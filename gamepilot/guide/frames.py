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

import sys
import threading
import time
from typing import Any, ClassVar

import numpy as np

from .capture_lock import CaptureLock, DeviceBusy
from .models import Frame, GuideError

DISCONNECT_AFTER = 30  # failed reads (~1.5 s) before the source counts as disconnected
RECONNECT_EVERY = 40  # failed reads (~2 s) between reopen attempts after a dropout
FIRST_FRAME_WAIT_S = 4.0  # capture cards can take a moment to lock onto HDMI
BLACK_MEAN = 8.0  # mean pixel value below this = black / no signal
FROZEN_AFTER_S = 5.0  # identical frames for this long = frozen signal
STALE_AFTER_S = 2.0  # no new frame for this long = stale


# ---------------------------------------------------------------------------
# device ownership
# ---------------------------------------------------------------------------

_owners: dict[str, str] = {}
_owners_lock = threading.Lock()


class DeviceLock:
    """Process-wide plus cross-application exclusive ownership of one device.

    The cross-process part is the shared ``capture-ownership/1`` contract
    (``capture_lock.py``), which BOT-MMORPG-AI implements too, so the two apps
    never open the same capture card at once.
    """

    def __init__(self, device_key: str, owner: str):
        self.device_key = device_key
        self.owner = owner
        self._lock = CaptureLock(device_key, app="GamePilot", owner=owner)

    def acquire(self) -> None:
        with _owners_lock:
            if self.device_key in _owners:
                raise GuideError(
                    "device_busy",
                    f"{self.device_key} is already in use by {_owners[self.device_key]}. "
                    "Stop that session first.",
                    409,
                )
            try:
                self._lock.acquire()
            except DeviceBusy as e:
                who = e.holder.get("app") or "another application (for example OBS)"
                raise GuideError(
                    "device_busy",
                    f"{self.device_key} is in use by {who}. Close it there, or share it "
                    "through OBS Virtual Camera.",
                    409,
                ) from e
            _owners[self.device_key] = self.owner

    def release(self) -> None:
        with _owners_lock:
            self._lock.release()
            if _owners.get(self.device_key) == self.owner:
                del _owners[self.device_key]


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


class NoPictureSource(FrameSource):
    """Chatting without a game picture: opens nothing and never claims to see anything."""

    kind = "none"

    def __init__(self) -> None:
        super().__init__("none")

    def open(self) -> None:
        self._closed = False

    def latest(self, fresh: bool = True) -> Frame:
        raise GuideError("no_picture", "your game is not connected to the chat yet", 409)

    def health(self) -> dict[str, Any]:
        return {"ok": True, "problems": [], "fixture": False, "frame_age_s": None}


