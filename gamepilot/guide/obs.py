"""OBS Studio as a capture source, through obs-websocket 5 (built into OBS 28+).

Many players already have OBS open with the Elgato card or Remote Play in a
scene. Instead of OBS Virtual Camera, the Guide can ask OBS for a screenshot of
the program scene (what OBS is outputting) or of one named source.

Read-only by construction: the client sends only the request types in
``READ_ONLY_REQUESTS`` (it can never start a stream or recording, switch scenes
or change a setting), subscribes to no events, and connects only to this PC
(loopback). The OBS password comes from the setup form (kept in memory for the
session) or ``GAMEPILOT_OBS_PASSWORD``; it is never returned to the browser.

Protocol: https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.parse
import uuid
from typing import Any

import numpy as np

from .frames import FrameSource
from .models import GuideError
from .providers import is_loopback_host

DEFAULT_OBS_URL = "ws://127.0.0.1:4455"
READ_ONLY_REQUESTS = frozenset(
    {"GetVersion", "GetCurrentProgramScene", "GetSceneList", "GetInputList", "GetSourceScreenshot"}
)
OP_HELLO, OP_IDENTIFY, OP_IDENTIFIED, OP_REQUEST, OP_RESPONSE = 0, 1, 2, 6, 7


def auth_string(password: str, salt: str, challenge: str) -> str:
    """obs-websocket 5 authentication: base64(sha256(base64(sha256(pw+salt)) + challenge))."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def _connect_ws(url: str, timeout: float):
    try:
        from websockets.sync.client import connect
    except ImportError as e:  # pragma: no cover - websockets ships with uvicorn[standard]
        raise GuideError("capture_unavailable", "the websockets package is missing", 501) from e
    kwargs: dict[str, Any] = {
        "subprotocols": ["obswebsocket.json"],
        "open_timeout": timeout,
        "max_size": 32 * 1024 * 1024,
    }
    try:
        try:
            conn = connect(url, proxy=None, **kwargs)  # loopback: never via a proxy
        except TypeError:  # websockets < 15: no proxy argument (and no proxy use)
            conn = connect(url, **kwargs)
        # websockets 17 wants the context-manager form; entering it explicitly works
        # on every version (older ones return the connection itself).
        return conn.__enter__()
    except Exception as e:  # refused, timed out, or not an OBS WebSocket server
        raise GuideError(
            "obs_unreachable",
            "OBS is not reachable. In OBS open Tools → WebSocket Server Settings, "
            "tick Enable WebSocket server (port 4455) and try again. "
            f"({type(e).__name__})",
            503,
        ) from e


