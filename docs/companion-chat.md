# Chat with Bit, your gaming buddy

![The Chat tab](images/companion-chat.png)

Bit is a little robot who keeps you company while you play. Pick your game, then type or talk.
You play. Bit helps. **Bit never touches your controller.**

## Start

1. Open GamePilot and press **Chat**.
2. Pick your game. Not in the list? Choose *Another game* and type its name.
3. Sign in with OllaBridge. That gives Bit a brain and a voice. No account? *Try the demo* shows how it works.
4. Press **Wake Bit up** and say hi.

Hold the microphone to talk, or switch on hands-free and just speak. Use headphones, so Bit does not hear the game.

## Let Bit see your PS5

You need an Elgato (or another capture card) and two HDMI cables.

1. PS5 → Elgato: HDMI into **IN**.
2. Elgato **OUT** → TV: HDMI.
3. Elgato → PC: USB.
4. On the PS5: **Settings → System → HDMI → Enable HDCP: off**.
5. Close Elgato's own app and OBS.
6. In the chat: **Show my game**, pick the card, **Connect**.

No capture card? Open the official **PS Remote Play** on your PC and pick its window. PC games work the same way.

Now ask: *What should I do now? Read my mission to me. Where do I go?*
**Coach me** gives you a tip about once a minute, without asking. It stays quiet when it has nothing useful to say.

## Two looks

Bit starts in **2D**. Want it shiny? Open **Settings** and pick **3D**. Both are animated. 2D is lighter for slower PCs.

## Good to know

- Bit can be wrong. Open **How do you know?** to see what it saw and what it only guessed.
- New games have few guides yet. Save a wiki in **Games** and Bit can look things up in it.
- Story mode only. Bit does not help in online modes.
- Pictures are sent only after *Show my game*, one with each question or tip. GamePilot does not save them.
- Coach me uses more of your AI account: up to 60 pictures an hour. It is off until you switch it on.

## For developers

One session, two views: the Chat tab and the AI Guide share the conversation, microphone and capture card.
`POST /guide/session` with `source.kind = "none"` and `buddy = true` starts a chat without a picture, `POST /guide/look`
swaps the picture, `POST /guide/coach` returns a tip or null. Every answer has a `mood` for the face. The mouth follows
the loudness of the voice that is playing. Voice: SonicAgent, directly or through OllaBridge Cloud.
Bit is drawn live in 3D (`frontend/bit3d.js`, three.js, MIT). It draws at most 30 pictures a second while the game is in
front and none while the Chat tab is hidden. BOT-MMORPG-AI is not needed for any of this: GamePilot reads the capture card itself.
