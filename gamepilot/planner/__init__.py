"""High-level planning for the PLAYER: what to look up and do first in a game. It never presses a key.

``save`` writes one small setup file per game (schema ``gamepilot.setup/1``): the game, its saved wiki, the goal and
the checklist. It holds no secrets. Other tools may read it; BOT-MMORPG-AI is not changed and does not need it.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

SCHEMA = "gamepilot.setup/1"
TOPICS = (
    ("controls", "Controls", "controls keyboard gamepad buttons"),
    ("travel", "Getting around", "map fast travel teleport waypoint"),
    ("first", "First quests", "beginner guide tutorial first quests"),
    ("alive", "Staying alive", "healing food health revive"),
    ("enemies", "Enemies", "common enemies weakness"),
    ("gather", "Things to collect", "gathering materials resources locations"),
)


def folder() -> Path:
    base = os.environ.get("GAMEPILOT_STATE_DIR", "").strip()
    return (Path(base) if base else Path.home() / ".gamepilot") / "setups"


def slug(game: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", game.lower()).strip("-")[:60] or "game"


def checklist(search, wiki: str) -> list[dict[str, Any]]:
    """Six things to know first, each with the wiki pages that explain it."""
    out = []
    for key, title, words in TOPICS:
        hits = search(wiki, words, 2)["hits"]
        out.append({"id": key, "title": title, "pages": hits, "done": False})
    return out


def save(game: str, wiki: dict[str, Any] | None, goal: str, steps: list[dict[str, Any]]) -> Path:
    known = {k for k, _, _ in TOPICS}
    data = {
        "schema": SCHEMA,
        "game": game[:80],
        "goal": goal[:200],
        "wiki": (
            {k: (wiki or {}).get(k) for k in ("name", "site", "source", "license")}
            if wiki
            else None
        ),
        "steps": [
            {"id": s["id"], "done": bool(s.get("done"))} for s in steps if s.get("id") in known
        ],
        "saved": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    path = folder() / f"{slug(game)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    return path


def saved() -> list[dict[str, Any]]:
    out = []
    for p in sorted(folder().glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("schema") == SCHEMA:
            out.append(d)
    return out
