"""Optional phone companion: pairing, credentials, LAN binding and the TLS gateway.

The gateway runs for real over TLS on 127.0.0.1 (loopback is allowed only in
tests; the product refuses it). The client pins the PC's certificate fingerprint,
as the QR code tells a real phone to do.
"""

from __future__ import annotations

import hashlib
import json
import socket
import ssl

import pytest

pytest.importorskip("cryptography")
httpx = pytest.importorskip("httpx")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from gamepilot.guide import mobile
from gamepilot.guide.api import guide_error_handler, make_router
from gamepilot.guide.models import GuideError
from gamepilot.guide.session import GuideManager, SessionSettings

H = {"X-GamePilot-Guide": "1"}


@pytest.fixture(autouse=True)
def _state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GAMEPILOT_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("GAMECAPTURE_LOCK_DIR", str(tmp_path / "capture-locks"))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ---- binding ------------------------------------------------------------------------


@pytest.mark.parametrize("addr", ["192.168.1.20", "10.0.0.5", "172.16.0.1", "fd00::1"])
def test_private_addresses_are_allowed(addr):
    assert mobile.check_bind_address(addr) == addr


@pytest.mark.parametrize(
    "addr", ["0.0.0.0", "::", "8.8.8.8", "1.1.1.1", "127.0.0.1", "192.0.2.2", "100.64.0.1", "nope"]
)
def test_public_wildcard_and_loopback_are_refused(addr):
    with pytest.raises(GuideError):
        mobile.check_bind_address(addr)
    assert mobile.check_bind_address("127.0.0.1", allow_loopback=True) == "127.0.0.1"


# ---- pairing and credentials ----------------------------------------------------------


def test_pairing_needs_a_fresh_single_use_code_and_pc_approval(tmp_path):
    clock = Clock()
    hub = mobile.MobileHub(tmp_path, clock=clock)
    with pytest.raises(GuideError, match="not valid"):
        hub.request_pairing("anything", "Phone", "10.0.0.9")  # no code shown yet
    code = hub.start_pairing()
    with pytest.raises(GuideError):
        hub.request_pairing("wrong", "Phone", "10.0.0.9")
    rid = hub.request_pairing(code.secret, "Anna's phone\x07", "10.0.0.9")
    with pytest.raises(GuideError):  # single use
        hub.request_pairing(code.secret, "Other", "10.0.0.8")
    assert hub.pairing_result(rid) == {"state": "waiting"}  # nothing until the PC approves
    assert hub.pending()[0]["name"] == "Anna's phone"  # control characters dropped
    hub.approve(rid, True)
    got = hub.pairing_result(rid)
    assert got["state"] == "approved" and len(got["device_token"]) > 30
    with pytest.raises(GuideError):  # the credential is handed out exactly once
        hub.pairing_result(rid)
    stored = (tmp_path / "devices.json").read_text()
    assert (
        got["device_token"] not in stored
        and hashlib.sha256(got["device_token"].encode()).hexdigest() in stored
    )  # only a hash is kept on the PC
    acc = hub.issue_access(got["device_token"])
    assert hub.check(acc["access_token"]) == got["device_id"]
    clock.t += mobile.ACCESS_TTL_S + 1  # access tokens are short-lived
    with pytest.raises(GuideError):
        hub.check(acc["access_token"])
    acc = hub.issue_access(got["device_token"])
    hub.revoke(got["device_id"])
    with pytest.raises(GuideError):
        hub.check(acc["access_token"])
    with pytest.raises(GuideError, match="not paired"):
        hub.issue_access(got["device_token"])


