"""SonicAgent speech adapter (speech-to-text and text-to-speech), server side.

SonicAgent (https://github.com/ruslanmv/sonicagent) runs Whisper and Piper.
GamePilot owns the conversation; SonicAgent only converts speech. The service
key stays on this server and never reaches the browser.

* Local (default ``http://127.0.0.1:8000``) works with the network denied.
* A remote SonicAgent (for example the Hugging Face Space) is separate,
  explicit voice consent, independent of cloud vision consent, and is refused
  in strict local mode.
* No fallback: if speech fails the Guide keeps working with typed questions
  and captions. GamePilot never silently switches to an online speech engine.
"""

from __future__ import annotations

import json
import re
import secrets
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from .models import GuideError
from .providers import Transport, is_loopback_host

DEFAULT_SONIC_URL = "http://127.0.0.1:8000"
MAX_AUDIO_BYTES = 2_000_000
MAX_TTS_CHARS = 600


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(A-Z0-9])")


def split_for_speech(text: str, min_chars: int = 24) -> list[str]:
    """Split an answer into sentences so the first one can be spoken sooner.

    Piper synthesizes per sentence anyway, so speaking sentence one while the
    rest is synthesized cuts time-to-first-audio without changing the voice.
    Very short pieces ("Yes.") are joined to the next one so playback has no
    choppy gaps. Joining the pieces gives back the original words.
    """
    text = " ".join(text.split())[:MAX_TTS_CHARS]
    if not text:
        return []
    out: list[str] = []
    for piece in _SENTENCE_END.split(text):
        if out and len(out[-1]) < min_chars:
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    if len(out) > 1 and len(out[-1]) < min_chars:
        last = out.pop()
        out[-1] = f"{out[-1]} {last}"
    return out


@dataclass
class VoiceConfig:
    enabled: bool = False
    base_url: str = DEFAULT_SONIC_URL
    api_key: str = field(default="", repr=False)
    remote_consent: bool = False
    language: str = "en"
    voice: str = ""  # empty = service default
    timeout_s: float = 45.0

    def is_local(self) -> bool:
        return is_loopback_host(urllib.parse.urlsplit(self.base_url).hostname)

    def validate(self, strict_local: bool) -> None:
        u = urllib.parse.urlsplit(self.base_url.rstrip("/"))
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            raise GuideError(
                "bad_voice_url",
                "voice service URL must be http(s)://host[:port] without credentials",
            )
        if self.is_local():
            return
        if strict_local:
            raise GuideError(
                "strict_local", "strict local mode is on: remote voice services are disabled"
            )
        if not self.remote_consent:
            raise GuideError(
                "voice_consent_required",
                f"a remote voice service sends your microphone audio to {u.hostname}. "
                "Turn on remote voice consent to use it.",
                403,
            )
        if u.scheme != "https":
            raise GuideError("bad_voice_url", "a remote voice service must use https")


