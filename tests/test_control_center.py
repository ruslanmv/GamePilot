"""GamePilot as the control center: WebClone over MCP, the checklist, and opening BOT-MMORPG-AI. A pretend WebClone, no network."""

import json
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gamepilot import planner
from gamepilot.executors import bot_mmorpg
from gamepilot.guide.api import guide_error_handler
from gamepilot.guide.models import GuideError
from gamepilot.guide.session import GuideManager, SessionSettings
from gamepilot.mcp_client import WebClone, find_program
from gamepilot.planner.api import make_games_router

H = {"X-GamePilot-Guide": "1"}
FAKE = r"""
import json, os, sys
SIGNALS = os.environ.get("FAKE_SIGNALS", "")
print("a line that is no message", flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    if m["method"] == "initialize": r = {"protocolVersion": "x", "capabilities": {}, "serverInfo": {}}
    else:
        t, a = m["params"]["name"], m["params"]["arguments"]
        if t == "find_game_wiki": d = {"status": "success", "games": [{"name": "Test Game", "wikis": [{"url": "https://wiki.example"}]}]}
        elif t == "build_knowledge_base": d = {"job": "test-game", "status": "running", "done": 3, "total": 10}
        elif t == "knowledge_base_status": d = {"status": "success", "builds": {}, "knowledge_bases": [{"name": "test-game", "site": "Test Wiki", "source": "https://wiki.example", "pages": 10, "license": "CC", "content_signals": SIGNALS, "env": sorted(os.environ)}]}
        elif a["name"] != "test-game": d = {"status": "error", "error": "no knowledge base named " + a["name"]}
        elif a["query"] == "die": sys.exit(1)
        else: d = {"status": "success", "site": "Test Wiki", "license": "CC", "results": [
            {"title": "Tale", "heading": "Dialogue", "text": "vo noe 02.ogg Noelle: Hmm", "url": "javascript:alert(1)"},
            {"title": "R\u00f6schen", "heading": "Where", "text": "On cliffs. Asked: " + a["query"], "url": "https://wiki.example/R"}]}
        r = {"content": [{"type": "text", "text": json.dumps(d)}]}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
"""


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "fake.py").write_text(FAKE, encoding="utf-8")
    w = WebClone([sys.executable, str(tmp_path / "fake.py")])
    yield w
    w.stop()


def _client(web):
    app = FastAPI()
    app.include_router(make_games_router(web))
    app.add_exception_handler(GuideError, guide_error_handler)
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5))


def test_finds_and_searches_with_facts_before_tales(web):
    assert web.find("test") == [{"name": "Test Game", "wikis": ["https://wiki.example"]}]
    d = web.search("test-game", "where")
    assert [h["title"] for h in d["hits"]] == ["Röschen", "Tale"]
    assert d["hits"][1]["url"] == "" and d["hits"][1]["text"] == "Noelle: Hmm"
    with pytest.raises(GuideError, match="no knowledge base"):
        web.search("other", "where")


def test_it_starts_again_after_a_crash(web):
    with pytest.raises(GuideError, match="stopped"):
        web.search("test-game", "die")
    assert web.search("test-game", "where")["hits"]


def test_a_closed_pipe_counts_as_ended(web):
    """Windows closes the pipe a moment before the process counts as ended."""
    web.status()
    old = web._proc
    old.poll = lambda: None  # still "running"
    with pytest.raises(GuideError, match="stopped"):
        web.search("test-game", "die")
    assert web.search("test-game", "where")["hits"] and web._proc is not old


