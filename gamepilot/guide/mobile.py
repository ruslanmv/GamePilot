"""Optional phone companion: a separate, minimal, encrypted LAN gateway.

The phone is a remote microphone, speaker and caption screen for the Guide that
runs on this PC. It never reaches the game, the desktop, the shell, files, the
legacy command routes or any proxy. Design (see docs/companion-v1/threat-model.md):

* Off by default. When enabled it binds ONE private-LAN address chosen on the PC
  (RFC 1918, link-local or IPv6 ULA); public, wildcard and loopback-only setups
  are refused (loopback only for tests). The loopback Guide service is untouched.
* TLS with a host certificate made on this PC. Its SHA-256 fingerprint travels
  in the QR code, so a client can pin it (no "accept any certificate").
* Pairing: a short-lived (120 s), single-use, high-entropy code shown only on the
  PC, rate-limited, plus explicit approval of the named phone on the PC.
* Each phone gets a device credential (30 days, stored only as a hash here) that
  it exchanges for short-lived access tokens (15 min). Revoke from the PC at any
  time; disconnect drops the access token and the microphone lease.
* One microphone at a time; the desktop can always take it back. Desktop stop is
  authoritative: no session, no answers.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .models import GuideError

PAIR_TTL_S = 120
PAIR_MAX_ATTEMPTS = 5
APPROVAL_TTL_S = 180
DEVICE_TTL_S = 30 * 24 * 3600
ACCESS_TTL_S = 15 * 60
MAX_DEVICES = 8
MAX_NAME = 40
RATE_WINDOW_S = 60
RATE_MAX = 20  # pairing attempts per client address per minute
DEFAULT_PORT = 8765


def state_dir() -> Path:
    base = os.environ.get("GAMEPILOT_STATE_DIR")
    if base:
        root = Path(base)
    elif os.name == "nt":
        root = Path(os.environ.get("APPDATA", str(Path.home()))) / "GamePilot"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "gamepilot"
    d = root / "mobile"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _private_file(path: Path, data: bytes) -> None:
    """Write a file only this user can read (0600 on POSIX)."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---- network ---------------------------------------------------------------------


# Home/LAN ranges only (Python's is_private also includes documentation and other
# reserved ranges, which are not a home network).
LAN_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "fc00::/7",
        "fe80::/10",
    )
)


def check_bind_address(addr: str, allow_loopback: bool = False) -> str:
    """Only a private LAN address may be used; never 0.0.0.0, :: or a public IP."""
    try:
        ip = ipaddress.ip_address(addr.strip())
    except ValueError:
        raise GuideError("bad_address", "give the PC's private Wi-Fi/LAN address") from None
    if ip.is_unspecified or ip.is_multicast:
        raise GuideError("bad_address", "listening on every network is not allowed")
    if ip.is_loopback:
        if allow_loopback:
            return str(ip)
        raise GuideError("bad_address", "a phone cannot reach a loopback address")
    if not any(ip in net for net in LAN_NETWORKS if net.version == ip.version):
        raise GuideError("public_address", "only a private home/LAN address is allowed")
    return str(ip)


def lan_addresses() -> list[str]:
    """Private IPv4 addresses of this PC (best effort, no packets are sent)."""
    found: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:  # the address of the default route; UDP connect sends nothing
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        found.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    out = []
    for a in sorted(found):
        try:
            out.append(check_bind_address(a))
        except GuideError:
            continue
    return out


# ---- TLS host certificate ---------------------------------------------------------


