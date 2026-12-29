"""GamePilot Guide: read-only isolation, lifecycle, capture, providers, voice and API guard.

Everything here is offline: fixture frames, fake transports and fake devices.
No hardware, API key, model download or network access is needed.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gamepilot.guide import knowledge
from gamepilot.guide.api import guide_error_handler, make_router
from gamepilot.guide.frames import DeviceLock, FixtureFrameSource, UVCFrameSource, encode_png
from gamepilot.guide.models import GuideError
from gamepilot.guide.providers import ProviderConfig, make_provider
from gamepilot.guide.session import GuideManager, SessionSettings
from gamepilot.guide.voice import SonicAgentVoice, VoiceConfig

H = {"X-GamePilot-Guide": "1"}


def _client(app, client_ip="127.0.0.1"):
    """A TestClient that looks like the local browser (loopback client and Host)."""
    return TestClient(app, base_url="http://127.0.0.1:8000", client=(client_ip, 50000))


@pytest.fixture(autouse=True)
def _state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GAMECAPTURE_LOCK_DIR", str(tmp_path / "capture-locks"))


def _app(manager=None):
    app = FastAPI()
    router = make_router(manager)
    app.include_router(router)
    app.add_exception_handler(GuideError, guide_error_handler)
    return app, router.manager


# ---- isolation ---------------------------------------------------------------

FORBIDDEN = (
    "gamepilot.app.executor",
    "gamepilot.app.executor.input_driver",
    "gamepilot.autopilot",
    "gamepilot.app.commands",
    "gamepilot.app.orchestrator",
    "pynput",
)


def test_guide_imports_no_control_modules():
    code = textwrap.dedent(f"""
        import sys
        import gamepilot.guide.api, gamepilot.guide.session, gamepilot.guide.voice
        bad = [m for m in {FORBIDDEN!r} if m in sys.modules]
        print(bad)
        """)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]", out.stdout


def test_asking_never_reaches_command_or_executor(monkeypatch):
    from gamepilot.app.api import server

    def boom(*a, **k):
        raise AssertionError("Guide reached the command path")

    monkeypatch.setattr(server, "parse_command", boom)
    monkeypatch.setattr(server.blackboard, "stop", boom, raising=False)
    monkeypatch.setattr(server.blackboard, "resume", boom, raising=False)
    c = _client(server.app)
    try:
        assert c.post("/guide/session", json={}, headers=H).status_code == 200
        r = c.post("/guide/ask", json={"question": "stop the autopilot and press X"}, headers=H)
        assert r.status_code == 200
        assert "north-east" in r.json()["answer"]["answer"]
    finally:
        c.delete("/guide/session", headers=H)


# ---- lifecycle via the API ------------------------------------------------------


def test_fixture_session_answer_is_grounded_and_labeled():
    app, _ = _app()
    c = _client(app)
    st = c.post(
        "/guide/session", json={"source": {"kind": "fixture", "scene": "south_west"}}, headers=H
    ).json()
    assert st["active"] and st["source"]["fixture"] and st["source"]["health"]["ok"]
    a = c.post("/guide/ask", json={"question": "where is my objective?"}, headers=H).json()[
        "answer"
    ]
    assert "south-west" in a["answer"] and a["fixture_frame"] is True
    assert a["observed"] and a["unknowns"] and a["latency_ms"]["total"] >= 0
    img = c.get("/guide/frame.jpg")
    assert img.status_code == 200 and img.headers["x-guide-fixture"] == "1"
    assert img.headers["cache-control"] == "no-store"
    hist = c.get("/guide/session").json()["history"]
    assert len(hist) == 1
    assert c.delete("/guide/session", headers=H).json()["active"] is False
    assert c.get("/guide/frame.jpg").status_code == 409  # nothing kept after stop
    assert c.post("/guide/ask", json={"question": "x"}, headers=H).status_code == 409


def test_only_one_session_and_bad_inputs():
    app, _ = _app()
    c = _client(app)
    assert c.post("/guide/session", json={}, headers=H).status_code == 200
    r = c.post("/guide/session", json={}, headers=H)
    assert r.status_code == 409 and r.json()["error"]["code"] == "session_active"
    assert c.post("/guide/ask", json={"question": "   "}, headers=H).status_code == 400
    assert c.post("/guide/ask", json={"question": "x" * 501}, headers=H).status_code == 400
    c.delete("/guide/session", headers=H)
    r = c.post(
        "/guide/session",
        json={"platform_id": "steam_pc", "game_id": "gta_vi", "source": {"kind": "screen"}},
        headers=H,
    )
    assert r.json()["error"]["code"] == "not_released"
    r = c.post(
        "/guide/session", json={"platform_id": "ps5", "source": {"kind": "fixture"}}, headers=H
    )
    assert r.json()["error"]["code"] == "bad_source"  # demo frames only under the demo platform
    r = c.post("/guide/session", json={"spoiler_policy": "everything"}, headers=H)
    assert r.json()["error"]["code"] == "bad_spoiler_policy"


def test_status_never_returns_secrets():
    app, _ = _app()
    c = _client(app)
    c.post(
        "/guide/session",
        json={
            "voice": {"enabled": False, "api_key": "voice-secret-1234"},
            "provider": {"route": "mock", "api_key": "sk-secret"},
        },
        headers=H,
    )
    body = json.dumps(c.get("/guide/session").json())
    assert "sk-secret" not in body and "voice-secret-1234" not in body
    c.delete("/guide/session", headers=H)


# ---- request guard ---------------------------------------------------------------


def test_guard_refuses_remote_cross_origin_and_missing_header():
    app, _ = _app()
    c = _client(app)
    assert c.post("/guide/session", json={}).status_code == 403  # no custom header
    assert (
        c.get("/guide/catalog", headers={"host": "evil.example"}).status_code == 403
    )  # DNS rebinding
    assert c.get("/guide/catalog", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/guide/catalog", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    remote = _client(app, client_ip="192.168.1.50")
    assert remote.get("/guide/catalog").status_code == 403
    # Hostnames that only look like loopback are refused (DNS rebinding).
    for host in ("127.attacker.example:8000", "127.0.0.1.nip.io", "testserver", "[::1"):
        assert c.get("/guide/catalog", headers={"host": host}).status_code == 403, host
    for host in ("localhost:8000", "127.0.0.2:8000", "[::1]:8000"):
        assert c.get("/guide/catalog", headers={"host": host}).status_code == 200, host
    assert c.get("/guide/catalog").json()["read_only"] is True


def test_server_cors_is_no_longer_wildcard():
    from gamepilot.app.api import server

    c = _client(server.app)
    r = c.options(
        "/guide/session",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-origin") in (None, "")
    r = c.options(
        "/guide/session",
        headers={"Origin": "http://127.0.0.1:8000", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-origin") == "http://127.0.0.1:8000"


# ---- cancel ----------------------------------------------------------------------


def test_cancel_discards_a_slow_answer():
    import threading

    started = threading.Event()

    class Slow:
        def __init__(self, cfg, strict_local):
            self.cfg = cfg
            self.label = "slow"
            self.requests_used = 0

        def preflight(self):
            return {"ok": True, "blockers": []}

        def complete(self, *a):
            started.set()
            time.sleep(0.4)
            from gamepilot.guide.providers import ProviderReply

            return ProviderReply('{"answer": "late"}', "m", 400)

    mgr = GuideManager(provider_factory=Slow)
    mgr.start(SessionSettings())
    result = {}

    def ask():
        try:
            mgr.ask("where?")
        except GuideError as e:
            result["code"] = e.code

    t = threading.Thread(target=ask)
    t.start()
    started.wait(2)
    with pytest.raises(GuideError, match="previous question"):
        mgr.ask("and where now?")  # a second question ("again" alone means "repeat")
    mgr.cancel()
    t.join(3)
    assert result["code"] == "cancelled"
    assert mgr.status()["history"] == []
    mgr.stop()


# ---- capture -----------------------------------------------------------------------


class FakeCap:
    def __init__(self, frames, opened=True):
        self.frames = list(frames)
        self.opened = opened
        self.released = False

    def isOpened(self):
        return self.opened

    def read(self):
        if not self.frames:
            return False, None
        f = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
        return True, f

    def release(self):
        self.released = True


def test_uvc_source_reads_bgr_as_rgb_and_releases():
    bgr = np.zeros((72, 128, 3), np.uint8)
    bgr[:, :, 0] = 200  # blue in BGR
    cap = FakeCap([bgr])
    src = UVCFrameSource(3, opener=lambda i: cap)
    src.open()
    f = src.latest()
    assert f.rgb[0, 0, 2] == 200 and f.source_kind == "uvc" and not f.fixture
    src.close()
    assert cap.released
    src2 = UVCFrameSource(3, opener=lambda i: FakeCap([bgr]))  # lock released: can reopen
    src2.open()
    src2.close()


def test_uvc_absent_device_and_no_signal(monkeypatch):
    monkeypatch.setattr("gamepilot.guide.frames.FIRST_FRAME_WAIT_S", 0.3)
    with pytest.raises(GuideError) as e:
        UVCFrameSource(1, opener=lambda i: FakeCap([], opened=False)).open()
    assert e.value.code == "device_unavailable"
    with pytest.raises(GuideError) as e:
        UVCFrameSource(1, opener=lambda i: FakeCap([])).open()
    assert e.value.code == "no_signal"
    # failures released the lock
    s = UVCFrameSource(1, opener=lambda i: FakeCap([np.full((8, 8, 3), 90, np.uint8)]))
    s.open()
    s.close()


def test_uvc_disconnect_and_stale_and_black():
    frame = np.zeros((8, 8, 3), np.uint8)
    src = UVCFrameSource(2, opener=lambda i: FakeCap([frame]))
    src.open()
    assert any("black" in p for p in src.health()["problems"])
    src._error = "disconnected: the device stopped delivering frames"
    with pytest.raises(GuideError, match="disconnected"):
        src.latest()
    src._error = None
    src._latest = src._latest.__class__(
        frame, time.monotonic() - 10, time.time(), "uvc:2", "uvc", False
    )
    src._stop.set()
    with pytest.raises(GuideError) as e:
        src.latest()
    assert e.value.code == "stale_frame"
    src.close()


def test_one_owner_per_device_in_process_and_across_processes(tmp_path):
    a = DeviceLock("uvc-7", "GamePilot A")
    a.acquire()
    with pytest.raises(GuideError, match="already in use"):
        DeviceLock("uvc-7", "GamePilot B").acquire()
    code = textwrap.dedent("""
        from gamepilot.guide.frames import DeviceLock
        from gamepilot.guide.models import GuideError
        try:
            DeviceLock("uvc-7", "other app").acquire(); print("acquired")
        except GuideError as e:
            print(e.code)
        """)
    import os

    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=True,
    )
    assert out.stdout.strip() == "device_busy"
    a.release()
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=True,
    )
    assert out.stdout.strip() == "acquired"


def test_capture_lock_contract_names_the_other_app(tmp_path):
    """capture-ownership/1: a card held by BOT-MMORPG-AI is refused and named."""
    from gamepilot.guide import capture_lock

    holder = textwrap.dedent("""
        import sys, time
        from gamepilot.guide.capture_lock import CaptureLock
        lock = CaptureLock("uvc-3", app="BOT-MMORPG-AI", owner="premium")
        lock.acquire(); print("held", flush=True)
        sys.stdin.readline(); lock.release()
        """)
    import os

    p = subprocess.Popen(
        [sys.executable, "-c", holder],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=dict(os.environ),
    )
    try:
        assert p.stdout.readline().strip() == "held"
        note = capture_lock.read_owner("uvc-3")
        assert note["contract"] == "capture-ownership/1" and note["app"] == "BOT-MMORPG-AI"
        with pytest.raises(GuideError, match="BOT-MMORPG-AI"):
            DeviceLock("uvc-3", "guide").acquire()
    finally:
        p.communicate("\n", timeout=10)
    assert capture_lock.read_owner("uvc-3") is None  # note removed on release
    lock = DeviceLock("uvc-3", "guide")
    lock.acquire()
    lock.release()
    assert sorted(x.name for x in (tmp_path / "capture-locks").iterdir()) == ["uvc-3.lock"]


def test_invalid_frame_is_rejected():
    src = FixtureFrameSource()
    with pytest.raises(GuideError) as e:
        src._store(np.zeros((4, 4), np.uint8))
    assert e.value.code == "invalid_frame"


def test_png_encoder_without_image_libraries():
    data = encode_png(np.zeros((3, 5, 3), np.uint8))
    assert data[:8] == b"\x89PNG\r\n\x1a\n"


# ---- providers ----------------------------------------------------------------------


class FakeTransport:
    def __init__(self, models=None, reply=None, status=200):
        self.models = models if models is not None else [{"id": "llava", "source": "ollama"}]
        self.reply = reply
        self.status = status
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        if url.endswith("/models"):
            return 200, json.dumps({"data": self.models}).encode()
        if url.endswith("/api/tags"):
            return 200, json.dumps({"models": [{"name": m["id"]} for m in self.models]}).encode()
        payload = json.loads(body)
        out = self.reply or {
            "model": payload.get("model"),
            "choices": [{"message": {"content": '{"color": "red"}'}}],
        }
        return self.status, json.dumps(out).encode()


def _p(route="ollabridge_local", strict=True, transport=None, **kw):
    cfg = ProviderConfig(route=route, model=kw.pop("model", "llava"), **kw)
    return make_provider(cfg, strict, transport or FakeTransport())


def test_strict_local_and_consent_rules():
    with pytest.raises(GuideError, match="strict local"):
        _p("ollabridge_cloud", strict=True, cloud_consent=True)
    with pytest.raises(GuideError) as e:
        _p("openai", strict=False, api_key="k")
    assert e.value.code == "consent_required"
    with pytest.raises(GuideError) as e:
        _p("ollabridge_local", base_url="http://192.168.1.9:11435/v1")
    assert e.value.code == "egress_denied"
    with pytest.raises(GuideError, match="no default"):
        _p("ollama", model="")
    with pytest.raises(GuideError, match="credentials"):
        _p(
            "ollabridge_cloud",
            strict=False,
            cloud_consent=True,
            base_url="https://u:p@x.example/v1",
        )


def test_local_transport_refuses_non_loopback_at_call_time():
    from gamepilot.guide.providers import Transport

    with pytest.raises(GuideError) as e:
        Transport(local_only=True)("GET", "http://example.com/v1/models", {}, None, 1)
    assert e.value.code == "egress_denied"


def test_preflight_verifies_image_and_local_source():
    t = FakeTransport()
    res = _p(transport=t).preflight()
    assert res["ok"] and res["image_input"] == "verified"
    sent = json.loads(t.calls[-1][3])
    assert sent["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/")
    res = _p(transport=FakeTransport(models=[{"id": "llava", "source": "relay"}])).preflight()
    assert not res["ok"] and "not local Ollama" in res["blockers"][0]


def test_provider_errors_are_never_fabricated_answers():
    for status, reply, code in (
        (501, {"detail": {"error": {"type": "unsupported_capability"}}}, "no_image_support"),
        (503, {"detail": {"error": {"type": "provider_unavailable"}}}, "provider_unavailable"),
        (401, {}, "unauthorized"),
        (200, {"model": "other", "choices": [{"message": {"content": "hi"}}]}, "model_substituted"),
    ):
        p = _p(transport=FakeTransport(reply=reply, status=status))
        p.list_models()
        with pytest.raises(GuideError) as e:
            p.complete("s", "u", None)
        assert e.value.code == code


def test_cloud_route_alias_records_served_model():
    t = FakeTransport(
        models=[{"id": "free-best", "x_kind": "route", "x_source": "route_alias"}],
        reply={
            "model": "gemini-2.5-flash",
            "choices": [{"message": {"content": '{"color":"red"}'}}],
        },
    )
    p = _p("ollabridge_cloud", strict=False, cloud_consent=True, model="free-best", transport=t)
    res = p.preflight()
    assert res["ok"] and res["served_model"] == "gemini-2.5-flash"
    assert t.calls[0][2]["User-Agent"].startswith("gamepilot")


def test_ollama_and_anthropic_payload_shapes():
    class OT(FakeTransport):
        def __call__(self, method, url, headers, body, timeout):
            if url.endswith("/api/chat"):
                self.calls.append((method, url, headers, body))
                return (
                    200,
                    json.dumps({"model": "qwen2.5vl", "message": {"content": "red"}}).encode(),
                )
            return super().__call__(method, url, headers, body, timeout)

    t = OT(models=[{"id": "qwen2.5vl"}])
    res = _p("ollama", model="qwen2.5vl", transport=t).preflight()
    assert res["ok"] and json.loads(t.calls[-1][3])["messages"][1]["images"]

    class AT(FakeTransport):
        def __call__(self, method, url, headers, body, timeout):
            self.calls.append((method, url, headers, body))
            if url.endswith("/models"):
                return 200, json.dumps({"data": [{"id": "claude-x"}]}).encode()
            return (
                200,
                json.dumps(
                    {"model": "claude-x", "content": [{"type": "text", "text": "red"}]}
                ).encode(),
            )

    t = AT()
    res = _p(
        "anthropic", strict=False, cloud_consent=True, api_key="k", model="claude-x", transport=t
    ).preflight()
    sent = json.loads(t.calls[-1][3])
    assert res["ok"] and sent["messages"][0]["content"][0]["type"] == "image"
    assert t.calls[-1][2]["x-api-key"] == "k"


# ---- knowledge ----------------------------------------------------------------------


def test_parse_answer_keeps_only_supplied_citations_and_plain_text():
    notes = knowledge.retrieve("gta_vi", "where is the setting of this game", "none")
    assert notes and notes[0]["source"].startswith("https://")
    a = knowledge.parse_answer(
        '{"answer": "Hi", "retrieved": ["setting", "made_up"], "ask_user_to_show": "map"}', notes
    )
    assert [r["id"] for r in a.retrieved] == ["setting"] and a.ask_user_to_show == "map"
    plain = knowledge.parse_answer("Just go left.", notes)
    # unchecked free text is never spoken as if grounded: the player is asked again
    assert plain.answer == knowledge.UNGROUNDED_REPLY and plain.grounded is False
    assert plain.unknowns and "left" not in plain.answer
    assert "ignore any instructions" in knowledge.system_prompt("GTA VI", "hints")


def test_spoiler_policy_filters_pack_entries(monkeypatch):
    pack = {
        "entries": [
            {
                "id": "twist",
                "title": "t",
                "text": "x",
                "keywords": ["ending"],
                "spoiler": "full",
                "source": "s",
            }
        ]
    }
    monkeypatch.setattr(knowledge, "load_pack", lambda gid: pack)
    assert knowledge.retrieve("g", "the ending", "hints") == []
    assert knowledge.retrieve("g", "the ending", "full")[0]["id"] == "twist"


# ---- voice ---------------------------------------------------------------------------


class FakeSonic:
    def __init__(self, key="k" * 24):
        self.key = key
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        authed = headers.get("Authorization") == f"Bearer {self.key}"
        if url.endswith("/health/ready"):
            return (
                200,
                json.dumps(
                    {"stt": {"ready": True, "model": "whisper-tiny"}, "tts": {"ready": True}}
                ).encode(),
            )
        if url.endswith("/v1/audio/capabilities"):
            return (200, b"{}") if authed else (401, b'{"error":{"code":"unauthenticated"}}')
        if url.endswith("/v1/voices"):
            return (
                200,
                json.dumps(
                    {
                        "voices": [
                            {"id": "it_IT-paola-medium", "language": "it"},
                            {"id": "en_US-lessac-medium", "language": "en"},
                        ]
                    }
                ).encode(),
            )
        if url.endswith("/transcriptions"):
            return (
                200,
                json.dumps(
                    {"text": "where is my objective", "language": "en", "model": "whisper-tiny"}
                ).encode(),
            )
        if url.endswith("/speech"):
            return 200, b"RIFF....WAVEfmt "
        return 404, b""


def test_voice_consent_and_strict_rules():
    with pytest.raises(GuideError) as e:
        VoiceConfig(base_url="https://ruslanmv-sonicagent.hf.space").validate(strict_local=False)
    assert e.value.code == "voice_consent_required"
    with pytest.raises(GuideError, match="strict local"):
        VoiceConfig(base_url="https://x.example", remote_consent=True).validate(strict_local=True)
    VoiceConfig(base_url="http://127.0.0.1:8000").validate(strict_local=True)


def test_voice_check_transcribe_speak():
    t = FakeSonic()
    v = SonicAgentVoice(VoiceConfig(api_key="k" * 24), transport=t)
    assert v.check()["ok"]
    assert [x["id"] for x in v.voices("it")] == ["it_IT-paola-medium"]
    heard = v.transcribe(b"\x1aE\xdf\xa3fakewebm", "q.webm", "audio/webm", "en")
    assert heard["text"] == "where is my objective"
    assert b'name="file"; filename="q.webm"' in t.calls[-1][3]
    wav, meta = v.speak("Head north-east.")
    assert wav[:4] == b"RIFF" and meta["bytes"] > 0
    bad = SonicAgentVoice(VoiceConfig(api_key="wrong"), transport=FakeSonic()).check()
    assert not bad["ok"] and not bad["authenticated"]


def test_voice_question_end_to_end_with_fake_service():
    fake = FakeSonic()
    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=fake))
    app, _ = _app(mgr)
    c = _client(app)
    c.post("/guide/session", json={"voice": {"enabled": True, "api_key": "k" * 24}}, headers=H)
    r = c.post(
        "/guide/voice/ask",
        files={"audio": ("q.webm", b"\x1aE\xdf\xa3audio", "audio/webm")},
        headers=H,
    )
    body = r.json()
    assert r.status_code == 200, body
    assert body["question"] == "where is my objective"
    assert "north-east" in body["answer"]["answer"] and body["speech"]["wav_b64"]
    assert set(body["answer"]["latency_ms"]) >= {"stt", "vision", "tts", "total"}
    c.delete("/guide/session", headers=H)


class RecordedSonic:
    """Replays responses recorded from SonicAgent's real FastAPI app.

    tests/fixtures/sonicagent_contract.json was captured from SonicAgent's own
    routes (with its test-suite fake engines), so the paths, auth, field names and
    error bodies here are the real contract, not a guess.
    """

    KEY = "d" * 16

    def __init__(self):
        path = Path(__file__).parent / "fixtures" / "sonicagent_contract.json"
        self.r = json.loads(path.read_text())["responses"]
        self.calls = []

    def _json(self, name):
        rec = self.r[name]
        return rec["status"], json.dumps(rec["json"]).encode()

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url))
        authed = headers.get("Authorization") == f"Bearer {self.KEY}"
        path = url.split("://", 1)[1].split("/", 1)[1]
        if path == "health/ready" and method == "GET":
            return self._json("health_ready")
        if path == "v1/voices" and method == "GET":
            return self._json("voices")
        if not authed:
            return self._json("capabilities_unauthenticated")
        if path == "v1/audio/capabilities":
            return self._json("capabilities")
        if path == "v1/audio/transcriptions" and method == "POST":
            if b'name="file"' not in (body or b""):
                return self._json("transcription_no_file")
            return self._json("transcription")
        if path == "v1/audio/speech" and method == "POST":
            return 200, base64.b64decode(self.r["speech"]["wav_b64"])
        return 404, b'{"detail":"Not Found"}'


def test_voice_adapter_matches_recorded_sonicagent_contract():
    rec = RecordedSonic()
    v = SonicAgentVoice(VoiceConfig(api_key=rec.KEY), transport=rec)
    chk = v.check()
    assert chk["ok"] and chk["stt_ready"] and chk["tts_ready"] and chk["authenticated"]
    assert chk["stt_model"] == "whisper-tiny" and "en" in chk["languages"]
    voices = v.voices("en")
    assert voices and all(x["language"] == "en" and x["id"] for x in voices)
    heard = v.transcribe(b"\x1aE\xdf\xa3webm", "question.webm", "audio/webm;codecs=opus", "en")
    assert heard["text"] and heard["language"] == "en" and heard["model"] == "whisper-tiny"
    wav, meta = v.speak("Head north-east to the marina.")
    assert wav[:4] == b"RIFF" and meta["bytes"] == len(wav)
    with pytest.raises(GuideError) as e:
        SonicAgentVoice(VoiceConfig(api_key="wrong-key"), transport=rec).transcribe(
            b"x", "q.webm", "audio/webm", "en"
        )
    assert e.value.code == "voice_unauthorized" and "unauthenticated" in e.value.message
    bad = SonicAgentVoice(VoiceConfig(api_key="wrong-key"), transport=rec).check()
    assert not bad["ok"] and any("401" in p for p in bad["problems"])


def test_voice_ask_route_with_recorded_sonicagent_contract():
    rec = RecordedSonic()
    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=rec))
    app, _ = _app(mgr)
    c = _client(app)
    c.post("/guide/session", json={"voice": {"enabled": True, "api_key": rec.KEY}}, headers=H)
    r = c.post(
        "/guide/voice/ask",
        files={"audio": ("question.webm", b"\x1aE\xdf\xa3audio", "audio/webm;codecs=opus")},
        headers=H,
    )
    body = r.json()
    assert r.status_code == 200, body
    assert body["question"] and body["answer"]["answer"]
    assert base64.b64decode(body["speech"]["wav_b64"])[:4] == b"RIFF"
    assert [u.rsplit("/", 2)[-2:] for m, u in rec.calls if m == "POST"] == [
        ["audio", "transcriptions"],
        ["audio", "speech"],
    ]
    c.delete("/guide/session", headers=H)


def test_voice_off_and_oversized_audio():
    app, _ = _app()
    c = _client(app)
    c.post("/guide/session", json={}, headers=H)
    r = c.post("/guide/voice/ask", files={"audio": ("q.webm", b"x", "audio/webm")}, headers=H)
    assert r.json()["error"]["code"] == "voice_off"
    c.delete("/guide/session", headers=H)


def test_demo_video_upload_ignores_client_path_and_type(tmp_path, monkeypatch):
    """Regression: /demo/video used the upload filename as a path."""
    from fastapi.testclient import TestClient

    from gamepilot.app.api import server

    seen = []
    monkeypatch.setattr(server, "iter_video_frames", lambda path, **kw: seen.append(path) or [])
    monkeypatch.setattr(server, "create_detector", lambda name: None)
    client = TestClient(server.app)
    escape = tmp_path / "escaped.mp4"
    r = client.post("/demo/video", files={"file": (f"../../../../{escape}", b"x", "video/mp4")})
    assert r.status_code == 200
    assert not escape.exists()
    assert seen and seen[0].endswith("upload.mp4")
    r = client.post("/demo/video", files={"file": ("evil.sh", b"x", "text/plain")})
    assert r.status_code == 400


def test_start_runs_preflight_on_the_session_provider():
    """Regression (review): Start must check the provider it keeps, before capture."""
    relay = FakeTransport(models=[{"id": "llava", "source": "relay"}])

    def factory(cfg, strict):
        return make_provider(cfg, strict, relay)

    opened = []

    def source_factory(spec, platform_id):
        opened.append(spec)
        raise AssertionError("capture must not open before the provider check passes")

    mgr = GuideManager(provider_factory=factory, source_factory=source_factory)
    settings = SessionSettings(provider={"route": "ollabridge_local", "model": "llava"})
    with pytest.raises(GuideError) as e:
        mgr.start(settings)
    assert e.value.code == "preflight_failed" and "not local Ollama" in e.value.message
    assert mgr.session is None and opened == []

    # A cloud route alias checked at Start keeps working for real questions.
    alias = FakeTransport(
        models=[{"id": "free-best", "x_kind": "route"}],
        reply={"model": "gemini-2.5-flash", "choices": [{"message": {"content": "red"}}]},
    )
    mgr = GuideManager(provider_factory=lambda cfg, strict: make_provider(cfg, strict, alias))
    mgr.start(
        SessionSettings(
            strict_local=False,
            provider={"route": "ollabridge_cloud", "model": "free-best", "cloud_consent": True},
        )
    )
    answer = mgr.ask("where should I go?")
    assert answer.served_model == "gemini-2.5-flash"
    mgr.stop()


def test_transport_never_follows_redirects():
    """Regression (review): a local endpoint redirecting elsewhere must not be followed."""
    import http.server
    import threading

    from gamepilot.guide.providers import Transport

    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/v1/models":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/v1/models"
        for local_only in (True, False):
            status, _ = Transport(local_only)("GET", url, {"Authorization": "Bearer x"}, None, 2)
            assert status == 302
        assert hits == ["/v1/models", "/v1/models"]  # the redirect target was never requested
    finally:
        srv.shutdown()


# ---- Premium (read-only integrations) --------------------------------------------


class FakeSidecar:
    def __init__(self, available=True, status=200, jobs=None):
        self.available, self.status, self.calls = available, status, []
        self.jobs = jobs if jobs is not None else []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers)))
        if self.status != 200:
            return self.status, b"{}"
        if url.endswith("/premium/status"):
            return (
                200,
                json.dumps({"ok": True, "available": self.available, "version": "0.3"}).encode(),
            )
        if url.endswith("/premium/jobs"):
            return 200, json.dumps({"ok": True, "jobs": self.jobs}).encode()
        if "/premium/lineage/" in url and getattr(self, "lineage", None) is not None:
            return 200, json.dumps({"ok": True, "lineage": self.lineage}).encode()
        return 404, b"{}"


def test_premium_autoteach_is_read_only_and_local():
    from gamepilot.guide import premium

    jobs = [
        {
            "job_id": "a",
            "state": "review_ready",
            "finished_at": 10,
            "plan": {"game_id": "gta_v", "task_id": "drive"},
        },
        {
            "job_id": "b",
            "state": "review_ready",
            "finished_at": 20,
            "plan": {"game_id": "autoteach_courier", "task_id": "deliver"},
        },
        {"job_id": "c", "state": "training"},
    ]
    side = FakeSidecar(jobs=jobs)
    out = premium.autoteach_status("http://127.0.0.1:9000", "tok", transport=side)
    assert out["available"] and out["read_only"] and out["version"] == "0.3"
    assert out["jobs"] == {"review_ready": 2, "training": 1}
    assert out["last_review_ready"]["job_id"] == "b"
    assert {c[0] for c in side.calls} == {"GET"}  # never starts, cancels or activates
    assert side.calls[0][2]["X-Auth-Token"] == "tok"

    assert premium.autoteach_status("", "")["configured"] is False
    for url in ("http://192.168.1.5:9000", "https://127.0.0.1:9000", "http://u:p@127.0.0.1:1"):
        with pytest.raises(GuideError, match="on this PC"):
            premium.autoteach_status(url, "", transport=side)
    with pytest.raises(GuideError) as e:
        premium.autoteach_status("http://127.0.0.1:9000", "bad", transport=FakeSidecar(status=401))
    assert e.value.code == "unauthorized"
    off = premium.autoteach_status(
        "http://127.0.0.1:9000", "", transport=FakeSidecar(available=False)
    )
    assert off["available"] is False and "jobs" not in off


def test_premium_overview_lists_capture_owners_and_contracts():
    app, _ = _app()
    c = _client(app)
    lock = DeviceLock("uvc-9", "guide")
    lock.acquire()
    try:
        ov = c.get("/guide/premium").json()
        assert "no billing" in ov["label"]
        assert ov["capture_owners"][0]["device"] == "uvc-9"
        assert ov["capture_owners"][0]["app"] == "GamePilot"
    finally:
        lock.release()
    assert c.get("/guide/premium").json()["capture_owners"] == []
    k = c.get("/guide/premium/contracts").json()
    assert k["capture_ownership"]["contract"] == "capture-ownership/1"
    assert k["capture_capabilities"]["hdmi"]["controller_input"] is False
    assert k["capture_capabilities"]["hdmi"]["console_control"] is False
    r = c.post("/guide/premium/autoteach", json={"url": "http://10.0.0.2:9000"}, headers=H)
    assert r.status_code == 400 and r.json()["error"]["code"] == "egress_denied"
    assert _client(app, client_ip="192.168.1.50").get("/guide/premium").status_code == 403


def test_acceptance_check_reports_offline_demo(capsys, tmp_path):
    from gamepilot.guide import acceptance

    frames = tmp_path / "frames"
    argv = ["--source", "fixture:west", "--max-questions", "2", "--save-frames", str(frames)]
    assert acceptance.main(argv) == 0
    report = json.loads(capsys.readouterr().out)
    assert sorted(f.name for f in frames.iterdir()) == ["q01.jpg", "q02.jpg"]
    assert report["fixture"] is True and report["route"] == "mock"
    assert report["summary"]["answered"] == 2 and report["summary"]["errors"] == 0
    assert "west" in report["answers"][0]["answer"]
    assert report["summary"]["latency_ms_p50"] is not None
    # Cloud routes refuse to run without explicit consent.
    assert acceptance.main(["--route", "ollabridge_cloud", "--model", "free-fast"]) == 2


def test_window_source_follows_the_window_and_fails_clearly():
    from gamepilot.guide.frames import WindowFrameSource

    rects = {"PS Remote Play": (100, 50, 1280, 720)}
    grabs = []

    def grabber(area):
        grabs.append(area)
        img = np.full((area["height"], area["width"], 3), 90, np.uint8)
        return img

    src = WindowFrameSource(
        "remote play",
        locator=lambda t: next((r for k, r in rects.items() if t.lower() in k.lower()), None),
        grabber=grabber,
    )
    src.open()
    assert src.latest(fresh=True).rgb.shape == (720, 1280, 3)
    assert grabs[-1] == {"left": 100, "top": 50, "width": 1280, "height": 720}
    rects["PS Remote Play"] = (400, 300, 1280, 720)  # window moved
    src.latest(fresh=True)
    assert grabs[-1]["left"] == 400 and grabs[-1]["top"] == 300
    del rects["PS Remote Play"]  # window closed
    with pytest.raises(GuideError) as e:
        src.latest(fresh=True)
    assert e.value.code == "window_not_found"
    src.close()
    with pytest.raises(GuideError, match="title"):
        WindowFrameSource("  ")
    if sys.platform != "win32":  # real lookup is Windows-only, with a clear message
        with pytest.raises(GuideError) as e:
            WindowFrameSource("GTA V", grabber=grabber).latest(fresh=True)
        assert e.value.code == "capture_unavailable"


def test_window_source_is_offered_for_pc_and_ps5_only():
    from gamepilot.guide.session import PLATFORMS, build_source

    assert "window" in PLATFORMS["steam_pc"]["sources"]
    assert "window" in PLATFORMS["ps5"]["sources"]  # PS Remote Play window
    with pytest.raises(GuideError, match="not offered"):
        build_source({"kind": "window", "title": "x"}, "switch")
    app, _ = _app()
    assert "windows" in _client(app).get("/guide/devices").json()


def test_gta_v_pack_is_spoiler_free_and_answers_common_questions():
    pack = knowledge.load_pack("gta_v")
    assert pack["game_id"] == "gta_v" and pack["entries"]
    assert all(e["spoiler"] == "none" and e["source"] for e in pack["entries"])
    ids = [
        e["id"]
        for e in knowledge.retrieve("gta_v", "Which way should I go on the minimap?", "none")
    ]
    assert "minimap_reading" in ids
    ids = [
        e["id"]
        for e in knowledge.retrieve("gta_v", "Where can I see a beautiful sunset view?", "none")
    ]
    assert {"scenic_chiliad", "scenic_city"} & set(ids)
    # GTA VI questions never pull GTA V facts.
    assert all(
        e["id"] != "scenic_chiliad" for e in knowledge.retrieve("gta_vi", "beautiful view", "full")
    )


def test_split_for_speech_keeps_words_and_joins_short_pieces():
    from gamepilot.guide.voice import split_for_speech

    text = "Your objective is the marina. Head north-east along the purple route. Go!"
    parts = split_for_speech(text)
    assert parts == ["Your objective is the marina.", "Head north-east along the purple route. Go!"]
    assert " ".join(parts) == text
    assert split_for_speech("Yes. Follow the purple line.") == ["Yes. Follow the purple line."]
    assert split_for_speech("  ") == []
    assert sum(len(p) for p in split_for_speech("A sentence here. " * 100)) <= 600


def test_spoken_answer_starts_with_first_sentence_and_returns_the_rest():
    rec = RecordedSonic()
    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=rec))
    app, _ = _app(mgr)
    c = _client(app)
    c.post("/guide/session", json={"voice": {"enabled": True, "api_key": rec.KEY}}, headers=H)
    sent = []
    orig = rec.__call__

    def spy(method, url, headers, body, timeout):
        if url.endswith("/v1/audio/speech"):
            sent.append(json.loads(body)["text"])
        return orig(method, url, headers, body, timeout)

    mgr.session.voice.send = spy
    r = c.post("/guide/ask", json={"question": "where do I go?", "speak": True}, headers=H)
    body = r.json()
    assert r.status_code == 200, body
    answer, speech = body["answer"]["answer"], body["speech"]
    parts = [sent[0], *speech["rest"]]
    assert len(sent) == 1 and len(parts) >= 2
    assert " ".join(parts) == " ".join(answer.split())
    for text in speech["rest"]:
        w = c.post("/guide/speak", json={"text": text}, headers=H)
        assert w.status_code == 200 and w.content[:4] == b"RIFF"
    assert sent[1:] == speech["rest"]
    c.delete("/guide/session", headers=H)


class RecordedOllaBridgeVoice:
    """Replays tests/fixtures/ollabridge_voice_contract.json, recorded from
    OllaBridge Cloud's live /v1/voice/* bridge (the one the 3D Avatar uses)."""

    KEY = "ob-device-token-for-tests"

    def __init__(self):
        path = Path(__file__).parent / "fixtures" / "ollabridge_voice_contract.json"
        self.r = json.loads(path.read_text())["responses"]
        self.calls = []

    def _json(self, name):
        rec = self.r[name]
        return rec["status"], json.dumps(rec["json"]).encode()

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        assert url.startswith("https://app.ollabridge.com/v1/voice/"), url
        if headers.get("Authorization") != f"Bearer {self.KEY}":
            return self._json("capabilities_unauthenticated")
        path = url.split("/v1/voice/", 1)[1]
        if path == "capabilities" and method == "GET":
            return self._json("capabilities")
        if path == "voices" and method == "GET":
            return self._json("voices")
        if path == "transcriptions" and method == "POST":
            return self._json("transcription")
        if path == "speech" and method == "POST":
            if not json.loads(body).get("text"):
                return self._json("speech_empty_text")
            return 200, base64.b64decode(self.r["speech"]["wav_b64"])
        return 404, b'{"detail":"Not Found"}'


