"""The Chat tab: talking without a game picture, showing the game later, and coaching tips."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gamepilot.guide import knowledge
from gamepilot.guide.frames import FixtureFrameSource
from gamepilot.guide.models import GuideError
from gamepilot.guide.providers import ProviderReply
from gamepilot.guide.session import GuideManager, SessionSettings, build_source
from tests.test_guide import H, _app, _client


class Brain:
    """A stand-in AI that remembers what it was given."""

    label = "Test AI"
    requests_used = 0

    def __init__(self, cfg, strict):
        self.cfg, self.seen = cfg, []
        self.say = {"answer": "Follow the road.", "observed": ["a road"], "mood": "excited"}

    def preflight(self):
        return {"ok": True}

    def complete(self, system, text, frame):
        self.seen.append((system, text, frame))
        return ProviderReply(json.dumps(self.say), "m", 1)


def _chat(source_factory=build_source, **settings):
    m = GuideManager(provider_factory=Brain, source_factory=source_factory)
    m.start(SessionSettings(platform_id="ps5", source={"kind": "none"}, buddy=True, **settings))
    return m, m.session.provider


def test_chatting_sends_no_picture_and_claims_to_see_nothing():
    m, ai = _chat()
    a = m.ask("tell me a joke")
    system, _, frame = ai.seen[-1]
    assert frame is None and "can NOT see their screen" in system and "gaming buddy" in system
    assert a.observed == [] and a.frame_time is None  # the AI said "a road", but it had no picture
    assert a.mood == "excited" and m.status()["source"]["health"]["ok"]
    with pytest.raises(GuideError) as e:
        m.preview_jpeg()
    assert e.value.code == "no_picture"


def test_showing_the_game_keeps_the_conversation():
    m, ai = _chat()
    m.ask("I want to find a boat")
    m.look({"kind": "fixture"}, "demo")
    a = m.ask("where now")
    system, text, frame = ai.seen[-1]
    assert frame is not None and "one screenshot" in system and "find a boat" in text
    assert a.observed == ["a road"]
    m.look({"kind": "none"}, "ps5")
    m.ask("and now")
    assert ai.seen[-1][2] is None and len(m.status()["history"]) == 3


def test_a_card_that_does_not_open_leaves_the_chat_running():
    opened = []

    class Card(FixtureFrameSource):
        kind = "uvc"

        def open(self):
            opened.append(self)
            raise GuideError("device_busy", "another app uses the card", 409)

    def factory(spec, platform):
        return Card() if spec["kind"] == "uvc" else build_source(spec, platform)

    m, ai = _chat(factory)
    m.look({"kind": "fixture"}, "demo")
    first = m.session.source
    with pytest.raises(GuideError) as e:
        m.look({"kind": "uvc", "device_index": 0}, "ps5")
    assert e.value.code == "device_busy" and first._closed and opened
    st = m.status()
    assert st["source"]["kind"] == "none" and st["settings"]["source"] == {"kind": "none"}
    assert m.ask("still there?").answer and ai.seen[-1][2] is None


def test_coaching_needs_the_picture_and_stays_quiet_without_a_tip():
    m, ai = _chat()
    with pytest.raises(GuideError) as e:
        m.coach()
    assert e.value.code == "no_picture" and not ai.seen
    m.look({"kind": "fixture"}, "demo")
    assert m.coach().answer == "Follow the road."
    assert "I did not ask anything" not in json.dumps(m.status()["history"])
    ai.say = {"answer": "-"}
    assert m.coach() is None and len(m.status()["history"]) == 1


def test_only_known_moods_reach_the_face():
    for said, want in (("happy", "happy"), ("angry<script>", "calm"), (None, "calm"), ([], "calm")):
        assert knowledge.parse_answer(json.dumps({"answer": "x", "mood": said}), []).mood == want


def test_online_modes_are_still_refused_in_the_chat():
    m, ai = _chat()
    with pytest.raises(GuideError) as e:
        m.ask("help me in gta online")
    assert e.value.code == "online_mode" and not ai.seen


def test_routes_and_guard():
    app, _ = _app(GuideManager(provider_factory=Brain))
    c = _client(app)
    body = {"platform_id": "ps5", "source": {"kind": "none"}, "buddy": True}
    assert c.post("/guide/session", json=body, headers=H).json()["settings"]["buddy"] is True
    look = {"platform_id": "demo", "source": {"kind": "fixture"}}
    assert c.post("/guide/look", json=look).status_code == 403  # another website cannot do this
    assert c.post("/guide/coach").status_code == 403
    assert c.post("/guide/look", json=look, headers=H).json()["source"]["fixture"] is True
    assert c.post("/guide/coach", headers=H).json()["answer"]["mood"] == "excited"


def test_the_chat_page_never_controls_a_game():
    js = (Path(__file__).parents[1] / "frontend" / "companion.js").read_text(encoding="utf-8")
    for word in ("/command", "/resume", "/stop", "innerHTML", "autopilot", "executor"):
        assert word not in js


def test_both_looks_of_bit_ship_with_the_app():
    root = Path(__file__).parents[1]
    page = (root / "frontend" / "app.html").read_text(encoding="utf-8")
    packed = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'value="3d"' in page and 'value="2d"' in page and 'id="ccBot3d"' in page
    for name in ("bit-3d.webp", "bit-2d.webp", "bit3d.js", "companion.js", "companion.css"):
        assert (root / "frontend" / name).is_file()
    assert "frontend/*.webp" in packed and "frontend/vendor/three/*" in packed
    assert "MIT" in (root / "frontend/vendor/three/LICENSE").read_text(encoding="utf-8")
