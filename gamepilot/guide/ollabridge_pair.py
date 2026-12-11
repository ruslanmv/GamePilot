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
import time
from pathlib import Path
from typing import Any

from .models import GuideError
from .providers import Transport

OLLABRIDGE_URL = "https://app.ollabridge.com"
PAIR_PATH = "/device/pair-simple"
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
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "server": OLLABRIDGE_URL,
        "device_token": data["device_token"],
        "device_id": data.get("device_id"),
        "paired_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    os.replace(tmp, path)
    return status()


def forget() -> dict[str, Any]:
    try:
        _file().unlink()
    except FileNotFoundError:
        pass
    return status()
