# GamePilot Ultimate — Guide implementation handoff (U0–U5 first slice)

Date: 2026-12-11. Branch `claude/brave-tesla-anes7c`, based on `ultimate` at
`585e62348a61450abb20a2092d2c28a39bccc38b`; PR targets `ultimate`. Nothing merged
to master, no release, no paid resources. User guide:
[ultimate-guide-setup.md](ultimate-guide-setup.md).

## What exists now

A dedicated, read-only **Guide** service and UI, separate from Coach/command/autopilot.

| Area | Files | Summary |
|---|---|---|
| Contracts | `gamepilot/guide/models.py` | `Frame` (RGB uint8 HxWx3, monotonic timestamp, source id/kind, `fixture` flag), `GuideAnswer` (text, observed / retrieved / inferred / unknowns, `ask_user_to_show`, citations, route, served model, latency), `GuideError(code, message, status)`. Shapes follow BOT-MMORPG-AI `platform_bridge/frame_source.py` (Apache-2.0, attributed in `guide/__init__.py`). |
| Capture | `gamepilot/guide/frames.py` | `FixtureFrameSource` (synthetic minimap scenes), `UVCFrameSource` (OpenCV; DirectShow on Windows; reader thread keeps latest frame), `ScreenFrameSource` (MSS monitor/region). Health: black, frozen, stale, disconnected, resolution change. `DeviceLock`: in-process **and** cross-process OS file lock per device (`locks/capture-<id>.lock`), so GamePilot and BOT-MMORPG-AI cannot both own a card. `close()` releases the device and drops frames. `list_video_devices()` never opens a device. |
| Providers | `gamepilot/guide/providers.py` | Routes mock, ollama, ollabridge_local, ollabridge_cloud, openai, gemini, anthropic. Explicit model required. Strict local: loopback only, no proxy, DNS checked at call time. Cloud: consent + https + key. `preflight()` sends a synthetic red image and checks the answer; OllaBridge Local must report source `ollama`. Route aliases (`x_kind: route`) may resolve upstream, the served model is recorded; a concrete model that comes back as another model is refused (`model_substituted`). HTTP errors map to codes; never a fabricated answer. |
| Knowledge | `gamepilot/guide/knowledge.py`, `packs/*.json` | Small curated packs (GTA VI facts from rockstargames.com/VI, generic). Spoiler policy none / hints / full filters entries. Grounded JSON prompt with prompt-injection warning; parser keeps only supplied citation ids, falls back to plain text. |
| Voice | `gamepilot/guide/voice.py` | SonicAgent batch adapter: `/health/ready`, `/v1/audio/capabilities`, `/v1/voices`, `/v1/audio/transcriptions`, `/v1/audio/speech` (WAV checked). Local default `http://127.0.0.1:8000`; remote needs strict-local off + separate voice consent + https. 2 MB audio cap, 600-char TTS cap. |
| Session | `gamepilot/guide/session.py` | `GuideManager`: one session; start/stop/status/ask/cancel/clear; fresh frame per question; memory-only history (6 turns); no media persistence. GTA VI on Steam/PC → `not_released`. |
| API | `gamepilot/guide/api.py` | `/guide/*` router: catalog, devices, providers/check, providers/models, voice/check, session (POST/GET/DELETE), history, cancel, frame.jpg, ask, voice/ask, speak. Guard: loopback client + Host, same-origin, `X-GamePilot-Guide: 1` on mutating calls. Keys only from server env or per-session request, never echoed. |
| UI | `frontend/guide.js`, `guide.css`, `app.html` | AI Coach screen replaced by **AI Guide**: 3-step setup (game & capture → AI & voice → checks & play), live preview, push-to-talk (button or Space), captions, spoken answers with output-device choice, "Why I think so", cancel/mute/clear/stop, real session status and latency. DOM built with `textContent` only. Lucide and fonts vendored (licenses kept). |
| Server/packaging | `server.py`, `main.py`, `Makefile`, `pyproject.toml`, `ci.yml` | CORS loopback-only (was `*`); default bind 127.0.0.1; `gamepilot guide` command; frontend shipped in the wheel (`share/gamepilot/frontend`); `guide`/`capture` extras; CI runs on master/ultimate, Guide lint must pass, wheel smoke on Ubuntu + Windows. `/demo/video` no longer uses the upload filename as a path and caps size (regression test). |