def host_certificate(directory: Path, address: str) -> tuple[Path, Path, str]:
    """(cert path, key path, SHA-256 fingerprint) of this PC's gateway certificate.
    Made once (ECDSA P-256, 2 years) and re-made if the address changes."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    directory.mkdir(parents=True, exist_ok=True)
    cert_p, key_p, meta_p = directory / "host.crt", directory / "host.key", directory / "host.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    if not (cert_p.exists() and key_p.exists() and meta.get("address") == address):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "GamePilot companion")])
        now = time.time()
        import datetime as dt

        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(dt.datetime.fromtimestamp(now - 60, dt.timezone.utc))
            .not_valid_after(dt.datetime.fromtimestamp(now + 2 * 365 * 86400, dt.timezone.utc))
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        _private_file(
            key_p,
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        meta_p.write_text(json.dumps({"address": address}))
    from cryptography import x509 as _x509
    from cryptography.hazmat.primitives import serialization as _ser

    der = _x509.load_pem_x509_certificate(cert_p.read_bytes()).public_bytes(_ser.Encoding.DER)
    return cert_p, key_p, hashlib.sha256(der).hexdigest()


def short_fingerprint(fp: str) -> str:
    """What the PC and the phone both show, for a person to compare."""
    return " ".join(fp[i : i + 4].upper() for i in range(0, 16, 4))


# ---- pairing and devices -----------------------------------------------------------


@dataclass
class PairCode:
    secret: str
    short: str
    expires: float
    attempts: int = 0
    used: bool = False


@dataclass
class PairRequest:
    id: str
    name: str
    client: str
    created: float
    approved: bool | None = None  # None = waiting for the PC
    token: str | None = None  # handed out once, then cleared


@dataclass
class Device:
    id: str
    name: str
    token_hash: str
    created: float
    expires: float
    last_seen: float = 0.0

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("token_hash")
        return d


@dataclass
class Access:
    device_id: str
    expires: float


class MobileHub:
    """Pairing, devices, access tokens and the microphone lease (no network here)."""

    def __init__(self, directory: Path | None = None, clock=time.time):
        self.dir = directory or state_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self._lock = threading.RLock()
        self.code: PairCode | None = None
        self.requests: dict[str, PairRequest] = {}
        self.access: dict[str, Access] = {}
        self.mic_owner: str | None = None  # a device id, or None (the desktop has it)
        self.attempts: dict[str, list[float]] = {}
        self.devices: dict[str, Device] = self._load()

    # -- persistence (hashes only) --
    def _load(self) -> dict[str, Device]:
        p = self.dir / "devices.json"
        if not p.exists():
            return {}
        try:
            raw = json.loads(p.read_text())
            return {d["id"]: Device(**d) for d in raw.get("devices", [])}
        except (ValueError, TypeError, KeyError):
            return {}

    def _save(self) -> None:
        data = {"devices": [asdict(d) for d in self.devices.values()]}
        _private_file(self.dir / "devices.json", json.dumps(data, indent=1).encode())

    # -- PC side --
    def start_pairing(self) -> PairCode:
        with self._lock:
            alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
            short = "".join(secrets.choice(alphabet) for _ in range(10))
            self.code = PairCode(
                secret=secrets.token_urlsafe(24),
                short=f"{short[:5]}-{short[5:]}",
                expires=self.clock() + PAIR_TTL_S,
            )
            return self.code

    def cancel_pairing(self) -> None:
        with self._lock:
            self.code = None

    def pending(self) -> list[dict[str, Any]]:
        now = self.clock()
        with self._lock:
            for rid in [r for r, q in self.requests.items() if now - q.created > APPROVAL_TTL_S]:
                del self.requests[rid]
            return [
                {"id": q.id, "name": q.name, "client": q.client, "created": q.created}
                for q in self.requests.values()
                if q.approved is None
            ]

    def approve(self, request_id: str, ok: bool) -> dict[str, Any]:
        with self._lock:
            q = self.requests.get(request_id)
            if q is None or q.approved is not None:
                raise GuideError("no_request", "that pairing request is gone", 404)
            q.approved = bool(ok)
            if not ok:
                return {"approved": False}
            if len(self.devices) >= MAX_DEVICES:
                q.approved = False
                raise GuideError(
                    "too_many_devices", f"remove a phone first (max {MAX_DEVICES})", 409
                )
            token = secrets.token_urlsafe(32)
            now = self.clock()
            dev = Device("dev_" + uuid.uuid4().hex[:10], q.name, _h(token), now, now + DEVICE_TTL_S)
            self.devices[dev.id] = dev
            self._save()
            q.token = token
            return {"approved": True, "device": dev.public()}

    def revoke(self, device_id: str) -> dict[str, Any]:
        with self._lock:
            if self.devices.pop(device_id, None) is None:
                raise GuideError("no_device", "no such phone", 404)
            self.access = {t: a for t, a in self.access.items() if a.device_id != device_id}
            if self.mic_owner == device_id:
                self.mic_owner = None
            self._save()
            return {"revoked": device_id}

    def take_mic_back(self) -> None:
        with self._lock:
            self.mic_owner = None

    def public(self) -> dict[str, Any]:
        with self._lock:
            code = None
            if self.code and not self.code.used and self.code.expires > self.clock():
                code = {
                    "short": self.code.short,
                    "expires_in": int(self.code.expires - self.clock()),
                }
            return {
                "code": code,
                "pending": self.pending(),
                "devices": [d.public() for d in self.devices.values()],
                "mic_owner": self.mic_owner,
            }

    # -- phone side --
    def _rate_ok(self, client: str) -> bool:
        now = self.clock()
        hits = [t for t in self.attempts.get(client, []) if now - t < RATE_WINDOW_S]
        hits.append(now)
        self.attempts[client] = hits
        return len(hits) <= RATE_MAX

    def request_pairing(self, code: str, name: str, client: str) -> str:
        with self._lock:
            if not self._rate_ok(client):
                raise GuideError("rate_limited", "too many tries; wait a minute", 429)
            c = self.code
            if c is None or c.used or c.expires <= self.clock():
                raise GuideError(
                    "bad_code", "this pairing code is not valid (expired or used)", 403
                )
            c.attempts += 1
            given = (code or "").strip()
            ok = hmac.compare_digest(given, c.secret) or hmac.compare_digest(
                given.upper().replace(" ", ""), c.short
            )
            if not ok:
                if c.attempts >= PAIR_MAX_ATTEMPTS:
                    self.code = None  # too many wrong tries: the PC must show a new code
                raise GuideError("bad_code", "this pairing code is not valid", 403)
            c.used = True  # single use
            clean = (
                "".join(ch for ch in (name or "Phone") if ch.isprintable())[:MAX_NAME] or "Phone"
            )
            rid = "pr_" + secrets.token_urlsafe(12)
            self.requests[rid] = PairRequest(rid, clean, client, self.clock())
            return rid

    def pairing_result(self, request_id: str) -> dict[str, Any]:
        with self._lock:
            q = self.requests.get(request_id)
            if q is None:
                raise GuideError("no_request", "pairing request expired; pair again", 404)
            if q.approved is None:
                return {"state": "waiting"}
            if not q.approved:
                del self.requests[request_id]
                return {"state": "refused"}
            token, q.token = q.token, None
            del self.requests[request_id]
            dev = next(d for d in self.devices.values() if token and d.token_hash == _h(token))
            return {"state": "approved", "device_id": dev.id, "device_token": token}

    def issue_access(self, device_token: str) -> dict[str, Any]:
        with self._lock:
            th = _h(device_token or "")
            dev = next(
                (d for d in self.devices.values() if hmac.compare_digest(d.token_hash, th)), None
            )
            if dev is None or dev.expires <= self.clock():
                raise GuideError("unpaired", "this phone is not paired (revoked or expired)", 401)
            tok = secrets.token_urlsafe(32)
            self.access[_h(tok)] = Access(dev.id, self.clock() + ACCESS_TTL_S)
            dev.last_seen = self.clock()
            return {"access_token": tok, "expires_in": ACCESS_TTL_S, "device_id": dev.id}

    def check(self, access_token: str) -> str:
        with self._lock:
            a = self.access.get(_h(access_token or ""))
            if a is None or a.expires <= self.clock() or a.device_id not in self.devices:
                raise GuideError("unauthorized", "sign in again", 401)
            return a.device_id

    def disconnect(self, access_token: str) -> None:
        with self._lock:
            a = self.access.pop(_h(access_token or ""), None)
            if a and self.mic_owner == a.device_id:
                self.mic_owner = None

    def lease_mic(self, device_id: str, take: bool) -> dict[str, Any]:
        with self._lock:
            if take:
                if self.mic_owner not in (None, device_id):
                    raise GuideError("mic_busy", "another phone is using the microphone", 409)
                self.mic_owner = device_id
            elif self.mic_owner == device_id:
                self.mic_owner = None
            return {"mic_owner": self.mic_owner, "yours": self.mic_owner == device_id}


# ---- the gateway server -------------------------------------------------------------

MAX_GATEWAY_AUDIO = 2_000_000
MOBILE_DIR = Path(__file__).resolve().parents[2] / "frontend" / "mobile"


def _game_title(game_id: str) -> str:
    from .knowledge import GAMES

    return GAMES.get(game_id, GAMES["generic"])["title"]


def make_gateway_app(hub: MobileHub, manager, fingerprint: str = ""):
    """The phone's API: only these routes exist. Everything needs an access token
    except pairing and the static client."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    sec = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Strict-Transport-Security": "max-age=31536000",
    }

    @app.exception_handler(GuideError)
    async def _err(_r: Request, e: GuideError):
        return JSONResponse({"error": e.to_dict()}, status_code=e.status, headers=sec)

    def device(authorization: str | None) -> str:
        if not authorization or not authorization.startswith("Bearer "):
            raise GuideError("unauthorized", "sign in first", 401)
        return hub.check(authorization[7:])

    def client(request: Request) -> str:
        return request.client.host if request.client else "?"

    @app.get("/m/v1/hello")
    def hello() -> JSONResponse:
        return JSONResponse(
            {"app": "GamePilot companion", "v": 1, "fingerprint": short_fingerprint(fingerprint)},
            headers=sec,
        )

    @app.post("/m/v1/pair")
    async def pair(request: Request) -> JSONResponse:
        body = await request.json()
        rid = hub.request_pairing(
            str(body.get("code", "")), str(body.get("name", "")), client(request)
        )
        return JSONResponse({"request_id": rid, "state": "waiting"}, headers=sec)

    @app.get("/m/v1/pair/{request_id}")
    def pair_result(request_id: str) -> JSONResponse:
        return JSONResponse(hub.pairing_result(request_id), headers=sec)

    @app.post("/m/v1/token")
    async def token(request: Request) -> JSONResponse:
        body = await request.json()
        return JSONResponse(hub.issue_access(str(body.get("device_token", ""))), headers=sec)

    def companion_status(dev: str) -> dict[str, Any]:
        st = manager.status()
        s = manager.session
        out = {
            "active": bool(st.get("active")),
            "busy": bool(st.get("busy")),
            "mic": {
                "owner": "you" if hub.mic_owner == dev else ("phone" if hub.mic_owner else "pc")
            },
        }
        if s is not None:
            out.update(
                game=s.settings.game_id,
                game_title=_game_title(s.settings.game_id),
                mode=s.context.mode,
                voice=s.voice is not None,
                fixture=bool(st["source"]["fixture"]),
                last_answer=s.last_answer.answer if s.last_answer else None,
            )
        return out

    @app.get("/m/v1/status")
    def status(authorization: str | None = Header(default=None)) -> JSONResponse:
        return JSONResponse(companion_status(device(authorization)), headers=sec)

    def speak(text: str) -> dict[str, Any]:
        s = manager.session
        if not text or s is None or s.voice is None:
            return {}
        try:
            wav, ms = s.voice.speak(text)
            return {"speech": {"wav_b64": base64.b64encode(wav).decode(), "ms": ms}}
        except GuideError as e:
            return {"speech_error": e.to_dict()}

    @app.post("/m/v1/ask")
    async def ask(
        request: Request, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        device(authorization)
        body = await request.json()
        q = str(body.get("text", ""))[:500]
        from starlette.concurrency import run_in_threadpool

        ans = await run_in_threadpool(manager.ask, q)
        out = {"question": q, "answer": ans.to_dict()}
        if body.get("speak", True):
            out.update(await run_in_threadpool(speak, ans.answer))
        return JSONResponse(out, headers=sec)

    @app.post("/m/v1/voice/ask")
    async def voice_ask(
        audio: UploadFile = File(...),  # noqa: B008
        language: str = Form(""),
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        dev = device(authorization)
        if hub.mic_owner != dev:
            raise GuideError("no_mic", "take the microphone first", 409)
        s = manager._require()
        if s.voice is None:
            raise GuideError("voice_off", "voice is off for this session on the PC", 409)
        data = await audio.read(MAX_GATEWAY_AUDIO + 1)
        if len(data) > MAX_GATEWAY_AUDIO:
            raise GuideError("audio_too_large", "keep spoken questions short", 413)
        from starlette.concurrency import run_in_threadpool

        heard = await run_in_threadpool(
            s.voice.transcribe,
            data,
            "question.webm",
            audio.content_type or "",
            language or s.voice.cfg.language,
        )
        if not heard["text"]:
            raise GuideError("no_speech", "I didn't catch that. Try again.", 422)
        ans = await run_in_threadpool(manager.ask, heard["text"])
        out = {"question": heard["text"], "answer": ans.to_dict()}
        out.update(await run_in_threadpool(speak, ans.answer))
        return JSONResponse(out, headers=sec)

    @app.post("/m/v1/replay")
    def replay(authorization: str | None = Header(default=None)) -> JSONResponse:
        device(authorization)
        ans = manager.ask("repeat that")
        return JSONResponse({"answer": ans.to_dict(), **speak(ans.answer)}, headers=sec)

    @app.post("/m/v1/cancel")
    def cancel(authorization: str | None = Header(default=None)) -> JSONResponse:
        device(authorization)
        return JSONResponse(manager.cancel(), headers=sec)

    @app.post("/m/v1/mic")
    async def mic(
        request: Request, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        dev = device(authorization)
        body = await request.json()
        return JSONResponse(hub.lease_mic(dev, bool(body.get("take"))), headers=sec)

    @app.post("/m/v1/disconnect")
    def disconnect(authorization: str | None = Header(default=None)) -> JSONResponse:
        device(authorization)
        hub.disconnect(authorization[7:])
        return JSONResponse({"disconnected": True}, headers=sec)

    @app.get("/m/")
    def client_page() -> FileResponse:
        return FileResponse(MOBILE_DIR / "index.html", headers=sec)

    @app.get("/m/{name}")
    def client_asset(name: str) -> FileResponse:
        if name not in ("mobile.js", "mobile.css"):
            raise GuideError("not_found", "not found", 404)
        return FileResponse(MOBILE_DIR / name, headers=sec)

    return app


class MobileGateway:
    """Runs the gateway (TLS) on one private address in a background thread."""

    def __init__(self, hub: MobileHub, manager):
        self.hub, self.manager = hub, manager
        self.server = None
        self.thread: threading.Thread | None = None
        self.address: str | None = None
        self.port: int | None = None
        self.fingerprint: str = ""

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def enable(
        self, address: str, port: int = DEFAULT_PORT, allow_loopback: bool = False
    ) -> dict[str, Any]:
        import uvicorn

        addr = check_bind_address(address, allow_loopback=allow_loopback)
        if not 1024 <= int(port) <= 65535:
            raise GuideError("bad_port", "use a port from 1024 to 65535")
        self.disable()
        cert, key, self.fingerprint = host_certificate(self.hub.dir, addr)
        app = make_gateway_app(self.hub, self.manager, self.fingerprint)
        cfg = uvicorn.Config(
            app,
            host=addr,
            port=int(port),
            ssl_certfile=str(cert),
            ssl_keyfile=str(key),
            log_level="warning",
            access_log=False,
            server_header=False,
        )
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, name="gamepilot-mobile", daemon=True)
        self.thread.start()
        deadline = time.time() + 5
        while not self.server.started and self.thread.is_alive() and time.time() < deadline:
            time.sleep(0.05)
        if not self.server.started:
            self.disable()
            raise GuideError("gateway_failed", f"could not listen on {addr}:{port} (in use?)", 409)
        self.address, self.port = addr, int(port)
        return self.public()

    def disable(self) -> dict[str, Any]:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(5)
        self.server = self.thread = None
        self.address = self.port = None
        self.hub.cancel_pairing()
        self.hub.access.clear()
        self.hub.take_mic_back()
        return self.public()

    def pairing_payload(self) -> dict[str, Any]:
        if not self.running:
            raise GuideError("gateway_off", "turn on Link phone first", 409)
        code = self.hub.start_pairing()
        url = f"https://{self.address}:{self.port}/m/#c={code.secret}&fp={self.fingerprint}"
        out = {
            "short_code": code.short,
            "expires_in": PAIR_TTL_S,
            "url": url,
            "fingerprint": short_fingerprint(self.fingerprint),
        }
        try:
            import segno

            out["qr_svg_b64"] = base64.b64encode(
                segno.make(url, error="m")
                .svg_inline(scale=5, dark="#0b1220", light="#ffffff")
                .encode()
            ).decode()
        except ImportError:
            out["qr_svg_b64"] = None
        return out

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.running,
            "address": self.address,
            "port": self.port,
            "fingerprint": short_fingerprint(self.fingerprint) if self.fingerprint else None,
            **self.hub.public(),
        }
