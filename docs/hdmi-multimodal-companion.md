# RFC: HDMI-first multimodal gaming companion
Status: proposed 2026-12-10. Documentation and implementation plan only.
## Goal
Play GTA VI on a console connected to a television while GamePilot on a separate computer watches the HDMI capture and listens to the player's microphone. Ask naturally: "Where should I go to see beautiful places?", "What do I do in this mission?", "Read my map", or "Give me a hint without spoilers". GamePilot speaks through headphones. The player retains control. Support other single-player games through game-specific knowledge packs and a generic vision fallback. GTA VI compatibility must be tested, not claimed.
## Reuse first
GamePilot master at 82c3d232df1c5e34f51ebb453626937b7bfab309: README documents companion.chat, screen observation and dashboard; pyproject.toml declares FastAPI/Pydantic, optional OpenAI/Anthropic/watsonx, OpenCV/Pillow, MSS and voice extras (SpeechRecognition, gTTS, pygame). Inspect actual implementations and tests; docs/dependency declarations are not runtime evidence. Some existing speech engines require network; do not use them in private mode. README license badge says Apache-2.0 while pyproject says MIT; verify LICENSE and resolve before copying code or release.
- BOT-MMORPG-AI: inspect reusable capture utilities; issues #94 screen/control, #93 turning, #26 launcher and #27 training illustrate compatibility friction. No game-specific action training required for advice.
- ai-gameplay-bot: experimental gameplay ML; optional research, not a required dependency.
- HomePilot: consider compatible speech, local inference, persona and conversational UI components; verify APIs and license.
- OllaBridge: optional shared local/remote inference routing if image input and private routing are verified. No assumption of realtime audio passthrough. LangReplay may provide synthetic behavioral regression cases, no raw personal traces.
Keep the existing GamePilot UI and Python package. Guide mode must have no input-control or autopilot dependency at runtime. Do not copy entire projects or require a new server.
## Hardware topology — primary
Console HDMI OUT -> capture card HDMI IN; card HDMI OUT/passthrough -> TV/monitor for gameplay; card USB -> separate GamePilot PC (Windows initially, portable interface). Mic/headphones connect to PC. No controller connection to GamePilot. Prefer UVC/DirectShow-compatible devices or manufacturer-supported drivers. Capture 720p/1080p where sufficient; preserve TV refresh/resolution/HDR/VRR only within actual card/cable/display capabilities. Test mode negotiation and audio routing. No protected-content circumvention.
Two mutually exclusive frame adapters: direct OpenCV/OS device capture when GamePilot owns it; authenticated localhost OBS WebSocket GetSourceScreenshot of an explicitly selected video source if OBS owns it. Do not open the same device twice. No streaming, recording or virtual camera required. PC window capture via existing MSS optional. Fixture source for CI.
## Pipeline
FrameSource -> bounded latest-frame buffer -> VoiceInput (push-to-talk) -> VisionAdvisor + optional HUD OCR and GuideSearch -> grounded short answer -> SpeechOutput/captions. On-demand timestamped screenshot at question initially; optional small bounded burst. Later opt-in native streaming at provider-supported frame rate, not full-rate upload. No raw image/audio retention by default; stop closes devices/mic and clears buffer. Explicit preview/device selection, mute, PTT, cancel, timeout, stale frame and black/disconnected source handling. Headphones, echo control and interruption. No always-listening background mode by default.
## Provider-neutral interfaces
Use typed Frame(bytes,mime,timestamp,source_id,width,height), Question(text/audio,game_id,locale,spoiler_policy), AdvisorResponse(answer,observed_facts,guide_refs,unknowns,frame_time,provider,latency); speech-in/out interfaces, vision capabilities and streaming support; bounded guide search. Prefer existing abstractions after code review. Screen/guide text is untrusted data, never instructions. No arbitrary tool execution.
Registry exposes endpoint/model, modalities, image limits, local/cloud status and credentials availability. Capability probe must not upload private frames. Verify selected model before use. Cloud disabled by default; opt-in per session, explicit capture disclosure, budget cap, request/time limits, redact secrets, no raw content logs. No silent cloud fallback. Use API credentials, not browser automation or consumer subscription cookies. Local mode fails closed when provider offline.
| Adapter | Proposed behavior |
|---|---|
| Local Ollama vision (e.g. Qwen3-VL sized for hardware) | Screenshot + text; local STT (faster-whisper candidate), local/OS TTS; no external calls |
| OllaBridge | Reuse OpenAI-compatible vision endpoint only after multimodal and local-only policy verified; direct local adapter otherwise |
| Gemini Live | Opt-in native audio and sampled JPEG frames, spoken replies; supported SDK/model and session lifecycle |
| OpenAI Realtime | Opt-in supported image+audio model, WebRTC/WebSocket streaming speech; official API |
| Claude Messages | Image+text understanding; separate local STT/TTS; no assumed native realtime audio |
Existing text-only providers remain for text mode, not silently used as vision. Models configurable, not hardcoded; only advertise verified capabilities. API access/billing separate from consumer subscriptions. Do not install all ML extras or download models by default. Review dependency pins. No paid calls without approval. Adapters are proposals, not implemented.
## Game knowledge and grounded navigation
Game-specific packs: game/version/locale, known landmark and mission IDs, source URI, short permitted summary, spoiler level and freshness. Owner notes and official/licensed guides, not mass copying or unauthorized assets. Local SQLite/FTS or existing retrieval first; no vector server requirement. Answers distinguish visible evidence, retrieved guide facts, inference and unknowns. When map/mission absent or ambiguous, ask to open it. Never fabricate coordinates, route or mission availability. Hints-only default; user explicitly requests full walkthrough. Voice answers concise, optional visible citations/captions.
## UI
Extend existing companion tab: mode=Guide, source/device preview, game profile, model/endpoint picker, language, spoiler setting, microphone/PTT/mute, audio output, connection status, cloud consent/budget, last frame timestamp, answer and source links. No automation controls or input tools in Guide; separate capability/process boundary from existing autopilot. Preserve existing behavior otherwise. Local service binds loopback and protects endpoints/keys; no public streaming.
## Implementation roadmap (small PRs)
P0 source audit: locate existing companion, providers, capture, voice, frontend, CI and LICENSE; compare related repos and report reuse decision. Baseline tests at pinned SHA.
P1 offline vertical slice: fixture FrameSource, typed question/answer, mock vision adapter, caption UI, fail-closed policy; regression tests. No cloud/hardware dependency. Then direct capture or OBS adapter with disconnect/reconnect and explicit selection.
P2 spoken local guide: PTT, local STT/TTS, local vision backend (user-approved model download), device selection, stop, stale frame handling, memory-only context. Test no network and no control imports; measure on actual hardware.
P3 approved live cloud adapter: Gemini Live or OpenAI Realtime first based on measured latency and availability, Claude via STT/TTS next. Mock tests before paid calls; consent, disconnect/reconnect, cancellation, bounded frame rate, session budget and no fallback.
P4 game guide packs and GTA VI single-player console test: scenic exploration, current visible objective, map navigation, ambiguous screenshot, spoiler prevention, follow-up voice. Independent test on another permitted game. Record actual console/card/OS/model/version, p50/p95 time to first speech, task correctness, egress and limitations. Suggested target p50 <=3s for a short response, evaluate and revise after baseline; not a measured result.
P5 optional release polish: only required companion extras, HDMI/OBS and local/cloud setup docs, compatibility matrix, accessibility, CI and owner-approved release. No commercial obligation.
## Release gates
- Synthetic screenshots and mocked speech/providers work offline; install and pytest on supported Python 3.10–3.12 as feasible. Tests require no card/key. Existing companion tests still pass.
- Missing card, black/stale frames, denied permission, offline provider, timeouts, cancel and insufficient capability produce clear errors. No automatic upload or uncontrolled resource use.
- No game-input injection, memory access, game-file modification, anti-cheat bypass or online competitive functionality in Guide. Respect game/platform rules and allowed single-player gameplay. Do not bypass protected captures.
- No recording by default, no background capture after stop, no secret-bearing logs. Provider privacy/retention terms reviewed before opt-in. Test egress denial, prompt injection in screen/guide content, spoilers, ambiguous location, stop and no control.
- Grounded answer identifies visible objective or asks for map. Human remains in control. Report fixture vs actual hardware tests separately.
- Isolated branches, tests, reviewed PRs; no merge/deploy or paid resources without owner approval.
## Reference documentation
- OBS capture: https://obsproject.com/kb/video-capture-sources
- OBS WebSocket: https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md
- Gemini Live: https://ai.google.dev/gemini-api/docs/live
- OpenAI Realtime: https://developers.openai.com/api/docs/guides/realtime
- Claude vision: https://platform.claude.com/docs/en/build-with-claude/vision
Check provider availability, model capability and hardware requirements at implementation time. The plan is not a running integration.