def test_expired_codes_lockout_and_rate_limit(tmp_path):
    clock = Clock()
    hub = mobile.MobileHub(tmp_path, clock=clock)
    code = hub.start_pairing()
    clock.t += mobile.PAIR_TTL_S + 1
    with pytest.raises(GuideError, match="expired"):
        hub.request_pairing(code.secret, "P", "10.0.0.9")
    hub.start_pairing()
    for _ in range(mobile.PAIR_MAX_ATTEMPTS):
        with pytest.raises(GuideError):
            hub.request_pairing("guess", "P", "10.0.0.9")
    assert hub.code is None  # too many wrong tries: the PC must show a new code
    hub.start_pairing()
    with pytest.raises(GuideError) as e:
        for _ in range(mobile.RATE_MAX + 1):
            try:
                hub.request_pairing("guess", "P", "10.0.0.7")
            except GuideError as err:
                if err.code == "rate_limited":
                    raise
                hub.start_pairing()
    assert e.value.code == "rate_limited"


def test_refused_pairing_and_short_code(tmp_path):
    hub = mobile.MobileHub(tmp_path, clock=Clock())
    code = hub.start_pairing()
    rid = hub.request_pairing(code.short.lower().replace("-", " - "), "P", "10.0.0.9")
    hub.approve(rid, False)
    assert hub.pairing_result(rid) == {"state": "refused"} and hub.devices == {}


def test_one_microphone_at_a_time(tmp_path):
    hub = mobile.MobileHub(tmp_path, clock=Clock())
    assert hub.lease_mic("dev_a", True)["yours"]
    with pytest.raises(GuideError, match="another phone"):
        hub.lease_mic("dev_b", True)
    hub.take_mic_back()  # the PC is in charge
    assert hub.mic_owner is None and hub.lease_mic("dev_b", True)["yours"]


# ---- the real TLS gateway ----------------------------------------------------------------


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _pinned_client(gw) -> httpx.Client:
    """Trust exactly the PC's certificate, after checking its fingerprint (as the
    QR code tells the phone), never "accept any certificate"."""
    pem = ssl.get_server_certificate(("127.0.0.1", gw.port))
    der = ssl.PEM_cert_to_DER_cert(pem)
    assert hashlib.sha256(der).hexdigest() == gw.fingerprint, "host certificate mismatch"
    ctx = ssl.create_default_context(cadata=pem)
    return httpx.Client(base_url=f"https://127.0.0.1:{gw.port}", verify=ctx, timeout=10)


@pytest.fixture()
def gateway(tmp_path):
    mgr = GuideManager()
    mgr.start(SessionSettings())
    gw = mobile.MobileGateway(mobile.MobileHub(tmp_path / "m"), mgr)
    gw.enable("127.0.0.1", _free_port(), allow_loopback=True)
    yield gw, mgr
    gw.disable()
    mgr.stop()