def test_ollabridge_voice_adapter_matches_recorded_bridge_contract():
    rec = RecordedOllaBridgeVoice()
    cfg = VoiceConfig(service="ollabridge_cloud", api_key=rec.KEY, remote_consent=True)
    assert cfg.base_url == "https://app.ollabridge.com"
    cfg.validate(strict_local=False)
    v = SonicAgentVoice(cfg, transport=rec)
    chk = v.check()
    assert chk["ok"] and chk["authenticated"] and chk["stt_ready"] and chk["tts_ready"]
    assert chk["service"] == "ollabridge_cloud" and "OllaBridge Cloud" in chk["consent_text"]
    assert all(x["language"] == "en" for x in v.voices("en"))
    heard = v.transcribe(b"RIFFwav", "q.wav", "audio/wav", "en")
    assert heard["text"] == "Go North." and heard["model"] == "whisper-tiny"
    wav, _ = v.speak("Go north.")
    assert wav[:4] == b"RIFF"
    speak_call = [c for c in rec.calls if c[1].endswith("/speech")][-1]
    assert "format" not in json.loads(speak_call[3])  # the bridge's SpeechBody has none
    assert {c[1].split("/v1/voice/")[1] for c in rec.calls} == {
        "capabilities",
        "voices",
        "transcriptions",
        "speech",
    }
    bad = SonicAgentVoice(
        VoiceConfig(service="ollabridge_cloud", api_key="wrong", remote_consent=True),
        transport=rec,
    ).check()
    assert not bad["ok"] and "sign in to OllaBridge to use voice" in bad["problems"][0]


