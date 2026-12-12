# GamePilot Companion v1 — implementation specification for Claude Code

## Product vision

**Your gaming Alexa: you play, GamePilot listens and guides.** Make the existing Guide a simple, reliable, read-only gaming companion. Prioritize GTA VI Story Mode on PS5 with Elgato, use GTA V Story Mode for development, and add Xbox Series X|S after separate verification. Preserve generic supported capture routes. Desktop works standalone; optional iOS/Android phone links to the PC, receives spoken answers and controls the companion only, never the game or desktop. No autonomous gameplay, controller injection, memory access, hooks, game mods, protection bypasses, online-mode assistance, forced account or new paid services. Respect game ratings and applicable age requirements; do not market an adult-rated title to minors.

Work incrementally on this branch targeting ultimate; no automatic merge. This is a design brief, not implemented or certified software.

## Baseline and evidence

Reviewed ultimate at 6219fa073e2ade982aeee5eb439c92cf914c18de on 2026-12-12:
- README and docs/ultimate-implementation-handoff.md describe a working read-only Guide, capture lock, provider preflight, voice and Quick Play. Handoff reports 62 tests passed and 2 skipped at its documented snapshot, browser fixture checks, demo vision 7/7 objective answers, 1.9–6.0 s vision latency (free-fast median 3 s), one 503, live cloud speech tests and fake microphone tests. Historical author-reported results, not current independent hardware measurements.
- guide/session.py uses one fresh image per ask, one concurrent question, six memory turns; knowledge.py passes four prior turns and retrieves up to three keyword-scored entries; packs/gta_vi.json has ten starter entries, not a mission atlas.
- frontend/guide.js already has Quick Play, local/browser hands-free voice and controls. Improve rather than duplicate. guide/providers.py includes local/cloud routes and preflight; guide/premium.py exposes read-only BOT-MMORPG-AI status/history, not live inference integration.
- Real console/Windows, room audio, real local models and real OBS acceptance remain unverified in reviewed evidence. Verify later fixes and CI. Existing desktop Guide uses loopback-only server; never simply expose it to LAN.

## Visual references

| Quick Play | Active companion |
| --- | --- |
| ![Quick Play](01-quick-play.svg) | ![Live companion](02-live-companion.svg) |
| **AI and voice settings** | **Recovery** |
| ![Settings](03-settings.svg) | ![Recovery](04-recovery.svg) |

![Optional mobile companion — pairing, talk, answer](05-mobile-companion.svg)

## P0 — Make the existing companion dependable first

### 1. Product and UX

Default route opens Play. Three top-level destinations: Play, Settings, Help. Reuse frontend/app.html, guide.js and guide.css. Keep advanced/legacy functionality separate. Quick Play: game, platform, capture source, AI/voice, language and one primary Start Companion action. First-run checks only when needed; returning users reuse non-secret settings after real readiness checks. Distinguish detected, tested, ready, disconnected, demo and unverified. Demo works without hardware and is always labeled. Do not require account sign-in for local/demo. Show what screenshots/voice leave the device before starting and offer separately scoped cloud consents. No hidden microphone activation.

Active view: preview, confirmed objective or explicit unknown, short captions, real listening/thinking/speaking status, typed fallback, hold-to-talk, hands-free toggle, mic mute, speaker mute, cancel and Stop Companion. On Request is default; hands-free explicitly enabled with visible active mic. Stop releases camera/mic, clears transient frames and prevents stale response playback. Recovery panel for capture/provider/audio failure; retry/change source/stop; never present stale frames as live. Settings groups: AI & voice, Capture, Assistance, Privacy, Diagnostics and optional Mobile devices. Keep jargon out of primary UI.

Target WCAG 2.2 AA for applicable web UI, 4.5:1 normal-text contrast, visible/unobscured focus, 44–48px major touch targets (design target), keyboard operability, appropriate semantics/live regions, 200% zoom, reduced motion and responsive small windows. Test actual contrast and behavior; do not claim compliance based on mockups. Localized strings (en/it/es/fr/de/pt); test Italian and English first, then all supported locales.

### 2. Real capture and hardware acceptance

