# GamePilot Guide — setup, compatibility and limits

GamePilot Guide is a read-only gaming companion. It watches the video from your
capture card, and when you ask a question (spoken or typed) it answers from the
current frame and a small game knowledge pack, out loud and as a caption.
**You keep the controller.** The Guide has no input, command or autopilot path:
it cannot press buttons, move the camera or start the autopilot.

![Step 1](images/ultimate/step1-source.png)
![Playing](images/ultimate/play-answer.png)


## Quick start (Windows, PS5 + Elgato)

1. Install Python 3.12 (python.org, tick *Add python.exe to PATH*).
2. Get the `ultimate` branch and double-click `install-windows.cmd`. It makes a
   `.venv`, installs `gamepilot[guide]` and puts a **GamePilot Guide** shortcut
   on the desktop.
3. PS5 → Elgato HDMI IN, Elgato HDMI OUT → TV, Elgato USB → PC; HDCP off on the
   PS5.
4. Start **GamePilot Guide**. **Quick play** checks three things and enables
   **Play** when all are green: the capture card (found by name), the
   OllaBridge Cloud sign-in (pairing code, once per PC) and your consent to send
   screenshots and voice to OllaBridge Cloud (remembered on this PC, untick to
   withdraw). Play uses the `free-fast` route and OllaBridge voice.
   The capture-card tile updates by itself when you plug the card in or out
   (no need to press Find again). If the card drops out during a session (USB
   hiccup, cable bumped, PS5 in rest mode), the Guide keeps the card reserved
   and reconnects by itself every ~2 s; the play screen shows "reconnecting"
   until frames come back.
5. Not sure the card works? Double-click `check-capture.cmd` (or run
   `gamepilot guide --check`): it opens the card for 3 seconds with no AI and
   prints resolution, frames per second and a fix for a black, frozen, slow or
   low-resolution picture.
6. **Try with a demo picture** works with nothing set up (offline demo reader
   when not signed in). **Advanced setup** has every other option.

## 1. Install (Windows first; Linux/macOS work the same way)

Requirements: Python 3.10+ (64-bit), no GPU needed for the Guide itself.

```powershell
py -3.11 -m venv %USERPROFILE%\gamepilot-venv
%USERPROFILE%\gamepilot-venv\Scripts\activate
pip install "gamepilot[guide] @ git+https://github.com/ruslanmv/GamePilot@ultimate"
gamepilot guide            # opens http://127.0.0.1:8000/app#guide
```

From a checkout: `pip install -e ".[guide]"` then `gamepilot guide`.

The `guide` extra installs only OpenCV (headless), MSS screen capture and, on
Windows, `pygrabber` to list DirectShow device names. It does not install
torch. Nothing is downloaded at launch and the UI loads no external assets
(icons and fonts are bundled).

The server binds to `127.0.0.1`. The Guide API refuses non-loopback clients,
cross-site requests and requests without its own header; do not expose it on
your network.

Uninstall: delete the virtualenv. The only other state is the lock folder
`%LOCALAPPDATA%\GamePilot\locks` (or `~/.gamepilot/locks`).

## 2. Connect a PS5 through an Elgato card

1. PS5 HDMI OUT → Elgato **HDMI IN**. Elgato **HDMI OUT** → TV/monitor (passthrough, so you play on the TV with no lag).
2. Elgato USB → PC (a USB 3 port for 4K60 cards).
3. On the PS5: Settings → System → HDMI → turn **Enable HDCP** off. With HDCP on, the card shows a black picture; the Guide reports `black frame` / `no signal`.
4. Close Elgato 4K Capture Utility, Camera Hub and OBS if they are using the card. Only one app can own the card; the Guide reports `device_unavailable` otherwise.
5. In the Guide: **Platform** PlayStation 5, **Game** Grand Theft Auto VI, **Capture source** → *Find devices* → pick the Elgato entry.

Alternatives:
- **OBS (recommended if you already use OBS)**: keep OBS owning the card. In OBS
  open **Tools → WebSocket Server Settings**, tick **Enable WebSocket server**
  (port 4455) and copy the password from **Show Connect Info**. In GamePilot pick
  **OBS Studio** as the capture source, paste the password and press **Connect
  to OBS**; then choose *Program* (whatever OBS outputs) or one scene or source.
  The Guide only asks OBS for screenshots: it never starts streams or
  recordings, switches scenes or changes settings, and connects only to OBS on
  this PC. `GAMEPILOT_OBS_PASSWORD` can hold the password instead.
