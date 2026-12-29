"""Find BOT-MMORPG-AI on this PC and open it when the player clicks. Nothing more.

BOT-MMORPG-AI stays a separate app: GamePilot imports none of it, sends it no commands and changes no file of it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from gamepilot.guide.models import GuideError

# The official installer. The player downloads and runs it: GamePilot installs nothing by itself.
PAGE = "https://github.com/ruslanmv/BOT-MMORPG-AI/releases/latest"
NAMES = ("BOT-MMORPG-AI.exe", "bot-mmorpg-ai.exe", "BOT MMORPG AI.exe")


def _folders() -> list[Path]:
    out = []
    if sys.platform == "win32":
        import winreg

        try:  # written by BOT-MMORPG-AI's installer
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"Software\BOT-MMORPG-AI",
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as k:
                out.append(Path(winreg.QueryValueEx(k, "InstallDir")[0]))
        except OSError:
            pass
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        out.append(Path(program_files) / "BOT-MMORPG-AI")
    return out


def find() -> Path | None:
    """GAMEPILOT_BOT_MMORPG names the program when it lives somewhere else."""
    own = os.environ.get("GAMEPILOT_BOT_MMORPG", "").strip()
    if own:
        return Path(own) if Path(own).is_file() else None
    return next((d / n for d in _folders() for n in NAMES if (d / n).is_file()), None)


def launch() -> None:
    program = find()
    if program is None:
        raise GuideError("no_bot", "BOT-MMORPG-AI is not installed on this PC.", 409)
    try:
        subprocess.Popen(
            [str(program)],
            cwd=program.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as e:
        raise GuideError("bot_failed", f"BOT-MMORPG-AI did not open: {e}", 502) from e
