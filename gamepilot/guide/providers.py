"""Vision providers for the Guide. One route per session, never a silent fallback.

Routes
------
``mock``              Deterministic, offline. Reads the fixture minimap pixels. Demo/tests only.
``ollama``            Local Ollama (``/api/chat`` with images). Loopback only.
``ollabridge_local``  OllaBridge Local, OpenAI-compatible. Loopback only and the model must be
                      listed with ``source: ollama`` (served on this machine).
``ollabridge_cloud``  OllaBridge Cloud, OpenAI-compatible over HTTPS. Needs cloud consent.
``openai``            OpenAI Chat Completions with image input. Needs cloud consent.
``gemini``            Gemini through its OpenAI-compatible endpoint. Needs cloud consent.
``anthropic``         Claude Messages API with image input. Needs cloud consent.

Strict local mode allows only ``mock``, ``ollama`` and ``ollabridge_local``; their HTTP
client refuses any non-loopback address and ignores proxy settings, so GamePilot itself
cannot send a frame off the machine. (OllaBridge Local's own routing is checked at
preflight via the model's ``source``; per-request proof of the serving route is a known
gap shared with BOT-MMORPG-AI and tracked for OllaBridge PR #54.)

The OpenAI-compatible contract handling (User-Agent, 501 ``unsupported_capability``,
503 ``provider_unavailable``, route aliases that report their upstream model, strict
substitution checks for concrete models) is adapted from BOT-MMORPG-AI
``ai_training/gateway.py`` (Apache-2.0), where it was verified against a live
OllaBridge Cloud account on 2026-12-11.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .frames import encode_jpeg, image_mime
from .models import Frame, GuideError

USER_AGENT = "gamepilot-guide/0.1"
LOCAL_ROUTES = ("mock", "ollama", "ollabridge_local")
CLOUD_ROUTES = ("ollabridge_cloud", "openai", "gemini", "anthropic")
ROUTES = LOCAL_ROUTES + CLOUD_ROUTES
DEFAULT_BASE = {
    "ollama": "http://127.0.0.1:11434",
    "ollabridge_local": "http://127.0.0.1:11435/v1",
    "ollabridge_cloud": "https://app.ollabridge.com/v1",
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
}
ROUTE_LABELS = {
    "mock": "Demo (offline fixture provider)",
    "ollama": "Ollama on this PC",
    "ollabridge_local": "OllaBridge Local",
    "ollabridge_cloud": "OllaBridge Cloud",
    "openai": "OpenAI",
    "gemini": "Google Gemini",
    "anthropic": "Anthropic Claude",
}


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


@dataclass
class ProviderConfig:
    route: str
    model: str = ""
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    cloud_consent: bool = False
    timeout_s: float = 45.0
    max_image_width: int = 1280
    max_image_bytes: int = 1_500_000
    max_requests: int = 200  # per session
    max_tokens: int = 400

    def resolved_base(self) -> str:
        return (self.base_url or DEFAULT_BASE.get(self.route, "")).rstrip("/")

    def validate(self, strict_local: bool) -> None:
        if self.route not in ROUTES:
            raise GuideError("bad_route", f"unknown provider route {self.route!r}")
        if self.route == "mock":
            return
        if not self.model.strip():
            raise GuideError("no_model", "choose a model explicitly (there is no default)")
        base = self.resolved_base()
        u = urllib.parse.urlsplit(base)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise GuideError("bad_url", "the endpoint must be http(s)://host[:port]")
        if u.username or u.password:
            raise GuideError("bad_url", "do not put credentials in the endpoint URL")
        if self.route in LOCAL_ROUTES:
            if not is_loopback_host(u.hostname):
                raise GuideError(
                    "egress_denied",
                    f"{ROUTE_LABELS[self.route]} must run on this PC (localhost). "
                    "A remote machine is a cloud route.",
                )
        else:
            if strict_local:
                raise GuideError(
                    "strict_local",
                    "strict local mode is on: cloud vision routes are disabled",
                )
            if not self.cloud_consent:
                raise GuideError(
                    "consent_required",
                    "cloud vision sends your game screenshots to "
                    f"{u.hostname}. Turn on cloud consent to use it.",
                    403,
                )
            if u.scheme != "https":
                raise GuideError("bad_url", "cloud routes must use https")
            if self.route != "ollabridge_cloud" and not self.api_key:
                raise GuideError("no_key", f"{ROUTE_LABELS[self.route]} needs an API key")


@dataclass
class ProviderReply:
    text: str
    served_model: str | None
    request_ms: int


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: they would skip the loopback/DNS checks and carry the
    Authorization header to another host. A 3xx is returned as an error status."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Transport:
    """urllib transport. Local routes: proxies ignored and loopback enforced per call.
    Redirects are never followed."""

    def __init__(self, local_only: bool):
        self.local_only = local_only
        handlers: list[urllib.request.BaseHandler] = [_NoRedirect()]
        if local_only:
            handlers.append(urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float
    ):
        host = urllib.parse.urlsplit(url).hostname
        if self.local_only:
            if not is_loopback_host(host):
                raise GuideError("egress_denied", f"refusing non-local address {host}")
            try:  # localhost must really resolve to loopback
                for info in socket.getaddrinfo(host, None):
                    if not ipaddress.ip_address(info[4][0]).is_loopback:
                        raise GuideError("egress_denied", f"{host} resolves off this machine")
            except socket.gaierror as e:
                raise GuideError("provider_unreachable", f"cannot resolve {host}") from e
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            raise GuideError(
                "provider_unreachable",
                f"{host} is not reachable: {getattr(e, 'reason', e)}",
                503,
            ) from e


class VisionProvider:
    def __init__(self, cfg: ProviderConfig, transport=None):
        self.cfg = cfg
        self.send = transport or Transport(local_only=cfg.route in LOCAL_ROUTES)
        self.requests_used = 0
        self.model_kind: str | None = None  # "route" for OllaBridge Cloud aliases

    @property
    def label(self) -> str:
        return ROUTE_LABELS.get(self.cfg.route, self.cfg.route)

    def _budget(self) -> None:
        if self.requests_used >= self.cfg.max_requests:
            raise GuideError("budget_exhausted", "this session's request limit was reached", 429)
        self.requests_used += 1

    def _json(
        self, method: str, path: str, payload: Any = None, headers: dict[str, str] | None = None
    ):
        self._budget()
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        h.update(headers or {})
        body = json.dumps(payload).encode() if payload is not None else None
        status, raw = self.send(
            method, self.cfg.resolved_base() + path, h, body, self.cfg.timeout_s
        )
        try:
            data = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            data = None
        return status, data

    @staticmethod
    def _error_type(data: Any) -> str:
        cur = data
        for key in ("detail", "error"):
            if isinstance(cur, dict) and isinstance(cur.get(key), dict):
                cur = cur[key]
        return str(cur.get("type", "")) if isinstance(cur, dict) else ""

    def _raise_for(self, status: int, data: Any) -> None:
        etype = self._error_type(data)
        if status == 501 or etype == "unsupported_capability":
            raise GuideError(
                "no_image_support", f"{self.label} / {self.cfg.model} cannot accept images", 502
            )
        if status == 503 or etype == "provider_unavailable":
            raise GuideError(
                "provider_unavailable",
                f"{self.label} reports the model is unavailable; try again",
                503,
            )
        if status in (401, 403):
            raise GuideError(
                "unauthorized", f"{self.label} rejected the credentials ({status})", 502
            )
        if status == 404:
            raise GuideError(
                "model_not_found", f"{self.label} has no model {self.cfg.model!r}", 502
            )
        if status == 429:
            raise GuideError("rate_limited", f"{self.label} is rate limiting; wait and retry", 429)
        raise GuideError("bad_response", f"{self.label} answered HTTP {status}", 502)

    def _image(self, frame: Frame) -> tuple[str, str]:
        data = encode_jpeg(frame.rgb, quality=80, max_width=self.cfg.max_image_width)
        if len(data) > self.cfg.max_image_bytes:
            data = encode_jpeg(frame.rgb, quality=60, max_width=self.cfg.max_image_width // 2)
        if len(data) > self.cfg.max_image_bytes:
            raise GuideError(
                "payload_too_large", "the screenshot is too large for this provider", 413
            )
        return image_mime(data), base64.b64encode(data).decode()

    # -- interface ------------------------------------------------------
    def list_models(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def complete(self, system: str, user_text: str, frame: Frame | None) -> ProviderReply:
        raise NotImplementedError

    def preflight(self) -> dict[str, Any]:
        """Model listed + can it read a synthetic red image? Sends no game frames."""
        out: dict[str, Any] = {
            "route": self.cfg.route,
            "model": self.cfg.model,
            "ok": False,
            "blockers": [],
        }
        try:
            models = self.list_models()
            out["model_listed"] = any(m.get("id") == self.cfg.model for m in models)
            entry = next((m for m in models if m.get("id") == self.cfg.model), None)
            if entry is None:
                out["blockers"].append(f"model {self.cfg.model!r} is not listed by {self.label}")
                return out
            out["model_source"] = entry.get("source") or entry.get("x_source")
            if self.cfg.route == "ollabridge_local" and out["model_source"] != "ollama":
                out["blockers"].append(
                    f"strict local: OllaBridge lists this model with source "
                    f"{out['model_source']!r}, not local Ollama; it may leave this PC"
                )
                return out
            probe = _probe_frame()
            reply = self.complete(
                "You check whether image input works.",
                'What is the dominant color of this image? Reply only with JSON {"color": "red"|"green"|"blue"}.',
                probe,
            )
            out["served_model"] = reply.served_model
            out["image_input"] = "verified" if "red" in reply.text.lower() else "unverified"
            if out["image_input"] != "verified":
                out["blockers"].append("the model answered but did not read the test image")
            out["latency_ms"] = reply.request_ms
        except GuideError as e:
            out["blockers"].append(e.message)
            out["error_code"] = e.code
        out["ok"] = not out["blockers"]
        out["requests_used"] = self.requests_used
        return out


def _probe_frame() -> Frame:
    rgb = np.zeros((32, 32, 3), np.uint8)
    rgb[:, :] = (220, 20, 20)
    now = time.monotonic()
    return Frame(rgb, now, time.time(), "probe:red", "fixture", True)


class OpenAICompatibleProvider(VisionProvider):
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.cfg.api_key}"} if self.cfg.api_key else {}

    def list_models(self) -> list[dict[str, Any]]:
        status, data = self._json("GET", "/models", headers=self._auth())
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get("data"), list):
            self._raise_for(status, data)
        models = [m for m in data["data"] if isinstance(m, dict)]
        entry = next((m for m in models if m.get("id") == self.cfg.model), None)
        if entry is not None:
            self.model_kind = str(entry.get("x_kind") or entry.get("kind") or "model")
        return models

    def complete(self, system: str, user_text: str, frame: Frame | None) -> ProviderReply:
        content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
        if frame is not None:
            mime, b64 = self._image(frame)
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        payload = {
            "model": self.cfg.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "max_tokens": self.cfg.max_tokens,
            "temperature": 0.2,
        }
        t0 = time.monotonic()
        status, data = self._json("POST", "/chat/completions", payload, headers=self._auth())
        ms = int((time.monotonic() - t0) * 1000)
        if status != 200 or not isinstance(data, dict):
            self._raise_for(status, data)
        served = data.get("model")
        if served and served != self.cfg.model and self.model_kind != "route":
            raise GuideError(
                "model_substituted",
                f"asked for {self.cfg.model!r} but {served!r} answered; refusing a silent swap",
                502,
            )
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise GuideError("bad_response", f"{self.label} returned no answer", 502) from e
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        return ProviderReply(str(text or ""), str(served) if served else None, ms)


class OllamaProvider(VisionProvider):
    def list_models(self) -> list[dict[str, Any]]:
        status, data = self._json("GET", "/api/tags")
        if status != 200 or not isinstance(data, dict):
            self._raise_for(status, data)
        return [
            {"id": m.get("name"), "source": "ollama"}
            for m in data.get("models", [])
            if isinstance(m, dict)
        ]

    def complete(self, system: str, user_text: str, frame: Frame | None) -> ProviderReply:
        msg: dict[str, Any] = {"role": "user", "content": user_text}
        if frame is not None:
            msg["images"] = [self._image(frame)[1]]
        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "system", "content": system}, msg],
            "stream": False,
            "options": {"temperature": 0.2, "num_predict": self.cfg.max_tokens},
        }
        t0 = time.monotonic()
        status, data = self._json("POST", "/api/chat", payload)
        ms = int((time.monotonic() - t0) * 1000)
        if (
            status == 400
            and isinstance(data, dict)
            and "image" in str(data.get("error", "")).lower()
        ):
            raise GuideError(
                "no_image_support", f"Ollama model {self.cfg.model} cannot read images", 502
            )
        if status != 200 or not isinstance(data, dict):
            self._raise_for(status, data)
        text = (data.get("message") or {}).get("content", "")
        return ProviderReply(str(text), str(data.get("model") or self.cfg.model), ms)


class AnthropicProvider(VisionProvider):
    def _auth(self) -> dict[str, str]:
        return {"x-api-key": self.cfg.api_key, "anthropic-version": "2023-06-01"}

    def list_models(self) -> list[dict[str, Any]]:
        status, data = self._json("GET", "/models", headers=self._auth())
        if status != 200 or not isinstance(data, dict):
            self._raise_for(status, data)
        return [m for m in data.get("data", []) if isinstance(m, dict)]

    def complete(self, system: str, user_text: str, frame: Frame | None) -> ProviderReply:
        content: list[dict[str, Any]] = []
        if frame is not None:
            mime, b64 = self._image(frame)
            content.append(
                {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}
            )
        content.append({"type": "text", "text": user_text})
        payload = {
            "model": self.cfg.model,
            "system": system,
            "max_tokens": self.cfg.max_tokens,
            "messages": [{"role": "user", "content": content}],
        }
        t0 = time.monotonic()
        status, data = self._json("POST", "/messages", payload, headers=self._auth())
        ms = int((time.monotonic() - t0) * 1000)
        if status != 200 or not isinstance(data, dict):
            self._raise_for(status, data)
        text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict))
        return ProviderReply(text, str(data.get("model") or self.cfg.model), ms)


class MockVisionProvider(VisionProvider):
    """Offline provider for demos and tests. Reads the fixture minimap; never claims more."""

    MODEL = "fixture-reader"

    def __init__(self, cfg: ProviderConfig, transport=None):
        super().__init__(
            cfg,
            transport=lambda *a, **k: (_ for _ in ()).throw(GuideError("egress_denied", "mock")),
        )

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": self.MODEL, "source": "mock"}]

    def complete(self, system: str, user_text: str, frame: Frame | None) -> ProviderReply:
        self._budget()
        t0 = time.monotonic()
        if frame is None:
            return ProviderReply(
                json.dumps(
                    {
                        "answer": "I'm only a demo right now, so I can't really chat yet. "
                        "Connect an AI and I'll wake up!",
                        "mood": "happy",
                    }
                ),
                "fixture-reader",
                0,
            )
        rgb = frame.rgb
        if rgb.shape[0] <= 64:  # synthetic probe image
            r, g, b = rgb.reshape(-1, 3).mean(0)
            color = "red" if r > max(g, b) else "green" if g > b else "blue"
            return ProviderReply(json.dumps({"color": color}), "fixture-reader", 1)
        marker = np.argwhere((rgb[:, :, 0] > 230) & (rgb[:, :, 1] > 190) & (rgb[:, :, 2] < 40))
        player = np.argwhere((rgb[:, :, 0] > 245) & (rgb[:, :, 1] > 245) & (rgb[:, :, 2] > 245))
        if len(marker) and len(player):
            (my, mx), (py, px) = marker.mean(0), player.mean(0)
            dy, dx = my - py, mx - px
            ns = "north" if dy < -5 else "south" if dy > 5 else ""
            ew = "east" if dx > 5 else "west" if dx < -5 else ""
            direction = (ns + ("-" if ns and ew else "") + ew) or "right next to you"
            answer = {
                "answer": f"Your objective marker is to the {direction} on the minimap. Head {direction} and look for the yellow marker.",
                "observed": [
                    f"yellow objective marker on the minimap, {direction} of the player arrow"
                ],
                "inferred": [
                    "the yellow marker is the current objective (standard minimap convention)"
                ],
                "unknowns": ["the mission name is not visible on screen"],
            }
        else:
            answer = {
                "answer": "I can't see the minimap or an objective marker. Open the map and ask again.",
                "unknowns": ["no objective marker visible"],
                "ask_user_to_show": "map",
            }
        return ProviderReply(
            json.dumps(answer), "fixture-reader", int((time.monotonic() - t0) * 1000)
        )


def make_provider(cfg: ProviderConfig, strict_local: bool, transport=None) -> VisionProvider:
    cfg.validate(strict_local)
    if cfg.route == "mock":
        cfg.model = MockVisionProvider.MODEL  # the demo has exactly one model
        return MockVisionProvider(cfg)
    if cfg.route == "ollama":
        return OllamaProvider(cfg, transport)
    if cfg.route == "anthropic":
        return AnthropicProvider(cfg, transport)
    return OpenAICompatibleProvider(cfg, transport)