def test_our_keys_stay_here(web, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_OPENAI_API_KEY", "x")
    monkeypatch.setenv("HF_TOKEN", "x")
    names = web.status()["wikis"][0]["env"]
    assert not [n for n in names if "TOKEN" in n or n.startswith("GAMEPILOT_")]


def test_a_site_that_says_no_ai_gives_the_guide_nothing(web, monkeypatch):
    assert web.notes("test-game", "where")[0]["source"] == "https://wiki.example/R"
    web.stop()
    monkeypatch.setenv("FAKE_SIGNALS", "search=yes, ai-input=no")
    assert web.notes("test-game", "where") == []
    assert web.search("test-game", "where")["hits"]  # a person may still read it


def test_without_webclone_the_page_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_WEBCLONE_MCP", str(tmp_path / "missing"))
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path))
    assert find_program() is None
    c = _client(WebClone())
    s = c.get("/games/status").json()
    assert s["webclone"] is False and "webclone" in s["install"]
    assert c.post("/games/find", json={"game": "Test"}, headers=H).status_code == 409


def test_checklist_and_setup_file(web):
    c = _client(web)
    steps = c.post("/games/checklist", json={"wiki": "test-game"}, headers=H).json()["steps"]
    assert [s["id"] for s in steps] == [t[0] for t in planner.TOPICS]
    body = {"game": "Test Game: 2/..", "wiki": "test-game", "goal": "reach the city"}
    body["steps"] = [{"id": "travel", "done": True, "junk": 1}, {"id": "nope", "done": True}]
    assert c.post("/games/save", json=body, headers=H).status_code == 200
    (f,) = planner.folder().glob("*.json")
    d = json.loads(f.read_text(encoding="utf-8"))
    assert f.name == "test-game-2.json" and d["schema"] == "gamepilot.setup/1"
    assert (
        d["steps"] == [{"id": "travel", "done": True}]
        and d["wiki"]["source"] == "https://wiki.example"
    )


def test_the_same_guard_as_the_guide(web):
    c = _client(web)
    assert c.post("/games/open-bot").status_code == 403  # another web page cannot open an app
    assert c.get("/games/status", headers={"Host": "evil.example"}).status_code == 403


def test_opens_the_other_app_only_when_it_is_there(web, tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_BOT_MMORPG", str(tmp_path / "missing.exe"))
    c = _client(web)
    assert c.post("/games/open-bot", headers=H).status_code == 409
    exe = tmp_path / "BOT-MMORPG-AI.exe"
    exe.write_text("")
    monkeypatch.setenv("GAMEPILOT_BOT_MMORPG", str(exe))
    web.status()  # WebClone is up before Popen is replaced
    ran = []
    monkeypatch.setattr(bot_mmorpg.subprocess, "Popen", lambda cmd, **k: ran.append(cmd))
    assert c.get("/games/my-ai").json()["installed"] and not ran  # looking opens nothing
    assert c.post("/games/open-bot", headers=H).json() == {"opened": True}
    assert ran == [[str(exe)]]


@pytest.mark.parametrize("policy,used", [("hints", 1), ("full", 1), ("none", 0)])
def test_the_guide_uses_the_saved_wiki_but_not_with_no_spoilers(policy, used):
    m, asked = GuideManager(), []
    m.wiki_notes = lambda wiki, q: asked.append((wiki, q)) or []
    m.start(SessionSettings(wiki="test-game", game_title="Test Game", spoiler_policy=policy))
    try:
        m.ask("Where should I go?")
    finally:
        m.stop()
    assert len(asked) == used


def test_a_silent_wiki_is_told_and_does_not_stop_the_answer():
    def broken(wiki, q):
        raise GuideError("wiki_slow", "too slow")

    m = GuideManager()
    m.wiki_notes = broken
    m.start(SessionSettings(wiki="test-game"))
    try:
        ans = m.ask("Where should I go?")
    finally:
        m.stop()
    assert ans.answer and any("too slow" in u for u in ans.unknowns)


def test_the_control_center_loads_no_input_code():
    bad = ("torch", "gamepilot.app.executor", "gamepilot.autopilot", "pynput", "bot_mmorpg")
    code = f"import sys, gamepilot.planner.api; print([m for m in {bad!r} if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
