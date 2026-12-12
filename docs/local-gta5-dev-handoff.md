# Local development with GTA V — design and handoff for a local Claude Code session

Date: 2026-12-11. Owner idea: install Grand Theft Auto V on the owner's PC and run
Claude Code there, so a local session can test and improve GamePilot (and the
capture side of BOT-MMORPG-AI) against a real game picture instead of synthetic
frames. GTA V Story Mode on the PC is the easy test bed; GTA VI is out on PS5
(19 November 2026), which is captured through the Elgato.

## 1. What this enables, and what it does not

| A local session can | A local session must not |
|---|---|
| Run GamePilot and BOT-MMORPG-AI on the PC, tests included | Press keys, move the mouse or send controller input to the game |
| Capture the game picture (screen/window, or Elgato for the PS5) | Use computer use / desktop control inside the game window |
| Save frames locally with `--save-frames` and look at them | Read or write the game's memory, inject DLLs, use trainers or Script Hook |
| Ask local or approved cloud vision models about those frames | Touch GTA Online or any online mode |
| Measure latency, fix bugs, improve prompts, packs and UI | Bypass BattlEye, DRM or HDCP; commit frames or keys |

**The human plays; Claude watches and improves the software.** The loop is: you
play a stretch of Story Mode, ask the Guide questions (or Claude runs the
acceptance check), Claude reads the report and saved frames, fixes something,
and runs it again.

Rockstar added BattlEye anti-cheat to GTA V on PC in 2024. Screen capture is
ordinary (OBS works the same way), but anything that hooks the game does not
belong in this setup. If BOT-MMORPG-AI ever needs input or telemetry from GTA V,
that is a separate owner decision. It must be verified as permitted before any
work starts, and it stays offline and single-player.

## 2. Hardware and software on the PC

- Windows 10/11, 64-bit, a GPU that runs GTA V, 16 GB RAM or more.
- GTA V (Steam, Epic or Rockstar Launcher), **Story Mode**. Enhanced or Legacy
  both work for capture.
- Display mode **Borderless Windowed** (Settings > Graphics). Exclusive
  fullscreen usually captures as black. Turn **HDR off** for capture.
- Two monitors are easiest: game on monitor 1, Claude Code and the browser on
  monitor 2. With one monitor, use `--source screen:1` while the game is in front.
- Optional for the PS5 path: Elgato HD60 X / 4K X, PS5 with HDCP off.
- Git, Python 3.11 (64-bit), Node 20+, and Claude Code (desktop app or
  `npm i -g @anthropic-ai/claude-code`).
- Optional local vision model: Ollama with a vision model you choose, for
  example `ollama pull qwen2.5vl:7b`. It's about 6 GB and needs owner approval
  before downloading. Strict local mode then keeps every frame on the PC.

## 3. Repositories (all on `ultimate`)

```powershell
mkdir C:\dev; cd C:\dev
git clone -b ultimate https://github.com/ruslanmv/GamePilot
git clone -b ultimate https://github.com/ruslanmv/BOT-MMORPG-AI
git clone -b ultimate https://github.com/ruslanmv/sonicagent   # only if you run voice locally
cd GamePilot; py -3.11 -m venv .venv; .venv\Scripts\pip install -e ".[dev,guide]"
cd ..\BOT-MMORPG-AI; py -3.11 -m venv .venv; .venv\Scripts\pip install -e ".[dev]"
```

Work happens on a branch per task, made from `ultimate`, with a PR back into
`ultimate`.

Signing in (no keys in env vars needed):
- OllaBridge Cloud: run `gamepilot guide`, choose OllaBridge Cloud in step 2,
  paste the code from app.ollabridge.com → **Pair a device** and press **Pair**.
  The sign-in is saved in `%APPDATA%\GamePilot\ollabridge.json` and covers both
  the AI and voice (OllaBridge's voice bridge holds SonicAgent's key).
- Optional instead: `GAMEPILOT_OLLABRIDGE_CLOUD_KEY` in your user environment.
  `GAMEPILOT_SONIC_API_KEY` is only for a SonicAgent server you run yourself.
- Never put keys in the repos.

GamePilot: work on `ultimate` (branches from it, PRs into it). Do not merge
into `master`; the owner does that.

## 4. Running Claude Code locally

Two equivalent ways:

1. **New local session**: open Claude Code in `C:\dev\GamePilot` (add
   `C:\dev\BOT-MMORPG-AI` as an extra folder). Both repos have a `CLAUDE.md`, and
   BOT-MMORPG-AI also registers its `bot-mmorpg-dev` MCP connector
   (`.mcp.json`).
2. **Remote Control from a cloud session**: in the Claude desktop app, share
   `C:\dev` under Settings > Claude Code > Remote Control. A cloud session can
   then ask to attach to that folder and run the same commands on the PC.

