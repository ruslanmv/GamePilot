"""Optional perception models from BOT-MMORPG-AI's ModelHub (read-only contract).

GamePilot does not load model files itself (no pickle, no foreign code). It asks
the BOT-MMORPG-AI app running on THIS PC to look at a picture with a model the
player already downloaded there, through that app's own read-only "Try it"
route. Rules:

* Loopback only (http://127.0.0.1:<port>), with the app's token.
* Only models the BOT-MMORPG-AI store marks Official (admin-approved, weights hash
  pinned) and that are installed; the player picks one explicitly.
* The answer is an *observation* (label + confidence) for the awareness engine,
  never proof that a game is supported and never a control action.
* No training, no activation, no job is started; a failure just disables it.
"""

from __future__ import annotations

import base64
import json
import time
import urllib.parse
from typing import Any

from .models import GuideError
from .providers import Transport, is_loopback_host

CONTRACT = "gamepilot.perception/1"
TIMEOUT_S = 10.0
MIN_INTERVAL_S = 0.5  # at most 2 pictures a second


class BotPerception:
    """Callable: rgb -> (label, confidence) using one reviewed ModelHub model."""

    def __init__(self, url: str, token: str, repo_id: str, transport=None, clock=time.monotonic):
        u = urllib.parse.urlsplit((url or "").strip().rstrip("/"))
        if u.scheme != "http" or not is_loopback_host(u.hostname) or u.username or u.password:
            raise GuideError(
                "egress_denied", "perception models come only from BOT-MMORPG-AI on this PC"
            )
        self.url = f"{u.scheme}://{u.netloc}"
        self.token = token
        self.repo_id = repo_id
        self.send = transport or Transport(local_only=True)
        self.clock = clock
        self._last = -1e9
        self.info: dict[str, Any] | None = None

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["X-Auth-Token"] = self.token
        status, raw = self.send(
            "POST", self.url + path, headers, json.dumps(body).encode(), TIMEOUT_S
        )
        if status in (401, 403):
            raise GuideError("unauthorized", "BOT-MMORPG-AI refused the token", 401)
        if status != 200:
            raise GuideError("perception_unavailable", f"BOT-MMORPG-AI answered HTTP {status}", 503)
        try:
            return json.loads(raw)
        except ValueError as e:
            raise GuideError("bad_response", "BOT-MMORPG-AI did not return JSON", 502) from e

    def check(self) -> dict[str, Any]:
        """Accept only an Official (reviewed) model that is installed on this PC."""
        d = self._post("/premium/store/details", {"repo_id": self.repo_id})
        card = d  # BOT-MMORPG-AI returns the model card fields at the top level
        if d.get("approved") is not True:
            raise GuideError(
                "not_reviewed", "only Official (reviewed) models can be used for perception", 403
            )
        classes = d.get("classes") or []
        if not isinstance(classes, list) or not classes:
            raise GuideError("bad_model", "the model has no labels", 422)
        self.info = {
            "contract": CONTRACT,
            "repo_id": self.repo_id,
            "classes": [str(c)[:40] for c in classes][:32],
            "license": card.get("license"),
            "score": card.get("score"),
            "game": card.get("game"),
        }
        return self.info

    def __call__(self, rgb) -> tuple[str, float] | None:
        if self.info is None:
            return None
        now = self.clock()
        if now - self._last < MIN_INTERVAL_S:
            return None
        self._last = now
        from .frames import encode_jpeg

        jpg = encode_jpeg(rgb, quality=80, max_width=640)
        out = self._post(
            "/premium/store/try",
            {"repo_id": self.repo_id, "image_b64": base64.b64encode(jpg).decode()},
        )
        label, conf = out.get("label"), out.get("confidence")
        if not isinstance(label, str) or not isinstance(conf, (int, float)):
            return None
        if label not in (self.info or {}).get("classes", []):
            return None  # only labels the reviewed model declares
        return label, float(conf)
