"""``/games/*``: set up a game (wiki, checklist, open the other app). Same request guard as the Guide."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from gamepilot import planner
from gamepilot.executors import bot_mmorpg, bot_records
from gamepilot.guide.api import guard
from gamepilot.mcp_client import INSTALL, WebClone


class GameIn(BaseModel):
    game: str = Field(min_length=2, max_length=200)


class AskIn(BaseModel):
    wiki: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=2, max_length=300)


class WikiIn(BaseModel):
    wiki: str = Field(min_length=1, max_length=100)


class SaveIn(BaseModel):
    game: str = Field(min_length=2, max_length=80)
    wiki: str = Field(default="", max_length=100)
    goal: str = Field(default="", max_length=200)
    steps: list[dict[str, Any]] = Field(default_factory=list, max_length=12)


def make_games_router(webclone: WebClone | None = None) -> APIRouter:
    web = webclone or WebClone()
    router = APIRouter(prefix="/games", tags=["games"], dependencies=[Depends(guard)])
    router.webclone = web  # type: ignore[attr-defined]  # for the Guide, tests and shutdown

    @router.get("/status")
    def status() -> dict[str, Any]:
        out: dict[str, Any] = {
            "webclone": web.installed(),
            "install": INSTALL,
            "setups": planner.saved(),
            "wikis": [],
            "builds": {},
        }
        return {**out, **web.status()} if out["webclone"] else out

    @router.get("/my-ai")
    def my_ai() -> dict[str, Any]:
        """BOT-MMORPG-AI on this PC: is it here, and how is the training going? Look only."""
        return {
            "installed": bot_mmorpg.find() is not None,
            "page": bot_mmorpg.PAGE,
            "trainings": bot_records.trainings(),
        }

    @router.post("/find")
    def find(body: GameIn) -> dict[str, Any]:
        return {"games": web.find(body.game)}

    @router.post("/wiki")
    def build(body: GameIn) -> dict[str, Any]:
        """Download the wiki. Only when the player asks: this is the one step that uses the internet."""
        return web.build(body.game)

    @router.post("/ask")
    def ask(body: AskIn) -> dict[str, Any]:
        return web.search(body.wiki, body.question)

    @router.post("/checklist")
    def checklist(body: WikiIn) -> dict[str, Any]:
        return {"steps": planner.checklist(web.search, body.wiki)}

    @router.post("/save")
    def save(body: SaveIn) -> dict[str, Any]:
        wiki = None
        if body.wiki and web.installed():
            wiki = next((w for w in web.status()["wikis"] if w.get("name") == body.wiki), None)
        planner.save(body.game, wiki, body.goal, body.steps)
        return {"setups": planner.saved()}

    @router.post("/open-bot")
    def open_bot() -> dict[str, Any]:
        bot_mmorpg.launch()
        return {"opened": True}

    return router