Added after the first review:

| Area | Files | Summary |
|---|---|---|
| Review fixes | `session.py`, `api.py`, `providers.py` | Start runs the provider check on the provider it keeps, before capture opens; Host/client must be `localhost` or a loopback IP (no `127.example.com`); HTTP redirects are never followed. |
| Cross-app capture lock | `gamepilot/guide/capture_lock.py` (identical copy in BOT-MMORPG-AI `platform_bridge/capture_lock.py`) | `capture-ownership/1`: per-user lock folder, `uvc-<index>` keys, OS lock (msvcrt byte 0 / flock), owner note naming the app. Verified both directions with the two real code bases. |
| Premium area | `gamepilot/guide/premium.py`, `/guide/premium*`, Premium panel in `app.html`/`guide.js` | Read-only AutoTeach status (loopback only, GET only), capture cards in use, shared contracts JSON. Feature label only, no billing. Browser-tested against the real BOT-MMORPG-AI sidecar. |
| UI state | `app.html`, `guide.js` | Sidebar shows the real Guide status (not a fake user). |
| CI | `ci.yml`, `Dockerfile` | First CI runs fixed: Guide-scoped black/ruff gates, uv via pip, Debian trixie `libgl1`, Docker image built from source and loaded. |

Isolation is tested: Guide modules import nothing from autopilot/executor/input
packages, and asking never calls `/command`, `/stop`, `/resume` or an executor.

## Evidence (this environment: Linux, Python 3.11, no hardware)

```
.venv/bin/python -m pytest tests -q          # 62 passed, 2 skipped (baseline 30 passed, 2 skipped)
.venv/bin/ruff check gamepilot/guide tests/test_guide.py   # All checks passed
uv build && fresh venv install, served from another directory  # /app, /static/*, /guide/* 200; session+ask OK; no torch
Playwright (Chromium) wizard → checks → start → ask → stop     # 0 page errors, 0 external requests, 0 command/autopilot calls
```

Screenshots: `docs/images/ultimate/step1-source.png`, `step2-ai-voice.png`,
`step3-checks.png`, `play-answer.png` (demo fixture, clearly labeled), `premium.png` (real BOT-MMORPG-AI sidecar with demo jobs).

Pre-existing, unchanged: whole-repo ruff reports ~420 findings (CI step now
non-blocking); pytest's asyncio loop-scope deprecation warning.

**Not run:** Elgato/PS5/Switch hardware, Windows (including `msvcrt` lock and
DirectShow names), live Ollama/OllaBridge/OpenAI/Gemini/Claude from GamePilot,
live SonicAgent (hosted key returned 401), GitHub CI.

## Live provider check (2026-12-11, synthetic frames, owner-approved OllaBridge Cloud)

- Through GamePilot's own session code, on the demo HUD frames, with the free
  routes `free-fast` and `free-best` (both served by `gemini-2.5-flash`):
  - Objective text read correctly in 7 of 7 answers.
  - Route followed, given as left/right turns.
  - Latency 1.9–6.0 s; `free-fast` p50 3.0 s.
  - One temporary 503 from the free tier.
- On the earlier, cruder demo frame, both routes said they could not see a
  minimap and asked to see the map, instead of guessing. That led to the more
  realistic demo HUD (`FixtureFrameSource`).
- `python -m gamepilot.guide.acceptance` repeats this on any source and prints a
  JSON report with p50/p95. `--save-frames` is for local development only.
