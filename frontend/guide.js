/* GamePilot Guide UI. Talks only to /guide/* (never /command, /stop or /resume).
   Keys typed here are sent once to this PC's server and never stored in the browser.
   Only non-secret preferences are remembered (localStorage: gp.guide.prefs). */
(function () {
  "use strict";
  var H = { "Content-Type": "application/json", "X-GamePilot-Guide": "1" };
  var PREFS = "gp.guide.prefs";
  var state = { catalog: null, session: null, step: 1, muted: false, recorder: null, chunks: [], stream: null,
                audio: null, previewTimer: null, statusTimer: null, busy: false, checks: {} };
  var $ = function (id) { return document.getElementById(id); };

  // The Chat tab (companion.js) shows the same session with its own look: it listens here.
  function tell(what, data) { document.dispatchEvent(new CustomEvent("gp:" + what, { detail: data })); }
  function setBusy(on) { state.busy = on; tell("busy", on); }

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function option(sel, value, label, selected) { var o = el("option", null, label); o.value = value; if (selected) o.selected = true; sel.appendChild(o); }

  async function call(method, path, body, raw) {
    var opts = { method: method, headers: method === "GET" ? {} : H, cache: "no-store" };
    if (body !== undefined && !(body instanceof FormData)) opts.body = JSON.stringify(body);
    if (body instanceof FormData) { opts.body = body; opts.headers = { "X-GamePilot-Guide": "1" }; }
    var r = await fetch(path, opts);
    if (raw) return r;
    var j = null; try { j = await r.json(); } catch (e) { /* not json */ }
    if (!r.ok) {
      var err = (j && (j.error || j.detail)) || { message: "HTTP " + r.status };
      var e2 = new Error(err.message || String(err)); e2.code = err.code; throw e2;
    }
    return j;
  }

  // ---------- preferences (non-secret only) ----------
  function savePrefs() {
    var p = { platform: $("gPlatform").value, game: $("gGame").value, source: $("gSource").value, route: $("gRoute").value,
              model: $("gModel").value, base: $("gBaseUrl").value, strict: $("gStrict").checked, spoil: spoiler(),
              voiceOn: $("gVoiceOn").checked, voiceUrl: $("gVoiceUrl").value, voiceService: $("gVoiceService").value,
              voiceServicePicked: !!state.voiceServicePicked, lang: $("gLang").value, quickConsent: $("gQConsent").checked, quickModel: $("gQModel").value || loadPrefs().quickModel, handsFree: $("gQHandsFree").checked,
              voice: $("gVoiceName").value, mic: $("gMic").value, speaker: $("gSpeaker").value };
    try { localStorage.setItem(PREFS, JSON.stringify(p)); } catch (e) { /* private mode */ }
  }
  function loadPrefs() { try { return JSON.parse(localStorage.getItem(PREFS) || "{}"); } catch (e) { return {}; } }
  function spoiler() { var c = document.querySelector('input[name="gSpoil"]:checked'); return c ? c.value : "hints"; }

  // ---------- step 1 ----------
  function fillPlatforms(prefs) {
    var sel = $("gPlatform"); clear(sel);
    Object.keys(state.catalog.platforms).forEach(function (id) { option(sel, id, state.catalog.platforms[id].title, id === (prefs.platform || "ps5")); });
    var g = $("gGame"); clear(g);
    Object.keys(state.catalog.games).forEach(function (id) { option(g, id, state.catalog.games[id].title, id === (prefs.game || "gta_vi")); });
  }
  async function fillSources(prefs) {
    var p = $("gPlatform").value, plat = state.catalog.platforms[p], sel = $("gSource"); clear(sel);
    $("gPlatformNote").textContent = plat.notes || "";
    var kinds = plat.sources;
    if (kinds.indexOf("fixture") >= 0) { option(sel, "fixture:north_east", "Demo frame (synthetic, not live)", true); }
    if (kinds.indexOf("uvc") >= 0 || kinds.indexOf("screen") >= 0) {
      var d = { video: [], monitors: null };
      try { d = await call("GET", "/guide/devices"); } catch (e) { /* listing is best effort */ }
      if (kinds.indexOf("uvc") >= 0) d.video.forEach(function (v) {
        var label = v.name + (v.likely_capture_card ? "  (capture card)" : v.obs_virtual_camera ? "  (OBS Virtual Camera)" : "");
        option(sel, "uvc:" + v.index, label, prefs.source ? prefs.source === "uvc:" + v.index : v.likely_capture_card);
      });
      if (kinds.indexOf("window") >= 0) (d.windows || []).forEach(function (w) {
        option(sel, "window:" + w.title, "Window: " + w.title + " (" + w.width + "×" + w.height + ")", prefs.source === "window:" + w.title);
      });
      if (kinds.indexOf("screen") >= 0) (d.monitors || [{ index: 1, width: "?", height: "?" }]).forEach(function (m) {
        option(sel, "screen:" + m.index, "Screen " + m.index + " (" + m.width + "×" + m.height + ") — Remote Play / PC window", prefs.source === "screen:" + m.index);
      });
    }
    if (kinds.indexOf("obs") >= 0) option(sel, "obs:", "OBS Studio (reads what OBS shows)", prefs.source === "obs:");
    option(sel, "fixture:north_east", "Demo frame (synthetic, not live)", false);
    if (prefs.source) Array.prototype.forEach.call(sel.options, function (o) { if (o.value === prefs.source) o.selected = true; });
  }
  function sourceSpec() {
    if (state.chat) return { kind: "none" };  // started from the Chat tab: no picture until the player shows the game
    var raw = $("gSource").value, i = raw.indexOf(":"), v = [raw.slice(0, i), raw.slice(i + 1)];
    if (v[0] === "window") return { kind: "window", title: v[1] };
    if (v[0] === "uvc") return { kind: "uvc", device_index: parseInt(v[1], 10) };
    if (v[0] === "screen") return { kind: "screen", monitor: parseInt(v[1], 10) };
    if (v[0] === "obs") return { kind: "obs", source: $("gObsSource").value, password: $("gObsPassword").value };
    return { kind: "fixture", scene: v[1] || "north_east" };
  }
  function sourceChanged() { $("gObsRow").hidden = sourceSpec().kind !== "obs"; }
  async function connectObs() {
    $("gObsStatus").textContent = "Connecting to OBS…";
    var r = await call("POST", "/guide/obs/sources", { password: $("gObsPassword").value }).catch(function (e) { return { available: false, error: { message: e.message } }; });
    if (!r.available) { $("gObsStatus").textContent = r.error.message; return; }
    var sel = $("gObsSource"), keep = sel.value; clear(sel);
    option(sel, "", "Program (now: " + (r.program_scene || "?") + ")", !keep);
    r.scenes.forEach(function (n) { option(sel, n, "Scene: " + n, n === keep); });
    r.inputs.forEach(function (i) { option(sel, i.name, "Source: " + i.name, i.name === keep); });
    $("gObsStatus").textContent = "Connected to OBS (obs-websocket " + (r.obs_websocket_version || "?") + "). Read-only: the Guide only takes screenshots.";
  }
  function platformFor() { return sourceSpec().kind === "fixture" ? "demo" : $("gPlatform").value; }

  // ---------- step 2 ----------
  function fillRoutes(prefs) {
    var sel = $("gRoute"); clear(sel);
    state.catalog.providers.forEach(function (p) { option(sel, p.route, p.label + (p.local ? "  · local" : "  · cloud"), p.route === (prefs.route || "mock")); });
    routeChanged();
  }
  function routeInfo() { var r = $("gRoute").value; return state.catalog.providers.filter(function (p) { return p.route === r; })[0]; }
  function routeChanged() {
    var p = routeInfo(), cloud = !p.local;
    $("gBaseUrl").placeholder = p.default_base_url || "not needed";
    $("gModel").disabled = p.route === "mock";
    $("gCloudConsent").closest("label").hidden = !cloud;
    $("gKeyHint").textContent = p.server_key_configured ? "(configured on this PC)" : "";
    if (cloud && $("gStrict").checked) $("gStrict").checked = false;
    var ob = p.route === "ollabridge_cloud";
    $("gObRow").hidden = !ob;
    $("gKeyLabel").textContent = ob ? "API key (optional: instead of pairing)" : "API key";
    if (ob) showPairing(state.catalog.ollabridge || {});
    // Signed in to OllaBridge Cloud for the AI: use its voice bridge too (as the
    // 3D Avatar does), unless the player picked a speech service themselves.
    if (p.route === "ollabridge_cloud" && !state.voiceServicePicked) {
      $("gVoiceService").value = "ollabridge_cloud"; $("gVoiceOn").checked = true; voiceServiceChanged();
    }
  }
  // OllaBridge Cloud sign-in by pairing code. The server keeps the device token;
  // the browser only ever sees whether this PC is paired.
  function showPairing(st) {
    state.catalog.ollabridge = st;
    $("gObForget").hidden = !st.paired;
    $("gObPair").textContent = st.paired ? "Pair again" : "Pair";
    $("gObStatus").textContent = st.paired
      ? "Signed in to OllaBridge Cloud (device " + st.device_id + "). The AI and voice use this sign-in."
      : "On app.ollabridge.com open Pair a device, copy the code, paste it here and press Pair. Or paste an API key instead.";
    $("gKeyHint").textContent = st.paired ? "(not needed: paired)" : (routeInfo().server_key_configured ? "(configured on this PC)" : "");
  }
  async function pairOllaBridge() {
    var code = $("gObCode").value.trim(); if (!code) { $("gObCode").focus(); return; }
    $("gObPair").disabled = true; $("gObStatus").textContent = "Pairing…";
    try {
      var st = await call("POST", "/guide/ollabridge/pair", { code: code });
      $("gObCode").value = ""; showPairing(st);
      state.catalog.providers.forEach(function (p) { if (p.route === "ollabridge_cloud") p.server_key_configured = true; });
      (state.catalog.voice_services || []).forEach(function (v) { if (v.id === "ollabridge_cloud") v.server_key_configured = true; });
      voiceServiceChanged(); quickRefresh();
    } catch (e) { $("gObStatus").textContent = "Pairing failed: " + e.message; }
    finally { $("gObPair").disabled = false; }
  }
  async function forgetOllaBridge() {
    try {
      showPairing(await call("DELETE", "/guide/ollabridge"));
      var fresh = await call("GET", "/guide/catalog");  // an env key may still sign in
      state.catalog.providers = fresh.providers; state.catalog.voice_services = fresh.voice_services;
      quickRefresh();
    } catch (e) { $("gObStatus").textContent = e.message; }
  }
  function voiceServiceInfo() {
    var id = $("gVoiceService").value;
    return (state.catalog.voice_services || []).filter(function (v) { return v.id === id; })[0] || { id: "sonicagent", local: true };
  }
  function voiceServiceChanged() {
    var v = voiceServiceInfo(), viaOb = v.id === "ollabridge_cloud";
    $("gVoiceServerRow").hidden = viaOb;
    $("gVoiceServiceHint").textContent = viaOb
      ? (v.server_key_configured || $("gRoute").value === "ollabridge_cloud"
          ? "Uses the same OllaBridge Cloud sign-in as the AI. The speech service key stays on OllaBridge Cloud."
          : "Choose OllaBridge Cloud as the AI and enter your OllaBridge key, or set GAMEPILOT_OLLABRIDGE_CLOUD_KEY.")
      : "A SonicAgent server on this PC, or your own with its key.";
    $("gVoiceConsentText").textContent = viaOb
      ? "I agree to send my voice to OllaBridge Cloud and SonicAgent for transcription"
      : "I agree to send my voice to this remote voice service";
  }
  function providerSpec() {
    return { route: $("gRoute").value, model: $("gModel").value.trim(), base_url: $("gBaseUrl").value.trim(),
             api_key: $("gApiKey").value, cloud_consent: $("gCloudConsent").checked };
  }
  function voiceSpec() {
    var viaOb = $("gVoiceService").value === "ollabridge_cloud";
    // OllaBridge Cloud: no URL or key here; the server reuses the AI's OllaBridge sign-in.
    return { enabled: $("gVoiceOn").checked, service: viaOb ? "ollabridge_cloud" : "sonicagent",
             base_url: viaOb ? voiceServiceInfo().default_base_url : $("gVoiceUrl").value.trim(),
             api_key: viaOb ? "" : $("gVoiceKey").value,
             remote_consent: $("gVoiceConsent").checked, language: $("gLang").value, voice: $("gVoiceName").value };
  }
  async function fillAudioDevices(prefs) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    var list = await navigator.mediaDevices.enumerateDevices();
    var mic = $("gMic"), spk = $("gSpeaker"); clear(mic); clear(spk);
    option(mic, "", "Default microphone", true); option(spk, "", "Default output", true);
    list.forEach(function (d) {
      if (d.kind === "audioinput" && d.deviceId !== "default") option(mic, d.deviceId, d.label || "Microphone", prefs.mic === d.deviceId);
      if (d.kind === "audiooutput" && d.deviceId !== "default") option(spk, d.deviceId, d.label || "Speaker", prefs.speaker === d.deviceId);
    });
  }

  // ---------- step 3: checks ----------
  function renderChecks() {
    var ul = $("gChecklist"); clear(ul);
    [["capture", "Capture"], ["ai", "AI vision"], ["voice", "Voice"]].forEach(function (k) {
      var c = state.checks[k[0]] || { st: "wait", text: "Not checked yet" };
      var li = el("li"); li.appendChild(el("span", "st " + c.st, c.st === "ok" ? "READY" : c.st === "bad" ? "PROBLEM" : c.st === "skip" ? "OFF" : "—"));
      var d = el("div"); d.appendChild(el("b", null, k[1])); d.appendChild(el("div", "detail", c.text)); li.appendChild(d); ul.appendChild(li);
    });
  }
  async function runChecks() {
    savePrefs();
    state.checks = {};
    var src = sourceSpec();
    state.checks.capture = src.kind === "fixture"
      ? { st: "ok", text: "Demo frame selected — answers are about a synthetic picture, not your game." }
      : { st: "wait", text: "The device is opened when you press Start (so it is not taken from another app early)." };
    renderChecks();
    try {
      var r = await call("POST", "/guide/providers/check", { provider: providerSpec(), strict_local: $("gStrict").checked });
      state.checks.ai = r.ok ? { st: "ok", text: "Model " + (r.model || "demo") + " read the test image" + (r.served_model && r.served_model !== r.model ? " (served by " + r.served_model + ")" : "") + (r.latency_ms ? " in " + r.latency_ms + " ms" : "") + "." }
                             : { st: "bad", text: (r.blockers || []).join(" ") || "Not ready." };
      var dl = $("gModelList"); clear(dl); (r.models || []).forEach(function (m) { var o = el("option"); o.value = m; dl.appendChild(o); });
    } catch (e) { state.checks.ai = { st: "bad", text: e.message }; }
    renderChecks();
    if (!$("gVoiceOn").checked) { state.checks.voice = { st: "skip", text: "Voice is off: type questions; answers appear as captions." }; }
    else {
      try {
        var v = await call("POST", "/guide/voice/check", { voice: voiceSpec(), provider: providerSpec(), strict_local: $("gStrict").checked });
        state.checks.voice = v.ok ? { st: "ok", text: "Speech recognition (" + (v.stt_model || "whisper") + ") and speech synthesis are ready" + (v.local ? " on this PC." : v.service === "ollabridge_cloud" ? " through OllaBridge Cloud." : " (remote).") }
                                  : { st: "bad", text: v.problems.join(" ") };
        var sel = $("gVoiceName"), keep = sel.value; clear(sel); option(sel, "", "Service default", !keep);
        (v.voices || []).forEach(function (x) { option(sel, x.id, x.id + (x.gender ? " · " + x.gender : ""), x.id === keep); });
      } catch (e) { state.checks.voice = { st: "bad", text: e.message }; }
    }
    renderChecks();
  }

  // ---------- session ----------
  async function start() {
    savePrefs();
    $("gStartBtn").disabled = true;
    try {
      state.session = await call("POST", "/guide/session", {
        platform_id: platformFor(), game_id: $("gGame").value, source: sourceSpec(), provider: providerSpec(), voice: voiceSpec(),
        spoiler_policy: spoiler(), locale: $("gLang").value, strict_local: $("gStrict").checked,
        buddy: !!state.chat,
        wiki: ((window.GamePilotGames || {}).use || {}).wiki || "", game_title: ((window.GamePilotGames || {}).use || {}).game_title || "" });
      $("gApiKey").value = ""; $("gVoiceKey").value = ""; $("gObsPassword").value = "";  // the server holds them now
      showPlay(true);
      if (!state.chat) addMsg("guide", "Guide ready. Ask about what's on screen: just talk with hands-free on, or hold the talk button (or Space). You stay in control of the game.");
      return true;
    } catch (e) {
      state.lastStartError = e.message;
      state.checks.capture = { st: "bad", text: e.message }; renderChecks();
      return false;
    } finally { $("gStartBtn").disabled = false; }
  }
  async function stop() {
    stopRecording(true);
    handsFree(false);
    stopSpeech();
    try { await call("DELETE", "/guide/session"); } catch (e) { /* already stopped */ }
    state.session = null; showPlay(false);
  }
  function showPlay(on) {
    if (!on) state.chat = null;
    tell("session", on);
    $("gSetup").hidden = on || !state.advanced; $("gQuick").hidden = on;
    $("gPlay").hidden = !on; $("gStopBtn").hidden = !on;
    $("gHfRow").hidden = !$("gVoiceOn").checked;
    if (!on) handsFree(false);  // however the session ended, the microphone is released
    clearInterval(state.previewTimer); clearInterval(state.statusTimer);
    if (on) {
      $("gPtt").disabled = !$("gVoiceOn").checked;
      refreshPreview(); refreshStatus();
      state.previewTimer = setInterval(refreshPreview, 1000);
      state.statusTimer = setInterval(refreshStatus, 3000);
    } else { $("gPreview").removeAttribute("src"); clear($("gHistory")); $("gCaption").textContent = ""; setPill("Not started", ""); }
  }
  async function refreshPreview() {
    if (document.hidden || !state.session || (state.session.source || {}).kind === "none") return;
    try {
      var r = await call("GET", "/guide/frame.jpg", undefined, true);
      if (!r.ok) return;
      var b = await r.blob(), url = URL.createObjectURL(b), img = $("gPreview"), old = img.src;
      img.src = url; tell("picture", url); if (old && old.indexOf("blob:") === 0) URL.revokeObjectURL(old);
      $("gFixtureBadge").hidden = r.headers.get("X-Guide-Fixture") !== "1";
      $("gFrameMeta").textContent = "frame " + r.headers.get("X-Guide-Frame-Age") + "s old";
    } catch (e) { /* status shows problems */ }
  }
  function setPill(text, kind) {
    $("gStateText").textContent = text; $("gStatePill").className = "pill " + (kind || "");
    var side = $("gSideStatus"); if (side) side.textContent = (kind === "ok" ? "● " : kind === "warn" ? "◐ " : "○ ") + text.toLowerCase();
  }

  // ---------- Premium (read-only integrations; feature label, no billing) ----------
  function row(ul, st, title, detail) {
    var label = { ok: "READY", bad: "PROBLEM", skip: "OFF", busy: "IN USE" }[st] || "—";
    var li = el("li"); li.appendChild(el("span", "st " + st, label));
    var d = el("div"); d.appendChild(el("b", null, title)); if (detail) d.appendChild(el("div", "detail", detail)); li.appendChild(d); ul.appendChild(li);
  }
  async function loadPremium() {
    var ul = $("gOwners"); clear(ul);
    try {
      var p = await call("GET", "/guide/premium");
      if (p.autoteach && p.autoteach.url && !$("gAtUrl").value) $("gAtUrl").value = p.autoteach.url;
      $("gAtTokHint").textContent = p.autoteach && p.autoteach.token_configured ? "(configured on this PC)" : "";
      if (!p.capture_owners.length) row(ul, "ok", "No capture card is claimed", "Any app may open a card now.");
      p.capture_owners.forEach(function (o) {
        var since = o.since ? new Date(o.since * 1000).toLocaleTimeString() : "";
        row(ul, "busy", o.device + " · " + (o.app || "unknown app"), (o.owner ? o.owner + " · " : "") + (since ? "since " + since : "") + (o.pid ? " · process " + o.pid : ""));
      });
    } catch (e) { row(ul, "bad", "Could not read capture owners", e.message); }
  }
  async function checkAutoTeach() {
    var ul = $("gAtResult"); clear(ul); row(ul, "wait", "Checking…");
    try {
      var r = await call("POST", "/guide/premium/autoteach", { url: $("gAtUrl").value.trim(), token: $("gAtToken").value });
      $("gAtToken").value = ""; clear(ul);
      if (!r.configured) { row(ul, "skip", "Not connected", r.message); return; }
      if (!r.available) { row(ul, "bad", "BOT-MMORPG-AI is running, AutoTeach is not loaded", r.reason); return; }
      row(ul, "ok", "AutoTeach " + (r.version || "") + " found on this PC", "Read-only view. Use BOT-MMORPG-AI to plan, approve and train.");
      var jobs = Object.keys(r.jobs || {}).map(function (k) { return r.jobs[k] + " " + k.replace("_", " "); }).join(" · ");
      row(ul, jobs ? "ok" : "skip", "Training jobs", jobs || "No jobs yet.");
      if (r.last_review_ready) row(ul, "ok", "Latest model ready for review", [r.last_review_ready.game_id, r.last_review_ready.task_id, r.last_review_ready.job_id].filter(Boolean).join(" · "));
      var pct = function (x) { return x == null ? "?" : Math.round(x * 100) + "%"; };
      if (r.models) {
        row(ul, "ok", "Trained models: " + r.models.accepted + " accepted, " + r.models.rejected + " rejected by the evaluation gate", r.models.note);
        r.models.versions.forEach(function (v) {
          row(ul, v.current ? "ok" : "wait", (v.current ? "Current: " : "Earlier: ") + v.model_id,
              "simulator success " + pct(v.success_rate) + " vs random " + pct(v.baseline_success_rate) +
              (v.frame_accuracy != null ? " · frame accuracy " + pct(v.frame_accuracy) : "") + " · job " + v.job_id);
        });
      } else if (r.models_error) row(ul, "bad", "Model history unavailable", r.models_error);
    } catch (e) { clear(ul); row(ul, "bad", "AutoTeach check failed", e.message); }
  }
  async function refreshStatus() {
    try {
      var s = await call("GET", "/guide/session");
      if (!s.active) { showPlay(false); return; }
      state.session = s; tell("status", s);
      var h = s.source.health, ul = $("gHealth"); clear(ul);
      (h.problems || []).forEach(function (p) { ul.appendChild(el("li", null, "⚠ " + p)); });
      if (s.source.kind === "none") setPill("Chatting · no game picture", "ok");
      else setPill(s.source.fixture ? "Demo session" : h.ok ? "Live · " + s.provider.label : "Check capture", s.source.fixture ? "warn" : h.ok ? "ok" : "warn");
      var m = $("gSessionMeta"); clear(m);
      [s.provider.label + (s.provider.model ? " · " + s.provider.model : ""), s.provider.local ? "local" : "cloud",
       s.voice.enabled ? "voice on" + (s.voice.local ? " (local)" : " (remote)") : "voice off", "turns " + s.turns,
       s.last_latency_ms && s.last_latency_ms.total ? "last answer " + s.last_latency_ms.total + " ms" : ""]
        .filter(Boolean).forEach(function (t) { m.appendChild(el("span", null, t)); });
    } catch (e) { /* transient */ }
  }

  // ---------- conversation ----------
  function addMsg(kind, text, ans) {
    tell("message", { kind: kind, text: text, answer: ans || null });
    var box = $("gHistory"), m = el("div", "g-msg " + kind);
    m.appendChild(el("div", null, text));
    if (ans) {
      var meta = [ans.provider, ans.served_model && ans.served_model !== ans.requested_model ? "served by " + ans.served_model : "",
                  ans.latency_ms && ans.latency_ms.total ? ans.latency_ms.total + " ms" : "", ans.fixture_frame ? "DEMO FRAME" : ""].filter(Boolean).join(" · ");
      m.appendChild(el("div", "meta", meta));
      var parts = [["Seen on screen", ans.observed], ["From the guide", (ans.retrieved || []).map(function (r) { return r.title + " — " + r.source + (r.verification === "unverified" ? " (not checked in game yet)" : ""); })],
                   ["Guessing", ans.inferred], ["Not sure", ans.unknowns]].filter(function (p) { return p[1] && p[1].length; });
      if (parts.length) {
        var d = el("details"); d.appendChild(el("summary", null, "Why I think so"));
        parts.forEach(function (p) { d.appendChild(el("b", null, p[0])); var ul = el("ul"); p[1].forEach(function (x) { ul.appendChild(el("li", null, x)); }); d.appendChild(ul); });
        m.appendChild(d);
      }
    }
    box.appendChild(m); box.scrollTop = box.scrollHeight;
  }
  // Spoken answers: sentence one arrives with the answer; the rest are fetched
  // from /guide/speak one ahead while the current one plays. Any new question,
  // cancel, mute or stop bumps speechGen, which ends the chain.
  function stopSpeech() {
    state.speechGen = (state.speechGen || 0) + 1; tell("talk", null);
    if (state.audio) { state.audio.pause(); state.audio = null; }
  }
  function playBlob(blob, gen) {
    return new Promise(function (resolve) {
      if (gen !== state.speechGen || state.muted) return resolve(false);
      var url = URL.createObjectURL(blob);
      var a = new Audio(url); state.audio = a;
      var done = function (ok) { tell("talk", null); URL.revokeObjectURL(url); resolve(ok); };
      a.onended = function () { done(gen === state.speechGen); };
      a.onerror = function () { done(false); };
      a.onpause = function () { if (!a.ended) done(false); };
      var sink = $("gSpeaker").value;
      a.onplaying = function () { tell("talk", { audio: a, blob: blob }); };
      var go = function () { a.play().catch(function () { done(false); /* autoplay blocked: captions remain */ }); };
      if (sink && a.setSinkId) a.setSinkId(sink).then(go, go); else go();
    });
  }
  function fetchSpeech(text) {
    return call("POST", "/guide/speak", { text: text }, true).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.blob();
    });
  }
  async function speakAnswer(speech) {
    stopSpeech();
    var gen = state.speechGen;
    if (!speech || !speech.wav_b64 || state.muted) return;
    var bytes = Uint8Array.from(atob(speech.wav_b64), function (c) { return c.charCodeAt(0); });
    var rest = (speech.rest || []).slice();
    var next = rest.length ? fetchSpeech(rest.shift()) : null;
    var ok = await playBlob(new Blob([bytes], { type: "audio/wav" }), gen);
    while (ok && next) {
      var blob;
      try { blob = await next; } catch (e) { addMsg("err", "Voice reply stopped: " + e.message + " (the caption has the full answer)"); return; }
      next = rest.length ? fetchSpeech(rest.shift()) : null;
      ok = await playBlob(blob, gen);
    }
  }
  // ---------- optional phone companion (Premium · advanced → Link phone) ----------
  // All of this talks to the loopback Guide API; the phone itself talks to a
  // separate encrypted gateway on the chosen private Wi-Fi address only.
  var mob = { timer: null };
  function mobMsg(t, bad) { $("gMobMsg").textContent = t || ""; $("gMobMsg").style.color = bad ? "var(--gp-danger)" : ""; }
  function renderMobile(m) {
    var sel = $("gMobAddr");
    if (m.addresses && !sel.options.length) {
      m.addresses.forEach(function (a) { var o = el("option", null, a); o.value = a; sel.appendChild(o); });
      if (!m.addresses.length) { var o = el("option", null, "No private Wi-Fi address found"); o.value = ""; sel.appendChild(o); }
    }
    if (m.address) sel.value = m.address;
    sel.disabled = !!m.enabled;
    $("gMobToggle").lastChild.textContent = m.enabled ? "Turn off" : "Turn on";
    $("gMobOnBox").hidden = !m.enabled;
    var list = $("gMobList"); clear(list);
    (m.pending || []).forEach(function (p) {
      var li = el("li", null, "Allow “" + p.name + "” (" + p.client + ") to link? ");
      var yes = el("button", "btn btn-ghost", "Allow"), no = el("button", "btn btn-ghost", "Deny");
      yes.type = no.type = "button";
      yes.onclick = function () { mobileCall("POST", "/guide/mobile/approve", { request_id: p.id, approve: true }); };
      no.onclick = function () { mobileCall("POST", "/guide/mobile/approve", { request_id: p.id, approve: false }); };
      li.appendChild(yes); li.appendChild(no); list.appendChild(li);
    });
    (m.devices || []).forEach(function (d) {
      var li = el("li", null, "📱 " + d.name + (m.mic_owner === d.id ? " · has the microphone" : "") + " ");
      var rm = el("button", "btn btn-ghost", "Remove"); rm.type = "button";
      rm.onclick = function () { mobileCall("DELETE", "/guide/mobile/devices/" + encodeURIComponent(d.id)); };
      li.appendChild(rm); list.appendChild(li);
    });
    if (m.enabled && !(m.devices || []).length && !(m.pending || []).length) list.appendChild(el("li", null, "No phone linked yet."));
    $("gMobMicBack").hidden = !m.mic_owner;
    if (!m.code) { clear($("gMobCode")); }
    if (m.enabled) mobMsg("On at https://" + m.address + ":" + m.port + " · security code " + m.fingerprint);
  }
  async function mobileCall(method, path, body) {
    try { var r = await call(method, path, body); if (path === "/guide/mobile/pair") showPairing(r); await loadMobile(); return r; }
    catch (e) { mobMsg(e.message, true); }
  }
  function showPairing(p) {
    var box = $("gMobCode"); clear(box);
    if (p.qr_svg_b64) { var img = el("img"); img.src = "data:image/svg+xml;base64," + p.qr_svg_b64; img.alt = "Pairing QR code for your phone"; img.width = 180; img.height = 180; box.appendChild(img); }
    box.appendChild(el("div", null, "Scan with your phone's camera, or type the code " + p.short_code + " on the phone."));
    box.appendChild(el("div", null, "The phone must show the same security code: " + p.fingerprint + ". The code works once, for 2 minutes."));
  }
  async function loadMobile() {
    try { renderMobile(await call("GET", "/guide/mobile")); }
    catch (e) { mobMsg(e.code === "mobile_unavailable" ? e.message : "Link phone is not available: " + e.message, true); }
  }
  function pollMobile(on) { clearInterval(mob.timer); mob.timer = on ? setInterval(loadMobile, 3000) : null; }

  function setMuted(on) {
    state.muted = !!on; var b = $("gMuteBtn");
    b.setAttribute("aria-pressed", String(state.muted)); b.lastChild.textContent = state.muted ? "Unmute voice" : "Mute voice";
    if (state.muted) stopSpeech();
  }
  // Spoken companion commands ("repeat that", "stop listening", "mute") are
  // recognised on the PC and only ever control the companion, never the game.
  var COMMAND_NOTES = { mute: "Voice muted. Say \u201cunmute\u201d or press Unmute voice.", unmute: "Voice on.",
    stop_listening: "Stopped listening. Turn Hands-free on again when you want.", stop_speaking: "Okay, stopped.", cancel: "Cancelled." };
  function applyCommand(r) {
    var c = r.answer.command;
    if (c === "mute") setMuted(true);
    else if (c === "unmute") setMuted(false);
    else if (c === "stop_listening") handsFree(false);
    else if (c === "stop_speaking" || c === "cancel") stopSpeech();
    if (COMMAND_NOTES[c]) { addMsg("guide", COMMAND_NOTES[c]); $("gCaption").textContent = COMMAND_NOTES[c]; return true; }
    return false;  // repeat and set_mode carry an answer to show and speak
  }
  function showAnswer(r) {
    var a = r.answer;
    if (a.command && applyCommand(r)) return;
    addMsg("guide", a.answer + (a.ask_user_to_show ? "  (Open the " + a.ask_user_to_show + " and ask again.)" : ""), a);
    $("gCaption").textContent = a.answer;
    if (r.speech && r.speech.wav_b64) speakAnswer(r.speech);
    else if (r.speech_error) addMsg("err", "Voice reply failed: " + r.speech_error.message + " (the caption above is the answer)");
  }
  async function askText() {
    var q = $("gQuestion").value.trim(); if (!q || state.busy) return;
    $("gQuestion").value = "";
    return ask(q);
  }
  async function ask(q) {
    if (state.busy) return;
    stopSpeech(); addMsg("you", q); setBusy(true); $("gCaption").textContent = (state.session.source || {}).kind === "none" ? "Thinking…" : "Looking at your screen…";
    try { showAnswer(await call("POST", "/guide/ask", { question: q, speak: $("gVoiceOn").checked })); }
    catch (e) { $("gCaption").textContent = ""; if (e.code !== "cancelled") addMsg("err", e.message); }
    finally { setBusy(false); }
  }

  // ---------- the Chat tab ----------
  async function chatStart() {  // same account, consent and voice as Quick play, but nothing is captured
    var cloud = quickSigned() && $("gQConsent").checked;
    if (cloud || !routeInfo().local || $("gRoute").value === "mock") useAccount(cloud);  // else: the local AI picked in Advanced setup
    state.chat = true;
    var ok = await start();
    if (!ok) { state.chat = null; throw new Error(state.lastStartError); }
    return $("gRoute").value !== "mock";
  }
  async function look(platform, spec) {
    var s = await call("POST", "/guide/look", { platform_id: platform, source: spec });
    state.session = s; await refreshStatus(); refreshPreview(); return s;
  }
  async function coach() {  // a tip nobody asked for: skipped while anyone is asking, talking or being heard
    if (state.busy || state.recorder || state.hfUtt || (state.audio && !state.audio.paused && !state.audio.ended)) return;
    setBusy(true);
    try { var r = await call("POST", "/guide/coach?speak=" + ($("gVoiceOn").checked && !state.muted)); if (r.answer) showAnswer(r); }
    finally { setBusy(false); }
  }

  // ---------- push to talk ----------
  async function startRecording() {
    if (state.recorder || state.busy || state.hfUtt || $("gPtt").disabled) return;
    try {
      var mic = $("gMic").value;
      state.stream = await navigator.mediaDevices.getUserMedia({ audio: mic ? { deviceId: { exact: mic }, echoCancellation: true } : { echoCancellation: true } });
    } catch (e) { addMsg("err", "Microphone unavailable: " + e.message); return; }
    stopSpeech();  // barge-in: stop the guide talking
    state.chunks = [];
    var mime = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm"].filter(function (t) { return window.MediaRecorder && MediaRecorder.isTypeSupported(t); })[0] || "";
    state.recorder = new MediaRecorder(state.stream, mime ? { mimeType: mime } : undefined);
    state.recorder.ondataavailable = function (ev) { if (ev.data.size) state.chunks.push(ev.data); };
    state.recorder.onstop = sendRecording;
    state.recorder.start();
    state.recStart = Date.now(); tell("listen", true);
    state.recTimer = setTimeout(function () { stopRecording(false); }, 14000);  // service limit ~15 s
    $("gPtt").classList.add("rec"); $("gPtt").querySelector("span").textContent = "Listening… release to ask";
  }
  function stopRecording(discard) {
    clearTimeout(state.recTimer);
    if (!state.recorder) return;
    state.discard = !!discard;
    try { state.recorder.stop(); } catch (e) { /* already stopped */ }
    if (state.stream) state.stream.getTracks().forEach(function (t) { t.stop(); });  // mic off immediately
    state.stream = null; state.recorder = null; tell("listen", false);
    $("gPtt").classList.remove("rec"); $("gPtt").querySelector("span").textContent = "Hold to talk";
  }
  async function sendRecording() {
    if (state.discard || !state.chunks.length || Date.now() - state.recStart < 300) { state.chunks = []; return; }
    var blob = new Blob(state.chunks, { type: state.chunks[0].type || "audio/webm" }); state.chunks = [];
    return sendAudio(blob, blob.type.indexOf("ogg") >= 0 ? "question.ogg" : "question.webm");
  }
  async function sendAudio(blob, name) {
    var fd = new FormData(); fd.append("audio", blob, name); fd.append("language", $("gLang").value);
    setBusy(true); $("gCaption").textContent = "Listening…";
    try {
      var r = await call("POST", "/guide/voice/ask", fd);
      addMsg("you", r.question); showAnswer(r);
    } catch (e) { $("gCaption").textContent = ""; if (e.code !== "cancelled") addMsg("err", e.message); }
    finally { setBusy(false); }
  }

  // ---------- hands-free: speak without pressing anything ----------
  // The player holds a controller and looks at the TV, so pressing a key on the
  // PC is awkward. With hands-free on, the microphone stays open while the
  // session runs; an utterance is recorded when the level rises above the room's
  // noise floor and sent after ~0.9 s of quiet. Nothing is sent while nobody is
  // speaking, and listening pauses while the Guide is thinking or talking, so it
  // does not answer itself. Turning it off (or stopping) releases the microphone.
  var HF = { minRms: 0.012, startFactor: 2.6, endFactor: 1.6, startMs: 150, endMs: 900, minSpeechMs: 350,
             maxMs: 14000, preRollMs: 600, outRate: 16000 };
  function hfLabel(text) { $("gHfState").textContent = text; }
  async function handsFree(on) {
    if (on === state.hf) return;
    if (!on) { hfStop(); return; }
    var mic = $("gMic").value;
    var audio = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    if (mic) audio.deviceId = { exact: mic };
    try { state.hfStream = await navigator.mediaDevices.getUserMedia({ audio: audio }); }
    catch (e) { addMsg("err", "Microphone unavailable for hands-free: " + e.message); return; }
    var Ctx = window.AudioContext || window.webkitAudioContext;
    var ctx = state.hfCtx = new Ctx(); try { await ctx.resume(); } catch (e) { /* resumes on the next click */ }
    // Raw samples, so the moment before speech was detected (the "Wh" of
    // "Where") is kept: a short rolling pre-roll is put in front of each question.
    var proc = state.hfProc = ctx.createScriptProcessor(2048, 1, 1);
    ctx.createMediaStreamSource(state.hfStream).connect(proc); proc.connect(ctx.destination);  // outputs silence
    state.hfRate = ctx.sampleRate; state.hfPre = []; state.hfPreLen = 0; state.hfUtt = null;
    state.hfFloor = 0.006; state.hfAbove = 0; state.hfBelow = 0; state.hf = true;
    proc.onaudioprocess = hfAudio;
    $("gHandsFree").setAttribute("aria-pressed", "true"); $("gHandsFree").lastChild.textContent = "Hands-free: on";
    tell("handsfree", true); $("gHfRow").classList.add("on"); hfLabel("Listening for your voice… just ask.");
  }
  function hfAudio(ev) {
    if (!state.hf) return;
    var input = ev.inputBuffer.getChannelData(0), chunk = new Float32Array(input), ms = 1000 * chunk.length / state.hfRate;
    var sum = 0; for (var i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
    var rms = Math.sqrt(sum / chunk.length);
    $("gHfLevel").style.width = Math.min(100, Math.round(rms * 900)) + "%";
    if (state.hfUtt) {  // recording a question
      state.hfUtt.push(chunk);
      var end = Math.max(HF.minRms * 0.7, state.hfFloor * HF.endFactor), now = Date.now();
      if (rms >= end) state.hfLastLoud = now;
      state.hfBelow = rms < end ? state.hfBelow + ms : 0;
      if (state.hfBelow >= HF.endMs || now - state.recStart > HF.maxMs) hfEnd();
      return;
    }
    state.hfPre.push(chunk); state.hfPreLen += ms;  // rolling pre-roll
    while (state.hfPreLen - 1000 * state.hfPre[0].length / state.hfRate > HF.preRollMs) state.hfPreLen -= 1000 * state.hfPre.shift().length / state.hfRate;
    var guideTalking = state.audio && !state.audio.paused && !state.audio.ended;
    if (state.busy || guideTalking || !state.session) {
      state.hfAbove = 0; hfLabel(state.busy ? "Thinking…" : guideTalking ? "Answering… (listening resumes after)" : "Listening for your voice… just ask."); return;
    }
    hfLabel("Listening for your voice… just ask.");
    if (rms < state.hfFloor * 1.5) state.hfFloor = Math.max(0.002, state.hfFloor * 0.95 + rms * 0.05);  // adapt in quiet only
    var start = Math.max(HF.minRms, state.hfFloor * HF.startFactor);
    state.hfAbove = rms > start ? state.hfAbove + ms : 0;
    if (state.hfAbove >= HF.startMs) hfBegin();
  }
  function hfBegin() {
    stopSpeech();
    state.hfUtt = state.hfPre.slice(); state.hfPre = []; state.hfPreLen = 0;
    state.recStart = Date.now() - HF.startMs; state.hfLastLoud = Date.now(); state.hfBelow = 0; state.hfAbove = 0;
    tell("listen", true); $("gHfRow").classList.add("rec"); hfLabel("Heard you… keep talking, then pause.");
  }
  function hfEnd() {
    var utt = state.hfUtt; state.hfUtt = null; tell("listen", false);
    $("gHfRow").classList.remove("rec");
    if (state.hfLastLoud - state.recStart < HF.minSpeechMs) return;  // a cough or a click: nothing is sent
    sendAudio(hfWav(utt, state.hfRate), "question.wav");
  }
  // Float32 at the device rate -> 16 kHz mono 16-bit WAV (what Whisper uses).
  function hfWav(chunks, rate) {
    var n = 0; chunks.forEach(function (c) { n += c.length; });
    var all = new Float32Array(n), o = 0; chunks.forEach(function (c) { all.set(c, o); o += c.length; });
    var ratio = rate / HF.outRate, len = Math.floor(n / ratio), pcm = new Int16Array(len);
    for (var i = 0; i < len; i++) {
      var a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio)), acc = 0;
      for (var k = a; k < b; k++) acc += all[k];
      var v = b > a ? acc / (b - a) : all[a]; v = Math.max(-1, Math.min(1, v));
      pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
    }
    var buf = new ArrayBuffer(44 + pcm.length * 2), d = new DataView(buf);
    function str(off, t) { for (var j = 0; j < t.length; j++) d.setUint8(off + j, t.charCodeAt(j)); }
    str(0, "RIFF"); d.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
    d.setUint32(16, 16, true); d.setUint16(20, 1, true); d.setUint16(22, 1, true); d.setUint32(24, HF.outRate, true);
    d.setUint32(28, HF.outRate * 2, true); d.setUint16(32, 2, true); d.setUint16(34, 16, true); str(36, "data");
    d.setUint32(40, pcm.length * 2, true); new Int16Array(buf, 44).set(pcm);
    return new Blob([buf], { type: "audio/wav" });
  }
  function hfStop() {
    state.hf = false; state.hfUtt = null; state.hfPre = []; tell("handsfree", false); tell("listen", false);
    if (state.hfProc) { state.hfProc.onaudioprocess = null; try { state.hfProc.disconnect(); } catch (e) { /* gone */ } }
    if (state.hfStream) state.hfStream.getTracks().forEach(function (t) { t.stop(); });  // microphone off
    if (state.hfCtx) state.hfCtx.close().catch(function () {});
    state.hfStream = null; state.hfCtx = null; state.hfProc = null;
    $("gHandsFree").setAttribute("aria-pressed", "false"); $("gHandsFree").lastChild.textContent = "Hands-free: off";
    $("gHfRow").classList.remove("on", "rec"); $("gHfLevel").style.width = "0";
    hfLabel("Turn on to just talk while you hold the controller. Headphones help.");
  }

  // ---------- quick play: PS5 + Elgato, one button ----------
  // Fills the same fields as the three steps and starts the same way, so the
  // quick path and the advanced path cannot drift apart.
  function quickSigned() {
    if (!state.catalog) return false;
    var ob = state.catalog.ollabridge || {};
    var p = state.catalog.providers.filter(function (x) { return x.route === "ollabridge_cloud"; })[0] || {};
    return !!(ob.paired || p.server_key_configured);
  }
  function quickRefresh() {
    var signed = quickSigned(), card = state.quickCard, waiting = !!state.signin;
    tell("account", signed);
    $("gQSignOut").hidden = signed || waiting; $("gQSignWait").hidden = !waiting || signed; $("gQSignedIn").hidden = !signed;
    $("gQSignText").textContent = signed
      ? "Signed in" + (state.catalog.ollabridge && state.catalog.ollabridge.device_id ? " · this PC is " + state.catalog.ollabridge.device_id : "") + ". Vision and voice use your account."
      : waiting ? "Waiting for you to approve on app.ollabridge.com…"
      : "AI and voice come from your OllaBridge Cloud account. One sign-in per PC.";
    if (signed && !state.modelsLoaded) quickLoadModels();
    $("gQSign").classList.toggle("ok", signed);
    $("gQCapture").classList.toggle("ok", !!card);
    $("gQConsentTile").classList.toggle("ok", $("gQConsent").checked);
    $("gQPlay").disabled = !(card && signed && $("gQConsent").checked);
  }
  async function quickFindCard(quiet) {
    if (!quiet) $("gQCaptureText").textContent = "Looking for your capture card…";
    var d = { video: [] };
    try { d = await call("GET", "/guide/devices" + (quiet ? "?video_only=1" : "")); } catch (e) { if (quiet) return; }
    var cards = (d.video || []).filter(function (v) { return v.likely_capture_card; });
    var before = state.quickCard ? state.quickCard.index + "|" + state.quickCard.name : "";
    state.quickCard = cards[0] || null;
    var now = state.quickCard ? state.quickCard.index + "|" + state.quickCard.name : "";
    if (quiet && before === now) return;  // nothing changed: leave the tile alone
    if (state.quickCard) $("gQCaptureText").textContent = state.quickCard.name + " is connected. Turn on the PS5 (HDCP off: Settings → System → HDMI).";
    else if ((d.video || []).length) $("gQCaptureText").textContent = "No Elgato card found (found: " + d.video.map(function (v) { return v.name; }).join(", ") + "). Plug the card's USB into this PC, or pick a device in Advanced setup.";
    else $("gQCaptureText").textContent = "No capture card found. Plug the Elgato's USB into this PC and press Find again. Close Elgato 4K Capture Utility or OBS if they are open.";
    quickRefresh();
  }
  async function quickPair() {
    var code = $("gQCode").value.trim(); if (!code) { $("gQCode").focus(); return; }
    $("gQPair").disabled = true; $("gQSignText").textContent = "Pairing…";
    try {
      var st = await call("POST", "/guide/ollabridge/pair", { code: code });
      $("gQCode").value = ""; state.catalog.ollabridge = st; state.modelsLoaded = false; $("gQPairRow").hidden = true;
      state.catalog.providers.forEach(function (p) { if (p.route === "ollabridge_cloud") p.server_key_configured = true; });
      (state.catalog.voice_services || []).forEach(function (v) { if (v.id === "ollabridge_cloud") v.server_key_configured = true; });
      if ($("gRoute").value === "ollabridge_cloud") showPairing(st);
      quickRefresh();
    } catch (e) { $("gQSignText").textContent = "Pairing failed: " + e.message; }
    finally { $("gQPair").disabled = false; }
  }
  // "Sign in with OllaBridge": GamePilot asks OllaBridge for a code, opens the
  // approval page, and collects the key itself once the player approves. The
  // secret device code stays on GamePilot's server.
  async function quickSignIn() {
    var tab = window.open("about:blank", "_blank");  // opened in the click, so it is not blocked
    try {
      var r = await call("POST", "/guide/ollabridge/signin");
      state.signin = r; $("gQUserCode").textContent = r.user_code; $("gQLink").href = r.verification_url;
      if (tab) { try { tab.opener = null; } catch (e) { /* cross-origin */ } tab.location.href = r.verification_url; }
      quickRefresh(); clearInterval(state.signinTimer);
      state.signinTimer = setInterval(quickPollSignIn, 2000);
    } catch (e) { if (tab) tab.close(); $("gQSignText").textContent = "Sign-in could not start: " + e.message; }
  }
  async function quickPollSignIn() {
    if (!state.signin) { clearInterval(state.signinTimer); return; }
    try {
      var r = await call("GET", "/guide/ollabridge/signin");
      if (r.state === "pending") return;
      clearInterval(state.signinTimer); state.signin = null;
      if (r.state === "approved") {
        state.catalog.ollabridge = r;
        state.catalog.providers.forEach(function (p) { if (p.route === "ollabridge_cloud") p.server_key_configured = true; });
        (state.catalog.voice_services || []).forEach(function (v) { if (v.id === "ollabridge_cloud") v.server_key_configured = true; });
        if ($("gRoute").value === "ollabridge_cloud") showPairing(r);
        state.modelsLoaded = false; quickRefresh();
      } else { quickRefresh(); $("gQSignText").textContent = r.state === "expired" ? "The sign-in code expired. Press Sign in again." : "Sign-in was cancelled."; }
    } catch (e) { clearInterval(state.signinTimer); state.signin = null; quickRefresh(); $("gQSignText").textContent = e.message; }
  }
  function quickCancelSignIn() { clearInterval(state.signinTimer); state.signin = null; quickRefresh(); }
  async function quickLoadModels() {
    state.modelsLoaded = true;
    var sel = $("gQModel"), keep = sel.value || loadPrefs().quickModel; clear(sel);
    try {
      var r = await call("GET", "/guide/ollabridge/models");
      var tag = { free: "free", may_cost: "may use paid providers", unknown: "" };
      r.models.forEach(function (m) {
        var bits = [m.cost === "free" ? "free" : tag[m.cost], m.vision_checked ? "reads game screens" : "", m.status && m.status !== "healthy" ? m.status : ""].filter(Boolean).join(" · ");
        option(sel, m.id, m.name + (bits ? "  —  " + bits : ""), m.id === (keep || r.recommended));
      });
      state.quickModels = r.models; quickModelNote();
    } catch (e) {
      option(sel, "free-fast", "Free Fast", true);
      $("gQModelNote").textContent = "Could not load your models (" + e.message + "); using Free Fast.";
    }
  }
  function quickModelNote() {
    var m = (state.quickModels || []).filter(function (x) { return x.id === $("gQModel").value; })[0];
    if (!m) return;
    $("gQModelNote").textContent = (m.description || "") + (m.vision_checked ? "" : " Not yet checked with game screenshots: Play checks it first.") + (m.cost === "may_cost" ? " May fall back to paid providers if your account allows it." : "");
  }
  async function quickPlay(demo) {
    var cloud = quickSigned() && $("gQConsent").checked;
    if (!demo && !(state.quickCard && cloud)) { quickRefresh(); return; }
    $("gQStatus").textContent = demo ? "Starting the demo…" : "Starting… (the AI is checked first)";
    $("gQPlay").disabled = true;
    $("gPlatform").value = "ps5";
    await fillSources({ source: demo ? "fixture:north_east" : "uvc:" + state.quickCard.index });
    $("gSource").value = demo ? "fixture:north_east" : "uvc:" + state.quickCard.index; sourceChanged();
    $("gGame").value = $("gQGame").value;
    useAccount(cloud);
    var ok = await start();
    $("gQStatus").textContent = ok ? "" : "Could not start: " + state.lastStartError;
    if (ok && $("gVoiceOn").checked && $("gQHandsFree").checked) handsFree(true);
    quickRefresh();
  }
  function useAccount(cloud) {
    if (cloud) {
      $("gRoute").value = "ollabridge_cloud"; routeChanged();
      $("gModel").value = $("gQModel").value || "free-fast";
      $("gStrict").checked = false; $("gCloudConsent").checked = true;
      $("gVoiceOn").checked = true; $("gVoiceService").value = "ollabridge_cloud"; voiceServiceChanged();
      $("gVoiceConsent").checked = true;
    } else {  // demo without sign-in: the built-in demo reader, nothing leaves the PC
      $("gRoute").value = "mock"; routeChanged(); $("gModel").value = ""; $("gVoiceOn").checked = false; $("gStrict").checked = true;
    }
  }
  function quickInit(prefs) {
    var g = $("gQGame"); clear(g);
    Object.keys(state.catalog.games).forEach(function (id) {
      if (state.catalog.games[id].platforms.indexOf("ps5") >= 0) option(g, id, state.catalog.games[id].title, id === (prefs.game || "gta_vi"));
    });
    $("gQConsent").checked = !!prefs.quickConsent;
    $("gQFind").addEventListener("click", quickFindCard);
    $("gQPair").addEventListener("click", quickPair);
    $("gQSignIn").addEventListener("click", quickSignIn);
    $("gQHaveCode").addEventListener("click", function () { $("gQPairRow").hidden = !$("gQPairRow").hidden; if (!$("gQPairRow").hidden) $("gQCode").focus(); });
    $("gQCancelSignIn").addEventListener("click", quickCancelSignIn);
    $("gQSignOutBtn").addEventListener("click", async function () { await forgetOllaBridge(); state.modelsLoaded = false; quickRefresh(); });
    $("gQModel").addEventListener("change", function () {
      quickModelNote(); var p = loadPrefs(); p.quickModel = this.value; try { localStorage.setItem(PREFS, JSON.stringify(p)); } catch (e) { /* private mode */ }
    });
    $("gQCode").addEventListener("keydown", function (e) { if (e.key === "Enter") quickPair(); });
    $("gQConsent").addEventListener("change", function () {
      var p = loadPrefs(); p.quickConsent = this.checked; try { localStorage.setItem(PREFS, JSON.stringify(p)); } catch (e) { /* private mode */ }
      quickRefresh();
    });
    // Answers and the voice follow this language; the voice is the service's
    // preset for it unless one is picked in Advanced setup.
    $("gQLang").value = prefs.lang || $("gLang").value || "en"; $("gLang").value = $("gQLang").value;
    $("gQLang").addEventListener("change", function () { $("gLang").value = this.value; $("gVoiceName").value = ""; savePrefs(); });
    $("gLang").addEventListener("change", function () { $("gQLang").value = this.value; });
    $("gQGame").addEventListener("change", function () { $("gGame").value = this.value; savePrefs(); });
    $("gQPlay").addEventListener("click", function () { quickPlay(false); });
    $("gQHandsFree").checked = prefs.handsFree !== false;
    $("gQHandsFree").addEventListener("change", function () { var p = loadPrefs(); p.handsFree = this.checked; try { localStorage.setItem(PREFS, JSON.stringify(p)); } catch (e) { /* private mode */ } });
    $("gHandsFree").addEventListener("click", function () { handsFree(!state.hf); });
    $("gQDemo").addEventListener("click", function () { quickPlay(true); });
    $("gQAdvanced").addEventListener("click", function () {
      state.advanced = !state.advanced; $("gSetup").hidden = !state.advanced;
      this.lastChild.textContent = state.advanced ? "Hide advanced setup" : "Advanced setup";
    });
    quickFindCard();
    // Plug-and-play: notice the card being plugged in or out while Quick play
    // is on screen (names only; the card is not opened until Play).
    state.cardWatch = setInterval(function () {
      if (!$("gQuick").hidden && !document.hidden && !state.session) quickFindCard(true);
    }, 3000);
  }
  function goto(step) {
    state.step = step;
    document.querySelectorAll(".g-step").forEach(function (b) { b.classList.toggle("active", +b.dataset.step === step); });
    document.querySelectorAll(".g-pane").forEach(function (p) { p.hidden = +p.dataset.pane !== step; });
    if (step === 3) { renderChecks(); savePrefs(); }
  }

  async function init(root) {
    if (!$("gSetup")) return;
    var prefs = loadPrefs();
    try { state.catalog = await call("GET", "/guide/catalog"); }
    catch (e) { $("gPlatformNote").textContent = "Guide service unavailable: " + e.message; return; }
    var vs = $("gVoiceService"); clear(vs);
    (state.catalog.voice_services || []).forEach(function (v) { option(vs, v.id, v.label, false); });
    state.voiceServicePicked = !!prefs.voiceServicePicked;
    vs.value = prefs.voiceService || "sonicagent";
    if (!vs.value) vs.value = "sonicagent";
    vs.addEventListener("change", function () { state.voiceServicePicked = true; voiceServiceChanged(); });
    fillPlatforms(prefs); await fillSources(prefs); sourceChanged(); fillRoutes(prefs);
    voiceServiceChanged();
    quickInit(prefs);
    if (prefs.model) $("gModel").value = prefs.model;
    if (prefs.base) $("gBaseUrl").value = prefs.base;
    if (prefs.strict === false) $("gStrict").checked = false;
    if (prefs.spoil) { var r = document.querySelector('input[name="gSpoil"][value="' + prefs.spoil + '"]'); if (r) r.checked = true; }
    if (prefs.voiceOn) $("gVoiceOn").checked = true;
    if (prefs.voiceUrl) $("gVoiceUrl").value = prefs.voiceUrl;
    if (prefs.lang) $("gLang").value = prefs.lang;
    $("gVoiceKeyHint").textContent = state.catalog.voice_server_key_configured ? "(configured on this PC)" : "";
    fillAudioDevices(prefs).catch(function () {});
    document.querySelectorAll(".g-step").forEach(function (b) { b.addEventListener("click", function () { goto(+b.dataset.step); }); });
    document.querySelectorAll("[data-goto]").forEach(function (b) { b.addEventListener("click", function () { goto(+b.dataset.goto); }); });
    $("gPlatform").addEventListener("change", function () { fillSources({}).then(sourceChanged); });
    $("gRefreshDevices").addEventListener("click", function () { fillSources(loadPrefs()); });
    $("gRoute").addEventListener("change", function () { routeChanged(); voiceServiceChanged(); });
    $("gStrict").addEventListener("change", function () { if ($("gStrict").checked && !routeInfo().local) { $("gRoute").value = "mock"; routeChanged(); } });
    $("gRunChecks").addEventListener("click", runChecks);
    $("gSource").addEventListener("change", sourceChanged);
    $("gObsConnect").addEventListener("click", connectObs);
    $("gObPair").addEventListener("click", pairOllaBridge);
    $("gObCode").addEventListener("keydown", function (e) { if (e.key === "Enter") pairOllaBridge(); });
    $("gObForget").addEventListener("click", forgetOllaBridge);
    $("gAtCheck").addEventListener("click", checkAutoTeach);
    $("gOwnersRefresh").addEventListener("click", loadPremium);
    $("gPremium").addEventListener("toggle", function () { if (this.open) { loadPremium(); loadMobile(); } pollMobile(this.open); });
    $("gMobToggle").addEventListener("click", function () {
      var on = $("gMobOnBox").hidden;
      if (on && !$("gMobAddr").value) return mobMsg("Connect this PC to your home Wi-Fi first.", true);
      mobileCall("POST", on ? "/guide/mobile/enable" : "/guide/mobile/disable", on ? { address: $("gMobAddr").value } : undefined);
    });
    $("gMobPair").addEventListener("click", function () { mobileCall("POST", "/guide/mobile/pair"); });
    $("gMobMicBack").addEventListener("click", function () { mobileCall("POST", "/guide/mobile/mic/take-back"); });
    $("gStartBtn").addEventListener("click", start);
    $("gStopBtn").addEventListener("click", stop);
    $("gAskBtn").addEventListener("click", askText);
    $("gQuestion").addEventListener("keydown", function (e) { if (e.key === "Enter") askText(); });
    $("gCancelBtn").addEventListener("click", function () { stopRecording(true); stopSpeech(); call("POST", "/guide/cancel").catch(function () {}); $("gCaption").textContent = ""; });
    $("gMuteBtn").addEventListener("click", function () { setMuted(!state.muted); });
    $("gClearBtn").addEventListener("click", function () { call("DELETE", "/guide/history").catch(function () {}); clear($("gHistory")); $("gCaption").textContent = ""; tell("cleared"); });
    var ptt = $("gPtt");
    ptt.addEventListener("pointerdown", function (e) { e.preventDefault(); startRecording(); });
    ["pointerup", "pointerleave", "pointercancel"].forEach(function (t) { ptt.addEventListener(t, function () { stopRecording(false); }); });
    document.addEventListener("keydown", function (e) {
      if (e.code === "Space" && !e.repeat && !$("gPlay").hidden && !/^(INPUT|TEXTAREA|SELECT|BUTTON|SUMMARY)$/.test(document.activeElement.tagName)) { e.preventDefault(); startRecording(); }
    });
    document.addEventListener("keyup", function (e) { if (e.code === "Space" && !$("gPlay").hidden) stopRecording(false); });
    window.addEventListener("pagehide", function () { stopRecording(true); });
    try { var s = await call("GET", "/guide/session"); if (s.active) {  // the page was loaded again: the conversation is still there
      state.session = s; state.chat = !!(s.settings || {}).buddy; showPlay(true);
      (s.history || []).forEach(function (t) { if (t.q.charAt(0) !== "(") addMsg("you", t.q); addMsg("guide", t.a); }); }  } catch (e) { /* none */ }
  }

  window.GamePilotGuide = { init: init, state: state, chatStart: chatStart, look: look, coach: coach, ask: ask, stop: stop, talk: startRecording,
    talkEnd: function () { stopRecording(false); }, handsFree: handsFree, mute: setMuted, call: call, cancel: function () { $("gCancelBtn").click(); }, signed: quickSigned };
})();