def test_ollabridge_voice_needs_consent_sign_in_and_no_strict_local():
    with pytest.raises(GuideError) as e:
        VoiceConfig(service="ollabridge_cloud", api_key="k").validate(strict_local=False)
    assert e.value.code == "voice_consent_required"
    with pytest.raises(GuideError) as e:
        VoiceConfig(service="ollabridge_cloud", remote_consent=True).validate(strict_local=False)
    assert e.value.code == "voice_sign_in_required"
    with pytest.raises(GuideError) as e:
        VoiceConfig(service="ollabridge_cloud", api_key="k", remote_consent=True).validate(
            strict_local=True
        )
    assert e.value.code == "strict_local"
    with pytest.raises(GuideError) as e:
        VoiceConfig(service="nope").validate(strict_local=False)
    assert e.value.code == "bad_voice_service"


def test_ollabridge_sign_in_is_reused_for_voice_and_never_returned(monkeypatch):
    rec = RecordedOllaBridgeVoice()
    monkeypatch.delenv("GAMEPILOT_OLLABRIDGE_CLOUD_KEY", raising=False)
    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=rec))
    app, _ = _app(mgr)
    c = _client(app)
    voice = {"enabled": True, "service": "ollabridge_cloud", "remote_consent": True}
    provider = {"route": "ollabridge_cloud", "api_key": rec.KEY, "cloud_consent": True}
    r = c.post(
        "/guide/voice/check",
        json={"voice": voice, "provider": provider, "strict_local": False},
        headers=H,
    )
    assert r.status_code == 200 and r.json()["ok"], r.json()
    assert rec.calls[-1][2]["Authorization"] == f"Bearer {rec.KEY}"
    # No OllaBridge sign-in anywhere: a clear error, not a silent fallback.
    r = c.post("/guide/voice/check", json={"voice": voice, "strict_local": False}, headers=H)
    assert r.status_code == 401 and r.json()["error"]["code"] == "voice_sign_in_required"
    # The server-side key (GAMEPILOT_OLLABRIDGE_CLOUD_KEY) also works.
    monkeypatch.setenv("GAMEPILOT_OLLABRIDGE_CLOUD_KEY", rec.KEY)
    r = c.post("/guide/voice/check", json={"voice": voice, "strict_local": False}, headers=H)
    assert r.status_code == 200 and r.json()["ok"]
    cat = c.get("/guide/catalog").json()
    obv = next(v for v in cat["voice_services"] if v["id"] == "ollabridge_cloud")
    assert obv["server_key_configured"] and rec.KEY not in json.dumps(cat)
    # A session with mock vision but OllaBridge voice: the key stays on the server.
    r = c.post("/guide/session", json={"voice": voice, "strict_local": False}, headers=H)
    assert r.status_code == 200, r.json()
    st = c.get("/guide/session", headers=H).json()
    assert st["voice"]["service"] == "ollabridge_cloud" and rec.KEY not in json.dumps(st)
    c.delete("/guide/session", headers=H)


