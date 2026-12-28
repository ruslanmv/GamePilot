# Set up any game

![The Games screen](images/games-setup.png)

GamePilot is your control center. Open **Games** in the menu:

1. **Pick your game.** Type its name and press Find.
2. **Save its wiki.** It is stored on your PC. After that it works without internet.
3. **Get ready.** Ask a question, or press *Show what to know first* and tick off what you know.
4. **Play.** Ask the AI Guide while you play.

## Three apps, three jobs

| App | Its job |
|---|---|
| **GamePilot** | The companion: chat about your game, talk and listen, watch the screen, plan. It never presses a key for this. |
| **[WebClone](https://github.com/ruslanmv/webclone)** | Finds and saves the game's wiki. |
| **[BOT-MMORPG-AI](https://github.com/ruslanmv/BOT-MMORPG-AI)** | Records, trains and plays. |

Each one is a separate app. GamePilot works without the other two.

## What you need

**WebClone.** Install [uv](https://docs.astral.sh/uv/), then run this in a terminal:

```bash
uv tool install "webclone[mcp] @ git+https://github.com/ruslanmv/webclone@ultimate"
```

**BOT-MMORPG-AI** (only if you want to teach an AI). Press *Install* on the card *Teach your own AI*. It opens the
official download. Run the setup file and come back: the button now says *Open*. A wiki you saved in GamePilot is also in
BOT-MMORPG-AI under Settings, because both use the same folder.

## Your own AI

The card *Teach your own AI* shows your trainings: which round is running, and how often your AI was right in its test.
You can also ask the Guide: "How is my training going?" GamePilot only looks. You train and play in BOT-MMORPG-AI.

## Good to know

- A wiki can be wrong or old, so the Guide calls it "unverified" and shows the link.
- With "no spoilers" the Guide does not use the wiki, because a wiki tells the whole story.
- If a site says its pages are not for AI, you can still read them here, but the Guide does not get them.
- "The wiki asks us to slow down": what was saved stays. Wait ten minutes and press the button again.

## With Claude Code or Codex

Your coding assistant can use the same saved wikis:

```bash
claude mcp add webclone -- webclone-mcp
codex mcp add webclone -- webclone-mcp
```

## For developers

- `gamepilot/mcp_client/` starts `webclone-mcp` and talks MCP over stdio. It gets no GamePilot keys or tokens.
  `GAMEPILOT_WEBCLONE_MCP` names another program file.
- `gamepilot/planner/` writes `~/.gamepilot/setups/<game>.json` (`gamepilot.setup/1`: game, goal, wiki, steps).
  BOT-MMORPG-AI does not read it today.
- `gamepilot/executors/bot_mmorpg.py` finds BOT-MMORPG-AI by its installer's registry entry, or by
  `GAMEPILOT_BOT_MMORPG`. It sends the app no commands.
- `gamepilot/executors/bot_records.py` reads the training records in `%LOCALAPPDATA%\com.bot.mmorpg.ai\premium\jobs`
  (or `GAMEPILOT_BOT_MMORPG_DATA`). **Never start that app's backend from here:** a second one marks a running training
  as interrupted. **Never open a record that is in use:** on Windows
  that makes the app's save fail and ends its training. A record is opened only after 20 quiet seconds, once per change;
  until then the card says "Working right now" or shows the last known round.
- When you ask about your AI, the names and scores of your last three trainings go to the AI you chose for the Guide.
- Checks: `tests/test_control_center.py` (pretend WebClone, no network) `tests/test_bot_records.py`,
  `devtools/ui_checks/games_setup.js` (real WebClone) and `devtools/ui_checks/my_ai_card.js`.