- Local GTA V development setup and handoff: `docs/local-gta5-dev-handoff.md`.

## Voice contract check (2026-12-11, no speech models, no hosted calls)

- SonicAgent's real FastAPI app (`ultimate` @ `b71a2ba`) was served on
  127.0.0.1 with its own test-suite fake STT/TTS engines, and GamePilot's
  adapter and `/guide/voice/ask` route were pointed at it. All matched: readiness,
  auth (Bearer), voice list (23 English voices), WebM/Opus upload (the browser's
  MediaRecorder format; SonicAgent decoded a 2 s clip to 32 000 samples),
  transcription fields, WAV speech, and a clear 401 message for a wrong key.
- Those real responses are recorded in `tests/fixtures/sonicagent_contract.json`
  and replayed by `test_voice_adapter_matches_recorded_sonicagent_contract` and
  `test_voice_ask_route_with_recorded_sonicagent_contract`, so a change to either
  side's routes or fields fails the tests. Re-record if SonicAgent's API changes.
- Not tested: real Whisper/Piper output quality and timing (needs the models
  or the hosted key).

## Voice through OllaBridge Cloud (2026-12-11, live, owner-approved)

- `VoiceConfig.service = "ollabridge_cloud"` uses OllaBridge Cloud's voice bridge
  (`/v1/voice/capabilities|voices|transcriptions|speech`), the same one the 3D
  Avatar Chatbot uses. The key is the OllaBridge sign-in: the OllaBridge Cloud AI
  route's key, else `GAMEPILOT_OLLABRIDGE_CLOUD_KEY`. SonicAgent's service key
  never enters GamePilot. Choosing OllaBridge Cloud as the AI selects this
  service and turns voice on unless the player picked a service; the voice
  consent tick stays (cloud voice needs explicit consent).
- Live: status ready, 23 English voices, Piper 1.3 s for two sentences, Whisper
  transcribed that audio back word for word in 1.4 s, wrong key refused (401).
  Browser run (demo frame, `free-fast`): all three checks ready, answer spoken in
  two parts, 0 page errors, the browser contacted no outside host.
- Recorded responses: `tests/fixtures/ollabridge_voice_contract.json` (no keys).
- Sign-in by pairing code (`gamepilot/guide/ollabridge_pair.py`): the player
  pastes the code from app.ollabridge.com "Pair a device"; GamePilot calls
  `POST /device/pair-simple` (one step, no dashboard confirm) and keeps the
  device token in `<state dir>/ollabridge.json` (0600). Routes:
  `GET/DELETE /guide/ollabridge`, `POST /guide/ollabridge/pair`. Key order for
  OllaBridge Cloud: typed key, `GAMEPILOT_OLLABRIDGE_CLOUD_KEY`, paired token.
  Live 2026-12-11: code accepted (device `dev_qwF1wSkP_qBt`), then vision
  (`free-fast`) and voice ready with nothing typed, spoken answer in the browser,
  a wrong code gave "Invalid pairing code", and the token never reached the browser.
- Fixed on the way: `/guide/voice/check` built its own voice client instead of
  the manager's factory, so a test could reach the network.

## OBS source (2026-12-11)

- `gamepilot/guide/obs.py`: obs-websocket 5 client (`websockets` sync, already a
  dependency via `uvicorn[standard]`) and `ObsFrameSource` (kind `obs`): the
  program scene by default, or a named scene/source, via `GetSourceScreenshot`.
  Read-only allowlist (`GetVersion`, `GetCurrentProgramScene`, `GetSceneList`,
  `GetInputList`, `GetSourceScreenshot`); anything else is refused before
  sending. Loopback `ws://` only. Password from the form or
  `GAMEPILOT_OBS_PASSWORD`, stripped from session status.