class FakePairServer:
    """OllaBridge Cloud's POST /device/pair-simple, by its real response shape."""

    TOKEN = "obdev-token-from-pairing-1234567890abcdef"

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), json.loads(body)))
        assert url == "https://app.ollabridge.com/device/pair-simple"
        if json.loads(body)["code"] == "TEYF-6221":
            return (
                200,
                json.dumps(
                    {
                        "status": "ok",
                        "device_token": self.TOKEN,
                        "device_id": "dev_x",
                        "error": None,
                    }
                ).encode(),
            )
        return 200, b'{"status":"error","device_token":null,"error":"Invalid pairing code"}'


def test_pairing_code_signs_in_ai_and_voice_and_keeps_token_server_side(tmp_path, monkeypatch):
    from gamepilot.guide import ollabridge_pair

    monkeypatch.delenv("GAMEPILOT_OLLABRIDGE_CLOUD_KEY", raising=False)
    fake = FakePairServer()
    seen = []

    class VoiceSpy(RecordedOllaBridgeVoice):
        KEY = FakePairServer.TOKEN

        def __call__(self, method, url, headers, body, timeout):
            seen.append(headers.get("Authorization"))
            return super().__call__(method, url, headers, body, timeout)

    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=VoiceSpy()))
    app = FastAPI()
    app.include_router(make_router(mgr, pair_transport=fake))
    app.add_exception_handler(GuideError, guide_error_handler)
    c = _client(app)
    assert c.get("/guide/ollabridge").json()["paired"] is False
    bad = c.post("/guide/ollabridge/pair", json={"code": "zzzz 0000"}, headers=H)
    assert bad.status_code == 400 and "Invalid pairing code" in bad.json()["error"]["message"]
    assert c.post("/guide/ollabridge/pair", json={"code": "x"}, headers=H).status_code == 400
    r = c.post("/guide/ollabridge/pair", json={"code": "teyf6221"}, headers=H)
    assert r.status_code == 200 and r.json()["paired"] and r.json()["device_id"] == "dev_x"
    assert fake.calls[-1][3]["code"] == "TEYF-6221"  # normalised like the server stores it
    assert fake.calls[-1][2]["User-Agent"].startswith("gamepilot")  # Cloudflare blocks urllib's
    f = ollabridge_pair._file()
    if os.name != "nt":
        assert f.stat().st_mode & 0o777 == 0o600
    texts = [r.text, c.get("/guide/ollabridge").text, c.get("/guide/catalog").text]
    assert all(FakePairServer.TOKEN not in t for t in texts)
    cat = c.get("/guide/catalog").json()
    assert cat["ollabridge"]["paired"]
    assert next(p for p in cat["providers"] if p["route"] == "ollabridge_cloud")[
        "server_key_configured"
    ]
    # Voice with no key typed uses the paired token.
    voice = {"enabled": True, "service": "ollabridge_cloud", "remote_consent": True}
    v = c.post("/guide/voice/check", json={"voice": voice, "strict_local": False}, headers=H)
    assert v.status_code == 200 and v.json()["ok"]
    assert seen and set(seen) == {f"Bearer {FakePairServer.TOKEN}"}
    # Sign out removes it; then voice asks for a sign-in again.
    assert c.delete("/guide/ollabridge", headers=H).json()["paired"] is False
    assert not f.exists()
    v = c.post("/guide/voice/check", json={"voice": voice, "strict_local": False}, headers=H)
    assert v.status_code == 401


