/* Games: set up a game in four steps. Find it, save its wiki (WebClone), read what to know first, then play with the AI Guide
   or open BOT-MMORPG-AI. Text from a wiki is always shown as text, never as HTML. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); }, H = { "Content-Type": "application/json", "X-GamePilot-Guide": "1" };
  var st = { s: null, game: "", wiki: "", steps: [], timer: 0, wanted: "" };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  async function call(method, path, body) {
    var r = await fetch("/games/" + path, { method: method, headers: method === "GET" ? {} : H, cache: "no-store", body: body ? JSON.stringify(body) : undefined });
    var d = await r.json().catch(function () { return {}; });
    if (!r.ok) throw new Error((d.error && d.error.message) || "GamePilot answered " + r.status);
    return d;
  }
  function say(text, bad) { var n = $("gmMsg"); n.textContent = text || ""; n.className = "g-note" + (bad ? " gm-bad" : ""); }
  async function busy(btn, fn) { btn.disabled = true; try { await fn(); } catch (e) { say(e.message, true); } finally { btn.disabled = false; } }
  function slug(t) { return t.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
  function wiki() { return (st.s.wikis || []).find(function (w) { return w.name === st.wiki; }); }
  function link(url, text) { var a = el("a", null, text); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; return a; }

  function pick(name) {
    st.game = name; $("gmGame").value = name; clear($("gmFound")); st.steps = []; clear($("gmSteps")); clear($("gmHits"));
    var have = (st.s.wikis || []).find(function (w) { return w.name === slug(name); });
    st.wiki = have ? have.name : ""; draw();
  }
  function draw() {
    var s = st.s; if (!s) return;
    $("gmNeed").hidden = s.webclone; $("gmInstall").textContent = s.install;
    $("gmSetup").hidden = !s.webclone;
    var saved = $("gmSaved"); clear(saved);
    (s.wikis || []).forEach(function (w) {
      var b = el("button", "btn btn-ghost btn-sm" + (w.name === st.wiki ? " gm-on" : ""), (w.site || w.name) + " · " + Number(w.pages || 0).toLocaleString() + " pages");
      b.type = "button"; b.setAttribute("aria-pressed", String(w.name === st.wiki));
      b.addEventListener("click", function () { var g = (s.setups || []).find(function (x) { return x.wiki && x.wiki.name === w.name; }); st.wiki = w.name; st.game = g ? g.game : String(w.site || w.name).replace(/ wiki$/i, ""); $("gmGame").value = st.game; $("gmGoal").value = g ? g.goal : ""; st.steps = []; clear($("gmSteps")); clear($("gmHits")); draw(); });
      saved.appendChild(b);
    });
    $("gmSavedBox").hidden = !(s.wikis || []).length;
    var label = st.wanted || slug(st.game), job = (s.builds || {})[label], on = job && job.status === "running", w = wiki();
    $("gmStep2").hidden = !st.game;
    $("gmSave").textContent = w ? "Get what is new" : "Save the wiki"; $("gmSave").disabled = !!on;
    var bar = $("gmBar"); bar.hidden = !on;
    if (on) { if (job.total) { bar.max = job.total; bar.value = job.done || 0; } else bar.removeAttribute("value"); }
    $("gmSaveText").textContent = on ? "Saving" + (job.total ? ": " + Number(job.done || 0).toLocaleString() + " of " + Number(job.total).toLocaleString() + " pages" : "…") + " You can already ask."
      : job && job.status === "error" ? (/429/.test(job.error) ? "The wiki asks us to slow down. What was saved stays. Wait ten minutes, then press the button again." : job.error)
      : w ? Number(w.pages || 0).toLocaleString() + " pages are on this PC." : "The whole wiki of " + st.game + " comes to this PC. Then it works without internet.";
    $("gmStep3").hidden = $("gmStep4").hidden = !w;
    $("gmLicence").textContent = w ? "From " + (w.site || w.name) + (w.license ? ". Licence: " + w.license : "") + ". A wiki can be wrong or old." : "";
    clearTimeout(st.timer); if (on) st.timer = setTimeout(load, 1500);
  }
  async function load() { try { st.s = await call("GET", "status"); if (st.wanted && !st.wiki && (st.s.wikis || []).some(function (w) { return w.name === st.wanted; })) st.wiki = st.wanted; draw(); } catch (e) { say(e.message, true); } }

  // One button, like a game library: Install, then Open. Trainings are only shown here; they are run in that app.
  function pct(x) { return Math.round(x * 100) + "%"; }
  function drawAi() {
    var a = st.ai, ul = $("gmTrain"); if (!a) return; clear(ul);
    var b = $("gmBot"), on = a.trainings.some(function (t) { return t.active; }); b.disabled = false; b.textContent = a.installed ? "Open" : "Install"; b.setAttribute("aria-label", b.textContent + " BOT-MMORPG-AI");
    $("gmBotText").textContent = on ? "BOT-MMORPG-AI is training right now." : !a.installed ? "BOT-MMORPG-AI learns from how you play. The button opens the official download. Run the setup file, then come back here." : a.trainings.length ? "BOT-MMORPG-AI is on this PC." : "BOT-MMORPG-AI is on this PC. Open it to train your first AI.";
    a.trainings.forEach(function (t) {
      var li = el("li"), top = el("div", "gm-train-top"); top.appendChild(el("b", null, t.name)); top.appendChild(el("span", "gm-state" + (t.active ? " gm-busy" : t.state === "review_ready" ? " gm-ok" : ""), t.text)); li.appendChild(top);
      if (t.rounds) { var p = el("progress"); p.max = t.rounds; p.value = t.round; p.setAttribute("aria-label", t.name + ": round " + t.round + " of " + t.rounds); li.appendChild(p); li.appendChild(el("span", "g-note", "Round " + t.round + " of " + t.rounds)); }
      if (t.score != null) li.appendChild(el("span", "g-note", "Right " + pct(t.score) + " of the time in its test" + (t.guess != null ? ". Guessing gets " + pct(t.guess) + "." : ".")));
      ul.appendChild(li);
    });
    clearTimeout(st.aiTimer); if (on) st.aiTimer = setTimeout(function () { if (seen()) loadAi(); }, 5000);
  }
  function seen() { return !document.hidden && $("gmBot").offsetParent; }
  async function loadAi() { try { st.ai = await call("GET", "my-ai"); drawAi(); } catch (e) { $("gmBotText").textContent = e.message; } }

  function hit(h) {
    var li = el("li", "gm-hit"), more = el("button", "gm-more", "Show more"), p = el("p", "gm-short", h.text); more.type = "button";
    li.appendChild(el("b", null, h.title + (h.heading ? " › " + h.heading : ""))); li.appendChild(p);
    if (h.text.length > 260) { more.addEventListener("click", function () { var open = p.classList.toggle("gm-short"); more.textContent = open ? "Show more" : "Show less"; }); li.appendChild(more); }
    if (h.url) li.appendChild(link(h.url, "Open the wiki page")); return li;
  }
  async function ask() {
    var q = $("gmQ").value.trim(); if (q.length < 2) return;
    say(""); var d = await call("POST", "ask", { wiki: st.wiki, question: q }), ul = $("gmHits"); clear(ul);
    d.hits.forEach(function (h) { ul.appendChild(hit(h)); }); if (!d.hits.length) ul.appendChild(el("li", "g-note", "Nothing found. Try the exact name from the game."));
  }
  function progress() { var n = st.steps.filter(function (s) { return s.done; }).length; $("gmDone").textContent = st.steps.length ? n + " of " + st.steps.length + " read" : ""; }
  async function store() { st.s.setups = (await call("POST", "save", { game: st.game, wiki: st.wiki, goal: $("gmGoal").value.trim(), steps: st.steps.map(function (s) { return { id: s.id, done: s.done }; }) })).setups; }
  async function plan() {
    say(""); st.steps = (await call("POST", "checklist", { wiki: st.wiki })).steps;
    var old = (st.s.setups || []).find(function (x) { return x.game === st.game; }), box = $("gmSteps"); clear(box);
    st.steps.forEach(function (s) {
      var was = old && (old.steps || []).find(function (o) { return o.id === s.id; }); s.done = !!(was && was.done);
      var d = el("details"), sum = el("summary"), c = el("input"), ul = el("ul"); c.type = "checkbox"; c.checked = s.done; c.setAttribute("aria-label", s.title + ": I know this");
      c.addEventListener("click", function (e) { e.stopPropagation(); }); c.addEventListener("change", function () { s.done = c.checked; progress(); store().catch(function (e) { say(e.message, true); }); });
      sum.appendChild(c); sum.appendChild(el("span", null, s.title)); d.appendChild(sum); s.pages.forEach(function (h) { ul.appendChild(hit(h)); }); if (!s.pages.length) ul.appendChild(el("li", "g-note", "The wiki has no clear page for this."));
      d.appendChild(ul); box.appendChild(d);
    });
    progress();
  }
  function chip() {
    var c = $("gWiki"); if (!c) return; var u = window.GamePilotGames.use; c.hidden = !u;
    if (u) $("gWikiText").textContent = "Answers can use the wiki you saved for " + u.game_title + ". With \"no spoilers\" the wiki stays off.";
  }
  function init() {
    if (!$("gmGame")) return;
    var nav = document.querySelector('.nav-item[data-screen="games"]'); nav.addEventListener("click", function () { load(); loadAi(); });
    var find = function () { return busy($("gmFind"), async function () {
      var q = $("gmGame").value.trim(); if (q.length < 2) return; say("Looking…"); var d = await call("POST", "find", { game: q }), ul = $("gmFound"); clear(ul); say(d.games.length ? "Pick your game." : "No wiki found for that name. Try the full name.");
      d.games.forEach(function (g) { var li = el("li"), b = el("button", "btn btn-ghost", g.name); b.type = "button"; b.addEventListener("click", function () { say(""); pick(g.name); }); li.appendChild(b); if (g.wikis[0]) li.appendChild(el("span", "g-note", g.wikis[0].replace(/^https?:\/\//, "").replace(/\/.*$/, ""))); ul.appendChild(li); });
    }); };
    // Back from installing BOT-MMORPG-AI or WebClone: look again.
    window.addEventListener("focus", function () { if (!seen()) return; loadAi(); if (st.s && !st.s.webclone) load(); });
    $("gmFind").addEventListener("click", find); $("gmGame").addEventListener("keydown", function (e) { if (e.key === "Enter") find(); });
    $("gmSave").addEventListener("click", function () { busy($("gmSave"), async function () { say(""); st.wanted = st.wiki || slug(st.game); $("gmSaveText").textContent = "Starting…"; $("gmBar").hidden = false; $("gmBar").removeAttribute("value"); var j = await call("POST", "wiki", { game: st.wiki || st.game }); st.wanted = j.job; await load(); }).then(draw); });
    $("gmAsk").addEventListener("click", function () { busy($("gmAsk"), ask); }); $("gmQ").addEventListener("keydown", function (e) { if (e.key === "Enter") busy($("gmAsk"), ask); });
    $("gmPlan").addEventListener("click", function () { busy($("gmPlan"), plan); });
    $("gmGoal").addEventListener("change", function () { store().then(function () { say("Goal saved."); }, function (e) { say(e.message, true); }); });
    $("gmGuide").addEventListener("click", function () { busy($("gmGuide"), async function () { await store(); window.GamePilotGames.use = { wiki: st.wiki, game_title: st.game }; ["gGame", "gQGame"].forEach(function (id) { var g = $(id); if (g && Array.prototype.some.call(g.options, function (o) { return o.value === "generic"; })) { g.value = "generic"; g.dispatchEvent(new Event("change")); } }); chip(); $("navGuide").click(); }); });
    $("gmBot").addEventListener("click", function () { if (!st.ai.installed) { window.open(st.ai.page, "_blank", "noopener"); return; } busy($("gmBot"), async function () { await call("POST", "open-bot"); say("BOT-MMORPG-AI is opening."); }); });
    $("gmCopy").addEventListener("click", function () { navigator.clipboard.writeText(st.s.install).then(function () { $("gmCopy").textContent = "Copied"; }, function () { say("Select the text and copy it."); }); });
    $("gWikiOff").addEventListener("click", function () { window.GamePilotGames.use = null; chip(); });
  }
  window.GamePilotGames = { init: init, use: null };
})();