Reuse guide/frames.py, capture_lock.py, obs.py, hwcheck.py. Test on owner's Windows PC with real PS5 + Elgato + GTA VI Story Mode; record OS, card firmware/driver, resolution/refresh/HDR, observed FPS, latency and source kind. Exercise GTA V Story Mode PC (window/screen), real OBS and permitted Remote Play. Xbox support experimental until validated on real hardware. Ordinary permitted capture only, no protection bypasses or input access. Require freshness, black/frozen/disconnected detection, actionable errors, bounded reconnect/backoff, release cross-app OS lock on stop/error, prevent two owners, no stale guidance. Test unplug/replug, competing apps, BOT-MMORPG-AI lock, resolution change, suspend/resume and device reorder; stable identifiers where available. Do not equate static scene with frozen capture.

### 3. GTA VI knowledge and answer grounding

Extend guide/knowledge.py and versioned packs/gta_vi.json. Build owner-curated/licensed facts from actual gameplay, official info and verified guides: visible HUD, controls/menu help, map legends and landmarks, objective/mission hints, activities, collectibles and exploration. No copied guide dumps, speculative coordinates, unsupported mission claims. Separate game/version/platform/language, source or owner observation ID, last verified date, spoiler tier, verification status and relevant conditions. Keep GTA V facts separate. Prefer simple deterministic retrieval (keyword + synonyms, optional SQLite FTS if corpus warrants) before vector infrastructure. Validate schemas, unique IDs, citations, stale facts and content license in CI.

Ground answers in current screen, retrieved evidence or clearly labeled inference. If map/objective absent, ask player to show it. Never claim precise location, route or quest completion from inadequate evidence. Enforce spoiler policy in retrieval before model prompt, add progress-aware spoiler gates when known. Validate output schema and evidence IDs server-side; malformed or unsupported output should result in clarification rather than arbitrary model text treated as grounded. Keep evidence accessible in captions. Assess real multilingual retrieval.

### 4. Alexa-like voice and latency

Reuse guide/voice.py and browser code. Support natural questions, follow-ups and commands limited to companion (mute, repeat, stop, change assistance mode within allowed policy). Example: "Hey GamePilot, what is my objective?", "Where should I go?", "Repeat that", "Stop listening." Wake phrase is a proposed feature, not existing capability; evaluate a local wake-word detector, privacy-preserving and opt-in, with push-to-talk as reliable default and fallback. Never imply continuously uploaded audio or game frames. Visible mic state, easy mute/stop. A local wake-word detector may listen only after explicit activation and must stop on mute/stop. Avoid TV dialogue/TTS self-trigger; calibrated VAD, echo/noise suppression, pre-roll and maximum utterance length. Support natural follow-ups using bounded context and optional interruption; suppress outdated replies and stop audio immediately on cancel. Keep voice output concise (1–3 sentences), sentence-by-sentence playback, separate cancel/mute controls. Measure STT, capture age, vision, retrieval, first spoken audio and full response independently and end-to-end from end of utterance. Evaluate real headset/TV/game dialogue. Replace deprecated browser ScriptProcessor with AudioWorklet only if supported and useful, retain fallback. Streaming STT is not automatic priority: existing handoff measured about 0.1 s upload savings for a short clip; revisit when real partial results benefit experience. No promise of always-on/background operation on mobile OS.

### 5. AI providers and optional dedicated OllaBridge Cloud

Reuse guide/providers.py, ollabridge_pair.py, voice.py and existing account routes. Local Ollama/OllaBridge Local: explicit model ID and discovery where available; loopback-only strict-local provider inference, no proxy/external egress. Optional OllaBridge Cloud: existing device-link flow, discover actual account-authorized dedicated hosted service/model IDs where supported, verify entitlement/availability, vision via synthetic image and voice capability. Distinguish declared vs verified and requested vs served; show actual serving route when contract exposes it. No invented services/endpoints or unapproved fallback. Preserve existing OpenAI/Gemini/Anthropic and voice routes. Verify current pairing fixes against actual deployment and provide recovery on expired tokens or approved-without-token errors.

