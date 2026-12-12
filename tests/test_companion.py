"""Companion layer: voice commands, wake phrase, online-mode pause, session context."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gamepilot.guide import companion
from gamepilot.guide.api import guide_error_handler, make_router
from gamepilot.guide.models import GuideError
from gamepilot.guide.session import GuideManager, SessionSettings

H = {"X-GamePilot-Guide": "1"}


@pytest.fixture(autouse=True)
def _state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GAMECAPTURE_LOCK_DIR", str(tmp_path / "capture-locks"))


@pytest.mark.parametrize(
    "said,action",
    [
        ("Hey GamePilot, repeat that", "repeat"),
        ("ripeti per favore", "repeat"),
        ("Ehi GamePilot, smetti di ascoltare", "stop_listening"),
        ("stop listening", "stop_listening"),
        ("Mute!", "mute"),
        ("silencio", "mute"),
        ("stop", "stop_speaking"),
        ("never mind", "cancel"),
        ("OK GamePilot, smart hints", "set_mode"),
        ("where is my objective?", "ask"),
        ("how do I stop the police from chasing me", "ask"),  # a question, not "stop"
        ("Hey GamePilot, what is my objective?", "ask"),
    ],
)
def test_commands_and_questions(said, action):
    assert companion.parse_command(said)["action"] == action


def test_wake_phrase_is_stripped_from_questions():
    cmd = companion.parse_command("Hey GamePilot, where should I go?")
    assert cmd == {"action": "ask", "text": "where should I go?", "wake": True}
    assert companion.parse_command("where should I go?")["wake"] is False


def test_online_mode_claims_pause_help():
    assert companion.online_mode_claim("I'm in GTA Online, where is the heist?")
    assert companion.online_mode_claim("sono in modalità online")
    assert not companion.online_mode_claim("where is the online store in the phone menu?")


def test_context_keeps_goals_and_only_seen_objectives():
    ctx = companion.SessionContext()
    ctx.note_question("I want to find a boat")
    ctx.note_answer(["Objective text: Go to the marina"], None)
    ctx.note_answer(["a palm tree"], "map")
    kinds = {(i.key, i.kind) for i in ctx.live()}
    assert ("goal", "user") in kinds and ("objective", "observation") in kinds
    assert ("note", "inference") in kinds
    assert any("seen on screen" in line for line in ctx.prompt_lines())
    ctx.items[1].mono -= companion.OBSERVATION_TTL_S + 1  # an old observation expires
    assert ("objective", "observation") not in {(i.key, i.kind) for i in ctx.live()}
    assert ("goal", "user") in {(i.key, i.kind) for i in ctx.live()}  # what the player said stays


def test_context_is_bounded():
    ctx = companion.SessionContext()
    for i in range(20):
        ctx._put("observation", "discovery", f"place {i}", "seen")
    assert len([i for i in ctx.items if i.key == "discovery"]) == companion.MAX_DISCOVERIES
    ctx._put("user", "goal", "x" * 500, "player said")
    assert len(ctx.items[-1].text) == companion.MAX_TEXT


def test_session_commands_need_no_model_call():
    calls = []

    class Counting:
        def __init__(self, cfg, strict_local):
            self.cfg, self.label, self.requests_used = cfg, "count", 0

        def preflight(self):
            return {"ok": True, "blockers": []}

        def complete(self, system, user, frame):
            calls.append(user)
            from gamepilot.guide.providers import ProviderReply

            return ProviderReply(
                '{"answer": "Go north.", "observed": ["Objective: reach the pier"]}', "m", 5
            )

    mgr = GuideManager(provider_factory=Counting)
    mgr.start(SessionSettings())
    with pytest.raises(GuideError, match="no answer to repeat"):
        mgr.ask("repeat that")
    first = mgr.ask("Hey GamePilot, I want to find the pier")
    assert first.answer == "Go north." and len(calls) == 1
    again = mgr.ask("say that again")
    assert again.command == "repeat" and again.answer == "Go north." and len(calls) == 1
    assert mgr.ask("mute").command == "mute" and len(calls) == 1
    assert mgr.ask("exploration mode").command == "set_mode"
    st = mgr.status()["context"]
    assert st["mode"] == "exploration" and {i["key"] for i in st["items"]} >= {"goal", "objective"}
    mgr.ask("where now?")
    assert "SESSION CONTEXT" in calls[-1] and "find the pier" in calls[-1]
    with pytest.raises(GuideError) as e:
        mgr.ask("I'm playing GTA Online, help me")
    assert e.value.code == "online_mode" and len(calls) == 2
    mgr.stop()
    assert mgr.session is None


def test_api_returns_commands_for_the_client():
    app = FastAPI()
    router = make_router(GuideManager())
    app.include_router(router)
    app.add_exception_handler(GuideError, guide_error_handler)
    c = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    c.post("/guide/session", json={"source": {"kind": "fixture"}}, headers=H)
    c.post("/guide/ask", json={"question": "where is my objective?"}, headers=H)
    r = c.post("/guide/ask", json={"question": "Hey GamePilot, repeat that"}, headers=H).json()
    assert r["answer"]["command"] == "repeat" and r["answer"]["answer"]
    r = c.post("/guide/ask", json={"question": "stop listening"}, headers=H).json()
    assert r["answer"]["command"] == "stop_listening"
    r = c.post("/guide/ask", json={"question": "GTA Online heist help"}, headers=H)
    assert r.status_code == 409 and r.json()["error"]["code"] == "online_mode"
    assert "context" in c.get("/guide/session").json()
    c.delete("/guide/session", headers=H)


# ---- knowledge packs: provenance and validation ------------------------------


def test_every_pack_is_valid_with_provenance():
    from gamepilot.guide import knowledge

    for game in ("gta_vi", "gta_v", "generic"):
        pack = knowledge.load_pack(game)
        assert knowledge.validate_pack(pack, today="2026-12-12") == [], game
        facts = [e for e in pack["entries"] if e["kind"] == "fact"]
        assert all(e["verification"] != "app" for e in facts)


def test_validation_catches_bad_entries():
    from gamepilot.guide import knowledge

    good = knowledge.load_pack("gta_vi")
    bad = {**good, "entries": [dict(good["entries"][0]), dict(good["entries"][0])]}
    bad["entries"][1]["verification"] = "official"
    bad["entries"][1]["source"] = "a guide I found"
    bad["entries"][0]["last_verified"] = "2099-01-01"
    errs = " | ".join(knowledge.validate_pack(bad, today="2026-12-12"))
    assert "duplicate id" in errs and "https source" in errs and "future" in errs
    old = {**good, "entries": [{**good["entries"][0], "last_verified": "2025-01-01"}]}
    assert knowledge.stale_entries(old, "2026-12-12") == ["setting"]


def test_unverified_notes_are_labeled_for_the_model():
    from gamepilot.guide import knowledge

    notes = knowledge.retrieve("gta_vi", "tell me about vice city", "hints")
    assert notes[0]["verification"] == "official"  # official facts rank first on ties
    prompt = knowledge.user_prompt("tell me about vice city", notes, [])
    assert "(unverified)" in prompt and "(official)" in prompt
    assert "may need checking" in knowledge.system_prompt("GTA VI", "hints")