- Offered for ps5, steam_pc, switch, switch2. Route `POST /guide/obs/sources`.
- Tests use `tests/fake_obs.py` (real WebSocket server speaking the protocol,
  auth challenge, close 4009 on a wrong password). Browser run against it on
  port 4455: errors for no/wrong password, scene list, session, JPEG preview,
  0 page errors. Not yet run against a real OBS.

## Premium: trained-model history (2026-12-11)

- `premium.autoteach_status` also reads `GET /premium/lineage/{game}/{task}` for
  the latest review-ready job and shows accepted versions (newest first, current
  marked), simulator success vs the random baseline, frame accuracy and the
  number rejected by the evaluation gate. No file paths; GET only (rollback
  stays in BOT-MMORPG-AI).
- Checked against the real BOT-MMORPG-AI sidecar with demo data: 2 accepted,
  current at 90% vs random 10% (frame accuracy 86%), earlier at 33%.
- Fixed: the sidecar's first `/premium/status` takes ~14.5 s cold (PyTorch
  import) and GamePilot gave up after 4 s; the timeout is now 25 s with a
  message explaining the wait.

## Decision: no streaming speech recognition for now (2026-12-11, measured)

- SonicAgent's speech socket (and OllaBridge's `/v1/voice/stream`) is
  endpointed Whisper with `partial_results: false`: the question is still
  transcribed once, after the player stops talking. Streaming would only save
  the upload.
- Measured through OllaBridge Cloud with a 4 s spoken question: WebM/Opus as the
  browser sends it (12.5 KB) median 1131 ms; the same audio as WAV (168 KB) 1289
  ms. The upload is ~0.1 s of it; the rest is Whisper and the relay.
- So streaming would save about 0.1 s for a new browser AudioWorklet (PCM16
  16 kHz frames), a WebSocket relay in GamePilot and OllaBridge session tickets.
  Not built. Revisit when SonicAgent offers partial results (e.g. a streaming
  model such as Moonshine for English), which would also allow live captions.
- What already cuts the wait: answers are spoken sentence by sentence (the first
  sentence plays while the rest is synthesized).

## Sign in with OllaBridge (device-code flow) and model sync (2026-12-11)

