"""Premium area: advanced integrations for the Guide. "Premium" is a feature label only:
there is no billing, licence check or paywall here.

Everything in this module is read-only:
- AutoTeach (BOT-MMORPG-AI) status: GET /premium/status and GET /premium/jobs on a
  sidecar running on this PC. The Guide never starts, cancels or rolls back a job and
  never activates a model; training stays in BOT-MMORPG-AI.
- Capture ownership: which app holds which capture card (capture-ownership/1 notes).
- Shared contracts: the versioned shapes GamePilot and BOT-MMORPG-AI agree on.
"""

from __future__ import annotations

import json
import os
import urllib.parse
from collections import Counter
from typing import Any

from . import GUIDE_VERSION
from .capture_lock import CONTRACT as CAPTURE_CONTRACT
from .capture_lock import lock_dir, read_owner
from .knowledge import GAMES
from .models import SPOILER_POLICIES, GuideError
from .providers import (
    CLOUD_ROUTES,
    LOCAL_ROUTES,
    ROUTE_LABELS,
    ROUTES,
    Transport,
    is_loopback_host,
)

AUTOTEACH_URL_ENV = "GAMEPILOT_BOTMMO_URL"
AUTOTEACH_TOKEN_ENV = "GAMEPILOT_BOTMMO_TOKEN"
AUTOTEACH_TIMEOUT_S = 4.0

FRAME_CONTRACT = "gamepilot.frame/1"


def autoteach_configured() -> dict[str, Any]:
    return {
        "url": os.environ.get(AUTOTEACH_URL_ENV, ""),
        "token_configured": bool(os.environ.get(AUTOTEACH_TOKEN_ENV)),
    }


def autoteach_status(url: str = "", token: str = "", transport=None) -> dict[str, Any]:
    """Read-only status of a BOT-MMORPG-AI sidecar on this PC."""
    url = (url or os.environ.get(AUTOTEACH_URL_ENV, "")).strip().rstrip("/")
    token = token or os.environ.get(AUTOTEACH_TOKEN_ENV, "")
    if not url:
        return {
            "configured": False,
            "message": f"Set {AUTOTEACH_URL_ENV} (and {AUTOTEACH_TOKEN_ENV}) to the "
            "BOT-MMORPG-AI sidecar running on this PC, or enter it here.",
        }
    u = urllib.parse.urlsplit(url)
    if u.scheme != "http" or not is_loopback_host(u.hostname) or u.username or u.password:
        raise GuideError(
            "egress_denied",
            "AutoTeach must be the BOT-MMORPG-AI app on this PC (http://127.0.0.1:<port>)",
        )
    send = transport or Transport(local_only=True)
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Auth-Token"] = token

    def get(path: str) -> Any:
        status, raw = send("GET", url + path, headers, None, AUTOTEACH_TIMEOUT_S)
        if status in (401, 403):
            raise GuideError("unauthorized", "AutoTeach refused the token", 401)
        if status != 200:
            raise GuideError("provider_unavailable", f"AutoTeach answered HTTP {status}", 503)
        try:
            return json.loads(raw)
        except ValueError as e:
            raise GuideError("bad_response", "AutoTeach did not return JSON", 502) from e

    out: dict[str, Any] = {"configured": True, "url": url, "read_only": True}
    st = get("/premium/status")
    out["available"] = bool(st.get("available"))
    out["version"] = st.get("version")
    if not out["available"]:
        out["reason"] = st.get("reason") or "the Premium AutoTeach plugin is not loaded"
        return out
    jobs = get("/premium/jobs").get("jobs") or []
    out["jobs"] = dict(Counter(str(j.get("state", "unknown")) for j in jobs if isinstance(j, dict)))
    ready = [j for j in jobs if isinstance(j, dict) and j.get("state") == "review_ready"]
    if ready:
        last = max(ready, key=lambda j: float(j.get("finished_at") or 0))
        plan = last.get("plan") if isinstance(last.get("plan"), dict) else {}
        out["last_review_ready"] = {
            "job_id": last.get("job_id"),
            "game_id": plan.get("game_id"),
            "task_id": plan.get("task_id"),
            "finished_at": last.get("finished_at"),
        }
    return out


def capture_owners() -> list[dict[str, Any]]:
    """Owner notes for capture cards. Informational: a crashed app can leave a stale note,
    but its OS lock is released, so the card can still be opened."""
    owners = []
    d = lock_dir()
    if not d.is_dir():
        return owners
    for note in sorted(d.glob("*.owner.json")):
        key = note.name[: -len(".owner.json")]
        data = read_owner(key)
        if not data:
            continue
        owners.append(
            {
                "device": key,
                "app": data.get("app"),
                "owner": data.get("owner"),
                "pid": data.get("pid"),
                "since": data.get("since"),
            }
        )
    return owners


def contracts() -> dict[str, Any]:
    """Versioned shapes shared with BOT-MMORPG-AI (and anything else that integrates)."""
    return {
        "guide_version": GUIDE_VERSION,
        "frame": {
            "contract": FRAME_CONTRACT,
            "pixels": "RGB uint8, shape (height, width, 3)",
            "fields": {
                "timestamp": "time.monotonic() seconds when captured",
                "wall_time": "time.time() seconds when captured",
                "source_id": "e.g. uvc-0, screen-1, fixture:north_east",
                "source_kind": "uvc | screen | fixture",
                "fixture": "true for synthetic frames (never shown as live)",
            },
            "compatible_with": "BOT-MMORPG-AI platform_bridge.frame_source.Frame",
        },
        "capture_ownership": {
            "contract": CAPTURE_CONTRACT,
            "device_key": "uvc-<OpenCV index>",
            "lock_dir_env": "GAMECAPTURE_LOCK_DIR",
            "lock": "msvcrt.locking byte 0 (Windows) / fcntl.flock (elsewhere), non-blocking",
            "owner_note": "<key>.owner.json {contract, app, owner, pid, since}",
        },
        "capture_capabilities": {
            "hdmi": {
                "video": True,
                "audio": True,
                "controller_input": False,
                "telemetry": False,
                "console_control": False,
            },
        },
        "games": GAMES,
        "spoiler_policies": list(SPOILER_POLICIES),
        "providers": {
            "routes": list(ROUTES),
            "local": list(LOCAL_ROUTES),
            "cloud": list(CLOUD_ROUTES),
            "labels": ROUTE_LABELS,
            "image_input": "verified per session with a synthetic probe image",
            "route_alias": "x_kind=route may be served by another model; served model recorded",
        },
    }
