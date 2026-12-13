"""Game Awareness Engine: bounded, local, read-only observations (feature-gated).

Off by default. When enabled for a session it samples the session's *existing*
frame source (never a second capture) at most ``rate_hz`` times a second, keeps
only tiny statistics of the last frame, and turns cheap local signals into typed
observations with an expiry:

* ``stale``   - the capture stopped producing new frames (timestamps stopped).
                A still game scene is NOT stale: only frame times count.
* ``black``   - the picture is black (cable, HDCP, sleep).
* ``scene_change`` - a big visual change (menu opened, cut-scene, new area).
* ``model_label``  - an optional reviewed perception model's answer (see
                perception.py), with its confidence.

No frames are kept, nothing is uploaded, no OCR or cloud call is made here.
Hints built from observations are deterministic, rate-limited and only offered
in the "smart_hints" / "exploration" assistance modes.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

MAX_OBSERVATIONS = 20
DEFAULT_TTL_S = 30.0
HINT_COOLDOWN_S = 60.0
STALE_AFTER_S = 3.0
BLACK_LEVEL = 12  # mean brightness (0-255) below which the picture counts as black
CHANGE_THRESHOLD = 28.0  # mean absolute difference of the tiny grey thumbnail


@dataclass
class Observation:
    kind: str
    text: str
    confidence: float
    frame_time: float | None
    source: str
    at: float = field(default_factory=time.monotonic)
    ttl_s: float = DEFAULT_TTL_S
    evidence: dict[str, Any] = field(default_factory=dict)

    def expired(self, now: float | None = None) -> bool:
        return ((now or time.monotonic()) - self.at) > self.ttl_s

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["age_s"] = round(time.monotonic() - d.pop("at"), 2)
        return d


def thumbnail(rgb: np.ndarray, w: int = 32, h: int = 18) -> np.ndarray:
    """A tiny grey picture: enough to see big changes, too small to keep content."""
    grey = rgb.mean(axis=2) if rgb.ndim == 3 else rgb
    ys = np.linspace(0, grey.shape[0] - 1, h).astype(int)
    xs = np.linspace(0, grey.shape[1] - 1, w).astype(int)
    return grey[np.ix_(ys, xs)].astype(np.float32)


class AwarenessEngine:
    """Samples one frame source; holds at most MAX_OBSERVATIONS observations."""

    def __init__(
        self,
        source,
        rate_hz: float = 1.0,
        perceive: Callable[[np.ndarray], tuple[str, float] | None] | None = None,
        clock=time.monotonic,
    ):
        if not 0.1 <= rate_hz <= 2.0:
            raise ValueError("rate_hz must be between 0.1 and 2")
        self.source = source
        self.rate_hz = rate_hz
        self.perceive = perceive  # optional reviewed model: rgb -> (label, confidence)
        self.clock = clock
        self.observations: list[Observation] = []
        self.paused_reason: str | None = None
        self._prev_thumb: np.ndarray | None = None
        self._last_frame_t: float | None = None
        self._last_new_frame: float | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # -- lifecycle --
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gamepilot-awareness", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(3)
        self._thread = None
        with self._lock:
            self.observations.clear()
        self._prev_thumb = None  # drop everything derived from frames

    def pause(self, reason: str) -> None:
        self.paused_reason = reason

    def resume(self) -> None:
        self.paused_reason = None

    def _run(self) -> None:
        period = 1.0 / self.rate_hz
        while not self._stop.wait(period):
            if self.paused_reason:
                continue
            try:
                self.step()
            except Exception as e:  # noqa: BLE001 - never crash the session; report, back off
                self._add(Observation("error", f"awareness paused: {e}", 1.0, None, "engine"))
                self._stop.wait(5)

    # -- one sample --
    def step(self) -> list[Observation]:
        frame = self.source.latest(fresh=False)
        now = self.clock()
        new: list[Observation] = []
        src = getattr(frame, "source_id", "?")
        if self._last_frame_t is None or frame.timestamp != self._last_frame_t:
            self._last_frame_t = frame.timestamp
            self._last_new_frame = now
        elif self._last_new_frame is not None and now - self._last_new_frame > STALE_AFTER_S:
            new.append(
                Observation(
                    "stale",
                    "the picture stopped updating",
                    0.9,
                    frame.wall_time,
                    src,
                    evidence={"no_new_frame_for_s": round(now - self._last_new_frame, 1)},
                )
            )
        thumb = thumbnail(frame.rgb)
        level = float(thumb.mean())
        if level < BLACK_LEVEL:
            new.append(
                Observation(
                    "black",
                    "the picture is black",
                    0.9,
                    frame.wall_time,
                    src,
                    evidence={"brightness": round(level, 1)},
                )
            )
        elif self._prev_thumb is not None:
            diff = float(np.abs(thumb - self._prev_thumb).mean())
            if diff > CHANGE_THRESHOLD:
                new.append(
                    Observation(
                        "scene_change",
                        "the scene changed a lot",
                        min(1.0, diff / 80.0),
                        frame.wall_time,
                        src,
                        ttl_s=10.0,
                        evidence={"difference": round(diff, 1)},
                    )
                )
        self._prev_thumb = thumb
        if self.perceive is not None:
            got = self.perceive(frame.rgb)
            if got:
                label, conf = got
                new.append(
                    Observation(
                        "model_label",
                        str(label)[:60],
                        float(conf),
                        frame.wall_time,
                        src,
                        ttl_s=10.0,
                    )
                )
        frame = None  # never keep the picture
        for o in new:
            self._add(o)
        return new

    def _add(self, obs: Observation) -> None:
        with self._lock:
            self.observations.append(obs)
            del self.observations[:-MAX_OBSERVATIONS]

    def live(self) -> list[Observation]:
        now = self.clock()
        with self._lock:
            self.observations = [o for o in self.observations if not o.expired(now)]
            return list(self.observations)

    def public(self) -> dict[str, Any]:
        return {
            "rate_hz": self.rate_hz,
            "paused": self.paused_reason,
            "observations": [o.public() for o in self.live()],
        }


# ---- opt-in hints ---------------------------------------------------------------------

HINTS = {
    "stale": "Your game picture stopped updating. Check the capture card cable, or press Find again.",
    "black": "Your game picture is black. If it is a PS5, turn off HDCP in Settings > System > HDMI.",
    "model_label:map": "The map is open. Ask me where to go.",
    "model_label:inventory": "Your inventory is open. Ask me what an item does.",
}


class Hinter:
    """Turns verified observations into at most one short hint per cooldown.
    Silent in "on_request" mode, while a question is being answered, or muted."""

    def __init__(self, cooldown_s: float = HINT_COOLDOWN_S, clock=time.monotonic):
        self.cooldown_s = cooldown_s
        self.clock = clock
        self._last: float | None = None
        self._said: dict[str, float] = {}

    def next_hint(
        self, observations: list[Observation], mode: str, busy: bool = False, muted: bool = False
    ) -> dict[str, Any] | None:
        if mode not in ("smart_hints", "exploration") or busy or muted:
            return None
        now = self.clock()
        if self._last is not None and now - self._last < self.cooldown_s:
            return None
        for o in reversed(observations):
            key = o.kind if o.kind != "model_label" else f"model_label:{o.text.lower()}"
            text = HINTS.get(key)
            if not text or o.confidence < 0.8:
                continue
            if now - self._said.get(key, -1e9) < 5 * self.cooldown_s:  # no repeats
                continue
            self._last = now
            self._said[key] = now
            return {"hint": text, "because": o.public()}
        return None
