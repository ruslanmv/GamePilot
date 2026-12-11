"""GamePilot Guide: a read-only voice and vision companion.

The Guide watches one explicitly selected capture source (for example a PS5
through an Elgato HDMI capture card), answers the player's spoken or typed
questions about the current scene, and speaks the answer. The player keeps the
controller and full control of the game.

Isolation rules, enforced by tests:

* This package never imports the executor, input driver, autopilot,
  ``pynput`` or the command parser, and never calls ``/command``, ``/stop``
  or ``/resume``.
* One capture owner at a time; stopping a session releases the device and
  clears frames and conversation from memory.
* No silent fallback between providers. Cloud vision and cloud voice each
  need their own explicit consent.

Parts of the capture-health and gateway contracts are adapted from
BOT-MMORPG-AI (Apache-2.0, https://github.com/ruslanmv/BOT-MMORPG-AI,
``src/bot_mmorpg/plugins/platform_bridge`` and ``ai_training/gateway.py``).
"""

GUIDE_VERSION = "0.1.0"