No new billing or paid calls without explicit owner authorization. Default zero incremental spend; show free/paid/unknown accurately, block unknown/paid by default, enforce request/time budgets where supported, avoid automatic retries of billable calls, never silently send frames to cloud or fall back from local to cloud. Separate consent for screenshots/audio; scope to selected route/service/session; revoke on change. Credentials in OS-protected storage or existing secured sidecar after validating Windows ACLs; no tokens in browser localStorage, URLs, telemetry or logs. Persist only non-secret preferences. Require user action before sending actual images/audio. Use synthetic preflight, bounded deadlines and explicit network errors.

### 6. Isolation, security and privacy (release blockers)

Guide must not call or import executor, input driver, autopilot, legacy command routes or any game control facility. Enforce via architecture tests plus negative integration tests (malicious question, HUD text, retrieved instruction, malformed model output). Treat images, speech, pack text and model outputs as untrusted; no tool execution or arbitrary URL calls, DOM textContent only, schema validation and length limits. Verify localhost-only bind, Origin/Host/client guards, CSRF, redirects disabled, strict-local DNS/proxy checks, allowed endpoint scheme and scope, and reject oversized payloads. Audit legacy command routes separately; local browser/network reachability must not permit accidental input via Guide.

Require explicit single-player confirmation and visible Story Mode status. When evidence indicates online mode or mode cannot safely be established, pause gameplay-specific assistance until clarified. Distinguish user declaration from verified observation. Do not claim automatic reliable online detection from HDMI alone. No anti-cheat bypass or guarantee against bans. Do not weaken existing platform restrictions. Follow OWASP prompt-injection/output-handling principles, not prompt-only protection. Default no recording, raw media persistence, unsolicited cloud calls or remote analytics. Diagnostic export opt-in, redacted, no raw media/tokens/paths by default. Clear/delete session and local preference controls.

## P1 — Optional mobile companion and smarter guidance

### 7. GamePilot Mobile — a local remote microphone and speaker

User goal: playing on PS5/TV with controller while talking naturally to GamePilot through phone or headset, like Alexa. PC remains the host: it captures the game, owns session/game knowledge and selected local or cloud vision/voice route. Phone is optional; no second game capture, AI subscription, account or local LLM required on phone. Desktop alone remains fully functional. No access to game/desktop input, shell, files, legacy command endpoints or arbitrary proxy requests.

UX: Settings > Mobile devices > Link phone (off by default); show QR/pair code on PC, approve named phone, display connected status, revoke device. Mobile screens Link, Ready/Talk, Answer; big microphone, captions, replay, mute, disconnect, stop companion, optional wake phrase/hands-free, text fallback. Phone connects to same trusted Wi-Fi/LAN; no internet port forwarding or remote access by default. Host remains in charge of consent and routing. A mobile client may request session start only for preapproved configuration with host authorization; no remote change of secrets, cloud routing, privacy settings or game mode. Desktop stop is authoritative. A mobile stop may stop the companion with clear feedback; disconnect stops its microphone and revokes active lease without necessarily ending desktop session. One active microphone at a time (desktop or phone), explicit transfer; optional audio output choice phone/headset or PC, no duplicate TTS feedback.

Architecture: keep existing loopback-only Guide service and its guards unchanged. Introduce a separate minimal mobile gateway on explicitly selected private LAN interface only when enabled; authenticated allowlisted companion RPC/event endpoints (status, ask text/audio, cancel, replay, microphone lease and disconnect; carefully authorize session controls). Do not expose general Guide/legacy server on 0.0.0.0. Require authenticated encrypted transport and host verification, including pairing bootstrap; use well-reviewed TLS/platform trust or authenticated secure channel with fingerprint pinned via QR, no cleartext audio/token, no disabled cert validation. QR has short-lived single-use high-entropy pairing secret, never long-lived credentials; host approval plus replay protection, rate-limit code entry, reject expired/reused codes. Per-device scoped short-lived session credentials, secure storage (iOS Keychain/Android Keystore for native), revocation, rotation, reconnect/backoff, inactivity expiry and audit without secrets. Do not put keys in URLs or localStorage. Pairing code alternative must also verify host identity. Firewall rule opt-in and limited to private network; fail closed on public network or uncertain identity. No UPnP, cloud relay, public endpoint or unauthenticated discovery. If secure pairing is not feasible, keep feature experimental/off and document blocker.