class ObsClient:
    def __init__(
        self,
        url: str = DEFAULT_OBS_URL,
        password: str = "",
        timeout: float = 5.0,
        connect=None,
    ):
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "ws" or not is_loopback_host(parts.hostname):
            raise GuideError(
                "bad_obs_url", "OBS must run on this PC: use ws://127.0.0.1:<port>", 400
            )
        self.url = url
        self.password = password or os.environ.get("GAMEPILOT_OBS_PASSWORD", "")
        self.timeout = timeout
        self._connect = connect or _connect_ws
        self._ws = None
        self.obs_version: str | None = None

    def _recv(self) -> dict[str, Any]:
        try:
            raw = self._ws.recv(timeout=self.timeout)
        except TimeoutError as e:
            raise GuideError("obs_timeout", "OBS did not answer in time", 504) from e
        except Exception as e:  # connection closed, e.g. wrong password (4009)
            code = getattr(getattr(e, "rcvd", None), "code", None)
            if code == 4009:
                raise GuideError(
                    "obs_auth_failed",
                    "OBS refused the password. Copy it from OBS → Tools → WebSocket Server "
                    "Settings → Show Connect Info.",
                    401,
                ) from e
            raise GuideError("obs_closed", f"OBS closed the connection ({code})", 502) from e
        msg = json.loads(raw)
        if not isinstance(msg, dict) or "op" not in msg:
            raise GuideError("obs_protocol", "unexpected message from OBS", 502)
        return msg

    def open(self) -> None:
        if self._ws is not None:
            return
        self._ws = self._connect(self.url, self.timeout)
        hello = self._recv()
        if hello["op"] != OP_HELLO:
            raise GuideError("obs_protocol", "OBS did not greet with Hello", 502)
        d = hello.get("d") or {}
        self.obs_version = d.get("obsWebSocketVersion")
        identify: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
        challenge = d.get("authentication")
        if challenge:
            if not self.password:
                self.close()
                raise GuideError(
                    "obs_password_required",
                    "OBS asks for a WebSocket password. Copy it from OBS → Tools → "
                    "WebSocket Server Settings → Show Connect Info.",
                    401,
                )
            identify["authentication"] = auth_string(
                self.password, challenge["salt"], challenge["challenge"]
            )
        self._ws.send(json.dumps({"op": OP_IDENTIFY, "d": identify}))
        if self._recv()["op"] != OP_IDENTIFIED:
            raise GuideError("obs_protocol", "OBS did not confirm the connection", 502)

    def request(self, request_type: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        if request_type not in READ_ONLY_REQUESTS:
            raise GuideError(
                "obs_request_refused",
                f"{request_type} is not a read-only OBS request; the Guide never controls OBS",
                403,
            )
        self.open()
        rid = uuid.uuid4().hex[:12]
        payload = {"requestType": request_type, "requestId": rid}
        if data:
            payload["requestData"] = data
        self._ws.send(json.dumps({"op": OP_REQUEST, "d": payload}))
        for _ in range(50):  # skip anything that is not our answer
            msg = self._recv()
            d = msg.get("d") or {}
            if msg["op"] == OP_RESPONSE and d.get("requestId") == rid:
                st = d.get("requestStatus") or {}
                if not st.get("result"):
                    raise GuideError(
                        "obs_request_failed",
                        f"OBS: {st.get('comment') or 'request failed'} (code {st.get('code')})",
                        409,
                    )
                return d.get("responseData") or {}
        raise GuideError("obs_protocol", "OBS never answered the request", 502)

    def sources(self) -> dict[str, Any]:
        scenes = self.request("GetSceneList")
        inputs = self.request("GetInputList")
        return {
            "program_scene": scenes.get("currentProgramSceneName"),
            "scenes": [
                s.get("sceneName") for s in scenes.get("scenes") or [] if s.get("sceneName")
            ],
            "inputs": [
                {"name": i.get("inputName"), "kind": i.get("inputKind")}
                for i in inputs.get("inputs") or []
                if i.get("inputName")
            ],
            "obs_websocket_version": self.obs_version,
        }

    def screenshot_jpeg(self, source: str, width: int = 1280) -> bytes:
        data = self.request(
            "GetSourceScreenshot",
            {
                "sourceName": source,
                "imageFormat": "jpg",
                "imageWidth": int(width),
                "imageCompressionQuality": 85,
            },
        )
        uri = data.get("imageData") or ""
        if "," not in uri:
            raise GuideError("obs_protocol", "OBS returned no image", 502)
        return base64.b64decode(uri.split(",", 1)[1])

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            finally:
                self._ws = None


def decode_jpeg(data: bytes) -> np.ndarray:
    try:
        import cv2
    except ImportError as e:
        raise GuideError(
            "capture_unavailable", "OpenCV is needed: pip install 'gamepilot[guide]'", 501
        ) from e
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise GuideError("invalid_frame", "OBS sent an image that could not be decoded", 502)
    return np.ascontiguousarray(bgr[:, :, ::-1])


class ObsFrameSource(FrameSource):
    """What OBS shows: the program scene (default) or one named source/scene.

    OBS keeps the capture card; GamePilot does not open the device, so there is
    no device-lock conflict with OBS. A blank or hidden source gives a black
    frame, which the frame health check reports.
    """

    kind = "obs"

    def __init__(
        self, source: str = "", url: str = DEFAULT_OBS_URL, password: str = "", client=None
    ):
        source = (source or "").strip()
        if len(source) > 200:
            raise GuideError("bad_source", "OBS source name is too long")
        super().__init__(f"obs:{source[:60] or 'program'}")
        self.source = source
        self.client = client or ObsClient(url, password)

    def _target(self) -> str:
        if self.source:
            return self.source
        name = self.client.request("GetCurrentProgramScene").get("currentProgramSceneName")
        if not name:
            raise GuideError("obs_request_failed", "OBS has no program scene", 409)
        return name

    def _grab(self) -> np.ndarray:
        return decode_jpeg(self.client.screenshot_jpeg(self._target()))

    def close(self) -> None:
        self.client.close()
        super().close()


def list_obs_sources(url: str = DEFAULT_OBS_URL, password: str = "", client=None) -> dict[str, Any]:
    c = client or ObsClient(url, password, timeout=3.0)
    try:
        return {"available": True, **c.sources()}
    except GuideError as e:
        return {"available": False, "error": e.to_dict()}
    finally:
        c.close()