- **OBS Virtual Camera** still works too: start it in OBS and select
  "OBS Virtual Camera" as the capture source.
- **Official PS Remote Play** on the same PC: choose *Window: PS Remote Play* (Windows), or *Screen* capture of its monitor.
- **Steam/PC**: choose the game's *Window* (run it Borderless Windowed; exclusive fullscreen often captures black), or *Screen* capture of its monitor. The window must stay visible on screen; the Guide reads screen pixels and never hooks the game.
- **Switch / Switch 2**: dock HDMI → capture card, as above. Switch Lite has no TV output.

HDMI carries video and audio only. The Guide never assumes controller input,
telemetry or a console control API.

## 3. Choose the AI

| Route | Where it runs | What you set | Notes |
|---|---|---|---|
| Demo | this PC | nothing | Synthetic frames and a rule-based answer, labeled **DEMO FRAME — NOT LIVE**. |
| Ollama | this PC (`127.0.0.1:11434`) | a vision model you already pulled, e.g. `ollama pull qwen2.5vl:7b` or `llava:7b` | Strict local allowed. |
| OllaBridge Local | this PC (`127.0.0.1:11435/v1`) | model id | Strict local allowed; preflight requires the model to be served by local Ollama. |
| OllaBridge Cloud | `app.ollabridge.com` | model or route (e.g. `homepilot-vision`, `free-best`), server key `GAMEPILOT_OLLABRIDGE_CLOUD_KEY` | Needs the cloud consent box. Route aliases may be answered by another upstream model; the answer shows which. |
| OpenAI / Gemini / Claude | vendor | model id, server key `GAMEPILOT_OPENAI_API_KEY` / `GAMEPILOT_GEMINI_API_KEY` / `GAMEPILOT_ANTHROPIC_API_KEY` | Needs the cloud consent box. Paid. |

There is no default model: pick one explicitly. **Run checks** sends one small
synthetic image to prove the model really accepts images before the session
starts.

**Strict local mode** (on by default) refuses every cloud route and every
non-loopback address, checks DNS at call time, and ignores proxy settings, so
frames and audio cannot leave the PC. Errors are shown as errors; the Guide
never invents an answer or silently switches provider.

Keys are read from server-side environment variables (set them before
`gamepilot guide`), or can be pasted in step 2 for the current session only.
They are not stored and never returned to the browser.

## 4. Voice

Speech uses [SonicAgent](https://github.com/ruslanmv/sonicagent) (Whisper Tiny
STT and Piper TTS on CPU). Pick the **Speech service** in step 2:

- **OllaBridge Cloud (easiest).** If OllaBridge Cloud is your AI, GamePilot
  picks this automatically and turns voice on. It uses the same OllaBridge
  sign-in as the AI (see "Signing in to OllaBridge Cloud" below) and OllaBridge Cloud's voice bridge
  (`/v1/voice/*`), the same one the 3D Avatar Chatbot uses. SonicAgent's own
  service key stays on OllaBridge Cloud: you never need it in GamePilot. Strict
  local must be off and you tick the voice consent ("send my voice to OllaBridge
  Cloud and SonicAgent for transcription").
- **SonicAgent on this PC.** Run SonicAgent's voice image from
  `hf/docker-compose.yml` on `http://127.0.0.1:8000`; if GamePilot also uses 8000,
  start GamePilot with `gamepilot guide --port 8010`. Set
  `GAMEPILOT_SONIC_API_KEY` to the service's `SONIC_API_KEY`. Works in strict local.
- **Your own SonicAgent over HTTPS:** strict local off, the separate voice
  consent, and its key.

### Signing in to OllaBridge Cloud

**Sign in with OllaBridge** (Quick play, *OllaBridge account* tile): GamePilot
shows a code and opens app.ollabridge.com in a new tab. Approve there (log in
first if asked, then type the code). GamePilot notices within two seconds,
keeps the key on this PC and lists **your AI models** from the account: free
routes first, Free Fast pre-selected, routes that may fall back to paid
providers marked, and the ones already checked on game screenshots marked
"reads game screens". The choice is remembered.

Have a code from the website instead? Press **Have a pairing code?**:

1. On https://app.ollabridge.com open **Pair a device** and copy the code
   (for example `TEYF-6221`; it is valid for about 10 minutes).
2. In GamePilot step 2, choose **OllaBridge Cloud**, paste the code under
   **Sign in to OllaBridge Cloud** and press **Pair**.

That is all: the AI and voice both use this sign-in, and it is remembered on
this PC (a private file in `%APPDATA%\GamePilot\ollabridge.json`, or
`~/.config/gamepilot/` on Linux/macOS; `GAMEPILOT_STATE_DIR` overrides). The
device token never goes to the browser. **Sign out** deletes it. Pasting an
OllaBridge API key, or setting `GAMEPILOT_OLLABRIDGE_CLOUD_KEY`, still works
instead (an env key wins over pairing).

**Language:** pick it in Quick play (English, Italiano, Español, Français,
Deutsch, Português). Answers are written in that language and spoken with the
voice service's preset voice for it (for Italian `it_IT-paola-medium`),
unless you pick a voice in Advanced setup. Without this the service used its
English voice for every language.

Answers are spoken sentence by sentence: the first sentence plays while the
next is prepared.

**Hands-free** (on by default from Quick play, or the *Hands-free* button on
the play screen): just talk. The page measures the microphone level against
the room's background noise, records when you start speaking (keeping the
0.6 s before, so the first word is not cut) and sends the question after about
0.9 s of quiet, as a 16 kHz WAV. Nothing is sent while nobody speaks; coughs and
clicks shorter than 0.35 s are dropped; listening pauses while the Guide is
thinking or talking, so it does not answer itself. The level meter shows the
microphone is live; turning hands-free off or stopping the Guide releases it.
Use a headset or keep the TV quiet near the microphone, or a loud game scene
can count as speech.

Push-to-talk: hold the button or **Space**. Recording stops at 14 s. Answers
play through the speaker you pick (Chrome/Edge support output selection); the
caption is always shown. Mute, Cancel and Clear conversation are on the play
screen. The microphone is never on unless you hold the button. Without voice,
type the question.

## 5. Premium area (advanced; no billing)

Open **Premium · advanced** under the Guide setup. "Premium" is only a label for
advanced features; there is nothing to buy.

- **AutoTeach (BOT-MMORPG-AI):** read-only status of the BOT-MMORPG-AI app on this
  PC: plugin version, training jobs by state, and the latest model ready for
  review. Enter the app's local address and token, or set `GAMEPILOT_BOTMMO_URL`
  and `GAMEPILOT_BOTMMO_TOKEN` before `gamepilot guide`. Only loopback `http` is
  accepted, and the Guide only reads (`GET /premium/status`, `GET /premium/jobs`).
  Planning, approval, training and model activation stay in BOT-MMORPG-AI.
- **Capture cards in use:** which app holds which card. GamePilot and BOT-MMORPG-AI
  share the `capture-ownership/1` lock (folder `%LOCALAPPDATA%\GameCaptureLocks`,
  or `~/.cache/gamecapture-locks`; override with `GAMECAPTURE_LOCK_DIR`), so they
  never open the same card at once. The lock is released automatically if an app
  crashes.
- **Shared contracts:** `/guide/premium/contracts` lists the frame format, capture
  ownership, HDMI capabilities (video and audio only), games and AI routes.

![Premium](images/ultimate/premium.png)

## 6. Compatibility

Synthetic and real-hardware results are kept separate.

