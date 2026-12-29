"""FastAPI router for the read-only Guide: ``/guide/*``.

Request guard (every route): the client and the Host header must be loopback
(defeats DNS rebinding), cross-site requests are refused, an Origin header
must match the Host, and state-changing calls need ``X-GamePilot-Guide: 1``
(a custom header that a cross-origin page cannot send without CORS approval).
Set ``GAMEPILOT_GUIDE_ALLOW_REMOTE=1`` only on a trusted LAN.

Server-side credentials come from environment variables so keys never have to
be typed into, or returned to, the browser:
``GAMEPILOT_OLLABRIDGE_CLOUD_KEY``, ``GAMEPILOT_OPENAI_API_KEY``,
``GAMEPILOT_GEMINI_API_KEY``, ``GAMEPILOT_ANTHROPIC_API_KEY``,
``GAMEPILOT_OLLABRIDGE_LOCAL_KEY``, ``GAMEPILOT_SONIC_API_KEY``.
"""

from __future__ import annotations

import base64
import os
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import GUIDE_VERSION, knowledge, ollabridge_pair, premium
from .frames import _mss_factory, list_video_devices, list_windows
from .models import SPOILER_POLICIES, GuideError
from .providers import (
    DEFAULT_BASE,
    LOCAL_ROUTES,
    ROUTE_LABELS,
    ROUTES,
    ProviderConfig,
    is_loopback_host,
    make_provider,
)
from .session import PLATFORMS, GuideManager, SessionSettings
from .voice import (
    DEFAULT_SONIC_URL,
    MAX_AUDIO_BYTES,
    OLLABRIDGE_VOICE_URL,
    VoiceConfig,
    split_for_speech,
)

KEY_ENV = {
    "ollabridge_cloud": "GAMEPILOT_OLLABRIDGE_CLOUD_KEY",
    "ollabridge_local": "GAMEPILOT_OLLABRIDGE_LOCAL_KEY",
    "openai": "GAMEPILOT_OPENAI_API_KEY",
    "gemini": "GAMEPILOT_GEMINI_API_KEY",
    "anthropic": "GAMEPILOT_ANTHROPIC_API_KEY",
}
NO_STORE = {"Cache-Control": "no-store"}
AUDIO_FILE = File(...)
LANGUAGE_FORM = Form(default="")


def _loopback(host: str | None) -> bool:
    """True only for ``localhost`` or a loopback IP literal (optionally with a port).

    Hostnames such as ``127.example.com`` are not loopback: a DNS-rebinding page
    could otherwise keep its own origin and pass every other check.
    """
    if not host:
        return False
    h = host.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        if end < 0:
            return False
        h = h[1:end]
    elif h.count(":") == 1:
        h = h.split(":")[0]
    return is_loopback_host(h)


def guard(request: Request) -> None:
    allow_remote = os.environ.get("GAMEPILOT_GUIDE_ALLOW_REMOTE", "").strip() == "1"
    if not allow_remote:
        client = request.client.host if request.client else None
        if not _loopback(client) or not _loopback(request.headers.get("host")):
            raise GuideError("forbidden", "the Guide only accepts requests from this computer", 403)
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise GuideError("forbidden", "cross-site requests are refused", 403)
    origin = request.headers.get("origin")
    if origin and origin.split("://", 1)[-1] != request.headers.get("host"):
        raise GuideError("forbidden", "cross-origin requests are refused", 403)
    if request.method not in ("GET", "HEAD") and request.headers.get("x-gamepilot-guide") != "1":
        raise GuideError("forbidden", "missing X-GamePilot-Guide header", 403)


class ProviderIn(BaseModel):
    route: str = "mock"
    model: str = ""
    base_url: str = ""
    api_key: str = Field(default="", repr=False)
    cloud_consent: bool = False


class VoiceIn(BaseModel):
    enabled: bool = False
    service: str = "sonicagent"  # or "ollabridge_cloud"
    base_url: str = "http://127.0.0.1:8000"
    api_key: str = Field(default="", repr=False)
    remote_consent: bool = False
    language: str = "en"
    voice: str = ""