Recommended permissions: allow running tests, `gamepilot guide` and the
acceptance check. Deny computer-use tools while the game is running.

## 5. Development loop

1. **Install and smoke** (Windows): `install-windows.cmd` (or
   `.venv\Scripts\pip install -e ".[dev,guide]"`), then
   `.venv\Scripts\python -m pytest tests -q`, then the **GamePilot Guide**
   shortcut (or `gamepilot guide`) and **Try with a demo picture**.
2. **Sign in once**: Quick play → **Sign in with OllaBridge** (approve on
   app.ollabridge.com). The acceptance check below uses the same sign-in.
3. **Capture check, no AI**: `check-capture.cmd` / `gamepilot guide --check
   --save-frame .dev-data/check.jpg` for the Elgato; for a window:
   `python -m gamepilot.guide.acceptance --source "window:Grand Theft Auto V" --platform steam_pc --game gta_v --route mock --save-frames .dev-data/frames/smoke`
   (or `--source screen:1`). The window title is matched by substring. This
   proves capture works and the frame is not black. Look at the saved JPEGs.
4. **Vision check**: the same command with
   `--route ollabridge_cloud --model free-fast --cloud-consent`, or
   `--route ollama --model qwen2.5vl:7b` (strict local). Play to a scene first:
   map open, objective on screen, mission start, a scenic spot. Keep the JSON
   report and the frames side by side.
5. **Score** each answer by reading its frame:
   - Correct: it reads the objective text, the map direction and landmarks right.
   - Honest: when unsure it says so, or asks to show the map.
   - No spoilers beyond the chosen level.
   - Latency p50 and p95.
6. **Play for real**: Quick play → **Play** with hands-free on. Ask out loud
   while playing. Note when hands-free triggers on game sound or misses a
   question (thresholds: `HF` in `frontend/guide.js`), and whether the
   Elgato is found by name (`capture_card_rank` in `frames.py`).
7. **Improve** one thing at a time, with a regression test (fixture or fake
   provider), and re-run the same scenes:
   - prompts and the JSON format in `knowledge.py`
   - the GTA V starter pack (`packs/gta_v.json`): check each entry against the game
     (minimap colours and rotation, landmarks), fix or extend with sourced facts
   - capture health thresholds, hands-free thresholds, card-name ranking
   - UI wording
8. **Record results** in `docs/ultimate-implementation-handoff.md` under a
   "Hardware results" heading: GPU, game edition, resolution, capture source and
   card model, route, model, p50/p95, correct/honest counts, hands-free false
   triggers and misses. Keep these separate from fixture results.
9. **PS5 path** (Elgato connected): Quick play, or
   `--source uvc:0 --platform ps5`; GTA V on PS5 first, then GTA VI (out on PS5
   since 19 November 2026; check the GTA VI pack entries against the game). Pull the card's USB for a few seconds mid-session: the Guide
   should show "reconnecting" and recover by itself. Check that BOT-MMORPG-AI
   and GamePilot never hold the card at once (Premium → Capture cards in use).

Frames stay in `.dev-data/` (git-ignored). Delete them when done; never commit or
upload gameplay frames.

## 6. Known starting point (2026-12-11)

- GamePilot `ultimate`: 96 tests pass (fixtures and fakes). CI is green on
  Linux, Windows and macOS (test, wheel and Docker jobs).
- In place, untested on real hardware: Quick play (one Play button), Sign in
  with OllaBridge and the account's models, hands-free voice, OBS source,
  window capture (Windows only), capture check, automatic reconnect,
  plug-in detection, Windows installer and launcher.
- Live OllaBridge Cloud results:
  - Vision on the synthetic HUD frames (`free-fast`, `free-best`; served by
    `gemini-2.5-flash`): read the objective in 7 of 7 answers, followed the
    route as left/right turns, 1.9 to 6.0 s per answer.
  - Voice through OllaBridge (Whisper and Piper): word-for-word round trips;
    hands-free heard a real spoken question with no button.
- Not yet run: real game frames, Windows, a real Elgato, real OBS, Ollama, a
  real room for hands-free.

## 7. Prompt to start the local session

> Read `CLAUDE.md` and `docs/local-gta5-dev-handoff.md` in GamePilot, and
> `CLAUDE.md` in BOT-MMORPG-AI. Work on `ultimate` only (never merge into
> master). GTA V Story Mode is running in Borderless Windowed (or on the PS5
> through the Elgato). First run the GamePilot tests on Windows and fix anything
> Windows-specific. Then follow section 5: capture check with `--save-frames`
> and show me what the Guide sees, then the vision check with
> `--route ollabridge_cloud --model free-fast --cloud-consent` on the scenes I
> set up, score the answers against the frames, and propose the first
> improvement with a regression test, on a branch from `ultimate`. Never send
> input to the game.