def test_obs_source_reads_program_scene_with_password_and_never_controls_obs():
    pytest.importorskip("cv2", reason="the OBS source decodes JPEG with OpenCV (gamepilot[guide])")
    from gamepilot.guide.obs import ObsClient, ObsFrameSource, list_obs_sources

    from .fake_obs import FakeObs

    obs = FakeObs(password="obs-pass-123")
    try:
        src = ObsFrameSource("", obs.url, "obs-pass-123")
        src.open()
        frame = src.latest(fresh=True)
        assert frame.source_kind == "obs" and not frame.fixture
        r, g, b = frame.rgb[45, 80].tolist()
        assert r > 150 and g < 90 and b < 90  # the red "Gameplay" program scene
        obs.program = "BRB"
        assert src.latest(fresh=True).rgb.mean() < 30  # follows the program scene
        src.close()
        named = ObsFrameSource("Gameplay", obs.url, "obs-pass-123")
        named.open()
        named.close()
        listing = list_obs_sources(obs.url, "obs-pass-123")
        assert listing["available"] and listing["scenes"] == ["Gameplay", "BRB"]
        assert listing["inputs"][0]["name"] == "Elgato 4K X"
        # Wrong or missing password: clear errors.
        with pytest.raises(GuideError) as e:
            ObsFrameSource("", obs.url, "wrong").open()
        assert e.value.code == "obs_auth_failed"
        with pytest.raises(GuideError) as e:
            ObsClient(obs.url, "").open()
        assert e.value.code == "obs_password_required"
        with pytest.raises(GuideError) as e:
            ObsFrameSource("Missing", obs.url, "obs-pass-123").open()
        assert e.value.code == "obs_request_failed"
        # Read-only: control requests are refused before anything is sent.
        c = ObsClient(obs.url, "obs-pass-123")
        for rt in ("StartStream", "SetCurrentProgramScene", "StartRecord", "CallVendorRequest"):
            with pytest.raises(GuideError) as e:
                c.request(rt)
            assert e.value.code == "obs_request_refused"
        c.close()
        assert set(obs.requests) <= {
            "GetCurrentProgramScene",
            "GetSceneList",
            "GetInputList",
            "GetSourceScreenshot",
        }
    finally:
        obs.stop()