class StartIn(BaseModel):
    platform_id: str = "demo"
    game_id: str = "gta_vi"
    source: dict[str, Any] = Field(default_factory=lambda: {"kind": "fixture"})
    provider: ProviderIn = Field(default_factory=ProviderIn)
    voice: VoiceIn = Field(default_factory=VoiceIn)
    spoiler_policy: str = "hints"
    locale: str = "en"
    strict_local: bool = True
    awareness: bool = False  # optional local screen watching (feature-gated)
    wiki: str = Field(default="", max_length=100)  # a wiki saved on this PC (/games)
    game_title: str = Field(default="", max_length=80)
    buddy: bool = False  # the Chat tab: talks like a gaming friend


class LookIn(BaseModel):
    platform_id: str = "ps5"
    source: dict[str, Any] = Field(default_factory=lambda: {"kind": "none"})


class CheckProviderIn(BaseModel):
    provider: ProviderIn
    strict_local: bool = True


class ObsIn(BaseModel):
    url: str = "ws://127.0.0.1:4455"
    password: str = Field(default="", repr=False, max_length=200)


class PairIn(BaseModel):
    code: str = Field(max_length=16)


class CheckVoiceIn(BaseModel):
    voice: VoiceIn
    strict_local: bool = True
    # With the OllaBridge Cloud voice service, the AI's OllaBridge sign-in is reused.
    provider: ProviderIn | None = None


class AskIn(BaseModel):
    question: str
    speak: bool = False


class MobileEnableIn(BaseModel):
    address: str
    port: int = 8765


class MobileApproveIn(BaseModel):
    request_id: str
    approve: bool


class AutoTeachIn(BaseModel):
    url: str = Field(default="", max_length=200)
    token: str = Field(default="", max_length=200, repr=False)


class SpeakIn(BaseModel):
    text: str


def _ollabridge_key() -> str:
    """Server-side OllaBridge sign-in: env key, else the paired device token."""
    return os.environ.get(KEY_ENV["ollabridge_cloud"], "") or ollabridge_pair.paired_token()


def _provider_dict(p: ProviderIn) -> dict[str, Any]:
    d = p.model_dump()
    if not d["api_key"] and p.route == "ollabridge_cloud":
        d["api_key"] = _ollabridge_key()
    elif not d["api_key"] and p.route in KEY_ENV:
        d["api_key"] = os.environ.get(KEY_ENV[p.route], "")
    return d


def _voice_dict(v: VoiceIn, provider: ProviderIn | None = None) -> dict[str, Any]:
    """Voice settings with the key filled in on the server side.

    SonicAgent: GAMEPILOT_SONIC_API_KEY. OllaBridge Cloud: the same OllaBridge
    sign-in as the AI (the key typed for the OllaBridge Cloud route, else
    GAMEPILOT_OLLABRIDGE_CLOUD_KEY), so one sign-in gives vision and voice.
    """
    d = v.model_dump()
    if d["api_key"]:
        return d
    if d["service"] == "ollabridge_cloud":
        if provider is not None and provider.route == "ollabridge_cloud" and provider.api_key:
            d["api_key"] = provider.api_key
        else:
            d["api_key"] = _ollabridge_key()
    else:
        d["api_key"] = os.environ.get("GAMEPILOT_SONIC_API_KEY", "")
    return d