class SonicAgentVoice:
    def __init__(self, cfg: VoiceConfig, transport=None):
        self.cfg = cfg
        self.send = transport or Transport(local_only=cfg.is_local())

    def _req(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        ctype: str | None = None,
        auth: bool = True,
    ):
        headers = {"User-Agent": "gamepilot-guide/0.1", "Accept": "*/*"}
        if auth and self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        if ctype:
            headers["Content-Type"] = ctype
        return self.send(
            method, self.cfg.base_url.rstrip("/") + path, headers, body, self.cfg.timeout_s
        )

    @staticmethod
    def _err(status: int, raw: bytes, what: str) -> GuideError:
        try:
            e = json.loads(raw.decode("utf-8")).get("error", {})
            detail = f"{e.get('code', '')}: {e.get('message', '')}".strip(": ")
        except (ValueError, AttributeError):
            detail = ""
        if status in (401, 403):
            return GuideError(
                "voice_unauthorized", f"the voice service rejected the key ({status}) {detail}", 502
            )
        if status == 429:
            return GuideError("voice_rate_limited", "the voice service is busy; try again", 429)
        return GuideError("voice_failed", f"{what} failed (HTTP {status}) {detail}".strip(), 502)

    def check(self) -> dict[str, Any]:
        """Readiness of STT and TTS (not just liveness) and whether the key works."""
        out: dict[str, Any] = {
            "base_url": self.cfg.base_url,
            "local": self.cfg.is_local(),
            "ok": False,
        }
        status, raw = self._req("GET", "/health/ready", auth=False)
        try:
            ready = json.loads(raw.decode("utf-8"))
        except ValueError:
            ready = {}
        stt, tts = ready.get("stt") or {}, ready.get("tts") or {}
        out["stt_ready"] = bool(stt.get("ready"))
        out["stt_model"] = stt.get("model")
        out["languages"] = stt.get("languages") or []
        out["tts_ready"] = bool(tts.get("ready"))
        status, raw = self._req("GET", "/v1/audio/capabilities")
        out["authenticated"] = status == 200
        problems = []
        if not out["stt_ready"]:
            problems.append("speech recognition is not ready on the voice service")
        if not out["tts_ready"]:
            problems.append("speech synthesis is not ready (enable Piper voices on the service)")
        if not out["authenticated"]:
            problems.append(str(self._err(status, raw, "authentication").message))
        out["problems"] = problems
        out["ok"] = not problems
        return out

    def voices(self, language: str | None = None) -> list[dict[str, Any]]:
        status, raw = self._req("GET", "/v1/voices", auth=False)
        if status != 200:
            raise self._err(status, raw, "listing voices")
        data = json.loads(raw.decode("utf-8"))
        out = []
        for v in data.get("voices") or []:
            if not isinstance(v, dict):
                continue
            if language and str(v.get("language", "")).lower() != language.lower():
                continue
            out.append(
                {k: v.get(k) for k in ("id", "language", "locale", "gender", "quality") if k in v}
            )
        return out

    def transcribe(
        self, audio: bytes, filename: str, mime: str, language: str | None
    ) -> dict[str, Any]:
        if not audio:
            raise GuideError("no_audio", "no audio was recorded", 400)
        if len(audio) > MAX_AUDIO_BYTES:
            raise GuideError(
                "audio_too_large", "the recording is too long; keep questions under 15 seconds", 413
            )
        boundary = "----gp" + secrets.token_hex(10)
        safe_name = (
            "".join(c for c in filename if c.isalnum() or c in "._-")[:40] or "question.webm"
        )
        parts = []
        if language:
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="language"\r\n\r\n{language}\r\n'.encode()
            )
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime or 'application/octet-stream'}\r\n\r\n".encode() + audio + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        t0 = time.monotonic()
        status, raw = self._req(
            "POST",
            "/v1/audio/transcriptions",
            b"".join(parts),
            f"multipart/form-data; boundary={boundary}",
        )
        if status != 200:
            raise self._err(status, raw, "speech recognition")
        data = json.loads(raw.decode("utf-8"))
        return {
            "text": str(data.get("text", "")).strip(),
            "language": data.get("language"),
            "model": data.get("model"),
            "ms": int((time.monotonic() - t0) * 1000),
        }

    def speak(
        self, text: str, voice: str | None = None, language: str | None = None
    ) -> tuple[bytes, dict[str, Any]]:
        text = text.strip()[:MAX_TTS_CHARS]
        if not text:
            raise GuideError("no_text", "nothing to say", 400)
        payload: dict[str, Any] = {"text": text, "format": "wav"}
        if voice or self.cfg.voice:
            payload["voice"] = voice or self.cfg.voice
        if language or self.cfg.language:
            payload["language"] = language or self.cfg.language
        t0 = time.monotonic()
        status, raw = self._req(
            "POST", "/v1/audio/speech", json.dumps(payload).encode(), "application/json"
        )
        if status != 200:
            raise self._err(status, raw, "speech synthesis")
        if raw[:4] != b"RIFF":
            raise GuideError("voice_failed", "the voice service did not return a WAV", 502)
        return raw, {"ms": int((time.monotonic() - t0) * 1000), "bytes": len(raw)}
