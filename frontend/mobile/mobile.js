/* GamePilot companion (phone). Talks only to the PC's companion gateway on this
 * Wi-Fi. Credentials stay in memory (never localStorage, never in URLs sent to
 * the server); reloading the page means linking again. Text is shown with
 * textContent only. The phone controls the companion, never the game. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var st = { deviceToken: null, access: null, accessUntil: 0, muted: false, rec: null, chunks: [], audio: null };

  function show(view) { ["vLink", "vWait", "vTalk"].forEach(function (v) { $(v).hidden = v !== view; }); }
  function err(msg) { $("err").textContent = msg || ""; $("err").hidden = !msg; }
  function caption(t) { $("caption").textContent = t; }

  // The QR opens https://<pc>:<port>/m/#c=<one-time code>&fp=<fingerprint>. The
  // fragment never reaches the server; we read it once and remove it.
  var frag = new URLSearchParams(location.hash.slice(1));
  if (frag.get("c")) {
    $("code").value = frag.get("c"); $("code").hidden = true; history.replaceState(null, "", location.pathname);
    $("codeLabel").textContent = "✓ Pairing code from the QR";
  }
  if (frag.get("fp")) { var f = frag.get("fp"); $("fp").textContent = [0, 4, 8, 12].map(function (i) { return f.slice(i, i + 4).toUpperCase(); }).join(" "); }

  async function req(method, path, body, auth, form) {
    var h = {}; if (auth) h.Authorization = "Bearer " + (await accessToken());
    var opt = { method: method, headers: h, cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer" };
    if (form) opt.body = form; else if (body) { h["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    var r = await fetch(path, opt), j = {};
    try { j = await r.json(); } catch (e) { /* not json */ }
    if (r.status === 401 && path.indexOf("/m/v1/pair") !== 0) unlinked();
    if (!r.ok) { var e2 = new Error((j.error && j.error.message) || ("HTTP " + r.status)); e2.code = j.error && j.error.code; e2.status = r.status; throw e2; }
    return j;
  }
  function unlinked() {  // removed on the PC, expired, or the PC restarted the link
    st.deviceToken = st.access = null; $("conn").textContent = "Not linked"; $("conn").classList.remove("on"); show("vLink");
    setTimeout(function () { err("This phone is no longer linked. On the PC, show a new code and link again."); }, 0);
  }
  async function accessToken() {
    if (st.access && Date.now() < st.accessUntil - 30000) return st.access;
    var t = await req("POST", "/m/v1/token", { device_token: st.deviceToken });
    st.access = t.access_token; st.accessUntil = Date.now() + t.expires_in * 1000;
    return st.access;
  }

  // ---- link ----
  $("pairBtn").addEventListener("click", async function () {
    err(""); var code = $("code").value.trim(); if (!code) return err("Enter the code shown on the PC.");
    try {
      var p = await req("POST", "/m/v1/pair", { code: code, name: $("name").value.trim() || "Phone" });
      show("vWait");
      for (var i = 0; i < 90; i++) {
        await new Promise(function (r) { setTimeout(r, 2000); });
        var s = await req("GET", "/m/v1/pair/" + encodeURIComponent(p.request_id));
        if (s.state === "approved") { st.deviceToken = s.device_token; $("code").value = ""; return ready(); }
        if (s.state === "refused") { show("vLink"); return err("The PC said no."); }
      }
      show("vLink"); err("No answer from the PC. Show a new code and try again.");
    } catch (e) { show("vLink"); err(e.message); }
  });

  async function ready() {
    show("vTalk"); $("conn").textContent = "Linked"; $("conn").classList.add("on");
    try {
      var s = await req("GET", "/m/v1/status", null, true);
      $("ready").textContent = s.active ? "Ready to play" : "Start the Guide on your PC";
      $("game").textContent = s.active ? (s.game_title || s.game || "") + (s.fixture ? " · demo picture" : "") + (s.voice ? "" : " · voice is off on the PC") : "";
    } catch (e) { err(e.message); }
  }

  // ---- answers ----
  function stopAudio() { if (st.audio) { st.audio.pause(); st.audio = null; } }
  function play(speech) {
    stopAudio(); if (!speech || !speech.wav_b64 || st.muted) return;
    var bytes = Uint8Array.from(atob(speech.wav_b64), function (c) { return c.charCodeAt(0); });
    var url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
    st.audio = new Audio(url); st.audio.onended = function () { URL.revokeObjectURL(url); };
    st.audio.play().catch(function () { /* autoplay blocked: the caption has it */ });
  }
  function answered(r) {
    var a = r.answer || {};
    if (a.command === "mute") { setMuted(true); return caption("Muted."); }
    if (a.command === "unmute") { setMuted(false); return caption("Voice on."); }
    if (a.command && !a.answer) return caption("Okay.");
    caption(a.answer || "—"); play(r.speech);
  }
  async function askText(q) {
    err(""); caption("Looking at your screen…");
    try { answered(await req("POST", "/m/v1/ask", { text: q, speak: !st.muted }, true)); }
    catch (e) { caption(""); err(e.code === "online_mode" ? e.message : e.message); }
  }
  $("typeForm").addEventListener("submit", function (ev) { ev.preventDefault(); var q = $("q").value.trim(); if (q) { $("q").value = ""; askText(q); } });
  $("replay").addEventListener("click", async function () { try { answered(await req("POST", "/m/v1/replay", null, true)); } catch (e) { err(e.message); } });
  $("cancel").addEventListener("click", async function () { stopAudio(); try { await req("POST", "/m/v1/cancel", null, true); caption("Cancelled."); } catch (e) { err(e.message); } });
  function setMuted(on) { st.muted = on; $("mute").setAttribute("aria-pressed", String(on)); $("mute").textContent = on ? "🔊 Unmute" : "🔇 Mute"; if (on) stopAudio(); }
  $("mute").addEventListener("click", function () { setMuted(!st.muted); });

  // ---- hold to talk: the microphone is on only while the button is held ----
  async function startTalk(ev) {
    ev.preventDefault(); if (st.rec) return; err(""); stopAudio();
    try { await req("POST", "/m/v1/mic", { take: true }, true); }
    catch (e) { return err(e.message); }
    var stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch (e) { await req("POST", "/m/v1/mic", { take: false }, true).catch(function () {}); return err("Microphone blocked. Allow it in the browser settings, or type your question."); }
    var mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].filter(function (t) { return window.MediaRecorder && MediaRecorder.isTypeSupported(t); })[0] || "";
    st.chunks = []; st.rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
    st.rec.ondataavailable = function (e) { if (e.data.size) st.chunks.push(e.data); };
    st.rec.onstop = function () { stream.getTracks().forEach(function (t) { t.stop(); }); send(); };
    st.rec.start(); st.started = Date.now(); st.timer = setTimeout(stopTalk, 14000);
    $("talk").classList.add("rec"); $("talk").setAttribute("aria-pressed", "true"); $("talkLabel").textContent = "Listening… let go to ask";
  }
  function stopTalk() {
    clearTimeout(st.timer); if (!st.rec) return;
    try { st.rec.stop(); } catch (e) { /* stopped */ }
    st.rec = null; $("talk").classList.remove("rec"); $("talk").setAttribute("aria-pressed", "false"); $("talkLabel").textContent = "Hold to talk";
  }
  async function send() {
    var short = Date.now() - st.started < 300, chunks = st.chunks; st.chunks = [];
    if (short || !chunks.length) { await req("POST", "/m/v1/mic", { take: false }, true).catch(function () {}); return; }
    var fd = new FormData(); fd.append("audio", new Blob(chunks, { type: chunks[0].type || "audio/webm" }), "question.webm");
    caption("Listening…");
    try { answered(await req("POST", "/m/v1/voice/ask", null, true, fd)); }
    catch (e) { caption(""); err(e.message); }
    finally { await req("POST", "/m/v1/mic", { take: false }, true).catch(function () {}); }
  }
  $("talk").addEventListener("pointerdown", startTalk);
  ["pointerup", "pointercancel", "pointerleave"].forEach(function (t) { $("talk").addEventListener(t, stopTalk); });
  $("talk").addEventListener("keydown", function (e) { if ((e.key === " " || e.key === "Enter") && !e.repeat) startTalk(e); });
  $("talk").addEventListener("keyup", function (e) { if (e.key === " " || e.key === "Enter") stopTalk(); });

  $("disc").addEventListener("click", async function () {
    stopTalk(); stopAudio();
    try { await req("POST", "/m/v1/disconnect", null, true); } catch (e) { /* already gone */ }
    st.deviceToken = st.access = null; $("conn").textContent = "Not linked"; $("conn").classList.remove("on"); show("vLink"); caption("");
  });
  document.addEventListener("visibilitychange", function () { if (document.hidden) stopTalk(); });  // never record in the background
})();
