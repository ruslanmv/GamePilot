"""The look-only link to BOT-MMORPG-AI's training records."""

import json
import os
import time

import pytest

from gamepilot.executors import bot_records as r
from gamepilot.guide.session import GuideManager, SessionSettings


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GAMEPILOT_BOT_MMORPG_DATA", str(tmp_path / "data"))
    d = tmp_path / "data" / "premium" / "jobs"
    d.mkdir(parents=True)
    r._known.clear()
    return d


def put(jobs, n, state, age=60, **more):
    p = jobs / f"job_{n}.json"
    d = {"state": state, "plan": {"game_id": "kart_racer"}, "metrics": {}, "progress": {}, **more}
    p.write_text(json.dumps(d), encoding="utf-8")
    os.utime(p, (time.time() - age,) * 2)
    return p


TEST = {"test": {"candidate": {"accuracy": 0.92}, "baseline_majority": {"accuracy": 0.21}}}


def test_newest_first_in_plain_words(jobs):
    put(jobs, 1, "review_ready", 900, metrics=TEST, reason="C:/Users/Somebody/secret")
    put(jobs, 2, "training", 30, progress={"epoch": 3, "epochs": 6})
    a, b = r.trainings()
    assert (a["name"], a["text"], a["round"], a["rounds"], a["active"]) == (
        "kart racer",
        "Training",
        3,
        6,
        True,
    )
    assert (b["text"], b["score"], b["guess"]) == ("Ready to try", 0.92, 0.21)
    assert "Somebody" not in json.dumps([a, b])  # paths hold the player's name


def test_a_training_that_went_silent_is_not_called_running(jobs):
    put(jobs, 1, "training", 3600, progress={"epoch": 3, "epochs": 6})
    (t,) = r.trainings()
    assert not t["active"] and t["rounds"] is None and "may have stopped" in t["text"]


def test_broken_and_missing_records(jobs, monkeypatch):
    (jobs / "job_9.json").write_text("{half", encoding="utf-8")
    (jobs / "job_8.json").write_text('["no"]', encoding="utf-8")
    for n in (8, 9):
        os.utime(jobs / f"job_{n}.json", (time.time() - 60,) * 2)
    assert [t["name"] for t in r.trainings()] == ["My game"]
    monkeypatch.delenv("GAMEPILOT_BOT_MMORPG_DATA")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert r.trainings() == []


def test_looking_changes_nothing(jobs):
    p = put(jobs, 1, "training", 60)
    before = (p.read_bytes(), p.stat().st_mtime_ns, sorted(x.name for x in jobs.iterdir()))
    r.trainings()
    assert before == (p.read_bytes(), p.stat().st_mtime_ns, sorted(x.name for x in jobs.iterdir()))


def test_a_record_in_use_is_never_opened(jobs, monkeypatch):
    """On Windows BOT-MMORPG-AI's save fails, and its training ends, while anybody has the record open."""
    opened, real = [], r._read
    monkeypatch.setattr(r, "_read", lambda p: opened.append(p.name) or real(p))
    now = time.time()
    p = put(jobs, 1, "training", 5, progress={"epoch": 1, "epochs": 6})
    (t,) = r.trainings(now)
    assert not opened and t["active"] and t["text"] == "Working right now"
    (t,) = r.trainings(now + 30)  # quiet for a while: read once, then remembered
    r.trainings(now + 35)
    assert opened == ["job_1.json"] and (t["text"], t["round"]) == ("Training", 1)
    put(jobs, 1, "training", 1, progress={"epoch": 2, "epochs": 6})
    (t,) = r.trainings(now)  # it saved again: shown from memory, not opened
    assert len(opened) == 1 and t["active"] and t["round"] == 1
    (t,) = r.trainings(now + 30)
    assert len(opened) == 2 and t["round"] == 2 and p.is_file()


@pytest.mark.parametrize(
    "q",
    ["How is my training going?", "Is my AI ready?", "Come va il mio modello?", "¿Cómo va mi IA?"],
)
def test_the_guide_hears_of_it_only_when_asked(jobs, q):
    put(jobs, 1, "review_ready", metrics=TEST)
    (n,) = r.notes(q)
    assert "Ready to try, 92% right in its test (guessing: 21%)" in n["text"]
    assert r.notes("Which way to the train station?") == []


def test_the_note_reaches_the_guide(jobs):
    put(jobs, 1, "review_ready", metrics=TEST)
    m, seen = GuideManager(), []
    m.training_notes = lambda q: seen.append(q) or r.notes(q)
    m.start(SessionSettings())
    try:
        s = m.session
        real = s.provider.complete
        s.provider.complete = lambda sy, user, fr: seen.append(user) or real(sy, user, fr)
        m.ask("How is my training going?")
    finally:
        m.stop()
    assert "92% right" in seen[1]