| Item | Synthetic / fixture tests | Real hardware |
|---|---|---|
| Guide session, ask, cancel, stop, history, Premium | 62 pytest passed (Linux) | — |
| UVC capture (OpenCV), disconnect, stale/black frame, reconnect errors, device release | fake camera tests | **Not tested**: no Elgato card available |
| Cross-app capture lock (capture-ownership/1) | tested across processes, and GamePilot ↔ BOT-MMORPG-AI with both real code bases (Linux `fcntl`) | Windows `msvcrt` path not run |
| AutoTeach status | fake sidecar tests; browser run against the real BOT-MMORPG-AI sidecar with demo jobs | — |
| Screen capture (MSS) | not covered by tests | not tested |
| PS5 + Elgato HD60 X / 4K X / 4K60 Pro, GTA VI | — | **Not tested**. No compatibility claim until owner acceptance. |
| OllaBridge Cloud vision | contract tests with a fake server | Earlier live check from BOT-MMORPG-AI: `homepilot-vision`, `free-best`, `free-fast` passed an image probe (served by `gemini-2.5-flash`). Not re-run from GamePilot. |
| Ollama / OllaBridge Local / OpenAI / Gemini / Claude | payload and error-mapping tests | not run live |
| Voice through OllaBridge Cloud | recorded live bridge responses replayed in tests | **Live 2026-12-11:** status, 23 English voices, Piper speech 1.3 s, Whisper round trip word for word 1.4 s; browser run with `free-fast` vision: checks ready, spoken two-sentence answer, 0 page errors |
| SonicAgent STT/TTS (direct) | SonicAgent's real API with fake engines, recorded and replayed | real models not run directly |
| Browser UI | Playwright, Chromium, Linux: 0 page errors, 0 external requests, 0 command/autopilot calls | Windows Edge/Chrome not run |
| Wheel install outside checkout | built and run on Linux | Windows job added to CI, not run yet |

## 7. Known limitations

- No real capture card, console, Windows machine or live model was used to test this release. The first success criterion (PS5 → Elgato → spoken GTA VI answer) still needs a run on owner hardware.
- Knowledge packs are small, spoiler-free starter packs: GTA V Story Mode has 15 entries (HUD, wanted level, saving, phone, travel, scenic places, activities); GTA VI has 10 (Leonida's six regions, the protagonists, exploring). Entries are marked "check in game" and need checking during local tests; answers rely mostly on what is on screen. Questions in Italian, Spanish, French, German and Portuguese find the same entries.
- GTA VI came out on PS5 on 19 November 2026 (PlayStation Store). No PC release is announced, so GTA VI on Steam/PC stays refused until one is verified.
- Mission hints come from the model reading the screen. If the objective or map isn't visible, the Guide asks you to show it, not guess.
- OBS WebSocket capture is tested against a protocol-accurate fake OBS server, not a real OBS yet. A frame takes one screenshot request (fine for questions, not for video).
- Window capture (by title) is Windows-only and untested on real Windows; it needs the window visible, not covered or minimized.
- Voice is record → transcribe → answer → speak, with the answer spoken sentence by sentence. Streaming speech-to-text is not used: the speech service has no partial results, so it would save only ~0.1 s (measured; see the handoff).
- OllaBridge cannot yet prove per request which upstream served an answer beyond the returned model name (OllaBridge #54 gap).
- The legacy `/command`, `/stop`, `/resume` routes still have no authentication; they are now loopback-bound with loopback-only CORS, and the Guide never calls them.
- `pyproject.toml` says MIT while `LICENSE` is Apache-2.0. This needs an owner decision.
- Dashboard, Autopilot and other non-Guide screens still show illustrative data; the sidebar now shows the real Guide status.

## 8. Troubleshooting

| Message | Fix |
|---|---|
| `device_busy` | BOT-MMORPG-AI or another GamePilot session holds the card (see Premium → Capture cards in use). Close it there, or let OBS own the card and pick the OBS Studio source. |
| `device_unavailable` | Another app (Elgato utility, OBS, Camera Hub) owns the card. Close it, or if OBS has it, pick the OBS Studio source. |
| `obs_unreachable` / `obs_auth_failed` | Enable the WebSocket server in OBS (Tools → WebSocket Server Settings) and copy the password from Show Connect Info. |
| `preflight_failed` | Start re-checks the AI you chose; the message says what is missing (model not listed, not local Ollama, can't read images). |
| `no_signal` / black frame | HDCP on, PS5 in rest mode, or wrong HDMI input. |
| `stale_frame` / `disconnected` | USB cable or port; replug and press *Start* again. |
| `no_image_support` | The chosen model is text-only. Pick a vision model. |
| `strict_local` | You chose a cloud route with strict local on. |
| `unauthorized` | Key missing or wrong in the server environment. |
| `provider_unavailable` | Model server down or busy (free cloud tiers rate-limit). |