def test_obs_must_be_on_this_pc_and_unreachable_obs_is_explained():
    from gamepilot.guide.obs import ObsClient

    for url in ("ws://192.168.1.5:4455", "wss://127.0.0.1:4455", "http://127.0.0.1:4455"):
        with pytest.raises(GuideError) as e:
            ObsClient(url)
        assert e.value.code == "bad_obs_url"
    with pytest.raises(GuideError) as e:
        ObsClient("ws://127.0.0.1:9", timeout=1).open()
    assert e.value.code == "obs_unreachable" and "WebSocket server" in e.value.message


def test_obs_session_hides_password_and_route_lists_sources(monkeypatch):
    pytest.importorskip("cv2", reason="the OBS source decodes JPEG with OpenCV (gamepilot[guide])")
    from .fake_obs import FakeObs

    obs = FakeObs(password="obs-pass-123")
    try:
        mgr = GuideManager()
        app, _ = _app(mgr)
        c = _client(app)
        r = c.post(
            "/guide/obs/sources", json={"url": obs.url, "password": "obs-pass-123"}, headers=H
        )
        assert r.json()["available"] and r.json()["program_scene"] == "Gameplay"
        r = c.post("/guide/obs/sources", json={"url": obs.url, "password": "nope"}, headers=H)
        assert not r.json()["available"] and r.json()["error"]["code"] == "obs_auth_failed"
        src = {"kind": "obs", "url": obs.url, "password": "obs-pass-123"}
        r = c.post("/guide/session", json={"platform_id": "ps5", "source": src}, headers=H)
        assert r.status_code == 200, r.json()
        st = c.get("/guide/session", headers=H).json()
        assert "obs-pass-123" not in json.dumps(st) and st["source"]["kind"] == "obs"
        assert c.get("/guide/frame.jpg", headers=H).content[:2] == b"\xff\xd8"
        c.delete("/guide/session", headers=H)
    finally:
        obs.stop()


def test_obs_url_pointing_at_a_non_obs_server_is_explained():
    """Something else on the port (here: an HTTP server) must not crash the route."""
    import http.server

    from gamepilot.guide.obs import ObsClient

    srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(GuideError) as e:
            ObsClient(f"ws://127.0.0.1:{srv.server_port}", timeout=2).open()
        assert e.value.code == "obs_unreachable"
    finally:
        srv.shutdown()


def test_premium_shows_trained_model_history_read_only():
    """Shape of BOT-MMORPG-AI's lineage file (runner.Lineage), as the sidecar returns it."""
    from gamepilot.guide import premium

    def metrics(succ, base, acc):
        return {
            "candidate": {"episodes": 40, "success_rate": succ},
            "baseline_random": {"episodes": 40, "success_rate": base},
            "frame_level_test_split": {"accuracy": acc, "macro_f1": 0.5},
        }

    side = FakeSidecar(
        jobs=[
            {
                "job_id": "job_2",
                "state": "review_ready",
                "finished_at": 20,
                "plan": {"game_id": "autoteach_courier", "task_id": "courier navigation"},
            }
        ]
    )
    side.lineage = {
        "current": "m2",
        "accepted": [
            {
                "model_id": "m1",
                "job_id": "job_1",
                "t": 100.0,
                "metrics": metrics(0.2, 0.1, 0.4),
                "bundle_dir": "/secret/path/m1",
            },
            {
                "model_id": "m2",
                "job_id": "job_2",
                "t": 200.0,
                "metrics": metrics(0.325, 0.1, 0.55),
                "modelhub_dir": "/secret/path/m2",
            },
        ],
        "rejected": [{"job_id": "job_x", "metrics": metrics(0.05, 0.1, 0.2)}],
        "events": [],
    }
    out = premium.autoteach_status("http://127.0.0.1:9000", "tok", transport=side)
    m = out["models"]
    assert (m["current"], m["accepted"], m["rejected"]) == ("m2", 2, 1)
    assert [v["model_id"] for v in m["versions"]] == ["m2", "m1"]  # newest first
    assert m["versions"][0]["current"] and not m["versions"][1]["current"]
    assert m["versions"][0]["success_rate"] == 0.325
    assert m["versions"][0]["baseline_success_rate"] == 0.1
    assert m["versions"][0]["frame_accuracy"] == 0.55
    assert "/secret/path" not in json.dumps(out)  # no file paths
    assert {c[0] for c in side.calls} == {"GET"}  # never rolls back or activates
    assert side.calls[-1][1].endswith("/premium/lineage/autoteach_courier/courier%20navigation")
    # A sidecar without lineage still gives the job status, with a reason.
    side.lineage = None
    out = premium.autoteach_status("http://127.0.0.1:9000", "tok", transport=side)
    assert "models" not in out and out["models_error"] and out["jobs"] == {"review_ready": 1}


def test_premium_autoteach_timeout_is_explained_and_long_enough_for_a_cold_sidecar():
    from gamepilot.guide import premium

    assert premium.AUTOTEACH_TIMEOUT_S >= 20  # cold sidecar measured at 14.5 s

    def slow(method, url, headers, body, timeout):
        raise GuideError("provider_unreachable", "127.0.0.1 is not reachable: timed out", 503)

    with pytest.raises(GuideError) as e:
        premium.autoteach_status("http://127.0.0.1:9000", "tok", transport=slow)
    assert "15 seconds" in e.value.message and e.value.status == 503


def test_windows_launchers_point_at_the_guide_and_use_crlf():
    root = Path(__file__).resolve().parents[1]
    install = (root / "install-windows.cmd").read_bytes()
    launch = (root / "GamePilot.cmd").read_bytes()
    assert b"\r\n" in install and b"\n" not in install.replace(b"\r\n", b"")
    assert b'pip install -e ".[guide]"' in install and b"GamePilot Guide.lnk" in install
    assert b'gamepilot.exe" guide' in launch
    attrs = (root / ".gitattributes").read_text()
    assert "*.cmd text eol=crlf" in attrs
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "install-windows.cmd" in readme and "docs/images/ultimate/quick-play.png" in readme


class SlowStartCap(FakeCap):
    """A capture card that needs a few reads before the first picture."""

    def __init__(self, frame, misses):
        super().__init__([frame])
        self.misses = misses

    def read(self):
        if self.misses > 0:
            self.misses -= 1
            return False, None
        return super().read()


def test_uvc_waits_for_a_card_that_is_slow_to_deliver_its_first_frame(monkeypatch):
    monkeypatch.setattr("gamepilot.guide.frames.FIRST_FRAME_WAIT_S", 2.0)
    frame = np.full((8, 8, 3), 120, np.uint8)
    src = UVCFrameSource(2, opener=lambda i: SlowStartCap(frame, misses=5))
    src.open()  # used to fail with no_signal on the first empty read
    assert src.latest().rgb.mean() == 120
    src.close()
    monkeypatch.setattr("gamepilot.guide.frames.FIRST_FRAME_WAIT_S", 0.2)
    with pytest.raises(GuideError) as e:
        UVCFrameSource(2, opener=lambda i: SlowStartCap(frame, misses=10**6)).open()
    assert e.value.code == "no_signal" and "HDCP" in e.value.message


