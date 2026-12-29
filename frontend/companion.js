/* Chat tab: talk with Bit, the robot, about the game you picked. It shows the same session as the AI Guide (guide.js):
   one conversation, one microphone, one capture card. Bit sees the game only after "Show my game" and never presses a button. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); }, PREFS = "gp.chat.prefs", TIP_EVERY = 60000, NAP_AFTER = 180000;
  var st = { on: false, busy: false, listen: false, talk: null, mood: "calm", sees: false, coach: 0, last: Date.now(), moodT: 0, gen: 0, typing: null };
  var G = function () { return window.GamePilotGuide; };
  var WORDS = { calm: "Bit is ready", happy: "Bit is happy", excited: "Bit is excited!", surprised: "Whoa!", worried: "Bit is worried", sad: "Bit feels with you", sleepy: "Bit is asleep" };
  var CHIPS = { off: ["Give me a tip for beginners", "What can I do in this game?", "Tell me a gaming joke"],
                on: ["What should I do now?", "Read my mission to me", "Where do I go?", "How do I win this fight?"] };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function prefs(p) { try { if (p) localStorage.setItem(PREFS, JSON.stringify(p)); return JSON.parse(localStorage.getItem(PREFS) || "{}"); } catch (e) { return {}; } }
  function hear(what, fn) { document.addEventListener("gp:" + what, function (e) { fn(e.detail); }); }

  // ---------- Bit's face ----------
  function face() {
    var b = $("ccBot"), doing = st.listen ? "listen" : st.talk ? "talk" : st.busy ? "think" : "";
    var mood = !st.on ? (st.mood === "happy" ? "happy" : "sleepy") : doing && st.mood === "sleepy" ? "calm" : doing === "listen" || doing === "think" ? "calm" : st.mood;
    b.dataset.mood = mood; b.dataset.doing = doing;
    if (doing === "think") { b.style.setProperty("--ex", "6px"); b.style.setProperty("--ey", "-8px"); }
    else if (doing) { b.style.setProperty("--ex", "0px"); b.style.setProperty("--ey", "0px"); }
    $("ccState").textContent = { listen: "Listening…", talk: "Talking", think: st.sees ? "Looking at your game…" : "Thinking…" }[doing] || WORDS[mood];
  }
  function feel(mood, ms) {
    st.mood = WORDS[mood] ? mood : "calm"; st.last = Date.now(); clearTimeout(st.moodT);
    if (ms && st.mood !== "calm") st.moodT = setTimeout(function () { if (st.talk) return feel(st.mood, 2000); st.mood = "calm"; face(); }, ms);
    face();
  }
  // The mouth follows the real voice: loudness is read from the same sound that is playing.
  async function mouth(t) {
    var gen = ++st.gen, b = $("ccBot"), loud = null; st.talk = t; face(); if (!t) return;
    try {
      var C = window.OfflineAudioContext || window.webkitOfflineAudioContext, buf = await new C(1, 1, 16000).decodeAudioData(await t.blob.arrayBuffer());
      var d = buf.getChannelData(0), step = Math.floor(buf.sampleRate / 30), top = 0.01; loud = [];
      for (var i = 0; i < d.length; i += step) { var s = 0, n = Math.min(step, d.length - i); for (var k = 0; k < n; k++) s += d[i + k] * d[i + k]; s = Math.sqrt(s / n); loud.push(s); top = Math.max(top, s); }
      loud = loud.map(function (x) { return x / top; });
    } catch (e) { loud = null; }
    (function frame() {
      if (gen !== st.gen) return;
      var x = loud ? loud[Math.floor(t.audio.currentTime * 30)] || 0 : 0.5 + 0.5 * Math.sin(Date.now() / 90);
      b.style.setProperty("--open", (0.18 + x * 1.1).toFixed(2)); requestAnimationFrame(frame);
    })();
  }
  function idle() {
    if (!st.on || document.hidden || st.busy || st.talk || st.listen) return;
    if (Date.now() - st.last > NAP_AFTER && st.mood === "calm") { st.mood = "sleepy"; face(); }
    if (st.mood !== "calm") return;
    var b = $("ccBot"), look = [[0, 0], [0, 0], [-9, 0], [9, 0], [6, -5], [-6, 4]][Math.floor(Math.random() * 6)];
    b.style.setProperty("--ex", look[0] + "px"); b.style.setProperty("--ey", look[1] + "px");
  }

  // ---------- conversation ----------
  function scroll() { var l = $("ccLog"); l.scrollTop = l.scrollHeight; }
  function message(m) {
    var row = el("div", "cc-msg " + (m.kind === "guide" ? "bit" : m.kind)), a = m.answer; row.appendChild(el("div", null, m.text));
    var parts = a ? [["I saw", a.observed], ["I looked it up", (a.retrieved || []).map(function (r) { return r.title + ": " + r.source + (r.verification === "unverified" ? " (not checked in the game yet)" : ""); })], ["I'm guessing", a.inferred], ["I'm not sure", a.unknowns]].filter(function (p) { return p[1] && p[1].length; }) : [];
    if (parts.length) {
      var d = el("details"); d.appendChild(el("summary", null, "How do you know?"));
      parts.forEach(function (p) { d.appendChild(el("b", null, p[0])); var ul = el("ul"); p[1].forEach(function (x) { ul.appendChild(el("li", null, x)); }); d.appendChild(ul); }); row.appendChild(d);
    }
    $("ccLog").insertBefore(row, st.typing); scroll();
    if (m.kind === "guide") feel(a ? a.mood : "calm", 9000); else if (m.kind === "err") feel("worried", 5000); else feel("calm");
  }
  function busy(on) {
    st.busy = on; $("ccSend").disabled = on;
    if (on && !st.typing) { st.typing = el("div", "cc-msg cc-dots"); st.typing.setAttribute("aria-hidden", "true"); [1, 2, 3].forEach(function () { st.typing.appendChild(el("span")); }); $("ccLog").appendChild(st.typing); scroll(); }
    if (!on && st.typing) { st.typing.remove(); st.typing = null; }
    face();
  }
  function chips() {
    var box = $("ccChips"); clear(box);
    CHIPS[st.sees ? "on" : "off"].forEach(function (t) { var b = el("button", null, t); b.type = "button"; b.addEventListener("click", function () { G().ask(t); }); box.appendChild(b); });
  }
  function fit() { var t = $("ccText"); t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }
  function send() { var t = $("ccText"), q = t.value.trim(); if (!q || st.busy) return; t.value = ""; fit(); G().ask(q); }

  // ---------- which game ----------
  async function games() {
    var sel = $("ccGame"), keep = sel.value || prefs().game || "gta_vi", all = [], cat = G().state.catalog; if (!cat) return;
    Object.keys(cat.games).forEach(function (id) { if (id !== "generic") all.push({ v: id, t: cat.games[id].title }); });
    try { var s = await G().call("GET", "/games/status"); (s.setups || []).forEach(function (g) { if (g.wiki) all.push({ v: "wiki:" + g.wiki.name, t: g.game + " (with wiki)", game: g.game }); }); } catch (e) { /* the games screen explains */ }
    all.push({ v: "other", t: "Another game…" }); st.games = all; clear(sel);
    all.forEach(function (g) { var o = el("option", null, g.t); o.value = g.v; sel.appendChild(o); });
    sel.value = all.some(function (g) { return g.v === keep; }) ? keep : all[0].v; $("ccOther").value = $("ccOther").value || prefs().other || ""; other();
  }
  function other() { $("ccOtherRow").hidden = $("ccGame").value !== "other"; }
  function useGame() {
    var v = $("ccGame").value, name = $("ccOther").value.trim(), g = (st.games || []).find(function (x) { return x.v === v; }) || {};
    if (v === "other" && name.length < 2) { $("ccOther").focus(); throw new Error("Type the name of your game first."); }
    $("gGame").value = v.indexOf("wiki:") === 0 || v === "other" ? "generic" : v;
    window.GamePilotGames.use = v === "other" ? { wiki: "", game_title: name } : v.indexOf("wiki:") === 0 ? { wiki: v.slice(5), game_title: g.game } : null;
    prefs(Object.assign(prefs(), { game: v, other: name }));
    return v === "other" ? name : g.game || g.t;
  }
  async function wake() {
    var b = $("ccWake"); b.disabled = true; $("ccMsg").textContent = "Waking up…";
    try {
      var game = useGame(), real = await G().chatStart(); $("ccMsg").textContent = "";
      message({ kind: "guide", text: real ? "Hey! I'm awake. " + game + ", nice choice! What are we up to?" : "Hey! This is the demo: you can see how I work, but my answers are pretend. Sign in to really chat about " + game + ".", answer: { mood: "happy" } });
      $("ccText").focus();
    } catch (e) { $("ccMsg").textContent = e.message; feel("calm"); }
    finally { b.disabled = false; }
  }
  // Another game means another conversation: notes and wiki belong to one game.
  async function changed() { other(); if (!st.on) return; var v = $("ccGame").value; await G().stop(); $("ccGame").value = v; $("ccMsg").textContent = "New game, new chat. Wake Bit up again."; }

  // ---------- show the game ----------
  async function sources() {
    var sel = $("ccSource"), d = { video: [], windows: [], monitors: [] }; $("ccSourceNote").textContent = "Looking…";
    try { d = await G().call("GET", "/guide/devices"); } catch (e) { /* the note below says what to do */ }
    clear(sel); var card = null;
    function add(v, t) { var o = el("option", null, t); o.value = JSON.stringify(v); sel.appendChild(o); }
    function isCard(v) { return v.likely_capture_card || v.obs_virtual_camera; }
    function video(v, what) { add({ p: "ps5", s: { kind: "uvc", device_index: v.index } }, v.name + what); }
    (d.video || []).filter(isCard).forEach(function (v) { if (v.likely_capture_card) card = card || v; video(v, v.likely_capture_card ? " (capture card)" : ""); });
    // Windows on this PC: PS Remote Play and PC games. A game that has no PC version keeps its console.
    var pc = $("gGame").value === "gta_vi" ? "ps5" : "steam_pc";
    (d.windows || []).forEach(function (w) { add({ p: pc, s: { kind: "window", title: w.title } }, "Window: " + w.title); });
    (d.monitors || []).forEach(function (m) { add({ p: pc, s: { kind: "screen", monitor: m.index } }, "Whole screen " + m.index); });
    add({ p: "demo", s: { kind: "fixture", scene: "north_east" } }, "Demo picture (not your game)");
    // Last on purpose: a webcam would show the player, not the game, so it is never the one already picked.
    (d.video || []).filter(function (v) { return !isCard(v); }).forEach(function (v) { video(v, " (a camera? it may show you)"); });
    $("ccSourceNote").textContent = card ? card.name + " found. Turn on your console and press Connect." : "No capture card found. Plug its USB cable into this PC, or pick your game's window.";
  }
  async function connect() {
    var v = JSON.parse($("ccSource").value), b = $("ccConnect"); b.disabled = true; $("ccSourceNote").textContent = "Connecting…";
    try { await G().look(v.p, v.s); $("ccPick").hidden = true; message({ kind: "guide", text: v.p === "demo" ? "I see the demo picture. It's not your game, just for trying." : "I can see your game now! Ask me what to do next, or switch on Coach me.", answer: { mood: "excited" } }); }
    catch (e) { $("ccSourceNote").textContent = e.message; feel("worried", 5000); }
    finally { b.disabled = false; }
  }
  async function hide() { coach(false); await G().look("ps5", { kind: "none" }); }
  function status(s) {
    var sees = s.source.kind !== "none", h = s.source.health || {};
    if (sees !== st.sees) { st.sees = sees; chips(); if (!sees) coach(false); }
    $("ccScreen").hidden = !sees; $("ccDemoBadge").hidden = !s.source.fixture; $("ccCoach").hidden = !sees;
    $("ccShow").lastChild.textContent = sees ? "Stop showing" : "Show my game";
    var bad = sees && (h.problems || []).join(". "); $("ccHealth").hidden = !bad; $("ccHealth").textContent = bad || "";
  }
  function coach(on) {
    clearInterval(st.coach); st.coach = 0; $("ccCoach").setAttribute("aria-pressed", String(on)); $("ccCoach").lastChild.textContent = "Coach me: " + (on ? "on" : "off");
    if (!on) return;
    var tip = function () { G().coach().catch(function (e) { if (e.code === "busy") return; coach(false); message({ kind: "err", text: "I stopped coaching: " + e.message }); }); };
    st.coach = setInterval(tip, TIP_EVERY); tip();
  }

  function session(on) {
    st.on = on; ["ccLive", "ccLog", "ccChips", "ccForm", "ccEnd"].forEach(function (id) { $(id).hidden = !on; }); $("ccStart").hidden = on;
    if (on) { chips(); voice(); } else { $("ccMute").hidden = true; coach(false); clear($("ccLog")); st.typing = null; st.busy = st.listen = st.sees = false; st.mood = "calm"; mouth(null); $("ccPick").hidden = $("ccScreen").hidden = $("ccHealth").hidden = true; }
    face();
  }
  function voice() { var v = $("gVoiceOn").checked; ["ccMic", "ccHands", "ccMute"].forEach(function (id) { $(id).hidden = !v; }); }
  function account(signed) { $("ccSignRow").hidden = signed; $("ccOkRow").hidden = !signed; $("ccOk").checked = $("gQConsent").checked; label(); if (!st.games) games(); }
  function label() { $("ccWake").textContent = (G().signed() && $("ccOk").checked) || !/^(mock|ollabridge_cloud|)$/.test($("gRoute").value) ? "Wake Bit up" : "Try the demo"; }

  function init() {
    if (!$("cc")) return;
    hear("message", message); hear("busy", busy); hear("listen", function (on) { st.listen = on; if (on) st.last = Date.now(); $("ccMic").classList.toggle("on", on); face(); }); hear("talk", mouth);
    hear("session", session); hear("status", status); hear("account", account); hear("picture", function (url) { $("ccPicture").src = url; });
    hear("handsfree", function (on) { $("ccHands").setAttribute("aria-pressed", String(on)); }); hear("cleared", function () { clear($("ccLog")); });
    $("navChat").addEventListener("click", function () { if (!st.on) { games(); account(G().signed()); } });
    $("ccGame").addEventListener("change", changed); $("ccWake").addEventListener("click", wake);
    $("ccSign").addEventListener("click", function () { $("navGuide").click(); $("gQSignIn").focus(); });
    $("ccOk").addEventListener("change", function () { $("gQConsent").checked = this.checked; $("gQConsent").dispatchEvent(new Event("change")); });
    $("ccForm").addEventListener("submit", function (e) { e.preventDefault(); send(); });
    $("ccText").addEventListener("input", fit);
    $("ccText").addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } });
    var mic = $("ccMic"); mic.addEventListener("pointerdown", function (e) { e.preventDefault(); G().talk(); });
    ["pointerup", "pointerleave", "pointercancel"].forEach(function (t) { mic.addEventListener(t, function () { G().talkEnd(); }); });
    mic.addEventListener("keydown", function (e) { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); G().talk(); } }); mic.addEventListener("keyup", function () { G().talkEnd(); });
    $("ccHands").addEventListener("click", function () { G().handsFree(this.getAttribute("aria-pressed") !== "true"); });
    $("ccMute").addEventListener("click", function () { var off = this.getAttribute("aria-pressed") !== "true"; G().mute(off); });
    new MutationObserver(function () { var off = $("gMuteBtn").getAttribute("aria-pressed") === "true"; $("ccMute").setAttribute("aria-pressed", String(off)); $("ccMute").textContent = off ? "Voice off" : "Voice on"; }).observe($("gMuteBtn"), { attributes: true, attributeFilter: ["aria-pressed"] });
    $("ccEnd").addEventListener("click", function () { G().stop(); });
    $("ccShow").addEventListener("click", function () { if (st.sees) hide().catch(function (e) { message({ kind: "err", text: e.message }); }); else { $("ccPick").hidden = false; sources(); } });
    $("ccLookAgain").addEventListener("click", sources); $("ccConnect").addEventListener("click", connect); $("ccPickClose").addEventListener("click", function () { $("ccPick").hidden = true; });
    $("ccCoach").addEventListener("click", function () { coach(!st.coach); });
    $("ccBot").addEventListener("click", function () { if (!st.on) return $("ccWake").focus(); feel(["happy", "excited", "surprised"][Math.floor(Math.random() * 3)], 2500); });
    // 2D unless the player picked 3D: bit3d.js reads data-look, and says in data-no3d when this PC cannot do it.
    var bot = $("ccBot"), look = prefs().look === "3d" ? "3d" : "2d"; bot.dataset.look = look;
    document.querySelectorAll('input[name="ccLook"]').forEach(function (r) { r.checked = r.value === look; r.addEventListener("change", function () { bot.dataset.look = r.value; prefs(Object.assign(prefs(), { look: r.value })); }); });
    function no3d() { $("ccNo3d").hidden = !(bot.dataset.no3d && bot.dataset.look === "3d"); }
    new MutationObserver(no3d).observe(bot, { attributes: true, attributeFilter: ["data-look", "data-no3d"] });
    $("ccLookLink").addEventListener("click", function () { $("navSettings").click(); document.querySelector('input[name="ccLook"]:checked').focus(); });
    setInterval(idle, 2600); face();
  }
  window.GamePilotCompanion = { init: init, feel: feel };
})();