def make_router(
    manager: GuideManager | None = None, pair_transport=None, obs_client=None
) -> APIRouter:
    mgr = manager or GuideManager()
    router = APIRouter(prefix="/guide", tags=["guide"], dependencies=[Depends(guard)])
    router.manager = mgr  # type: ignore[attr-defined]  # for tests and shutdown

    @router.get("/catalog")
    def catalog() -> dict[str, Any]:
        return {
            "version": GUIDE_VERSION,
            "platforms": PLATFORMS,
            "games": knowledge.GAMES,
            "spoiler_policies": list(SPOILER_POLICIES),
            "providers": [
                {
                    "route": r,
                    "label": ROUTE_LABELS[r],
                    "local": r in LOCAL_ROUTES,
                    "default_base_url": DEFAULT_BASE.get(r, ""),
                    "server_key_configured": bool(
                        _ollabridge_key()
                        if r == "ollabridge_cloud"
                        else os.environ.get(KEY_ENV.get(r, ""), "")
                    ),
                }
                for r in ROUTES
            ],
            "voice_server_key_configured": bool(os.environ.get("GAMEPILOT_SONIC_API_KEY")),
            "ollabridge": ollabridge_pair.status(),
            "voice_services": [
                {
                    "id": "ollabridge_cloud",
                    "label": "OllaBridge Cloud (uses your OllaBridge sign-in)",
                    "local": False,
                    "default_base_url": OLLABRIDGE_VOICE_URL,
                    "server_key_configured": bool(_ollabridge_key()),
                },
                {
                    "id": "sonicagent",
                    "label": "SonicAgent (this PC or your own server)",
                    "local": True,
                    "default_base_url": DEFAULT_SONIC_URL,
                    "server_key_configured": bool(os.environ.get("GAMEPILOT_SONIC_API_KEY")),
                },
            ],
            "read_only": True,
        }

    @router.get("/devices")
    def devices(video_only: bool = False) -> dict[str, Any]:
        if video_only:  # Quick play's plug-in watcher: names only, every few seconds
            return {"video": list_video_devices()}
        monitors = None
        try:
            import mss

            with _mss_factory(mss)() as m:
                monitors = [
                    {"index": i, "width": mon["width"], "height": mon["height"]}
                    for i, mon in enumerate(m.monitors)
                    if i > 0
                ]
        except Exception:  # noqa: BLE001 -- screen capture is optional
            monitors = None
        return {"video": list_video_devices(), "monitors": monitors, "windows": list_windows()}

    @router.post("/providers/check")
    def check_provider(body: CheckProviderIn) -> dict[str, Any]:
        cfg = ProviderConfig(**_provider_dict(body.provider))
        cfg.max_requests = 3
        provider = make_provider(cfg, body.strict_local)
        result = provider.preflight()
        try:
            result["models"] = (
                [m.get("id") for m in provider.list_models()][:100]
                if result.get("model_listed") is not None
                else []
            )
        except GuideError:
            result["models"] = []
        return result

    @router.post("/providers/models")
    def provider_models(body: CheckProviderIn) -> dict[str, Any]:
        d = _provider_dict(body.provider)
        d["model"] = d["model"] or "_list_"
        cfg = ProviderConfig(**d)
        cfg.max_requests = 1
        provider = make_provider(cfg, body.strict_local)
        return {"models": [m.get("id") for m in provider.list_models()][:200]}

    @router.post("/voice/check")
    def check_voice(body: CheckVoiceIn) -> dict[str, Any]:
        cfg = VoiceConfig(**_voice_dict(body.voice, body.provider))
        cfg.validate(body.strict_local)
        v = mgr.voice_factory(cfg)
        out = v.check()
        try:
            out["voices"] = v.voices(cfg.language)
        except GuideError as e:
            out["voices"] = []
            out["problems"].append(e.message)
        return out

    @router.post("/session")
    def start(body: StartIn) -> dict[str, Any]:
        settings = SessionSettings(
            platform_id=body.platform_id,
            game_id=body.game_id,
            source=body.source,
            provider=_provider_dict(body.provider),
            voice=_voice_dict(body.voice, body.provider),
            spoiler_policy=body.spoiler_policy,
            locale=body.locale,
            strict_local=body.strict_local,
            awareness=body.awareness,
            wiki=body.wiki,
            game_title=body.game_title,
            buddy=body.buddy,
        )
        return mgr.start(settings)

    @router.get("/session")
    def status() -> dict[str, Any]:
        return mgr.status()

    @router.post("/look")
    def look(body: LookIn) -> dict[str, Any]:
        """Connect or disconnect the game's picture; the conversation goes on."""
        return mgr.look(body.source, body.platform_id)

    @router.post("/coach")
    def coach(speak: bool = False) -> dict[str, Any]:
        """One tip about what is on screen now, or null when there is nothing useful to say."""
        ans = mgr.coach()
        if ans is None:
            return {"answer": None}
        return {"answer": ans.to_dict(), **(_speak_answer(ans.answer) if speak else {})}

    @router.delete("/session")
    def stop() -> dict[str, Any]:
        return mgr.stop()

    @router.delete("/history")
    def clear_history() -> dict[str, Any]:
        return mgr.clear_history()

    @router.post("/cancel")
    def cancel() -> dict[str, Any]:
        return mgr.cancel()

    @router.get("/frame.jpg")
    def frame() -> Response:
        data, meta = mgr.preview_jpeg()
        media = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
        return Response(
            data,
            media_type=media,
            headers={
                **NO_STORE,
                "X-Guide-Fixture": "1" if meta["fixture"] else "0",
                "X-Guide-Frame-Age": str(meta["age_s"]),
            },
        )

    def _speak_answer(text: str) -> dict[str, Any]:
        s = mgr.session
        if s is None or s.voice is None:
            return {"speech": None}
        parts = split_for_speech(text)
        if not parts:
            return {"speech": None}
        try:
            # Speak the first sentence now; the browser fetches the rest from
            # /guide/speak while it plays, so audio starts sooner.
            wav, meta = s.voice.speak(parts[0])
            return {
                "speech": {
                    "wav_b64": base64.b64encode(wav).decode(),
                    **meta,
                    "rest": parts[1:],
                }
            }
        except GuideError as e:
            return {"speech": None, "speech_error": e.to_dict()}

    @router.post("/ask")
    def ask(body: AskIn) -> dict[str, Any]:
        ans = mgr.ask(body.question)
        out: dict[str, Any] = {"question": body.question, "answer": ans.to_dict()}
        if body.speak and ans.answer:  # commands like "mute" have nothing to say
            out.update(_speak_answer(ans.answer))
        return out

    @router.post("/voice/ask")
    async def voice_ask(
        audio: UploadFile = AUDIO_FILE, language: str = LANGUAGE_FORM
    ) -> dict[str, Any]:
        s = mgr._require()
        if s.voice is None:
            raise GuideError(
                "voice_off", "voice is not enabled for this session; type your question", 409
            )
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            raise GuideError("audio_too_large", "keep spoken questions under 15 seconds", 413)
        from starlette.concurrency import run_in_threadpool

        heard = await run_in_threadpool(
            s.voice.transcribe,
            data,
            audio.filename or "question.webm",
            audio.content_type or "",
            language or s.voice.cfg.language,
        )
        if not heard["text"]:
            raise GuideError(
                "no_speech", "I didn't catch that. Hold the talk button and speak clearly.", 422
            )
        ans = await run_in_threadpool(mgr.ask, heard["text"])
        ans.latency_ms["stt"] = heard["ms"]
        out: dict[str, Any] = {
            "question": heard["text"],
            "transcription": heard,
            "answer": ans.to_dict(),
        }
        if ans.answer:  # commands like "mute" or "stop listening" have nothing to say
            out.update(await run_in_threadpool(_speak_answer, ans.answer))
        if out.get("speech"):
            ans.latency_ms["tts"] = out["speech"]["ms"]
            out["answer"]["latency_ms"] = ans.latency_ms
        return out

    @router.post("/speak")
    def speak(body: SpeakIn) -> Response:
        s = mgr._require()
        if s.voice is None:
            raise GuideError("voice_off", "voice is not enabled for this session", 409)
        wav, _ = s.voice.speak(body.text)
        return Response(wav, media_type="audio/wav", headers=NO_STORE)

    # ---- Premium (feature label, no billing): read-only integrations ----
    @router.post("/obs/sources")
    def obs_sources(body: ObsIn) -> dict[str, Any]:
        """Scenes and inputs of OBS on this PC (read-only; for the source picker)."""
        from .obs import list_obs_sources

        client = obs_client(body.url, body.password) if obs_client else None
        return list_obs_sources(body.url, body.password, client=client)

    # ---- OllaBridge Cloud sign-in by pairing code (the token stays here) ----
    @router.get("/ollabridge")
    def ollabridge_status() -> dict[str, Any]:
        return ollabridge_pair.status()

    @router.post("/ollabridge/pair")
    def ollabridge_pair_code(body: PairIn) -> dict[str, Any]:
        return ollabridge_pair.pair(body.code, transport=pair_transport)

    @router.post("/ollabridge/signin")
    def ollabridge_signin_start() -> dict[str, Any]:
        return ollabridge_pair.start_signin(transport=pair_transport)

    @router.get("/ollabridge/signin")
    def ollabridge_signin_poll() -> dict[str, Any]:
        return ollabridge_pair.poll_signin(transport=pair_transport)

    @router.get("/ollabridge/models")
    def ollabridge_models() -> dict[str, Any]:
        return ollabridge_pair.models(_ollabridge_key(), transport=pair_transport)

    @router.delete("/ollabridge")
    def ollabridge_forget() -> dict[str, Any]:
        return ollabridge_pair.forget()

    @router.get("/premium")
    def premium_overview() -> dict[str, Any]:
        return {
            "label": "Premium (advanced features; no billing)",
            "autoteach": premium.autoteach_configured(),
            "capture_owners": premium.capture_owners(),
            "contracts": list(premium.contracts()),
        }

    @router.post("/premium/autoteach")
    def premium_autoteach(body: AutoTeachIn) -> dict[str, Any]:
        return premium.autoteach_status(body.url, body.token)

    @router.get("/premium/contracts")
    def premium_contracts() -> dict[str, Any]:
        return premium.contracts()

    @router.get("/hints")
    def hints(muted: bool = False) -> dict[str, Any]:
        """Opt-in smart hints (assistance mode smart_hints/exploration + awareness on)."""
        return {"hint": mgr.next_hint(muted)}

    # ---- optional phone companion (off by default; PC-side controls only) ----
    def gateway():
        if getattr(router, "mobile", None) is None:
            try:
                from .mobile import MobileGateway, MobileHub
            except ImportError as e:  # pragma: no cover - optional extra missing
                raise GuideError(
                    "mobile_unavailable",
                    "install the phone extra: pip install gamepilot[mobile]",
                    501,
                ) from e
            router.mobile = MobileGateway(MobileHub(), mgr)  # type: ignore[attr-defined]
        return router.mobile  # type: ignore[attr-defined]

    @router.get("/mobile")
    def mobile_state() -> dict[str, Any]:
        from .mobile import lan_addresses

        addrs = lan_addresses()
        if os.environ.get("GAMEPILOT_MOBILE_DEV_LOOPBACK") == "1":
            addrs.append("127.0.0.1")  # development only: a phone cannot reach it
        return {**gateway().public(), "addresses": addrs}

    @router.post("/mobile/enable")
    def mobile_enable(body: MobileEnableIn) -> dict[str, Any]:
        # Loopback cannot be reached by a phone; it is allowed only for local
        # development and tests when GAMEPILOT_MOBILE_DEV_LOOPBACK=1.
        dev = os.environ.get("GAMEPILOT_MOBILE_DEV_LOOPBACK") == "1"
        return gateway().enable(body.address, body.port, allow_loopback=dev)

    @router.post("/mobile/disable")
    def mobile_disable() -> dict[str, Any]:
        return gateway().disable()

    @router.post("/mobile/pair")
    def mobile_pair() -> dict[str, Any]:
        return gateway().pairing_payload()

    @router.post("/mobile/approve")
    def mobile_approve(body: MobileApproveIn) -> dict[str, Any]:
        return gateway().hub.approve(body.request_id, body.approve)

    @router.delete("/mobile/devices/{device_id}")
    def mobile_revoke(device_id: str) -> dict[str, Any]:
        return gateway().hub.revoke(device_id)

    @router.post("/mobile/mic/take-back")
    def mobile_mic_back() -> dict[str, Any]:
        gateway().hub.take_mic_back()
        return {"mic_owner": None}

    return router


async def guide_error_handler(_request: Request, exc: GuideError) -> JSONResponse:
    return JSONResponse({"error": exc.to_dict()}, status_code=exc.status, headers=NO_STORE)