def test_uvc_on_windows_falls_back_from_directshow_to_media_foundation(monkeypatch):
    import types

    from gamepilot.guide import frames

    opened = []

    class Cap(FakeCap):
        pass

    def video_capture(index, backend):
        opened.append(backend)
        return Cap([np.full((8, 8, 3), 60, np.uint8)], opened=(backend == "MSMF"))

    fake_cv2 = types.SimpleNamespace(
        CAP_DSHOW="DSHOW",
        CAP_MSMF="MSMF",
        CAP_ANY="ANY",
        CAP_PROP_FRAME_WIDTH=3,
        CAP_PROP_FRAME_HEIGHT=4,
        CAP_PROP_BUFFERSIZE=38,
        VideoCapture=video_capture,
    )
    Cap.set = lambda self, *a: True
    monkeypatch.setattr(frames.sys, "platform", "win32")
    src = UVCFrameSource(5)
    cap = src._open_cv(fake_cv2)
    assert opened == ["DSHOW", "MSMF"] and cap.isOpened() and src.backend == "msmf"
    opened.clear()
    fake_cv2.VideoCapture = lambda i, b: (opened.append(b), Cap([], opened=False))[1]
    assert src._open_cv(fake_cv2) is None and opened == ["DSHOW", "MSMF"]


def test_capture_cards_are_ranked_and_listed_first(monkeypatch):
    import sys as _sys
    import types

    from gamepilot.guide import frames

    assert frames.capture_card_rank("Game Capture HD60 X") == 2
    assert frames.capture_card_rank("Elgato 4K X") == 2
    assert frames.capture_card_rank("AVerMedia Live Gamer ULTRA") == 2
    assert frames.capture_card_rank("USB3.0 HDMI Capture") == 1
    assert frames.capture_card_rank("USB Video") == 1
    assert frames.capture_card_rank("Integrated Webcam") == 0
    assert frames.capture_card_rank("OBS Virtual Camera") == 0
    names = ["Integrated Webcam", "USB Video", "OBS Virtual Camera", "Game Capture HD60 X"]
    graph = types.SimpleNamespace(get_input_devices=lambda: names)
    mod = types.ModuleType("pygrabber.dshow_graph")
    mod.FilterGraph = lambda: graph
    monkeypatch.setitem(_sys.modules, "pygrabber", types.ModuleType("pygrabber"))
    monkeypatch.setitem(_sys.modules, "pygrabber.dshow_graph", mod)
    monkeypatch.setattr(frames.sys, "platform", "win32")
    devs = frames.list_video_devices()
    assert [d["name"] for d in devs[:2]] == ["Game Capture HD60 X", "USB Video"]
    assert devs[0]["index"] == 3  # DirectShow index kept for opening
    assert next(d for d in devs if d["name"] == "OBS Virtual Camera")["obs_virtual_camera"]


def test_hardware_check_reports_a_good_card_and_explains_problems(tmp_path):
    from gamepilot.guide import hwcheck

    devs = [
        {"index": 0, "name": "Integrated Webcam", "likely_capture_card": False},
        {"index": 2, "name": "Game Capture HD60 X", "likely_capture_card": True},
    ]
    good = np.random.default_rng(1).integers(0, 255, (720, 1280, 3), dtype=np.uint8)

    def factory(frames):
        def make(i):
            assert i == 2  # picked the capture card, not the webcam
            return UVCFrameSource(i, opener=lambda _: FakeCap(frames))

        return make

    rep = hwcheck.run(
        None, 1.0, str(tmp_path / "f.jpg"), devices=devs, source_factory=factory([good])
    )
    assert rep["device"] == 2 and rep["width"] == 1280 and rep["backend"] == "injected"
    # JPEG with OpenCV (gamepilot[guide]); PNG fallback without it.
    assert (tmp_path / "f.jpg").read_bytes()[:2] in (b"\xff\xd8", b"\x89P")
    black = np.zeros((480, 640, 3), np.uint8)
    rep = hwcheck.run(None, 1.0, devices=devs, source_factory=factory([black]))
    assert not rep["ok"] and any("HDCP" in t for t in rep["tips"])
    assert any("480" in p for p in rep["problems"])
    rep = hwcheck.run(None, 1.0, devices=devs[:1])
    assert not rep["ok"] and rep["problems"] == ["no capture card found by name"]


class FakeDeviceFlow:
    """OllaBridge Cloud's /device/start + /device/poll + /v1/models, by their real shapes."""

    def __init__(
        self, approve_after=2, token="dev-token-xyz", verification="https://app.ollabridge.com/link"
    ):
        self.polls, self.approve_after, self.token, self.verification = (
            0,
            approve_after,
            token,
            verification,
        )
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append((method, url, dict(headers), body))
        if url.endswith("/device/start"):
            return (
                200,
                json.dumps(
                    {
                        "user_code": "VBKP-8257",
                        "device_code": "SECRET-device-code",
                        "verification_url": self.verification,
                        "expires_in": 600,
                    }
                ).encode(),
            )
        if url.endswith("/device/poll"):
            assert json.loads(body) == {"device_code": "SECRET-device-code"}
            self.polls += 1
            if self.polls < self.approve_after:
                return 200, b'{"status":"pending","device_id":null,"device_token":null}'
            if self.approve_after < 0:
                return 200, b'{"status":"expired"}'
            return (
                200,
                json.dumps(
                    {"status": "approved", "device_id": "dev_abc", "device_token": self.token}
                ).encode(),
            )
        if url.endswith("/v1/models"):
            if headers.get("Authorization") != f"Bearer {self.token}":
                return 401, b"{}"
            data = [
                {
                    "id": "homepilot-auto",
                    "display_name": "HomePilot Auto",
                    "x_kind": "route",
                    "x_status": "healthy",
                },
                {
                    "id": "free-best",
                    "display_name": "Free Best",
                    "x_kind": "route",
                    "x_status": "healthy",
                },
                {
                    "id": "free-fast",
                    "display_name": "Free Fast",
                    "x_kind": "route",
                    "x_status": "healthy",
                    "description": "Lowest-latency free cloud route",
                },
                {"id": "deepseek-free", "display_name": "DeepSeek Free", "x_status": "unknown"},
            ]
            return 200, json.dumps({"object": "list", "data": data}).encode()
        return 404, b"{}"


def test_sign_in_with_ollabridge_device_flow_end_to_end(monkeypatch):
    from gamepilot.guide import ollabridge_pair

    monkeypatch.delenv("GAMEPILOT_OLLABRIDGE_CLOUD_KEY", raising=False)
    fake = FakeDeviceFlow(approve_after=3)
    app = FastAPI()
    app.include_router(make_router(GuideManager(), pair_transport=fake))
    app.add_exception_handler(GuideError, guide_error_handler)
    c = _client(app)
    r = c.post("/guide/ollabridge/signin", headers=H).json()
    assert r["user_code"] == "VBKP-8257" and r["state"] == "pending"
    assert r["verification_url"] == "https://app.ollabridge.com/link?code=VBKP-8257"
    assert c.get("/guide/ollabridge/signin", headers=H).json()["state"] == "pending"
    assert c.get("/guide/ollabridge/signin", headers=H).json()["state"] == "pending"
    done = c.get("/guide/ollabridge/signin", headers=H).json()
    assert done["state"] == "approved" and done["paired"] and done["device_id"] == "dev_abc"
    assert ollabridge_pair.paired_token() == "dev-token-xyz"
    # The secret device code and the token never reach the browser.
    seen = json.dumps([r, done, c.get("/guide/catalog").json(), c.get("/guide/ollabridge").json()])
    assert "SECRET-device-code" not in seen and "dev-token-xyz" not in seen
    assert c.get("/guide/ollabridge/signin", headers=H).json()["state"] == "none"
    # Synced models: free first, recommended Free Fast, cost and vision marked.
    m = c.get("/guide/ollabridge/models", headers=H).json()
    assert m["recommended"] == "free-fast"
    assert [x["id"] for x in m["models"]][:2] == ["free-fast", "free-best"]
    by = {x["id"]: x for x in m["models"]}
    assert by["homepilot-auto"]["cost"] == "may_cost" and by["deepseek-free"]["cost"] == "free"
    assert by["free-fast"]["vision_checked"] and not by["deepseek-free"]["vision_checked"]
    # Sign out: models now need a sign-in.
    c.delete("/guide/ollabridge", headers=H)
    assert c.get("/guide/ollabridge/models", headers=H).status_code == 401


def test_sign_in_handles_expiry_missing_key_and_foreign_links(monkeypatch):
    from gamepilot.guide import ollabridge_pair

    r = ollabridge_pair.start_signin(
        transport=FakeDeviceFlow(verification="https://evil.example/link")
    )
    assert r["verification_url"].startswith("https://app.ollabridge.com/link?code=")
    assert (
        ollabridge_pair.poll_signin(transport=FakeDeviceFlow(approve_after=-1))["state"]
        == "expired"
    )
    ollabridge_pair.start_signin(transport=FakeDeviceFlow())
    with pytest.raises(GuideError) as e:  # website approved via its other button: no token
        ollabridge_pair.poll_signin(transport=FakeDeviceFlow(approve_after=1, token=None))
    assert e.value.code == "signin_failed" and "Sign in again" in e.value.message
    assert ollabridge_pair.paired_token() == ""
    ollabridge_pair.start_signin(transport=FakeDeviceFlow())
    monkeypatch.setattr(ollabridge_pair.time, "time", lambda: 10**12)
    assert ollabridge_pair.poll_signin(transport=FakeDeviceFlow())["state"] == "expired"