def test_gateway_pairs_and_answers_over_pinned_tls(gateway):
    gw, mgr = gateway
    c = _pinned_client(gw)
    assert c.get("/m/v1/hello").json()["v"] == 1
    assert c.get("/m/v1/status").status_code == 401  # nothing without a token
    pay = gw.pairing_payload()
    assert (
        pay["url"].startswith(f"https://127.0.0.1:{gw.port}/m/#c=") and gw.fingerprint in pay["url"]
    )
    secret = pay["url"].split("#c=")[1].split("&")[0]
    rid = c.post("/m/v1/pair", json={"code": secret, "name": "Test phone"}).json()["request_id"]
    assert c.get(f"/m/v1/pair/{rid}").json()["state"] == "waiting"
    gw.hub.approve(rid, True)  # the person at the PC approves
    tok = c.get(f"/m/v1/pair/{rid}").json()["device_token"]
    acc = c.post("/m/v1/token", json={"device_token": tok}).json()["access_token"]
    auth = {"Authorization": f"Bearer {acc}"}
    st = c.get("/m/v1/status", headers=auth).json()
    assert st["active"] and st["fixture"] and st["mic"]["owner"] == "pc"
    a = c.post("/m/v1/ask", json={"text": "where is my objective?"}, headers=auth).json()
    assert a["answer"]["answer"] and a["answer"]["fixture_frame"]
    r = c.post("/m/v1/replay", headers=auth).json()
    assert r["answer"]["command"] == "repeat" and r["answer"]["answer"] == a["answer"]["answer"]
    v = c.post("/m/v1/voice/ask", files={"audio": ("q.webm", b"x", "audio/webm")}, headers=auth)
    assert v.status_code == 409 and v.json()["error"]["code"] == "no_mic"
    assert c.post("/m/v1/mic", json={"take": True}, headers=auth).json()["yours"]
    v = c.post("/m/v1/voice/ask", files={"audio": ("q.webm", b"x", "audio/webm")}, headers=auth)
    assert v.json()["error"]["code"] == "voice_off"  # voice is off for this PC session
    big = c.post(
        "/m/v1/voice/ask", files={"audio": ("q.webm", b"x" * 10, "audio/webm")}, headers=auth
    )
    assert big.status_code in (409, 413)
    assert c.post("/m/v1/disconnect", headers=auth).json()["disconnected"]
    assert gw.hub.mic_owner is None  # disconnect releases the microphone
    assert c.get("/m/v1/status", headers=auth).status_code == 401
    mgr.stop()  # desktop stop is authoritative
    acc = c.post("/m/v1/token", json={"device_token": tok}).json()["access_token"]
    r = c.post("/m/v1/ask", json={"text": "hi"}, headers={"Authorization": f"Bearer {acc}"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_session"


def test_gateway_exposes_only_companion_routes(gateway):
    gw, _ = gateway
    c = _pinned_client(gw)
    for path in (
        "/command",
        "/guide/session",
        "/guide/catalog",
        "/api/command",
        "/docs",
        "/openapi.json",
    ):
        assert c.get(path).status_code == 404, path
    assert c.get("/m/../../etc/passwd").status_code == 404
    assert c.get("/m/secret.py").status_code == 404
    page = c.get("/m/")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"


def test_a_different_certificate_is_refused(gateway, tmp_path):
    """Man in the middle: a client pinned to the real fingerprint rejects another cert."""
    gw, _ = gateway
    real = gw.fingerprint
    _, _, other = mobile.host_certificate(tmp_path / "other", "127.0.0.1")
    assert other != real
    gw.fingerprint = other  # pretend the QR said something else
    with pytest.raises(AssertionError, match="mismatch"):
        _pinned_client(gw)
    gw.fingerprint = real


def test_disable_stops_listening(tmp_path):
    mgr = GuideManager()
    gw = mobile.MobileGateway(mobile.MobileHub(tmp_path), mgr)
    port = _free_port()
    gw.enable("127.0.0.1", port, allow_loopback=True)
    assert gw.running
    gw.disable()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    with pytest.raises(GuideError, match="Link phone"):
        gw.pairing_payload()


# ---- PC-side controls on the loopback Guide API ----------------------------------------------


def test_desktop_controls_refuse_public_and_wildcard_addresses():
    app = FastAPI()
    router = make_router(GuideManager())
    app.include_router(router)
    app.add_exception_handler(GuideError, guide_error_handler)
    c = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    st = c.get("/guide/mobile").json()
    assert st["enabled"] is False and st["devices"] == []  # off by default
    for addr in ("0.0.0.0", "8.8.8.8", "127.0.0.1"):
        r = c.post("/guide/mobile/enable", json={"address": addr}, headers=H)
        assert r.status_code == 400, addr
    r = c.post("/guide/mobile/pair", headers=H)
    assert r.status_code == 409 and r.json()["error"]["code"] == "gateway_off"
    # the existing guard still protects these routes from other origins
    r = c.post(
        "/guide/mobile/enable",
        json={"address": "192.168.1.5"},
        headers={**H, "Origin": "http://evil.example"},
    )
    assert r.status_code == 403
    assert json.loads(json.dumps(st))  # serialisable
