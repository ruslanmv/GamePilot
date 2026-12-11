"""Frame sources for the Guide: fixture, UVC capture card, screen region.

One explicitly selected source per session. A source keeps only the latest
frame in memory (bounded buffer of one), reports health (black, frozen,
stale, disconnected, resolution change) and releases the device on ``close``.

Device ownership is enforced inside this process *and* across processes with
an OS file lock (``<state dir>/locks/capture-<id>.lock``), so GamePilot and
another cooperating app (for example BOT-MMORPG-AI's Platform Bridge) never
open the same capture card twice. The lock is released automatically if the
process dies.

Health thresholds and the "never present a synthetic frame as live" rule are
adapted from BOT-MMORPG-AI ``platform_bridge/frame_source.py`` (Apache-2.0).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

from .models import Frame, GuideError

BLACK_MEAN = 8.0  # mean pixel value below this = black / no signal
FROZEN_AFTER_S = 5.0  # identical frames for this long = frozen signal
STALE_AFTER_S = 2.0  # no new frame for this long = stale


def state_dir() -> Path:
    base = os.environ.get("GAMEPILOT_STATE_DIR")
    if base:
        return Path(base)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "GamePilot"
    return Path.home() / ".gamepilot"


# ---------------------------------------------------------------------------
# device ownership
# ---------------------------------------------------------------------------

_owners: dict[str, str] = {}
_owners_lock = threading.Lock()


class DeviceLock:
    """Process-wide plus cross-process exclusive ownership of one device."""

    def __init__(self, device_key: str, owner: str):
        self.device_key = device_key
        self.owner = owner
        self._fh = None

    def acquire(self) -> None:
        with _owners_lock:
            if self.device_key in _owners:
                raise GuideError(
                    "device_busy",
                    f"{self.device_key} is already in use by {_owners[self.device_key]}. "
                    "Stop that session first.",
                    409,
                )
            path = state_dir() / "locks" / f"capture-{_safe(self.device_key)}.lock"
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "a+b")  # noqa: SIM115 -- held for the session lifetime
            try:
                _lock_file(fh)
            except OSError as e:
                fh.close()
                raise GuideError(
                    "device_busy",
                    f"{self.device_key} is in use by another application "
                    "(for example OBS or BOT-MMORPG-AI). Close it there, or use OBS "
                    "Virtual Camera as the source.",
                    409,
                ) from e
            self._fh = fh
            _owners[self.device_key] = self.owner

    def release(self) -> None:
        with _owners_lock:
            if self._fh is not None:
                try:
                    _unlock_file(self._fh)
                finally:
                    self._fh.close()
                    self._fh = None
            if _owners.get(self.device_key) == self.owner:
                del _owners[self.device_key]


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)[:80]


def _lock_file(fh) -> None:
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_file(fh) -> None:
    if sys.platform == "win32":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------


class FrameHealth:
    def __init__(self) -> None:
        self.last_sig: bytes | None = None
        self.same_since: float | None = None
        self.size: tuple[int, int] | None = None
        self.resolution_changed = False

    def observe(self, rgb: np.ndarray, now: float) -> None:
        h, w = rgb.shape[:2]
        if self.size is not None and self.size != (w, h):
            self.resolution_changed = True
        self.size = (w, h)
        sig = rgb[:: max(1, h // 24), :: max(1, w // 32)].tobytes()
        if sig == self.last_sig:
            if self.same_since is None:
                self.same_since = now
        else:
            self.same_since = None
        self.last_sig = sig

    def report(self, frame: Frame | None, now: float, error: str | None) -> dict[str, Any]:
        problems: list[str] = []
        if error:
            problems.append(error)
        if frame is None:
            problems.append("no frame yet")
        else:
            if float(frame.rgb.mean()) < BLACK_MEAN:
                problems.append(
                    "black image: check the HDMI cable, that the console is on and that "
                    "HDCP is disabled for gameplay (PS5: Settings > System > HDMI)"
                )
            if frame.age_s(now) > STALE_AFTER_S:
                problems.append(f"stale: last frame {frame.age_s(now):.1f}s ago")
            if self.same_since is not None and now - self.same_since > FROZEN_AFTER_S:
                problems.append("frozen: the picture has not changed for a while")
        if self.resolution_changed:
            problems.append("resolution changed during the session")
        return {
            "ok": not problems,
            "problems": problems,
            "width": frame.width if frame else None,
            "height": frame.height if frame else None,
            "frame_age_s": round(frame.age_s(now), 2) if frame else None,
            "fixture": bool(frame.fixture) if frame else False,
        }


# ---------------------------------------------------------------------------
# sources
# ---------------------------------------------------------------------------


class FrameSource:
    kind = "base"
    fixture = False

    def __init__(self, source_id: str):
        self.source_id = source_id
        self._latest: Frame | None = None
        self._error: str | None = None
        self._health = FrameHealth()
        self._lock = threading.Lock()
        self._closed = False

    # subclasses implement _grab() -> np.ndarray (RGB uint8)
    def _grab(self) -> np.ndarray:
        raise NotImplementedError

    def open(self) -> None:
        self.latest(fresh=True)  # fail at start, not at the first question

    def latest(self, fresh: bool = True) -> Frame:
        """Return the newest frame. With ``fresh`` grab one now (on-demand)."""
        if self._closed:
            raise GuideError("source_closed", "the capture source is closed", 409)
        if fresh or self._latest is None:
            self._store(self._grab())
        assert self._latest is not None
        return self._latest

    def _store(self, rgb: np.ndarray) -> None:
        if rgb is None or rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
            raise GuideError("invalid_frame", "the source returned an invalid image", 502)
        now = time.monotonic()
        with self._lock:
            self._health.observe(rgb, now)
            self._latest = Frame(
                rgb=rgb,
                timestamp=now,
                wall_time=time.time(),
                source_id=self.source_id,
                source_kind=self.kind,
                fixture=self.fixture,
            )
            self._error = None

    def health(self) -> dict[str, Any]:
        with self._lock:
            return self._health.report(self._latest, time.monotonic(), self._error)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._latest = None  # clear memory


class FixtureFrameSource(FrameSource):
    """Synthetic open-world scene for demos and tests. Always labeled fixture.

    The minimap (bottom-left) shows a yellow objective marker whose direction
    changes with ``scene`` so a grounded answer can be checked against pixels.
    """

    kind = "fixture"
    fixture = True
    SCENES: ClassVar[dict[str, tuple[float, float]]] = {
        "north_east": (0.75, 0.2),
        "south_west": (0.25, 0.8),
        "west": (0.15, 0.5),
    }

    def __init__(self, source_id: str = "fixture:open_world", scene: str = "north_east"):
        super().__init__(source_id)
        if scene not in self.SCENES:
            raise GuideError("bad_scene", f"unknown fixture scene {scene!r}")
        self.scene = scene
        self._tick = 0

    def _grab(self) -> np.ndarray:
        h, w = 360, 640
        img = np.zeros((h, w, 3), np.uint8)
        y = np.linspace(0, 1, h // 2)[:, None]
        img[: h // 2] = (np.array([255, 140, 90]) * (1 - y) + np.array([70, 110, 200]) * y)[
            :, None, :
        ].astype(
            np.uint8
        )  # sunset sky
        img[h // 2 :] = (60, 62, 66)  # road
        img[h // 2 + 80 : h // 2 + 86, :] = (230, 220, 90)  # lane line
        for i, x in enumerate(range(40, w, 120)):  # palm silhouettes
            img[h // 2 - 70 - (i % 2) * 20 : h // 2, x : x + 6] = (30, 40, 30)
        # minimap
        mx, my, ms = 16, h - 116, 100
        img[my : my + ms, mx : mx + ms] = (34, 52, 70)
        img[my + ms // 2 - 2 : my + ms // 2 + 2, mx + 10 : mx + ms - 10] = (150, 150, 150)
        cx, cy = mx + ms // 2, my + ms // 2
        img[cy - 3 : cy + 3, cx - 3 : cx + 3] = (255, 255, 255)  # player
        fx, fy = self.SCENES[self.scene]
        ox, oy = mx + int(fx * ms), my + int(fy * ms)
        img[oy - 4 : oy + 4, ox - 4 : ox + 4] = (255, 214, 0)  # objective marker
        self._tick += 1
        img[0, 0] = (self._tick % 256, 0, 0)  # changes every grab: not frozen
        return img


class UVCFrameSource(FrameSource):
    """A UVC / DirectShow device: Elgato HD60/4K capture cards, OBS Virtual Camera.

    A reader thread keeps only the newest frame. ``opener`` is injectable for
    tests; by default OpenCV is used (``pip install gamepilot[capture]``).
    """

    kind = "uvc"

    def __init__(
        self,
        device_index: int,
        width: int = 1920,
        height: int = 1080,
        opener=None,
        owner: str = "GamePilot Guide",
    ):
        super().__init__(f"uvc:{device_index}")
        self.device_index = int(device_index)
        self.req = (int(width), int(height))
        self._opener = opener
        self._cap = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._fails = 0
        self._dev_lock = DeviceLock(f"uvc-{self.device_index}", owner)

    def open(self) -> None:
        self._dev_lock.acquire()
        try:
            if self._opener is not None:
                self._cap = self._opener(self.device_index)
            else:
                try:
                    import cv2
                except ImportError as e:
                    raise GuideError(
                        "capture_unavailable",
                        "OpenCV is not installed. Install the capture extra: "
                        "pip install 'gamepilot[capture]'",
                        501,
                    ) from e
                backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
                cap = cv2.VideoCapture(self.device_index, backend)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.req[0])
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.req[1])
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self._cap = cap
            if self._cap is None or not self._cap.isOpened():
                raise GuideError(
                    "device_unavailable",
                    f"could not open video device {self.device_index}. Check the USB "
                    "cable, that Elgato software or OBS is not holding the card, and the "
                    "Windows camera privacy setting for desktop apps.",
                    503,
                )
            ok, frame = self._cap.read()
            if not ok or frame is None:
                raise GuideError(
                    "no_signal",
                    "the device opened but delivered no picture. Check the HDMI input "
                    "and that the console is on.",
                    503,
                )
            self._store(np.ascontiguousarray(frame[:, :, ::-1]))
        except Exception:
            self._release_cap()
            self._dev_lock.release()
            raise
        self._thread = threading.Thread(target=self._loop, daemon=True, name=self.source_id)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                ok, frame = self._cap.read()
            except Exception as e:  # noqa: BLE001 -- surfaced through health
                ok, frame = False, None
                self._error = f"read error: {type(e).__name__}"
            if ok and frame is not None:
                self._fails = 0
                try:
                    self._store(np.ascontiguousarray(frame[:, :, ::-1]))
                except GuideError as e:
                    self._error = e.message
            else:
                self._fails += 1
                if self._fails >= 30:
                    self._error = "disconnected: the device stopped delivering frames"
                time.sleep(0.05)

    def _grab(self) -> np.ndarray:
        # The reader thread keeps the buffer fresh; on demand we return the newest.
        if self._latest is None:
            raise GuideError("no_signal", "no frame from the capture device yet", 503)
        if self._error and self._error.startswith("disconnected"):
            raise GuideError("disconnected", self._error, 503)
        return self._latest.rgb

    def latest(self, fresh: bool = True) -> Frame:
        if self._closed:
            raise GuideError("source_closed", "the capture source is closed", 409)
        self._grab()  # raises when disconnected
        assert self._latest is not None
        if self._latest.age_s() > STALE_AFTER_S:
            raise GuideError(
                "stale_frame",
                f"the newest frame is {self._latest.age_s():.1f}s old; the capture "
                "may have stalled",
                503,
            )
        return self._latest

    def _release_cap(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            finally:
                self._cap = None

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        self._release_cap()
        self._dev_lock.release()
        super().close()


class ScreenFrameSource(FrameSource):
    """A monitor or region of it (PS Remote Play / Steam window on this PC). Uses MSS."""

    kind = "screen"

    def __init__(self, monitor: int = 1, region: dict[str, int] | None = None, grabber=None):
        super().__init__(f"screen:{monitor}")
        self.monitor = int(monitor)
        self.region = region
        self._grabber = grabber
        self._mss = None

    def open(self) -> None:
        if self._grabber is None:
            try:
                import mss
            except ImportError as e:
                raise GuideError(
                    "capture_unavailable",
                    "MSS is not installed. Install: pip install 'gamepilot[screen]'",
                    501,
                ) from e
            self._mss = mss.mss()
        self.latest(fresh=True)

    def _grab(self) -> np.ndarray:
        if self._grabber is not None:
            return self._grabber()
        mons = self._mss.monitors
        if self.monitor >= len(mons):
            raise GuideError("bad_monitor", f"monitor {self.monitor} does not exist", 400)
        area = dict(mons[self.monitor])
        if self.region:
            area = {
                "left": area["left"] + int(self.region.get("left", 0)),
                "top": area["top"] + int(self.region.get("top", 0)),
                "width": int(self.region["width"]),
                "height": int(self.region["height"]),
            }
        shot = np.asarray(self._mss.grab(area))  # BGRA
        return np.ascontiguousarray(shot[:, :, 2::-1])

    def close(self) -> None:
        if self._mss is not None:
            self._mss.close()
            self._mss = None
        super().close()


def list_video_devices() -> list[dict[str, Any]]:
    """Name the video devices without opening them (opening could steal a card).

    Names come from DirectShow via ``pygrabber`` on Windows when installed;
    otherwise devices are listed by index only and the user picks one.
    """
    devices: list[dict[str, Any]] = []
    if sys.platform == "win32":
        try:
            from pygrabber.dshow_graph import FilterGraph

            for i, name in enumerate(FilterGraph().get_input_devices()):
                low = name.lower()
                devices.append(
                    {
                        "index": i,
                        "name": name,
                        "likely_capture_card": any(
                            k in low
                            for k in (
                                "elgato",
                                "game capture",
                                "cam link",
                                "hd60",
                                "4k60",
                                "4k x",
                                "avermedia",
                            )
                        ),
                        "obs_virtual_camera": "obs" in low,
                    }
                )
            return devices
        except Exception:  # noqa: BLE001,S110 -- fall back to index listing
            pass
    for i in range(4):
        devices.append(
            {
                "index": i,
                "name": f"Video device {i}",
                "likely_capture_card": False,
                "obs_virtual_camera": False,
            }
        )
    return devices


def encode_jpeg(rgb: np.ndarray, quality: int = 80, max_width: int | None = None) -> bytes:
    """JPEG bytes for preview/upload. OpenCV or Pillow; raises if neither."""
    if max_width and rgb.shape[1] > max_width:
        step = int(np.ceil(rgb.shape[1] / max_width))
        rgb = rgb[::step, ::step]
    try:
        import cv2

        ok, buf = cv2.imencode(".jpg", rgb[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
        if ok:
            return buf.tobytes()
    except ImportError:
        pass
    try:
        import io

        from PIL import Image

        out = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(rgb)).save(out, "JPEG", quality=int(quality))
        return out.getvalue()
    except ImportError:
        pass
    return encode_png(rgb)


def encode_png(rgb: np.ndarray) -> bytes:
    """Dependency-free PNG encoder (used when neither OpenCV nor Pillow is present)."""
    import struct
    import zlib

    h, w = rgb.shape[:2]
    raw = b"".join(b"\x00" + np.ascontiguousarray(rgb[y]).tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def image_mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
