"""WebClone as GamePilot's knowledge layer, over MCP (optional).

GamePilot has no wiki code of its own. It starts ``webclone-mcp`` (https://github.com/ruslanmv/webclone,
Apache-2.0) as a separate program and asks it. Without WebClone everything else works as before.
The saved wikis live in WebClone's own folder on this PC, so BOT-MMORPG-AI's "Game knowledge" tab sees the
same ones. Standard library only: MCP over stdio is one JSON message per line.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from gamepilot.guide.models import GuideError

INSTALL = 'uv tool install "webclone[mcp] @ git+https://github.com/ruslanmv/webclone@ultimate"'
_SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH", re.IGNORECASE)
# Talk and tales use the same words as facts but answer nothing: they come last.
_TALES = re.compile(
    r"\b(dialogue|story|stories|lore|voice-?overs?|voicelines?|gifts|trivia|gallery|change history"
    r"|soundtrack|namecard|version/)",
    re.IGNORECASE,
)
_SOUND = re.compile(r"\bvo [\w ]{1,60}?\.ogg ?", re.IGNORECASE)  # file names of spoken lines


def find_program() -> list[str] | None:
    """The webclone-mcp command, or None. GAMEPILOT_WEBCLONE_MCP names another place."""
    own = os.environ.get("GAMEPILOT_WEBCLONE_MCP", "").strip()
    if own:
        return [own] if Path(own).is_file() else None
    exe = "webclone-mcp.exe" if os.name == "nt" else "webclone-mcp"
    found = shutil.which("webclone-mcp") or next(
        (str(p) for p in [Path.home() / ".local" / "bin" / exe] if p.is_file()), None
    )
    return [found] if found else None


def _env() -> dict[str, str]:
    """GamePilot's keys and tokens are none of WebClone's business."""
    env = {k: v for k, v in os.environ.items() if not _SECRET.search(k) and k[:10] != "GAMEPILOT_"}
    return {**env, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


class WebClone:
    """One webclone-mcp process, started on first use and kept (it follows running downloads)."""

    def __init__(self, command: list[str] | None = None) -> None:
        self._command = command
        self._proc: subprocess.Popen[str] | None = None
        self._lock, self._write = threading.RLock(), threading.Lock()
        self._waiting: dict[int, queue.Queue[dict[str, Any] | None]] = {}
        self._next = 0

    def installed(self) -> bool:
        return bool(self._command or find_program())

    # ---- MCP over stdio ----
    def _read(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # not a message
            box = (
                self._waiting.pop(msg["id"], None) if "id" in msg and "method" not in msg else None
            )
            if box is not None:
                box.put(msg)
        if (
            self._proc is proc
        ):  # it ended: the next question starts a new one, nobody waits for ever
            self._proc = None
            for box in list(self._waiting.values()):
                box.put(None)
            self._waiting.clear()

    def _send(self, msg: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise OSError("WebClone ended")
        with self._write:
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
            proc.stdin.flush()

    def _request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        box: queue.Queue[dict[str, Any] | None] = queue.Queue()
        with self._lock:
            self._next += 1
            number = self._next
            self._waiting[number] = box
        try:
            self._send({"id": number, "method": method, "params": params})
            msg = box.get(timeout=timeout)
        except queue.Empty:
            raise GuideError(
                "wiki_slow", "WebClone did not answer in time. Try again.", 504
            ) from None
        except OSError:
            msg = None
        finally:
            self._waiting.pop(number, None)
        if msg is None:
            raise GuideError("wiki_stopped", "WebClone stopped. Try again.", 503)
        if "error" in msg:
            raise GuideError("wiki_error", str(msg["error"].get("message", "?"))[:300], 502)
        return msg["result"]

    def _start(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            command = self._command or find_program()
            if not command:
                raise GuideError("no_webclone", "WebClone is not installed on this PC.", 409)
            quiet = {"creationflags": 0x08000000} if os.name == "nt" else {}  # no black window
            self._proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=_env(),
                encoding="utf-8",
                errors="replace",
                **quiet,
            )
            threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()
            try:
                about = {"name": "gamepilot", "version": "1"}
                hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": about}
                self._request("initialize", hello, 40)
                self._send({"method": "notifications/initialized"})
            except (GuideError, OSError):
                self.stop()
                raise

    def call(self, tool: str, args: dict[str, Any], timeout: float = 20) -> dict[str, Any]:
        self._start()
        result = self._request("tools/call", {"name": tool, "arguments": args}, timeout)
        text = "".join(c.get("text", "") for c in result.get("content", []))
        try:
            data = json.loads(text)
        except ValueError:
            raise GuideError("wiki_error", text[:300] or "WebClone gave no answer", 502) from None
        if data.get("status") == "error" and "job" not in data:
            raise GuideError("wiki_error", str(data.get("error", "?"))[:300], 409)
        return data

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()

    # ---- what GamePilot asks ----
    def find(self, game: str) -> list[dict[str, Any]]:
        games = self.call("find_game_wiki", {"query": game[:80], "limit": 6}, 40)["games"]
        return [
            {"name": g["name"], "wikis": [w["url"] for w in g.get("wikis", []) if w.get("url")]}
            for g in games
        ]

    def build(self, source: str) -> dict[str, Any]:
        return self.call("build_knowledge_base", {"source": source[:200]}, 60)

    def status(self) -> dict[str, Any]:
        d = self.call("knowledge_base_status", {})
        return {"builds": d.get("builds", {}), "wikis": d.get("knowledge_bases", [])}

    def search(self, name: str, question: str, limit: int = 4) -> dict[str, Any]:
        """The wiki's own words, facts before tales, with where they come from."""
        ask = {"name": name, "query": question[:300], "limit": limit * 3, "max_chars": 9000}
        d = self.call("search_knowledge_base", ask)
        hits = []
        for h in d.get("results", []):
            raw, url = str(h.get("text", "")), str(h.get("url", ""))
            tale = bool(
                _SOUND.search(raw) or _TALES.search(f"{h.get('title')}\n{h.get('heading')}")
            )
            hits.append(
                {
                    "title": str(h.get("title", "")),
                    "heading": str(h.get("heading", "") or ""),
                    "text": _SOUND.sub("", raw).strip()[:900],
                    "url": url if re.match(r"https?://", url) else "",
                    "tale": tale,
                }
            )
        hits.sort(key=lambda h: h.pop("tale"))
        return {"site": d.get("site"), "license": d.get("license"), "hits": hits[:limit]}

    def notes(self, name: str, question: str) -> list[dict[str, str]]:
        """Notes for the AI Guide. Empty when the site says its pages are not for AI."""
        saved = next((w for w in self.status()["wikis"] if w.get("name") == name), None)
        if saved is None or re.search(
            r"ai-input\s*=\s*no", str(saved.get("content_signals") or "")
        ):
            return []
        return [
            {
                "id": f"wiki-{i}",
                "title": " > ".join(x for x in (h["title"], h["heading"]) if x),
                "text": h["text"],
                "source": h["url"],
                "verification": "unverified",
            }
            for i, h in enumerate(self.search(name, question, 3)["hits"], 1)
        ]
