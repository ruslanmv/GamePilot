"""Typed contracts shared by the Guide service, its API and its tests."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

SPOILER_POLICIES = ("none", "hints", "full")


@dataclass(frozen=True)
class Frame:
    """One captured image. ``rgb`` is HxWx3 uint8 (numpy array)."""

    rgb: Any
    timestamp: float  # time.monotonic() when captured
    wall_time: float  # time.time() when captured, for display
    source_id: str
    source_kind: str  # fixture | uvc | screen
    fixture: bool  # True for synthetic frames: never present them as live

    @property
    def width(self) -> int:
        return int(self.rgb.shape[1])

    @property
    def height(self) -> int:
        return int(self.rgb.shape[0])

    def age_s(self, now: float | None = None) -> float:
        return (time.monotonic() if now is None else now) - self.timestamp


MOODS = ("calm", "happy", "excited", "surprised", "worried", "sad")


@dataclass
class GuideAnswer:
    answer: str
    observed: list[str] = field(default_factory=list)
    retrieved: list[dict[str, str]] = field(default_factory=list)
    inferred: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    ask_user_to_show: str | None = None
    provider: str = ""
    route: str = ""
    requested_model: str = ""
    served_model: str | None = None
    frame_time: float | None = None
    frame_age_s: float | None = None
    fixture_frame: bool = False
    latency_ms: dict[str, int] = field(default_factory=dict)
    # companion: a voice command the client applies (repeat, mute, ...), or None
    command: str | None = None
    # False when the model gave no structured, checkable grounding
    grounded: bool = True
    # how the companion's face looks while it says this (one of MOODS)
    mood: str = "calm"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class GuideError(Exception):
    """An error the user should see as-is (never a fabricated answer)."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}