class FixtureFrameSource(FrameSource):
    """Synthetic open-world scene for demos and tests. Always labeled fixture.

    A round minimap (bottom-left) shows a white player arrow, streets, water and a
    yellow objective blip with a route line; its direction depends on ``scene`` so
    a grounded answer can be checked against pixels. An objective line is drawn at
    the bottom when OpenCV is available. Generic art: no game assets.
    """

    kind = "fixture"
    fixture = True
    # scene -> (blip x, blip y) as a fraction of the minimap box, objective text
    SCENES: ClassVar[dict[str, tuple[float, float, str]]] = {
        "north_east": (0.78, 0.2, "Go to the marina."),
        "south_west": (0.22, 0.8, "Pick up the car at the garage."),
        "west": (0.12, 0.5, "Meet your contact at the diner."),
    }
    W, H = 1280, 720
    MAP_CX, MAP_CY, MAP_R = 150, 570, 120

    def __init__(self, source_id: str = "fixture:open_world", scene: str = "north_east"):
        super().__init__(source_id)
        if scene not in self.SCENES:
            raise GuideError("bad_scene", f"unknown fixture scene {scene!r}")
        self.scene = scene
        self._tick = 0
        self._base: np.ndarray | None = None

    def _draw(self) -> np.ndarray:
        h, w = self.H, self.W
        img = np.zeros((h, w, 3), np.uint8)
        hz = int(h * 0.45)
        t = np.linspace(0, 1, hz)[:, None]
        sky = np.array([255, 150, 95]) * (1 - t) + np.array([80, 120, 205]) * t
        img[:hz] = sky[:, None, :].astype(np.uint8)
        yy, xx = np.mgrid[0:h, 0:w]
        # sea on the right of the horizon, beach, then the road in perspective
        img[hz - 40 : hz, 760:] = (40, 110, 170)
        img[hz:] = (196, 178, 128)
        road = (yy >= hz) & (np.abs(xx - w / 2) < 30 + (yy - hz) * 1.35)
        img[road] = (62, 64, 70)
        for k in range(8):  # lane dashes
            y0 = hz + 12 + k * k * 6
            if y0 + 8 + k < h:
                img[y0 : y0 + 6 + k, w // 2 - 2 - k // 2 : w // 2 + 2 + k // 2] = (230, 220, 90)
        for i, x in enumerate(range(60, w, 150)):  # palm trees
            top = hz - 120 - (i % 3) * 25
            img[top:hz, x : x + 8] = (40, 34, 30)
            crown = (yy - top) ** 2 / 0.35 + (xx - x - 4) ** 2 < 38**2
            img[crown & (yy < top + 20)] = (30, 70, 40)
        for i, x in enumerate(range(380, 700, 70)):  # skyline
            img[hz - 60 - (i * 37) % 70 : hz - 40, x : x + 50] = (70, 60, 90)
        # minimap
        cx, cy, r = self.MAP_CX, self.MAP_CY, self.MAP_R
        disk = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
        ring = disk & ((xx - cx) ** 2 + (yy - cy) ** 2 >= (r - 5) ** 2)
        img[disk] = (34, 46, 60)
        img[disk & (xx > cx + 55)] = (40, 95, 150)  # water to the east
        for off in (-80, -40, 0, 40, 80):  # street grid
            img[disk & (np.abs(yy - (cy + off)) <= 2) & (xx <= cx + 55)] = (128, 132, 140)
            img[disk & (np.abs(xx - (cx + off)) <= 2) & (xx <= cx + 55)] = (128, 132, 140)
        img[ring] = (20, 20, 24)
        fx, fy, _ = self.SCENES[self.scene]
        bx, by = int(cx - r + fx * 2 * r), int(cy - r + fy * 2 * r)
        # route: along the row, then the column (purple)
        x0, x1 = sorted((cx, bx))
        y0, y1 = sorted((cy, by))
        img[cy - 2 : cy + 3, x0 : x1 + 1] = (180, 70, 210)
        img[y0 : y1 + 1, bx - 2 : bx + 3] = (180, 70, 210)
        img[(xx - bx) ** 2 + (yy - by) ** 2 <= 8 * 8] = (255, 214, 0)  # objective blip
        # player arrow (pure white, points up = north)
        arrow = (yy >= cy - 11) & (yy <= cy + 8) & (np.abs(xx - cx) <= (yy - (cy - 11)) * 0.45)
        img[arrow] = (255, 255, 255)
        try:  # objective text, only when OpenCV is installed
            import cv2
        except ImportError:
            return img
        text = self.SCENES[self.scene][2]
        org = (w // 2 - 11 * len(text), h - 40)
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_DUPLEX, 1.0, (0, 0, 0), 5, cv2.LINE_AA)
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_DUPLEX, 1.0, (235, 235, 235), 2, cv2.LINE_AA)
        return img

    def _grab(self) -> np.ndarray:
        if self._base is None:
            self._base = self._draw()
        img = self._base.copy()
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
        self.backend = "injected" if opener is not None else None
        self.reconnects = 0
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
                self._cap = self._open_cv(cv2)
            if self._cap is None or not self._cap.isOpened():
                raise GuideError(
                    "device_unavailable",
                    f"could not open video device {self.device_index}. Check the USB "
                    "cable, that Elgato software or OBS is not holding the card, and the "
                    "Windows camera privacy setting for desktop apps.",
                    503,
                )
            # Capture cards often deliver nothing for the first moments after
            # opening (signal lock, format negotiation): keep trying briefly.
            frame = None
            deadline = time.monotonic() + FIRST_FRAME_WAIT_S
            while True:
                ok, frame = self._cap.read()
                if ok and frame is not None:
                    break
                if time.monotonic() >= deadline:
                    raise GuideError(
                        "no_signal",
                        "the device opened but delivered no picture. Check that the console "
                        "is on, the HDMI cable goes into the card's HDMI IN, and HDCP is off "
                        "(PS5: Settings > System > HDMI).",
                        503,
                    )
                time.sleep(0.1)
            self._store(np.ascontiguousarray(frame[:, :, ::-1]))
        except Exception:
            self._release_cap()
            self._dev_lock.release()
            raise
        self._thread = threading.Thread(target=self._loop, daemon=True, name=self.source_id)
        self._thread.start()

    def _open_cv(self, cv2):
        """DirectShow first on Windows (names match pygrabber's list), then Media
        Foundation; elsewhere OpenCV's default. Returns an opened capture or None."""
        backends = (
            [("dshow", cv2.CAP_DSHOW), ("msmf", cv2.CAP_MSMF)]
            if sys.platform == "win32"
            else [("default", cv2.CAP_ANY)]
        )
        for name, backend in backends:
            cap = cv2.VideoCapture(self.device_index, backend)
            if cap is not None and cap.isOpened():
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.req[0])
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.req[1])
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.backend = name
                return cap
            if cap is not None:
                cap.release()
        return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                ok, frame = self._cap.read() if self._cap is not None else (False, None)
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
                if self._fails >= DISCONNECT_AFTER:
                    self._error = (
                        "disconnected: the device stopped delivering frames; reconnecting "
                        "(check the card's USB cable and that the console is on)"
                    )
                    if self._fails % RECONNECT_EVERY == 0:
                        self._reconnect()
                time.sleep(0.05)

    def _reconnect(self) -> None:
        """Reopen the device after a dropout (USB hiccup, cable bumped, console in
        rest mode). The cross-app lock stays held, so no other app takes the card
        in between; the session recovers by itself once frames flow again."""
        self._release_cap()
        try:
            if self._opener is not None:
                cap = self._opener(self.device_index)
            else:
                import cv2

                cap = self._open_cv(cv2)
            if cap is None or not cap.isOpened():
                return
            ok, frame = cap.read()
            if not ok or frame is None:
                cap.release()
                return
            self._cap = cap
            self._fails = 0
            self._store(np.ascontiguousarray(frame[:, :, ::-1]))
            self.reconnects += 1  # only now: the new picture is there and the error is gone
        except Exception as e:  # noqa: BLE001 -- keep trying; surfaced through health
            self._error = f"disconnected: reopening failed ({type(e).__name__}); retrying"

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
            self._mss = _mss_factory(mss)()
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


