# GamePilot UI checks (development only)

Playwright scripts that drive the real GamePilot app in Chromium against a running
server. Run from the repository root; screenshots go to `$OUT` (default `/tmp/ui-checks`).

```bash
.venv/bin/python -m uvicorn gamepilot.app.api.server:app --host 127.0.0.1 --port 8611 &
OUT=/tmp/ui-checks node devtools/ui_checks/gp_shots.js http://127.0.0.1:8611 /tmp/ui-checks base
```

| Script | What it does |
|---|---|
| `gp_shots.js` | Desktop screenshots (dashboard, Guide, autopilot, safety, models) for before/after pixel comparison |
| `gp_cmd.js` | Voice commands in the Guide (repeat, mute/unmute, online-mode pause) on the demo session |
| `gp_mobile.js` | Phone companion end to end: Link phone on the PC, QR link, phone pairing, Allow, ask, remove. Start the server with `GAMEPILOT_MOBILE_DEV_LOOPBACK=1` (loopback is for development only) |
| `gp_e2e.js`, `gp_e2e_check.js` | Guide setup → ask → stop, no outside requests |
| `quick_e2e.js`, `quick_shot.js` | Quick Play flow and screenshots |
| `ob_pair_e2e.js`, `ob_voice_e2e.js`, `signin_e2e.js` + `fake_ob_server.py` | OllaBridge pairing, sign-in and voice against a local fake OllaBridge |
| `obs_e2e.js` + `run_fake_obs.py` | OBS Studio source against the fake OBS (tests/fake_obs.py) |
| `handsfree_e2e.js`, `handsfree_quiet.js`, `speech_chain.js`, `italian_e2e.js` | Hands-free voice, quiet room, sentence-by-sentence speech, Italian UI |
| `hotplug_e2e.js` | Capture device unplug/replug handling |
| `premium_e2e.js`, `premium_models.js` | Premium panel: AutoTeach status and model history from BOT-MMORPG-AI |

Hardware results (Elgato, PS5, phones) are reported separately from these fixture checks.
