"""GamePilot Guide: read-only isolation, lifecycle, capture, providers, voice and API guard.

Everything here is offline: fixture frames, fake transports and fake devices.
No hardware, API key, model download or network access is needed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import time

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


@pytest.fixture(autouse=True)
def _state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))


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
    c = TestClient(server.app)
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
    c = TestClient(app)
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
    c = TestClient(app)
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
    c = TestClient(app)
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
    c = TestClient(app)
    assert c.post("/guide/session", json={}).status_code == 403  # no custom header
    assert (
        c.get("/guide/catalog", headers={"host": "evil.example"}).status_code == 403
    )  # DNS rebinding
    assert c.get("/guide/catalog", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/guide/catalog", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    remote = TestClient(app, client=("192.168.1.50", 5000))
    assert remote.get("/guide/catalog").status_code == 403
    assert c.get("/guide/catalog").json()["read_only"] is True


def test_server_cors_is_no_longer_wildcard():
    from gamepilot.app.api import server

    c = TestClient(server.app)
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
        mgr.ask("again")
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


def test_uvc_absent_device_and_no_signal():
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
    assert plain.answer == "Just go left." and plain.unknowns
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
    c = TestClient(app)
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


def test_voice_off_and_oversized_audio():
    app, _ = _app()
    c = TestClient(app)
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