class _Win32Windows:
    """Find top-level windows and their client area in screen pixels (Windows only)."""

    def __init__(self):
        if sys.platform != "win32":
            raise GuideError(
                "capture_unavailable",
                "window capture is available on Windows; use screen capture here",
                501,
            )
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wintypes = ctypes, wintypes
        self.user32 = ctypes.windll.user32
        try:  # physical pixels, matching MSS on high-DPI screens
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:  # noqa: BLE001,S110 -- older Windows: best effort
            pass

    def _title(self, hwnd) -> str:
        n = self.user32.GetWindowTextLengthW(hwnd)
        buf = self.ctypes.create_unicode_buffer(n + 1)
        self.user32.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value

    def windows(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        proto = self.ctypes.WINFUNCTYPE(
            self.wintypes.BOOL, self.wintypes.HWND, self.wintypes.LPARAM
        )

        def visit(hwnd, _lparam):
            if self.user32.IsWindowVisible(hwnd):
                title = self._title(hwnd)
                rect = self.client_rect(hwnd)
                if title and rect and rect[2] >= 320 and rect[3] >= 200:
                    out.append({"title": title, "width": rect[2], "height": rect[3]})
            return True

        self.user32.EnumWindows(proto(visit), 0)
        return out

    def find(self, title: str):
        want = title.lower()
        best = None
        for w in self.windows():
            if w["title"] == title:
                best = w["title"]
                break
            if best is None and want in w["title"].lower():
                best = w["title"]
        return self.user32.FindWindowW(None, best) if best else None

    def client_rect(self, hwnd) -> tuple[int, int, int, int] | None:
        if self.user32.IsIconic(hwnd):
            raise GuideError("window_minimized", "the game window is minimized", 409)
        r = self.wintypes.RECT()
        if not self.user32.GetClientRect(hwnd, self.ctypes.byref(r)):
            return None
        pt = self.wintypes.POINT(0, 0)
        self.user32.ClientToScreen(hwnd, self.ctypes.byref(pt))
        return pt.x, pt.y, r.right - r.left, r.bottom - r.top


def _mss_factory(mss_module):
    """MSS 10 renamed ``mss.mss`` to ``mss.MSS``; support both."""
    return getattr(mss_module, "MSS", None) or mss_module.mss


def list_windows() -> list[dict[str, Any]]:
    """Visible top-level windows large enough to be a game (Windows only)."""
    try:
        return _Win32Windows().windows()
    except GuideError:
        return []


class WindowFrameSource(ScreenFrameSource):
    """One application window (PS Remote Play, a Steam/PC game in borderless mode).

    The window is looked up by title on every grab, so moving it is fine; only its
    client area is captured. The window must be visible on screen (not covered or
    minimized): this reads screen pixels, it does not hook the game.
    """

    kind = "window"

    def __init__(self, title: str, locator=None, grabber=None):
        title = (title or "").strip()
        if not title or len(title) > 200:
            raise GuideError("bad_window", "choose a window by its title")
        FrameSource.__init__(self, f"window:{title[:60]}")
        self.title = title
        self.monitor = 0
        self.region = None
        self._grabber = grabber
        self._mss = None
        self._locator = locator
        self._win = None

    def _locate(self) -> tuple[int, int, int, int]:
        if self._locator is not None:
            rect = self._locator(self.title)
        else:
            if self._win is None:
                self._win = _Win32Windows()
            hwnd = self._win.find(self.title)
            rect = self._win.client_rect(hwnd) if hwnd else None
        if not rect:
            raise GuideError(
                "window_not_found", f"no visible window titled like {self.title!r}", 409
            )
        if rect[2] < 64 or rect[3] < 64:
            raise GuideError("window_too_small", "the window is too small to capture", 409)
        return rect

    def _grab(self) -> np.ndarray:
        left, top, width, height = self._locate()
        if self._grabber is not None:
            return self._grabber({"left": left, "top": top, "width": width, "height": height})
        shot = np.asarray(
            self._mss.grab({"left": left, "top": top, "width": width, "height": height})
        )
        return np.ascontiguousarray(shot[:, :, 2::-1])


# Names Windows reports for HDMI capture devices. Strong: made for console
# capture. Weak: generic HDMI-to-USB dongles, which often show up as "USB Video"
# or "... Capture"; they rank below a named card.
_CARD_STRONG = (
    "elgato",
    "game capture",
    "hd60",
    "4k60",
    "4k x",
    "4k s",
    "cam link",
    "avermedia",
    "live gamer",
    "razer ripsaw",
    "magewell",
)
_CARD_WEAK = ("capture", "hdmi", "usb3", "usb 3", "usb video", "uvc")


def capture_card_rank(name: str) -> int:
    """2 for a named capture card, 1 for a generic HDMI grabber, 0 otherwise."""
    low = (name or "").lower()
    if "obs" in low or "virtual" in low:
        return 0  # OBS Virtual Camera is offered separately
    if any(k in low for k in _CARD_STRONG):
        return 2
    if any(k in low for k in _CARD_WEAK):
        return 1
    return 0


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
                rank = capture_card_rank(name)
                devices.append(
                    {
                        "index": i,
                        "name": name,
                        "likely_capture_card": rank > 0,
                        "rank": rank,
                        "obs_virtual_camera": "obs" in name.lower(),
                    }
                )
            # Best capture card first, so Quick play picks the Elgato over a webcam
            # or a generic "USB Video" device. Indices stay the DirectShow ones.
            devices.sort(key=lambda d: -d["rank"])
            return devices
        except Exception:  # noqa: BLE001,S110 -- fall back to index listing
            pass
    for i in range(4):
        devices.append(
            {
                "index": i,
                "name": f"Video device {i}",
                "likely_capture_card": False,
                "rank": 0,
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
