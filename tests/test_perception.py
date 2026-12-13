"""ModelHub perception contract: loopback only, Official models only, labels only."""

from __future__ import annotations

import json

import numpy as np
import pytest

from gamepilot.guide.models import GuideError
from gamepilot.guide.perception import BotPerception


class FakeBot:
    def __init__(self, approved=True, label="map", confidence=0.93):
        self.approved, self.label, self.conf, self.calls = approved, label, confidence, []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers.get("X-Auth-Token")))
        if url.endswith("/premium/store/details"):
            return (
                200,
                json.dumps(
                    {
                        "approved": self.approved,
                        "classes": ["map", "walking"],
                        "license": "mit",
                        "score": "90/90",
                        "game": "Flare",
                    }
                ).encode(),
            )
        if url.endswith("/premium/store/try"):
            assert "image_b64" in json.loads(body)
            return 200, json.dumps({"label": self.label, "confidence": self.conf}).encode()
        return 404, b"{}"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_only_loopback_bot_apps():
    for url in ("http://192.168.1.5:8000", "https://127.0.0.1:1", "http://u:p@127.0.0.1:1", ""):
        with pytest.raises(GuideError):
            BotPerception(url, "t", "ruslanmv/autoteach-flare-screens", transport=FakeBot())


def test_official_models_give_observations_at_a_bounded_rate():
    bot, clock = FakeBot(), Clock()
    p = BotPerception(
        "http://127.0.0.1:8798",
        "tok",
        "ruslanmv/autoteach-flare-screens",
        transport=bot,
        clock=clock,
    )
    assert p(np.zeros((8, 8, 3), np.uint8)) is None  # nothing before check()
    info = p.check()
    assert info["classes"] == ["map", "walking"] and info["contract"] == "gamepilot.perception/1"
    rgb = np.zeros((90, 160, 3), np.uint8)
    assert p(rgb) == ("map", pytest.approx(0.93))
    assert p(rgb) is None  # at most 2 pictures a second
    clock.t += 1
    assert p(rgb) is not None
    assert all(tok == "tok" for _, _, tok in bot.calls)


def test_unreviewed_models_and_undeclared_labels_are_refused():
    with pytest.raises(GuideError, match="Official"):
        BotPerception(
            "http://127.0.0.1:1", "t", "x/autoteach-y", transport=FakeBot(approved=False)
        ).check()
    p = BotPerception(
        "http://127.0.0.1:1", "t", "x/autoteach-y", transport=FakeBot(label="press_x")
    )
    p.check()
    assert p(np.zeros((8, 8, 3), np.uint8)) is None  # a label the model never declared
