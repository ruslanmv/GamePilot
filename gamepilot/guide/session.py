"""Guide session lifecycle: start -> ask (repeat) -> cancel -> stop.

Exactly one session per process. A session owns one frame source, one vision
provider and an optional voice service. Conversation history is text only,
bounded and in memory; ``stop`` releases the device and clears everything.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from . import companion, knowledge
from .frames import (
    FixtureFrameSource,
    FrameSource,
    NoPictureSource,
    ScreenFrameSource,
    UVCFrameSource,
    WindowFrameSource,
)
from .models import SPOILER_POLICIES, GuideAnswer, GuideError
from .providers import LOCAL_ROUTES, ProviderConfig, VisionProvider, make_provider
from .voice import SonicAgentVoice, VoiceConfig

PLATFORMS = {
    "ps5": {
        "title": "PlayStation 5",
        "sources": ["uvc", "obs", "screen", "window"],
        "notes": "HDMI capture gives video and audio only: no controller data and no console control. "
        "Disable HDCP for games (Settings > System > HDMI). PS Remote Play on this PC: pick its window. Already using OBS with the card? Pick OBS.",
    },
    "steam_pc": {
        "title": "Steam / PC",
        "sources": ["window", "obs", "screen", "uvc"],
        "notes": "Pick the game window (Borderless Windowed; exclusive fullscreen often captures black) or a whole monitor.",
    },
    "switch": {
        "title": "Nintendo Switch (dock HDMI)",
        "sources": ["uvc", "obs"],
        "notes": "Switch Lite has no TV output.",
    },
    "switch2": {
        "title": "Nintendo Switch 2 (dock HDMI)",
        "sources": ["uvc", "obs"],
        "notes": "Verify your capture card with the dock first.",
    },
    "demo": {
        "title": "Demo (no console)",
        "sources": ["fixture"],
        "notes": "Synthetic frames, clearly labeled.",
    },
}
MAX_HISTORY = 6
MAX_QUESTION_CHARS = 500


@dataclass
class SessionSettings:
    platform_id: str = "demo"
    game_id: str = "gta_vi"
    source: dict[str, Any] = field(default_factory=lambda: {"kind": "fixture"})
    provider: dict[str, Any] = field(default_factory=lambda: {"route": "mock"})
    voice: dict[str, Any] = field(default_factory=dict)
    spoiler_policy: str = "hints"
    locale: str = "en"
    strict_local: bool = True
    # Optional, local, read-only screen watching (off until validated on hardware)
    awareness: bool = False
    # Optional: a wiki the player saved on this PC, and the name of the game it is about
    wiki: str = ""
    game_title: str = ""
    # The Chat tab: the companion talks like a gaming friend
    buddy: bool = False

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["provider"] = {k: v for k, v in d["provider"].items() if k != "api_key"}
        d["provider"]["has_key"] = bool(self.provider.get("api_key"))
        d["voice"] = {k: v for k, v in d["voice"].items() if k != "api_key"}
        d["voice"]["has_key"] = bool(self.voice.get("api_key"))
        d["source"] = {k: v for k, v in d["source"].items() if k != "password"}
        return d


def build_source(spec: dict[str, Any], platform_id: str) -> FrameSource:
    kind = spec.get("kind", "fixture")
    if kind == "none":  # just chatting, no game picture
        return NoPictureSource()
    allowed = PLATFORMS.get(platform_id, {}).get("sources", [])
    if kind not in allowed:
        raise GuideError("bad_source", f"{kind} capture is not offered for {platform_id}")
    if kind == "fixture":
        return FixtureFrameSource(scene=str(spec.get("scene", "north_east")))
    if kind == "uvc":
        if "device_index" not in spec:
            raise GuideError("no_device", "select a capture device")
        return UVCFrameSource(
            int(spec["device_index"]), int(spec.get("width", 1920)), int(spec.get("height", 1080))
        )
    if kind == "window":
        return WindowFrameSource(str(spec.get("title", "")))
    if kind == "screen":
        return ScreenFrameSource(int(spec.get("monitor", 1)), spec.get("region"))
    if kind == "obs":
        from .obs import DEFAULT_OBS_URL, ObsFrameSource

        return ObsFrameSource(
            str(spec.get("source", "")),
            str(spec.get("url") or DEFAULT_OBS_URL),
            str(spec.get("password", "")),
        )
    raise GuideError("bad_source", f"unknown source kind {kind!r}")


class GuideSession:
    def __init__(
        self,
        settings: SessionSettings,
        source: FrameSource,
        provider: VisionProvider,
        voice: SonicAgentVoice | None,
    ):
        self.id = "gs_" + uuid.uuid4().hex[:10]
        self.settings = settings
        self.source = source
        self.provider = provider
        self.voice = voice
        self.started_at = time.time()
        self.history: list[dict[str, str]] = []
        self.turns = 0
        self.last_latency: dict[str, int] = {}
        self.cancel_event = threading.Event()
        self.busy = threading.Lock()
        self.context = companion.SessionContext()
        self.last_answer: GuideAnswer | None = None
        self.awareness = None
        self.hinter = None


class GuideManager:
    def __init__(
        self,
        source_factory=build_source,
        provider_factory=make_provider,
        voice_factory=SonicAgentVoice,
    ):
        self.session: GuideSession | None = None
        self._lock = threading.RLock()
        self.source_factory = source_factory
        self.provider_factory = provider_factory
        self.voice_factory = voice_factory
        # (saved wiki, question) -> notes; set by the server when WebClone is there
        self.wiki_notes: Any = None
        # question -> notes about the player's own AI (BOT-MMORPG-AI), only when they ask about it
        self.training_notes: Any = None

    # -- lifecycle --------------------------------------------------------
    def start(self, settings: SessionSettings) -> dict[str, Any]:
        if settings.spoiler_policy not in SPOILER_POLICIES:
            raise GuideError(
                "bad_spoiler_policy", f"spoiler policy must be one of {SPOILER_POLICIES}"
            )
        if settings.platform_id not in PLATFORMS:
            raise GuideError("bad_platform", f"unknown platform {settings.platform_id!r}")
        if settings.game_id == "gta_vi" and settings.platform_id == "steam_pc":
            raise GuideError("not_released", "GTA VI is not verified on Steam/PC; choose PS5")
        pcfg = ProviderConfig(
            **{
                k: v
                for k, v in settings.provider.items()
                if k in ProviderConfig.__dataclass_fields__
            }
        )
        provider = self.provider_factory(pcfg, settings.strict_local)
        # Check the provider this session will actually use (not a throwaway one):
        # model listed, local-source rule for OllaBridge Local, image input works.
        # This also records route aliases (model_kind) on this instance. Runs
        # before the capture device is opened; sends only a synthetic image.
        check = provider.preflight()
        if not check.get("ok"):
            blockers = "; ".join(check.get("blockers") or ["provider check failed"])
            raise GuideError("preflight_failed", f"{provider.label}: {blockers}", 409)
        voice = None
        if settings.voice.get("enabled"):
            vcfg = VoiceConfig(
                **{k: v for k, v in settings.voice.items() if k in VoiceConfig.__dataclass_fields__}
            )
            vcfg.validate(settings.strict_local)
            voice = self.voice_factory(vcfg)
        with self._lock:
            if self.session is not None:
                raise GuideError(
                    "session_active", "a Guide session is already running; stop it first", 409
                )
            source = self.source_factory(settings.source, settings.platform_id)
            source.open()  # may raise: device busy, no signal, missing driver
            self.session = GuideSession(settings, source, provider, voice)
            if settings.awareness:
                from .awareness import AwarenessEngine, Hinter

                self.session.awareness = AwarenessEngine(source)
                self.session.hinter = Hinter()
                self.session.awareness.start()
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            s = self.session
            if s is None:
                return {"active": False}
            s.cancel_event.set()
            if s.awareness is not None:
                s.awareness.stop()  # before the device is released; drops all observations
            try:
                s.source.close()
            finally:
                s.history.clear()
                s.context.clear()
                s.last_answer = None
                self.session = None
            return {"active": False, "stopped": s.id, "released": s.source.source_id}

    def look(self, source: dict[str, Any], platform_id: str) -> dict[str, Any]:
        """Swap what the companion looks at while the conversation goes on."""
        if platform_id not in PLATFORMS:
            raise GuideError("bad_platform", f"unknown platform {platform_id!r}")
        s = self._require()
        if s.settings.game_id == "gta_vi" and platform_id == "steam_pc":
            raise GuideError("not_released", "GTA VI is not verified on Steam/PC; choose PS5")
        if s.awareness is not None:
            raise GuideError("watching", "stop the Guide before changing the picture", 409)
        if not s.busy.acquire(blocking=False):
            raise GuideError("busy", "still answering; try again in a moment", 409)
        try:
            with self._lock:
                if self.session is not s:
                    raise GuideError("no_session", "start a Guide session first", 409)
                new = self.source_factory(source, platform_id)
                old = s.source
                # The old one is let go first: it may hold the very card we want to open.
                old.close()
                s.source, s.settings.source = NoPictureSource(), {"kind": "none"}
                new.open()  # may raise: device busy, no signal. The chat goes on without a picture.
                s.source = new
                s.settings.source, s.settings.platform_id = dict(source), platform_id
        finally:
            s.busy.release()
        return self.status()

    def _require(self) -> GuideSession:
        if self.session is None:
            raise GuideError("no_session", "start a Guide session first", 409)
        return self.session

    def status(self) -> dict[str, Any]:
        s = self.session
        if s is None:
            return {"active": False}
        return {
            "active": True,
            "session_id": s.id,
            "settings": s.settings.public(),
            "provider": {
                "route": s.provider.cfg.route,
                "label": s.provider.label,
                "model": s.provider.cfg.model,
                "local": s.provider.cfg.route in LOCAL_ROUTES,
                "requests_used": s.provider.requests_used,
            },
            "voice": {
                "enabled": s.voice is not None,
                "local": s.voice.cfg.is_local() if s.voice else None,
                "service": s.voice.cfg.service if s.voice else None,
            },
            "source": {
                "id": s.source.source_id,
                "kind": s.source.kind,
                "fixture": s.source.fixture,
                "health": s.source.health(),
            },
            "turns": s.turns,
            "history": list(s.history),
            "context": s.context.public(),
            "awareness": s.awareness.public() if s.awareness is not None else None,
            "busy": s.busy.locked(),
            "last_latency_ms": s.last_latency,
            "started_at": s.started_at,
        }

    def clear_history(self) -> dict[str, Any]:
        s = self._require()
        s.history.clear()
        s.context.clear()
        s.last_answer = None
        return {"cleared": True}

    def cancel(self) -> dict[str, Any]:
        s = self._require()
        s.cancel_event.set()
        return {"cancelled": s.busy.locked()}

    # -- the guide ----------------------------------------------------------
    def _command(self, s: GuideSession, cmd: dict[str, Any]) -> GuideAnswer:
        """A companion command: answered here, no screenshot and no model call."""
        action = cmd["action"]
        if action == "repeat":
            if s.last_answer is None:
                raise GuideError("nothing_to_repeat", "there is no answer to repeat yet", 409)
            again = GuideAnswer(**{**s.last_answer.to_dict(), "command": "repeat"})
            again.latency_ms = {"total": 0}
            return again
        if action == "set_mode":
            mode = cmd.get("mode")
            if mode not in companion.ASSISTANCE_MODES:
                raise GuideError(
                    "bad_mode", f"assistance mode must be one of {companion.ASSISTANCE_MODES}"
                )
            s.context.mode = mode
            text = {
                "on_request": "Okay, I'll only talk when you ask.",
                "smart_hints": "Smart hints are on. I'll speak up only for clear, useful tips.",
                "exploration": "Exploration mode is on. Ask me about places to discover.",
            }[mode]
            return GuideAnswer(answer=text, command="set_mode", latency_ms={"total": 0})
        if action == "cancel":
            s.cancel_event.set()
        return GuideAnswer(answer="", command=action, latency_ms={"total": 0})

    def coach(self) -> GuideAnswer | None:
        """A tip the player did not have to ask for, or None. Needs the game's picture."""
        if self._require().source.kind == "none":
            raise GuideError("no_picture", "show your game first, then I can coach you", 409)
        return self._answer(knowledge.COACH_QUESTION, coach=True)

    def ask(self, question: str) -> GuideAnswer:
        s = self._require()
        cmd = companion.parse_command(question or "")
        if cmd["action"] != "ask":
            return self._command(s, cmd)
        question = cmd["text"].strip()
        if not question:
            raise GuideError("empty_question", "ask a question first")
        if companion.online_mode_claim(question):
            s.context._put("user", "note", "said they are in an online mode", "player said")
            if s.awareness is not None:
                s.awareness.pause("online mode")
            raise GuideError(
                "online_mode",
                "GamePilot only helps in single-player Story Mode. Go back to Story Mode "
                "and ask again.",
                409,
            )
        if len(question) > MAX_QUESTION_CHARS:
            raise GuideError(
                "question_too_long", f"keep questions under {MAX_QUESTION_CHARS} characters"
            )
        return self._answer(question)

    def _answer(self, question: str, coach: bool = False) -> GuideAnswer | None:
        s = self._require()
        if not s.busy.acquire(blocking=False):
            raise GuideError(
                "busy", "still answering the previous question; cancel it or wait", 409
            )
        frame = None
        try:
            s.cancel_event.clear()
            t0 = time.monotonic()
            sees = s.source.kind != "none"
            frame = s.source.latest(fresh=True) if sees else None
            t_frame = time.monotonic()
            game = knowledge.GAMES.get(s.settings.game_id, knowledge.GAMES["generic"])
            notes = knowledge.retrieve(s.settings.game_id, question, s.settings.spoiler_policy)
            if self.training_notes:
                notes = notes + self.training_notes(question)
            wiki_problem = ""
            # A wiki tells the whole story, so it is never used with "no spoilers".
            if s.settings.wiki and self.wiki_notes and s.settings.spoiler_policy != "none":
                try:
                    notes = notes + self.wiki_notes(s.settings.wiki, question)
                except GuideError as e:
                    wiki_problem = f"the saved wiki did not answer: {e.message}"
            title = " ".join(s.settings.game_title.split())[:80] or game["title"]
            system = knowledge.system_prompt(
                title, s.settings.spoiler_policy, s.settings.locale, sees, s.settings.buddy
            )
            if not coach:
                s.context.note_question(question)
            ctx_lines = s.context.prompt_lines()
            if s.awareness is not None:  # fresh local observations, clearly labeled
                ctx_lines += [
                    f"- screen watch ({o.kind}, {o.confidence:.0%}): {o.text}"
                    for o in s.awareness.live()
                    if o.kind != "error"
                ]
            reply = s.provider.complete(
                system,
                knowledge.user_prompt(question, notes, s.history, ctx_lines),
                frame,
            )
            if s.cancel_event.is_set() or self.session is not s:
                raise GuideError("cancelled", "the question was cancelled", 409)
            ans = knowledge.parse_answer(reply.text, notes)
            if not sees:
                ans.observed = []  # it had no picture, whatever the model says
                if not ans.grounded:
                    ans.answer = "That came out garbled. Ask me again?"
            if wiki_problem:
                ans.unknowns.append(wiki_problem)
            ans.provider = s.provider.label
            ans.route = s.provider.cfg.route
            ans.requested_model = s.provider.cfg.model or "fixture-reader"
            ans.served_model = reply.served_model
            if frame is not None:
                ans.frame_time = frame.wall_time
                ans.frame_age_s = round(frame.age_s(t_frame), 3)
                ans.fixture_frame = frame.fixture
            ans.latency_ms = {
                "frame": int((t_frame - t0) * 1000),
                "vision": reply.request_ms,
                "total": int((time.monotonic() - t0) * 1000),
            }
            if coach and (not ans.grounded or not ans.answer.strip(" -.")):
                return None  # nothing useful to say: stay quiet
            s.context.note_answer(ans.observed, ans.ask_user_to_show)
            s.last_answer = ans
            said = "(said nothing; you gave a tip)" if coach else question[:300]
            s.history.append({"q": said, "a": ans.answer[:400]})
            del s.history[:-MAX_HISTORY]
            s.turns += 1
            s.last_latency = ans.latency_ms
            return ans
        finally:
            frame = None  # never keep the image beyond the request
            s.busy.release()

    def next_hint(self, muted: bool = False) -> dict[str, Any] | None:
        """An opt-in, rate-limited hint from local observations, or None."""
        s = self._require()
        if s.awareness is None or s.hinter is None:
            return None
        return s.hinter.next_hint(
            s.awareness.live(), s.context.mode, busy=s.busy.locked(), muted=muted
        )

    def preview_jpeg(self) -> tuple[bytes, dict[str, Any]]:
        from .frames import encode_jpeg

        s = self._require()
        frame = s.source.latest(fresh=s.source.kind != "uvc")
        return encode_jpeg(frame.rgb, quality=70, max_width=960), {
            "fixture": frame.fixture,
            "age_s": round(frame.age_s(), 2),
            "source": frame.source_id,
        }
