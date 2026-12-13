# Companion v1 — threat model (M0)

Baseline: `ultimate` at `6219fa0` (2026-12-12). Desktop Guide tests: 101 passed,
1 skipped (`python -m pytest tests -q`); `black --check` and `ruff check` on
`gamepilot/guide` and `tests/test_guide.py` clean. Baseline desktop screenshots:
`docs/companion-v1/baseline/`.

## Assets

| Asset | Where it lives | Must never |
|---|---|---|
| Game frames (capture card, screen, window, OBS) | PC memory, one request at a time | be saved, or leave the PC without the player's OK |
| Microphone audio (desktop or phone) | PC/phone memory per question | be streamed continuously, saved, or sent to the cloud without the player's OK |
| OllaBridge / provider / voice keys | PC sidecar (server-side) | reach the browser, the phone, URLs, logs or localStorage |
| Phone device credential | Phone secure storage; PC keeps only a hash | be long-lived in a QR, reused after revoke |
| Game controls, desktop input, legacy `/command` routes | Not reachable from the Guide | be callable from the Guide or the phone |

## Trust boundaries

1. **Browser ↔ Guide service** (existing): loopback only, Origin/Host guard, no
   CORS. Unchanged by this work.
2. **Guide ↔ providers** (existing): strict-local blocks non-loopback; cloud needs
   consent per session.
3. **Phone ↔ PC mobile gateway** (new, P1): a *separate* server, off by default,
   bound only to a chosen private-LAN address, TLS with a host certificate whose
   fingerprint is pinned through the QR code, one-time pairing code with PC
   approval, per-device scoped tokens, allowlisted companion endpoints only.
4. **Model output / pack text / screen text / speech** → untrusted data. Never
   executed, never turned into URLs or tool calls; rendered with `textContent`;
   schema- and length-checked.

## Threats and controls

| # | Threat | Control | Test |
|---|---|---|---|
| T1 | Someone on the Wi-Fi pairs a phone | Short-lived single-use high-entropy code, shown only on the PC; PC owner must approve the named device; rate limit on attempts | wrong / expired / reused code, approval required |
| T2 | Man-in-the-middle on the LAN | TLS; the QR carries the certificate SHA-256 fingerprint; the client refuses any other certificate (no "accept anyway") | host mismatch test |
| T3 | Stolen or old phone keeps access | Device tokens are scoped, expire, can be revoked from the PC; PC stores only a hash | revoked/expired token refused |
| T4 | Phone reaches game input or the desktop | Gateway exposes only status / ask / cancel / replay / mic lease / disconnect; no proxy, no legacy routes; Guide never imports executor/autopilot (existing architecture test) | unknown route 404, legacy routes absent |
| T5 | Gateway exposed to the internet | Off by default; binds one private address (RFC 1918 / link-local), refuses public or wildcard addresses; no UPnP, relay or discovery | public/wildcard bind refused |
| T6 | Prompt injection via HUD text, speech, packs or model output | System prompt marks them as data; server-side JSON schema; retrieved ids must be ones we supplied; companion voice commands parsed locally before any model | malicious question / malformed output tests |
| T7 | Cloud upload without consent | Strict-local default; per-route consent; phone cannot change routing, secrets or privacy settings | phone settings change refused |
| T8 | Two microphones at once / stale answers played | One microphone lease; cancel/stop drops in-flight replies; desktop stop is authoritative | lease and stop tests |
| T9 | Online-mode assistance | Single-player confirmation; online/unknown mode pauses gameplay help; HDMI alone never "proves" mode | session policy tests |
| T10 | Untrusted model files | Only reviewed models with checksum/licence/evaluation; `weights_only` loading; never auto-activated | ModelHub contract tests |

## Out of scope / not claimed

No remote access over the internet, no background or locked-screen listening on
phones, no GTA VI "ready" label before the owner's real PS5 + Elgato test, no
compliance claims from mockups.
