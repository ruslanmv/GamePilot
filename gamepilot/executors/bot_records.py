"""Look at the training records BOT-MMORPG-AI writes on this PC. Look only: nothing is started, changed or locked.

Why files and not its server: a second server would mark a training that is running as interrupted, and the running
one gives its key only to its own window. The records are plain JSON, so this also works while that app is closed.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

SHOWN = 5
QUIET_S = 15 * 60  # an unfinished training that wrote nothing for this long has probably stopped
WORDS = {
    "queued": "Waiting to start",
    "preflight": "Checking",
    "collecting": "Collecting examples",
    "training": "Training",
    "evaluating": "Being tested",
    "exporting": "Packing",
    "review_ready": "Ready to try",
    "rejected": "Did not pass its test",
    "failed": "Stopped with a problem",
    "blocked": "Could not start",
    "cancelled": "Cancelled",
}
DONE = ("review_ready", "rejected", "failed", "blocked", "cancelled")
# A question about the player's own AI, in the languages of the Guide.
ABOUT = re.compile(
    r"\b(trainings?\b|trained\b|my (own )?(ai|model|bot)\b|addestra\w*|(mia|mio) (ia|ai|modello|bot)\b"
    r"|entrena\w*|mi (ia|modelo|bot)\b|entra[iî]n\w*|mon (ia|mod[eè]le|bot)\b)",
    re.IGNORECASE,
)


def folder() -> Path | None:
    """Where the installed app keeps its data. GAMEPILOT_BOT_MMORPG_DATA names another place."""
    own = os.environ.get("GAMEPILOT_BOT_MMORPG_DATA", "").strip()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(own) if own else Path(local) / "com.bot.mmorpg.ai" if local else None
    return base / "premium" / "jobs" if base else None


def _read(path: Path) -> bytes:
    """Read without getting in the way: on Windows a normal open would make the app's own save fail."""
    if os.name != "nt":
        return path.read_bytes()
    import _winapi
    import msvcrt

    share_all, open_existing, generic_read = 7, 3, 0x80000000
    handle = _winapi.CreateFile(str(path), generic_read, share_all, 0, open_existing, 0, 0)
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as f:
        return f.read()


def _dict(x: Any) -> dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _share(x: Any) -> float | None:
    ok = isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1
    return float(x) if ok else None


def _name(plan: dict[str, Any], metrics: dict[str, Any]) -> str:
    game = str(plan.get("game_id") or "")
    if game in ("", "custom", "generic"):
        game = str(_dict(metrics.get("dataset_report")).get("dataset_id") or "My game")
    return game.replace("_", " ")[:60]


def _summary(d: dict[str, Any], changed: float, now: float) -> dict[str, Any]:
    state, metrics, progress = (
        str(d.get("state")),
        _dict(d.get("metrics")),
        _dict(d.get("progress")),
    )
    test = _dict(metrics.get("test"))
    got = _dict(test.get("candidate"))
    guess = _dict(test.get("baseline_random")) or _dict(test.get("baseline_majority"))
    kind = "success_rate" if "success_rate" in got else "accuracy"
    step, steps = progress.get("epoch"), progress.get("epochs")
    known = isinstance(step, int) and isinstance(steps, int) and steps > 0
    active = state not in DONE and now - changed < QUIET_S
    return {
        "name": _name(_dict(d.get("plan")), metrics),
        "state": state,
        "text": (
            WORDS.get(state, state)
            if active or state in DONE
            else "No news for a while. It may have stopped."
        ),
        "active": active,
        "round": step if active and known else None,
        "rounds": steps if active and known else None,
        "score": _share(got.get(kind)),
        "guess": _share(guess.get(kind)),
        # The reason can hold file paths, and with them the player's name: it stays in the other app.
        "changed": changed,
    }


def trainings(now: float | None = None) -> list[dict[str, Any]]:
    """The newest trainings, newest first. An unreadable record is left out, never guessed."""
    where, now = folder(), time.time() if now is None else now
    if where is None or not where.is_dir():
        return []
    found = []
    for p in where.glob("job_*.json"):
        try:
            found.append((p.stat().st_mtime, p))
        except OSError:
            continue
    out = []
    for changed, p in sorted(found, reverse=True)[:SHOWN]:
        try:
            out.append(_summary(_dict(json.loads(_read(p))), changed, now))
        except (OSError, ValueError):
            continue
    return out


def notes(question: str) -> list[dict[str, str]]:
    """What the Guide may say about the player's own AI. Only when they ask about it."""
    if not ABOUT.search(question):
        return []
    lines = []
    for t in trainings()[:3]:
        line = f"{t['name']}: {t['text']}"
        if t["rounds"]:
            line += f", round {t['round']} of {t['rounds']}"
        if t["score"] is not None:
            line += f", {t['score']:.0%} right in its test"
        if t["guess"] is not None:
            line += f" (guessing: {t['guess']:.0%})"
        lines.append(line)
    return [
        {
            "id": "my-training",
            "title": "The player's own AI in BOT-MMORPG-AI, newest first",
            "text": ". ".join(lines) or "No training was found on this PC yet.",
            "source": "gamepilot:bot-mmorpg-ai",
            "verification": "app",
        }
    ]
