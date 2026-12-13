"""Game awareness: bounded local observations and opt-in hints (no hardware needed)."""

from __future__ import annotations

import numpy as np
import pytest

from gamepilot.guide.awareness import (
    MAX_OBSERVATIONS,
    STALE_AFTER_S,
    AwarenessEngine,
    Hinter,
    Observation,
)
from gamepilot.guide.models import Frame, GuideError
from gamepilot.guide.session import GuideManager, SessionSettings


@pytest.fixture(autouse=True)
def _state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GAMECAPTURE_LOCK_DIR", str(tmp_path / "capture-locks"))


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Feed:
    """A fake frame source we can freeze, blank or change."""

    def __init__(self):
        self.t = 0.0
        self.value = 120
        self.frozen = False

    def latest(self, fresh=False):
        if not self.frozen:
            self.t += 1.0
        rgb = np.full((90, 160, 3), self.value, np.uint8)
        return Frame(rgb, self.t, 1e9 + self.t, "fake:0", "uvc", False)


def test_a_still_scene_is_not_stale_but_a_frozen_feed_is():
    feed, clock = Feed(), Clock()
    eng = AwarenessEngine(feed, clock=clock)
    for _ in range(5):  # same picture, new frame times: a still scene, not a problem
        clock.t += 1.0
        assert not [o for o in eng.step() if o.kind == "stale"]
    feed.frozen = True
    clock.t += 1.0
    eng.step()
    clock.t += STALE_AFTER_S + 1
    kinds = [o.kind for o in eng.step()]
    assert "stale" in kinds


def test_black_picture_and_scene_change():
    feed, clock = Feed(), Clock()
    eng = AwarenessEngine(feed, clock=clock)
    eng.step()
    feed.value = 250
    assert [o.kind for o in eng.step()] == ["scene_change"]
    feed.value = 2
    assert "black" in [o.kind for o in eng.step()]


def test_observations_are_bounded_expire_and_are_dropped_on_stop():
    feed, clock = Feed(), Clock()
    eng = AwarenessEngine(feed, clock=clock)
    for i in range(MAX_OBSERVATIONS + 10):
        eng._add(Observation("scene_change", f"x{i}", 1.0, None, "t"))
    assert len(eng.observations) == MAX_OBSERVATIONS
    for o in eng.observations:
        o.at = clock.t - 1000
    assert eng.live() == []
    eng._add(Observation("black", "b", 1.0, None, "t"))
    eng.stop()
    assert eng.observations == [] and eng._prev_thumb is None
    with pytest.raises(ValueError):
        AwarenessEngine(feed, rate_hz=10)  # no fast background sampling


def test_optional_perception_model_is_just_an_observation():
    feed, clock = Feed(), Clock()
    eng = AwarenessEngine(feed, perceive=lambda rgb: ("map", 0.93), clock=clock)
    obs = [o for o in eng.step() if o.kind == "model_label"]
    assert obs and obs[0].text == "map" and obs[0].confidence == pytest.approx(0.93)


def test_hints_are_opt_in_rate_limited_and_never_repeat_quickly():
    clock = Clock()
    h = Hinter(cooldown_s=60, clock=clock)
    stale = [Observation("stale", "frozen", 0.9, None, "t")]
    assert h.next_hint(stale, "on_request") is None  # default mode: only when asked
    assert h.next_hint(stale, "smart_hints", busy=True) is None
    assert h.next_hint(stale, "smart_hints", muted=True) is None
    first = h.next_hint(stale, "smart_hints")
    assert first and "stopped updating" in first["hint"]
    clock.t += 10
    assert h.next_hint(stale, "smart_hints") is None  # cooldown
    clock.t += 61
    assert h.next_hint(stale, "smart_hints") is None  # same hint not repeated soon
    weak = [Observation("model_label", "map", 0.5, None, "t")]
    assert h.next_hint(weak, "smart_hints") is None  # low confidence: stay quiet
    sure = [Observation("model_label", "map", 0.95, None, "t")]
    assert "map is open" in h.next_hint(sure, "exploration")["hint"].lower()


def test_session_awareness_is_off_by_default_and_released_on_stop():
    mgr = GuideManager()
    mgr.start(SessionSettings())
    assert mgr.status()["awareness"] is None and mgr.next_hint() is None
    mgr.stop()
    mgr.start(SessionSettings(awareness=True))
    eng = mgr.session.awareness
    assert eng is not None and mgr.status()["awareness"]["rate_hz"] == 1.0
    mgr.ask("exploration mode")
    with pytest.raises(GuideError, match="single-player"):
        mgr.ask("I'm in GTA Online")
    assert eng.paused_reason == "online mode"  # online claims pause screen watching
    mgr.stop()
    assert eng._thread is None and eng.observations == []