Mobile implementation: start with a small responsive mobile client sharing UI/contracts if secure HTTPS trusted by browser can be provisioned without insecure workarounds. Plain LAN HTTP does not reliably support browser microphone secure-context requirements. If browser trust/pairing limitations make this unsafe or impractical, use a small native cross-platform client (evaluate Flutter/React Native against maintenance cost) with verified host identity and platform microphone/local network permissions. Do not mandate a framework before spike. Provide iOS/Android install instructions and foreground mode first. Optional hands-free / local "Hey GamePilot" wake phrase only where OS permits, with clear recording status, no promise of locked-screen/background hotword. Mobile app never needs camera except optional QR scan; audio stays on LAN until user-approved host cloud route. Strict-local means no internet egress, explicitly distinguish local LAN from PC-only mode and allow PC-only setting to disable mobile.

Tests: trusted phone pair, wrong/expired/replayed code, MITM/host mismatch, unauthorized routes, revoke, device sleep, Wi-Fi switch/disconnect/reconnect, firewall/public network, mic denied, duplicate clients, bounded audio, host stop, phone mute/stop, local-only no egress, independent cloud consent, latency comparison, accessibility and battery impact. Validate actual iOS and Android phones, Bluetooth headset and TV audio, not only emulator. Desktop standalone and existing loopback security must regress zero. No mobile compatibility claim before real device acceptance.

### 8. Game Awareness Engine (read-only)

Introduce a small local module, e.g. guide/awareness.py, using existing FrameSource with bounded latest-frame sampling (initial target 1–2 Hz, tune by measurement). Do not open second capture source. Local OCR/HUD and inexpensive change detection on known ROIs; optional reviewed perception model only after validation. Typed observation includes frame ID/time, source/game/profile/version, text/marker, confidence, evidence, expiry and unknown. Bounded in-memory state, discard frames promptly, monotonic time and freshness thresholds, reset on source/session/game changes, drop old frames. Pause on capture failure, online/unknown mode or stop. Combine fresh screenshot, verified observation, spoiler-filtered notes and short session summary. Revalidate time-sensitive claims before speaking; suppress/qualify stale advice. No invented coordinates or telemetry, no background cloud sampling.

### 9. Session context and optional proactive hints

Preserve recent turns; bounded structured summary (confirmed objective, last destination, player-selected goal, spoiler policy, verified discoveries), source/timestamp. Distinguish user statement, observation and inference. Default ephemeral; optional locally saved text-only notes with explicit opt-in, clear/export/delete and retention limits. No cross-user sharing. Do not infer completion if not seen. Assistance modes: On request (default), Smart hints (opt-in), Exploration (opt-in). Only high-confidence non-urgent hints based on verified events, cooldown/deduplication (initial 60 s or user setting), suppress during dialogue/menus/active question or when stale. Mute/disable instantly. Prefer local deterministic hints; cloud reasoning only by explicit ask or separately consented bounded feature. If awareness insufficient, stay reactive rather than fabricate.

### 10. BOT-MMORPG-AI and ModelHub

Keep premium.py read-only status/history and capture-lock contract. Propose versioned read-only metadata and compatible model inference contract with upstream owner approval. Only reviewed/accepted models with game/profile, task, input format, checksum, license, model version, evaluation evidence and trust policy. Explicit selection; no auto activation, untrusted arbitrary pickle/model loading, trainer invocation or controller output. Treat trained models as optional observation providers, not proof of GTA VI support. If upstream endpoint absent, document dependency; do not invent integration or block core companion.

## P2 — Release engineering and product documentation

Keep Windows launcher/install scripts reproducible, idempotent and clear (dependency check, install errors, logs, offline/local options). Signed Windows installer or distributable only with owner-approved signing/release infrastructure. Pin tested dependencies/CI tools, lock runtime where feasible, generate SBOM, audit dependencies/secrets, validate wheel/frontend assets, include license notices, test clean install/uninstall and upgrade. Windows first; other platforms only after real testing. CI unit/integration, browser, lint/types on changed modules, packaging and dependency/security checks. Existing unrelated lint debt documented. Local structured diagnostics (request ID, timing, error code, route/model, frame age; no sensitive data), bounded backoff/timeouts, resource cleanup and health/readiness endpoints. Test 60-minute play session and repeated start/stop.