- `ollabridge_pair.start_signin/poll_signin`: `POST /device/start` (code +
  secret device code kept server-side), the browser opens
  `https://app.ollabridge.com/link?code=…` (OllaBridge's own site only), then
  `POST /device/poll` every 2 s until `approved` with a token. Routes:
  `POST/GET /guide/ollabridge/signin`, `GET /guide/ollabridge/models`.
- `models()`: `/v1/models` of the account with name, description, status, cost
  (`free`, `may_cost`, `unknown`) and `vision_checked`; Free Fast recommended.
- Live: start and poll against app.ollabridge.com (pending) and the account's
  10 models. The approve step needs the owner's login, so the full loop was run
  in a browser against a local stand-in for OllaBridge (signed in, models
  listed, sign out); 0 page errors, the device code and token never reached
  the page.
- OllaBridge Cloud gaps found (fixed on ollabridge-cloud `claude/brave-tesla-anes7c` @ `2c1c530`, not deployed; the owner decides):
  1. `/login?next=/link&code=…` drops the code after login, so a player who was
     logged out types the code on `/link` (GamePilot shows it large).
  2. The website's `/pair/confirm` button marks the session approved without
     handing the token to the app; `/device/poll` then answers approved with no
     token. GamePilot reports this and asks to sign in again. `/link?code=`
     (what GamePilot opens) uses the working path.

## Hands-free voice (2026-12-11)

- `frontend/guide.js` hands-free: Web Audio (ScriptProcessor) level detection
  with an adaptive noise floor (start: 150 ms above 2.6x floor; end: 900 ms
  below 1.6x floor; max 14 s), a 600 ms pre-roll, 16 kHz mono WAV upload to the
  existing `/guide/voice/ask`. Pauses while busy or speaking.
- Browser runs with Chromium's fake microphone fed a real spoken question,
  through live OllaBridge Cloud: speech detected with no button, Whisper
  transcribed it word for word ("Where is my next objective on the map? And
  which way should I drive?"); before the pre-roll it heard "Here is…".
  Exactly one question sent; 20 s of silence plus clicks sent none; stop
  released the microphone; 0 page errors.
- Not tested: a real room, game audio from TV speakers, or a real headset. The
  thresholds may need tuning on the owner's PC (`HF` constants).

## Plug-and-play robustness (2026-12-11)

- `UVCFrameSource`: after `DISCONNECT_AFTER` failed reads it reports
  "disconnected … reconnecting" and reopens the device every `RECONNECT_EVERY`
  reads (~2 s), keeping the cross-app lock; `reconnects` counts recoveries.
- Quick play polls `GET /guide/devices?video_only=1` every 3 s while visible and
  no session runs (names only, the card is not opened), so the tile follows the
  card being plugged in or out. Browser check: green 2.0 s after "plugging in".

## Knowledge in every language; bigger GTA V pack (2026-12-11)

- `knowledge.question_words`: accents stripped and common question words in
  it/es/fr/de/pt mapped to the English concepts the packs use (`_SYNONYMS`).
  Before, a non-English question matched no pack entry. Live: an Italian
  "Dove posso vedere un bel panorama?" retrieved City views and Mount Chiliad
  and the answer used them.
- `packs/gta_v.json`: 15 entries (was 7): HUD bars, wanted level, saving, phone,
  getting around, coast and countryside, city landmarks, activities. All
  spoiler "none", marked `gamepilot:guidance (check in game)`: verify each
  against the game during local tests and fix what differs.

## Related branches

- BOT-MMORPG-AI `ultimate` @ `a6f1385`: Premium AutoTeach M0/M1, simulator proof, OllaBridge gateway fixes (User-Agent for Cloudflare, route aliases), Claude Code connector with OllaBridge and SonicAgent tools. Evidence in `docs/premium-autoteach-m0-m1-evidence.md`.
- SonicAgent `ultimate` @ `b71a2ba`: admin sign-in on the Space UI to check/reveal the configured API key (`SONIC_ADMIN_PASSWORD`, off unless set). Deployed to the Space; the Admin button appears once that secret is set.
- OllaBridge #54 / Cloud #73: Guide consumes the OpenAI-compatible contract and `x_kind`/`x_source` model metadata. Gap: no per-request proof of the serving route beyond the returned model name.

## Next steps (in order)

1. **Owner hardware acceptance (U2):** Windows 11, PS5 → Elgato (record card model/firmware) → `gamepilot guide` → GTA V Story Mode then GTA VI. Check preview, unplug/replug, stop releases the card, Elgato utility open at the same time gives `device_unavailable`. Record resolution/refresh/HDR.
2. **Live model check (U3):** Ollama with a vision model (e.g. `qwen2.5vl:7b`) in strict local with the network off; then OllaBridge Cloud `homepilot-vision` with consent. Record p50/p95 latency and answer quality on 20 real frames.
3. **Live voice (U4a):** local SonicAgent compose image; fix the hosted Space key (use the new admin panel). Measure STT, vision, TTS-first-audio, end to end.
4. U4b streaming speech (`/v1/audio/stream-sessions`, `llm:false`), OBS WebSocket source, window-title capture for Remote Play.
5. Premium: add model metadata (read-only, from BOT ModelHub) once BOT exposes a stable read-only model endpoint.
6. Owner decisions: MIT vs Apache-2.0 metadata; auth for legacy `/command` routes; pin ruff in CI.

Rules that must hold: Guide stays read-only; no question reaches command/autopilot;
HDMI ≠ controller/telemetry; strict local never egresses; cloud vision and cloud
voice each need consent; no fabricated answers; no GTA VI compatibility claim
before owner hardware validation.
