# GamePilot — guide for Claude Code

GamePilot is a gaming companion. The part under active development is the
**AI Guide** (`gamepilot/guide/`, `/guide/*`, `frontend/guide.*`): a read-only
assistant that watches a capture card, screen or demo frame and answers
spoken or typed questions. Development branch: `ultimate` (branch from it, PRs
into it; never merge into `master` or `main`, the owner does that).

## Who reads the README

Players are young people, mostly teenagers (about 15). Every README and
player-facing text: plain words, no jargon, pictures first, short sentences.
Keep the original README text as it is on `master`; add new things as a short
section at the end.

## Rules that must not regress

- The Guide is read-only. It never imports or calls the autopilot, executor,
  input drivers or `/command`, `/stop`, `/resume` (tests enforce this). Never send
  keyboard, mouse or controller input to a game from this repo or from a Claude
  session, and never attach to or read a game's process memory.
- HDMI capture gives video and audio only: no controller data, telemetry or
  console control.
- Single-player only. Never automate or assist in GTA Online or any online mode;
  do not bypass anti-cheat, DRM or HDCP.
- Strict local mode never sends frames or audio off the PC. Cloud vision and
  cloud voice each need explicit consent. Errors are shown, never replaced by an
  invented answer, and a provider is never silently swapped.
- Keys stay server-side (`GAMEPILOT_*` env vars) and are never printed,
  committed or sent to the browser.
- One owner per capture card across apps (`capture_lock.py`, shared verbatim with
  BOT-MMORPG-AI). Keep both copies identical.
- No paid API calls, merges to master, releases or deploys without the owner.

## Commands

- Install: `python -m venv .venv` then `.venv/Scripts/pip install -e ".[dev,guide]"`
  (Windows) or `.venv/bin/pip ...` (Linux/macOS).
- Tests: `python -m pytest tests -q`. Lint the Guide (CI gate):
  `black --check gamepilot/guide tests/test_guide.py` and
  `ruff check gamepilot/guide tests/test_guide.py`. The rest of the repo has
  existing findings; don't mass-reformat.
- Run the app: `gamepilot guide` (opens http://127.0.0.1:8000/app#guide).
- Acceptance check (same code path as the app, prints JSON):
  `python -m gamepilot.guide.acceptance --source "window:Grand Theft Auto V" --platform steam_pc --game gta_v --route ollama --model <vision model> --save-frames .dev-data/frames`
  Then look at `.dev-data/frames/qNN.jpg` next to each answer in the report.
  `--save-frames` is for local development only; frames are never saved otherwise.

## Layout

- `gamepilot/guide/frames.py`: fixture, UVC (Elgato / OBS Virtual Camera) and screen
  sources, health checks, device lock. `capture_lock.py`: cross-app lock.
- `providers.py`: Ollama, OllaBridge Local/Cloud, OpenAI, Gemini, Claude, demo.
- `knowledge.py` + `packs/*.json`: small curated game packs, spoiler filter, prompts.
- `voice.py`: SonicAgent STT/TTS. `session.py`: lifecycle. `api.py`: routes + guard.
- `premium.py`: read-only AutoTeach status, capture owners, shared contracts.
- `acceptance.py`: the acceptance check above.
- **Control center** (`docs/control-center.md`): `gamepilot/mcp_client/` (WebClone over MCP: the only wiki code, never
  scrape here), `gamepilot/planner/` (checklist, setup file, `/games/*` routes), `gamepilot/executors/bot_mmorpg.py`
  (finds, opens or points to BOT-MMORPG-AI; never controls it), `frontend/games.js`. BOT-MMORPG-AI is never changed
  or copied from here. UI check: `devtools/ui_checks/games_setup.js`.
- **Chat tab** (`docs/companion-chat.md`): `frontend/companion.js|css` and `bit3d.js` (Bit the robot, our own design, three.js in
  `vendor/three`; the animated flat SVG Bit is the default (owner, 2026-12-28), 3D is picked in Settings; moods come from the answer's `mood`; film: `devtools/ui_checks/bit_film.js`). It shows the same session as the AI Guide through `gp:*` page events from `guide.js`: one
  conversation, one microphone, one card. Without a picture the source is `none` and `observed` is always empty.
  `/guide/look` swaps the picture, `/guide/coach` gives a tip. UI check: `devtools/ui_checks/companion_chat.js`.
- **Who does what (owner, 2026-12-28):** companion features (chat with the game, voice, speaking, listening, media) are
  built in GamePilot; making models and running bots is BOT-MMORPG-AI's job. GamePilot's existing screens, Autopilot
  and models included, stay as they are.
- Docs: `docs/ultimate-guide-setup.md`, `docs/ultimate-implementation-handoff.md`,
  `docs/local-gta5-dev-handoff.md`.

Add a regression test with every fix. Report hardware results separately from
fixture results.