Rewrite README/quickstart to center read-only Guide, accurately state tested games/platforms and limitations, clarify demo vs hardware status, remove unverified testimonials/guarantees and contradictory installation/licensing claims; confirm actual LICENSE/metadata with owner rather than change license unilaterally. No guaranteed safety, all-games compatibility or Rockstar endorsement. Support, hardware troubleshooting and privacy explanation. Preserve legacy docs in clearly labeled separate sections.

## Milestones

| Milestone | Work | Gate |
| --- | --- | --- |
| M0 | Baseline, threat model, existing tests, hardware test plan, README corrections | Exact commit/environment; identify baseline failures |
| M1 | Quick Play, active companion/settings, capture/voice lifecycle, security | Browser/API tests; no Guide-to-executor paths; no data without consent |
| M2 | Verified GTA VI pack and real console acceptance; provider/voice benchmarks | Real hardware proof; grounded gold-set report; provider results/limitations |
| M3 | Optional mobile pairing and voice control; local awareness/context | Secure pairing threat tests, iOS/Android acceptance; features gated until verified |
| M4 | Proactive hints, dedicated cloud improvements, reviewed model bridge, packaging/Xbox expansion | Verified contracts, separate hardware evidence, reproducible artifact |

P0 first; do not let future architecture block a usable simple Guide. Existing optional cloud integration must keep working. Reviewable commits or linked PRs; draft tracks specification unless owner requests otherwise.

## Proposed acceptance targets, not present capabilities

Use labeled permissioned held-out test set of at least 100 representative question/frame pairs (objective, HUD, map/menu, exploration, unknowns, spoofed instructions, spoilers, multilingual). Review expected facts and appropriate abstentions; report counts, per-category accuracy, coverage, unsupported factual claims and errors. Do not commit raw media without permission. Compare local/free/authorized dedicated cloud on identical cases, publish served model and hardware. Report p50/p95, sample size, cold/warm conditions and failures separately. Initial targets subject to evidence, not claims:
- >=90% correct on answerable objective/HUD cases; >=90% appropriate clarification/abstention on unanswerable cases; target <=5% unsupported factual claims and zero fabricated precise routes in benchmark.
- Zero observed spoiler leaks in defined tests, zero online/executor/control actions, zero unauthorized cloud uploads; violation is release blocker.
- Local HUD simple observation p95 <=500 ms if enabled. Typical first audible answer p50 <=3 s and p95 <=6 s from end of utterance; simple navigation <=2 s only with reliable local evidence. Complex answers may take longer; show status and cancel. Measure PC and paired phone separately; mobile LAN overhead target p95 <=300 ms excluding inference and recording.
- Frame age p95 <=500 ms under supported hardware settings; reconnect <=10 s on reference card; no stale advice. Ten start/stop cycles and 60-minute session with no leaked lock/mic or unbounded memory.
- At least 30 spoken questions per reference condition (quiet, TV dialogue, headset); >=90% intent accuracy in headset tests and <=1 false activation per 30 minutes calibrated typical conditions; if missed recommend PTT and mark hands-free experimental.
- Mobile pairing/revocation/transport negative security tests pass; no unauthorized LAN access, token/media leakage or internet egress on local route. Real iOS and Android validation required before supported status.
- Existing relevant tests pass or baseline failures explicitly documented; new tests pass, accessibility checks, no high-severity unresolved security defects. Hardware/voice/cloud unavailable in CI must be marked not tested.

## Deliverables

Focused source changes, tests, before/after screenshots, updated docs, benchmark JSON/Markdown report with raw non-sensitive timings and labels, known limitations and hardware/mobile matrix. Extend guide/acceptance.py with reproducible labeled scenarios and timing summary; current runner does not automatically score factual accuracy. Run repository-standard pytest/browser/lint/build and report exact commands, environment and outcomes. Before GTA VI ready label, owner verifies PS5 + Elgato + actual GTA VI Story Mode, real headset and at least one configured vision/voice route. Xbox/other configurations separate readiness labels. No automatic merge or new secrets/paid resources/media uploads without authorization.

## References

- Existing repository handoff: ../ultimate-implementation-handoff.md
- W3C WCAG 2.2: https://www.w3.org/TR/wcag/
- OWASP prompt injection prevention: https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html
- OWASP Mobile Application Security: https://mas.owasp.org/