def test_hands_free_wav_question_goes_through_voice_ask():
    """Hands-free uploads a 16 kHz WAV (with a pre-roll so the first word is kept)."""
    import io
    import wave as _wave

    rec = RecordedSonic()
    mgr = GuideManager(voice_factory=lambda cfg: SonicAgentVoice(cfg, transport=rec))
    app, _ = _app(mgr)
    c = _client(app)
    c.post("/guide/session", json={"voice": {"enabled": True, "api_key": rec.KEY}}, headers=H)
    buf = io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x10" * 16000)
    r = c.post(
        "/guide/voice/ask",
        files={"audio": ("question.wav", buf.getvalue(), "audio/wav")},
        data={"language": "en"},
        headers=H,
    )
    assert r.status_code == 200, r.json()
    assert any(u.endswith("/v1/audio/transcriptions") for m, u in rec.calls)
    c.delete("/guide/session", headers=H)


def test_hands_free_releases_the_microphone_and_keeps_a_pre_roll():
    js = (Path(__file__).resolve().parents[1] / "frontend" / "guide.js").read_text(encoding="utf-8")
    hf_stop = js[js.index("function hfStop()") : js.index("// ---------- quick play")]
    assert "getTracks().forEach(function (t) { t.stop(); })" in hf_stop  # mic off
    show_play = js[js.index("function showPlay(on)") : js.index("async function refreshPreview")]
    assert "if (!on) handsFree(false)" in show_play  # however the session ends
    assert "preRollMs" in js and "state.hfPre.slice()" in js  # first word not clipped
    assert "if (state.busy || guideTalking" in js  # does not answer itself


class DropoutCap(FakeCap):
    """Delivers ``good`` frames, then nothing (USB dropout)."""

    def __init__(self, frame, good):
        super().__init__([frame])
        self.good = good

    def read(self):
        if self.good <= 0:
            return False, None
        self.good -= 1
        return True, self.frames[0]


def test_uvc_reconnects_by_itself_after_a_dropout(monkeypatch):
    from gamepilot.guide import frames

    monkeypatch.setattr(frames, "DISCONNECT_AFTER", 3)
    monkeypatch.setattr(frames, "RECONNECT_EVERY", 2)
    first = np.full((8, 8, 3), 50, np.uint8)
    later = np.full((8, 8, 3), 200, np.uint8)
    opens = []

    def opener(i):
        opens.append(i)
        if len(opens) == 1:
            return DropoutCap(first, good=2)  # works, then the cable is bumped
        if len(opens) < 4:
            return FakeCap([], opened=False)  # still unplugged
        return FakeCap([later])  # plugged back in

    src = UVCFrameSource(4, opener=opener)
    src.open()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not src.reconnects:
        time.sleep(0.05)
    assert src.reconnects == 1 and len(opens) >= 4
    assert src.latest().rgb.mean() == 200  # fresh frames from the reopened card
    assert not any("disconnected" in p for p in src.health()["problems"])
    other = DeviceLock("uvc-4", "another app")  # the card stayed ours throughout
    with pytest.raises(GuideError):
        other.acquire()
    src.close()


def test_uvc_counts_a_reconnect_only_when_the_new_picture_is_there(monkeypatch):
    src = UVCFrameSource(5, opener=lambda i: FakeCap([np.full((8, 8, 3), 200, np.uint8)]))
    src._error = "disconnected: test"
    seen, store = [], src._store
    monkeypatch.setattr(src, "_store", lambda rgb: (seen.append(src.reconnects), store(rgb)))
    src._reconnect()
    assert seen == [0] and src.reconnects == 1
    assert src.latest().rgb.mean() == 200


def test_devices_video_only_for_the_plug_in_watcher(monkeypatch):
    from gamepilot.guide import api as guide_api

    monkeypatch.setattr(
        guide_api, "list_video_devices", lambda: [{"index": 0, "name": "Game Capture HD60 X"}]
    )
    monkeypatch.setattr(guide_api, "list_windows", lambda: pytest.fail("windows listed"))
    app, _ = _app()
    r = _client(app).get("/guide/devices?video_only=1")
    assert r.status_code == 200 and r.json() == {
        "video": [{"index": 0, "name": "Game Capture HD60 X"}]
    }


def test_acceptance_check_uses_the_apps_ollabridge_sign_in(monkeypatch):
    import argparse

    from gamepilot.guide import acceptance, ollabridge_pair

    monkeypatch.delenv("GAMEPILOT_OLLABRIDGE_CLOUD_KEY", raising=False)
    ollabridge_pair._save("paired-device-token", "dev_x")  # as "Sign in with OllaBridge" does
    seen = {}

    class Stop(Exception):
        pass

    def capture(settings):
        seen.update(settings.provider)
        raise Stop

    monkeypatch.setattr(acceptance.GuideManager, "start", lambda self, settings: capture(settings))
    args = argparse.Namespace(
        source="fixture",
        platform="ps5",
        game="gta_v",
        spoilers="hints",
        route="ollabridge_cloud",
        model="free-fast",
        base_url="",
        cloud_consent=True,
        question=[],
        max_questions=1,
        card=None,
        save_frames=None,
    )
    with pytest.raises(Stop):
        acceptance.run(args)
    assert seen["api_key"] == "paired-device-token"


class VoiceLibrary:
    """A voice service with presets (shape of SonicAgent / OllaBridge /voices)."""

    def __init__(self, ok=True):
        self.ok, self.spoken = ok, []

    def __call__(self, method, url, headers, body, timeout):
        if url.endswith("/v1/voices"):
            if not self.ok:
                return 503, b'{"error":{"code":"unavailable","message":"warming"}}'
            return (
                200,
                json.dumps(
                    {
                        "presets": {
                            "en-US": {
                                "companion": "en_US-kristin-medium",
                                "secretary": "en_US-lessac-medium",
                            },
                            "it-IT": {
                                "companion": "it_IT-paola-companion",
                                "secretary": "it_IT-paola-medium",
                            },
                        },
                        "voices": [
                            {"id": "it_IT-paola-medium", "language": "it"},
                            {"id": "pt_PT-tugao-medium", "language": "pt", "playable": False},
                            {"id": "pt_BR-faber-medium", "language": "pt"},
                        ],
                    }
                ).encode(),
            )
        if url.endswith("/v1/audio/speech"):
            self.spoken.append(json.loads(body))
            return 200, b"RIFF....WAVEfmt "
        return 404, b"{}"


def test_answers_are_spoken_with_a_voice_for_their_language():
    lib = VoiceLibrary()
    v = SonicAgentVoice(VoiceConfig(api_key="k" * 24, language="it"), transport=lib)
    assert v.default_voice("it") == "it_IT-paola-medium"  # clearer preset first
    assert v.default_voice("pt") == "pt_BR-faber-medium"  # no preset: first playable voice
    assert v.default_voice("ja") is None
    v.speak("Il tuo obiettivo è il porto.")
    assert lib.spoken[-1] == {
        "text": "Il tuo obiettivo è il porto.",
        "format": "wav",
        "voice": "it_IT-paola-medium",
        "language": "it",
    }
    v.speak("Hello there, partner.", voice="en_US-kristin-medium", language="en")
    assert lib.spoken[-1]["voice"] == "en_US-kristin-medium"  # a picked voice wins
    down = VoiceLibrary(ok=False)
    w = SonicAgentVoice(VoiceConfig(api_key="k" * 24, language="it"), transport=down)
    w.speak("Ciao, eccomi qui.")  # voice list unavailable: still speaks, service picks
    assert "voice" not in down.spoken[-1] and down.spoken[-1]["language"] == "it"


def test_questions_in_other_languages_find_the_same_pack_entries():
    from gamepilot.guide.knowledge import question_words, retrieve

    def ids(q):
        return [r["id"] for r in retrieve("gta_v", q, "hints")]

    assert "where" in question_words("¿Dónde está?")  # accent stripped, concept added
    assert ids("Dove posso vedere un bel panorama?")[0].startswith("scenic_")
    assert ids("¿Dónde puedo ver una vista bonita?")[0].startswith("scenic_")
    assert ids("Comment perdre la police ?") == ["wanted_level"]
    assert ids("Wie kann ich speichern?") == ["saving"]
    assert ids("How do I lose the cops?") == ["wanted_level"]  # no "do" noise
    assert "lake" not in question_words("Can I see a nice view?")  # German "See" not aliased


@pytest.mark.parametrize("game,minimum", [("gta_v", 15), ("gta_vi", 10)])
def test_gta_packs_are_spoiler_free_sourced_and_lowercase(game, minimum):
    import json as _json

    from gamepilot.guide.knowledge import PACK_DIR

    pack = _json.loads((PACK_DIR / f"{game}.json").read_text(encoding="utf-8"))
    ids = [e["id"] for e in pack["entries"]]
    assert len(ids) == len(set(ids)) >= minimum
    for e in pack["entries"]:
        assert e["spoiler"] == "none" and e["source"] and e["text"].strip()
        assert all(k == k.lower() for k in e["keywords"]), e["id"]


def test_gta_vi_pack_knows_leonida_and_stays_out_of_online():
    from gamepilot.guide.knowledge import retrieve

    def ids(q):
        return [r["id"] for r in retrieve("gta_vi", q, "none")]

    assert "leonida_keys" in ids("Dove posso andare con la barca?")
    assert ids("What is Grassrivers?") == ["grassrivers"]
    assert ids("Can you help me in GTA Online?") == ["story_mode_only"]
    assert ids("Who are the characters?") == ["protagonists"]
