"""Companion layer: voice commands, wake phrase and bounded session context.

Everything here runs locally and deterministically, before any model call:

* ``parse_command`` turns short spoken commands ("Hey GamePilot, repeat that",
  "stop listening", "mute") into companion actions. Commands only ever control the
  companion itself (repeat, mute, listening, assistance mode); never the game.
* ``online_mode_claim`` spots a player saying they are in an online mode, so the
  Guide pauses gameplay help (the Guide is single-player only).
* ``SessionContext`` keeps a small structured memory of the session: what the
  player said (user), what was seen on screen (observation) and guesses
  (inference), each with a source and a time. Observations expire; nothing is
  saved to disk.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

ASSISTANCE_MODES = ("on_request", "smart_hints", "exploration")

# Wake phrases in the Guide's languages ("Hey GamePilot", "Ehi GamePilot", ...).
_WAKE = re.compile(
    r"^(?:hey|hi|ok|okay|ehi|ciao|oye|hola|he|salut|hallo|ola|oi)?\s*,?\s*game\s*pilot\b[\s,.!?:]*",
    re.IGNORECASE,
)

# Short commands per action, accents stripped and lower case. Only utterances of
# at most MAX_COMMAND_WORDS words count, so "how do I stop the police" is a question.
MAX_COMMAND_WORDS = 6
_POLITE = {"please", "per", "favore", "por", "favor", "s'il", "te", "plait", "bitte", "pf"}
COMMANDS: dict[str, tuple[str, ...]] = {
    "repeat": (
        "repeat",
        "repeat that",
        "say that again",
        "say it again",
        "again",
        "what did you say",
        "ripeti",
        "puoi ripetere",
        "ripetilo",
        "repite",
        "repitelo",
        "repetir",
        "repete",
        "repetez",
        "repete ca",
        "wiederhole",
        "wiederholen",
        "nochmal",
        "noch einmal",
        "repita",
        "repete isso",
    ),
    "stop_listening": (
        "stop listening",
        "stop hands free",
        "smetti di ascoltare",
        "non ascoltare",
        "deja de escuchar",
        "arrete d'ecouter",
        "arrete d ecouter",
        "arrete decouter",
        "hor auf zuzuhoren",
        "hor auf zu horen",
        "para de ouvir",
        "pare de ouvir",
    ),
    "mute": (
        "mute",
        "be quiet",
        "quiet",
        "silence",
        "shh",
        "silenzio",
        "zitto",
        "stai zitto",
        "silencio",
        "callate",
        "calla",
        "tais toi",
        "chut",
        "ruhe",
        "leise",
        "sei still",
        "fica quieto",
        "fica calado",
    ),
    "unmute": (
        "unmute",
        "you can talk",
        "speak again",
        "riattiva la voce",
        "puoi parlare",
        "activa la voz",
        "puedes hablar",
        "tu peux parler",
        "du kannst sprechen",
        "pode falar",
    ),
    "stop_speaking": (
        "stop",
        "stop talking",
        "enough",
        "basta",
        "ferma",
        "para",
        "detente",
        "arrete",
        "stopp",
        "halt",
        "pare",
        "chega",
    ),
    "cancel": (
        "cancel",
        "never mind",
        "nevermind",
        "forget it",
        "annulla",
        "lascia stare",
        "cancela",
        "olvidalo",
        "olvidate",
        "annule",
        "laisse tomber",
        "abbrechen",
        "vergiss es",
        "cancelar",
        "esquece",
    ),
    "mode_on_request": (
        "only when i ask",
        "on request",
        "hints off",
        "solo quando chiedo",
        "solo cuando pregunte",
        "seulement quand je demande",
        "nur wenn ich frage",
        "so quando eu pedir",
    ),
    "mode_smart_hints": (
        "smart hints",
        "hints on",
        "give me hints",
        "suggerimenti",
        "consigli attivi",
        "pistas",
        "activa pistas",
        "indices",
        "astuces",
        "tipps an",
        "dicas",
    ),
    "mode_exploration": (
        "exploration mode",
        "explore mode",
        "modalita esplorazione",
        "modo exploracion",
        "mode exploration",
        "erkundungsmodus",
        "modo exploracao",
    ),
}
_COMMAND_INDEX = {phrase: action for action, phrases in COMMANDS.items() for phrase in phrases}

ONLINE_PHRASES = (
    "gta online",
    "online mode",
    "in online",
    "playing online",
    "multiplayer",
    "lobby",
    "modalita online",
    "modo online",
    "en linea",
    "mode en ligne",
    "en ligne",
    "online modus",
    "online-modus",
    "mehrspieler",
    "multijogador",
    "multijugador",
)


def plain(text: str) -> str:
    t = unicodedata.normalize("NFKD", (text or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t).strip()


def strip_wake(text: str) -> tuple[str, bool]:
    """Remove a leading wake phrase; tell whether there was one."""
    m = _WAKE.match((text or "").strip())
    if not m:
        return (text or "").strip(), False
    return text.strip()[m.end() :].strip(), True


def parse_command(text: str) -> dict[str, Any]:
    """{"action": "ask" | <command>, "text": what remains, "wake": bool}."""
    rest, wake = strip_wake(text)
    p = re.sub(r"[^\w\s']", " ", plain(rest)).strip()
    words = [w for w in p.split() if w not in _POLITE]
    key = " ".join(words)
    if words and len(words) <= MAX_COMMAND_WORDS and key in _COMMAND_INDEX:
        action = _COMMAND_INDEX[key]
        out: dict[str, Any] = {"action": action, "text": "", "wake": wake}
        if action.startswith("mode_"):
            out = {"action": "set_mode", "mode": action[5:], "text": "", "wake": wake}
        return out
    return {"action": "ask", "text": rest, "wake": wake}


def online_mode_claim(question: str) -> bool:
    """True when the player says they are in an online mode (a user declaration,
    never proof from the picture)."""
    p = " " + re.sub(r"[^\w\s-]", " ", plain(question)) + " "
    return any(f" {phrase} " in p for phrase in ONLINE_PHRASES)


# ---- session context ----------------------------------------------------------

KINDS = ("user", "observation", "inference")
KEYS = ("goal", "objective", "destination", "discovery", "note")
OBSERVATION_TTL_S = 600.0  # time-sensitive things seen on screen expire after 10 min
MAX_ITEMS = 12
MAX_DISCOVERIES = 5
MAX_TEXT = 160

_GOAL = re.compile(
    r"^(?:my goal is|i want to|i'd like to|i would like to|i need to|"
    r"il mio obiettivo e|voglio|vorrei|devo|mi objetivo es|quiero|necesito|"
    r"mon objectif est|je veux|je voudrais|mein ziel ist|ich will|ich mochte|"
    r"meu objetivo e|eu quero|quero)\s+(.{3,})$"
)
_OBJECTIVE_WORDS = ("objective", "mission", "obiettivo", "missione", "objetivo", "objectif", "ziel")


@dataclass
class ContextItem:
    kind: str
    key: str
    text: str
    source: str
    at: float = field(default_factory=time.time)
    mono: float = field(default_factory=time.monotonic)

    def expired(self, now: float | None = None) -> bool:
        if self.kind == "user":
            return False  # what the player told us lasts for the session
        return ((now or time.monotonic()) - self.mono) > OBSERVATION_TTL_S

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("mono")
        return d


class SessionContext:
    """Small, structured, in-memory session memory (cleared on stop)."""

    def __init__(self) -> None:
        self.items: list[ContextItem] = []
        self.mode = "on_request"

    def clear(self) -> None:
        self.items.clear()

    def _put(self, kind: str, key: str, text: str, source: str) -> None:
        text = re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]
        if not text or kind not in KINDS or key not in KEYS:
            return
        if key == "discovery":
            if any(i.key == key and i.text.lower() == text.lower() for i in self.items):
                return
            disc = [i for i in self.items if i.key == key]
            if len(disc) >= MAX_DISCOVERIES:
                self.items.remove(disc[0])
        else:  # one current value per key and kind
            self.items = [i for i in self.items if not (i.key == key and i.kind == kind)]
        self.items.append(ContextItem(kind, key, text, source))
        del self.items[:-MAX_ITEMS]

    def note_question(self, question: str) -> None:
        """Remember a goal the player states ("I want to find a boat")."""
        m = _GOAL.match(plain(question).rstrip(" ?.!"))
        if m:
            self._put("user", "goal", m.group(1), "player said")

    def note_answer(self, observed: list[str], ask_user_to_show: str | None) -> None:
        """Keep an objective only if it was actually seen on screen this turn."""
        for o in observed:
            if any(w in plain(o) for w in _OBJECTIVE_WORDS):
                self._put("observation", "objective", o, "seen on screen")
                break
        if ask_user_to_show:
            self._put("inference", "note", f"needs the {ask_user_to_show} to answer", "guide")

    def live(self) -> list[ContextItem]:
        now = time.monotonic()
        self.items = [i for i in self.items if not i.expired(now)]
        return list(self.items)

    def prompt_lines(self) -> list[str]:
        labels = {"user": "player said", "observation": "seen on screen", "inference": "guess"}
        return [f"- {i.key} ({labels[i.kind]}): {i.text}" for i in self.live()]

    def public(self) -> dict[str, Any]:
        return {"mode": self.mode, "items": [i.public() for i in self.live()]}
