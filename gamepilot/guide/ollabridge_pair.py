"""Sign in to OllaBridge Cloud with a pairing code (the simple way).

On app.ollabridge.com, "Pair a device" shows a code such as ``TEYF-6221``. The
player pastes it into GamePilot and presses Pair; GamePilot calls OllaBridge
Cloud's one-step ``POST /device/pair-simple`` and gets a device token. That token
then signs in both the AI (``ollabridge_cloud`` route) and voice (the
``/v1/voice/*`` bridge). Pasting an API key still works as the alternative.

The token stays on this PC's server side: a private file in GamePilot's state
folder (mode 0600 where the OS supports it). It is never sent to the browser,
logged or put in a session status.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

from .models import GuideError
from .providers import Transport

OLLABRIDGE_URL = "https://app.ollabridge.com"
PAIR_PATH = "/device/pair-simple"
START_PATH = "/device/start"
POLL_PATH = "/device/poll"
MODELS_PATH = "/v1/models"
_HEADERS = {
    "User-Agent": "gamepilot-guide/0.1",  # Cloudflare refuses Python's default
    "Content-Type": "application/json",
    "Accept": "application/json",
}
# The sign-in in progress (device-code flow). Server-side only: the device code
# is the secret that collects the token and never goes to the browser.
_pending: dict[str, Any] = {}
_pending_lock = threading.Lock()
_CODE = re.compile(r"^[A-Z0-9]{8}$")


def state_dir() -> Path:
    env = os.environ.get("GAMEPILOT_STATE_DIR")
    if env:
        return Path(env)
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "GamePilot"
    return Path.home() / ".config" / "gamepilot"


def _file() -> Path:
    return state_dir() / "ollabridge.json"


def normalize_code(code: str) -> str:
    raw = re.sub(r"[\s-]", "", code or "").upper()
    if not _CODE.match(raw):
        raise GuideError(
            "bad_pairing_code",
            "a pairing code has 8 letters and digits, like TEYF-6221",
            400,
        )
    return f"{raw[:4]}-{raw[4:]}"


def paired_token() -> str:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    token = data.get("device_token") if isinstance(data, dict) else ""
    return token if isinstance(token, str) else ""


def status() -> dict[str, Any]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    paired = bool(isinstance(data, dict) and data.get("device_token"))
    return {
        "paired": paired,
        "device_id": data.get("device_id") if paired else None,
        "paired_at": data.get("paired_at") if paired else None,
        "server": OLLABRIDGE_URL,
    }


def pair(code: str, transport=None) -> dict[str, Any]:
    user_code = normalize_code(code)
    send = transport or Transport(local_only=False)
    body = json.dumps(
        {
            "code": user_code,
            "label": "GamePilot Guide",
            "client": {"name": "GamePilot", "version": "0.1"},
        }
    ).encode()
    headers = {
        "User-Agent": "gamepilot-guide/0.1",  # Cloudflare refuses Python's default
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    status_code, raw = send("POST", OLLABRIDGE_URL + PAIR_PATH, headers, body, 30.0)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        data = {}
    if status_code != 200 or data.get("status") != "ok" or not data.get("device_token"):
        msg = data.get("error") or (data.get("detail") if isinstance(data, dict) else None)
        raise GuideError(
            "pairing_failed",
            f"OllaBridge Cloud did not accept the code: {msg or f'HTTP {status_code}'}",
            400 if status_code in (200, 400, 404, 422) else 502,
        )
    _save(data["device_token"], data.get("device_id"))
    return status()


def _save(token: str, device_id: str | None) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "server": OLLABRIDGE_URL,
        "device_token": token,
        "device_id": device_id,
        "paired_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    os.replace(tmp, path)


def _post(send, path: str, payload: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode() if payload is not None else b"{}"
    status_code, raw = send("POST", OLLABRIDGE_URL + path, dict(_HEADERS), body, 30.0)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        data = {}
    return status_code, data if isinstance(data, dict) else {}


def start_signin(transport=None) -> dict[str, Any]:
    """Begin "Sign in with OllaBridge": a code the player approves on the website.

    Returns the code and the approval link for the browser; the device code that
    later collects the token stays here.
    """
    send = transport or Transport(local_only=False)
    status_code, data = _post(send, START_PATH, None)
    code, device_code = data.get("user_code"), data.get("device_code")
    if status_code != 200 or not code or not device_code:
        raise GuideError(
            "signin_failed",
            f"OllaBridge Cloud could not start a sign-in (HTTP {status_code})",
            502,
        )
    expires_in = int(data.get("expires_in") or 600)
    # Only ever send the player to OllaBridge's own site.
    url = str(data.get("verification_url") or "")
    if not url.startswith(OLLABRIDGE_URL + "/"):
        url = OLLABRIDGE_URL + "/link"
    link = f"{url}?code={urllib.parse.quote(code)}"
    with _pending_lock:
        _pending.clear()
        _pending.update(
            device_code=device_code, user_code=code, expires_at=time.time() + expires_in
        )
    return {
        "state": "pending",
        "user_code": code,
        "verification_url": link,
        "expires_in": expires_in,
    }


def poll_signin(transport=None) -> dict[str, Any]:
    """One check of the sign-in in progress; saves the token when approved."""
    with _pending_lock:
        pending = dict(_pending)
    if not pending:
        return {"state": "none", **status()}
    if time.time() > pending["expires_at"]:
        cancel_signin()
        return {"state": "expired"}
    send = transport or Transport(local_only=False)
    status_code, data = _post(send, POLL_PATH, {"device_code": pending["device_code"]})
    state = data.get("status")
    if status_code == 404 or state == "expired":
        cancel_signin()
        return {"state": "expired"}
    if status_code != 200:
        return {"state": "pending", "user_code": pending["user_code"], "retrying": True}
    if state == "approved":
        cancel_signin()
        if not data.get("device_token"):
            # Approved with the website's other "confirm" button, which does not
            # hand the token to the app: say so instead of waiting forever.
            raise GuideError(
                "signin_failed",
                "OllaBridge approved the sign-in but did not send GamePilot its key. "
                "Press Sign in again and approve on the page that opens.",
                502,
            )
        _save(data["device_token"], data.get("device_id"))
        return {"state": "approved", **status()}
    return {"state": "pending", "user_code": pending["user_code"]}


def cancel_signin() -> None:
    with _pending_lock:
        _pending.clear()


_PAID_FALLBACK = ("homepilot-auto", "homepilot-vision", "cheap-reasoning", "grok-best")
# Routes that read a game screenshot correctly in GamePilot's own live checks.
VISION_CHECKED = ("free-fast", "free-best", "homepilot-vision")


def models(token: str, transport=None) -> dict[str, Any]:
    """The AI models of the signed-in OllaBridge Cloud account, for the picker."""
    if not token:
        raise GuideError("not_signed_in", "sign in to OllaBridge Cloud first", 401)
    send = transport or Transport(local_only=False)
    headers = {k: v for k, v in _HEADERS.items() if k != "Content-Type"}
    headers["Authorization"] = f"Bearer {token}"
    status_code, raw = send("GET", OLLABRIDGE_URL + MODELS_PATH, headers, None, 30.0)
    if status_code in (401, 403):
        raise GuideError(
            "not_signed_in", "OllaBridge Cloud no longer accepts this sign-in; sign in again", 401
        )
    if status_code != 200:
        raise GuideError(
            "provider_unavailable", f"OllaBridge Cloud answered HTTP {status_code}", 502
        )
    try:
        items = json.loads(raw.decode("utf-8")).get("data") or []
    except (ValueError, AttributeError):
        items = []
    out = []
    for m in items:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        mid = str(m["id"])
        out.append(
            {
                "id": mid,
                "name": m.get("display_name") or mid,
                "description": m.get("description") or "",
                "kind": m.get("x_kind"),
                "status": m.get("x_status"),
                "available": m.get("x_available", True),
                "cost": (
                    "free"
                    if mid.startswith("free-") or mid.endswith("-free")
                    else ("may_cost" if mid in _PAID_FALLBACK else "unknown")
                ),
                "vision_checked": mid in VISION_CHECKED,
            }
        )
    rank = {"free-fast": 0, "free-best": 1, "homepilot-vision": 2}
    out.sort(key=lambda x: (rank.get(x["id"], 9), x["cost"] != "free", x["id"]))
    return {
        "models": out,
        "recommended": "free-fast" if any(x["id"] == "free-fast" for x in out) else None,
    }


def forget() -> dict[str, Any]:
    cancel_signin()
    try:
        _file().unlink()
    except FileNotFoundError:
        pass
    return status()
