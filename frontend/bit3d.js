/* Bit in 3D. companion.js decides how Bit feels (data-mood, data-doing, --open for the mouth); this file only acts it out.
   Every movement is a spring, so Bit glides from one mood to the next. It draws less when the game is in front and
   nothing when the Chat tab is not on screen. The flat drawing is used when the player picks 2D in Settings or 3D is not available. */
import * as T from "./vendor/three/three-0.170.0.module.min.js";
import { RoundedBoxGeometry } from "./vendor/three/RoundedBoxGeometry.js";
import { RoomEnvironment } from "./vendor/three/RoomEnvironment.js";

const host = document.getElementById("ccBot"), canvas = document.getElementById("ccBot3d");
const calmMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const { sin, cos, abs, max, min, PI, random } = Math;

// How each mood looks. glow: colour; eye: height, width; joy: 0 round eyes, 1 laughing arcs; brow: slanted lids; star: star eyes;
// smile: mouth curve; head and arms: angles.
const BASE = { eyeH: 1, eyeW: 1, joy: 0, brow: 0, star: 0, smile: 0.55, mouthW: 1, mouthO: 0, doze: 0, pitch: 0, roll: 0, yaw: 0, sink: 0, armL: 0.12, armR: 0.12, swingL: 0, swingR: 0, lamp: 1 };
const MOODS = {
  calm: { glow: 0x22d3ee },
  happy: { glow: 0x4ade80, joy: 1, smile: 1, mouthW: 1.25, armL: 0.75, armR: 0.75 },
  excited: { glow: 0xffc91f, star: 1, smile: 1, mouthW: 1.4, armL: 2.5, armR: 2.5 },
  surprised: { glow: 0xe879f9, eyeH: 1.25, eyeW: 1.15, smile: 0, mouthO: 1, pitch: -0.12, armL: 1.0, armR: 1.0 },
  worried: { glow: 0xfb923c, eyeH: 0.85, brow: 0.8, smile: -0.35, mouthW: 0.9, pitch: 0.06, armL: 0.3, armR: 0.3, swingL: 0.9, swingR: 0.9 },
  sad: { glow: 0x60a5fa, eyeH: 0.75, brow: 1, smile: -0.9, pitch: 0.24, roll: 0.07, sink: 0.07, armL: 0.02, armR: 0.02 },
  sleepy: { glow: 0x6d93c7, doze: 1, eyeH: 0.1, smile: 0.15, mouthW: 0.7, pitch: 0.3, roll: -0.1, sink: 0.09, armL: 0.04, armR: 0.04, lamp: 0.3 },
};
const DOING = {
  listen: { roll: 0.16, pitch: -0.04, eyeH: 1.12, armR: 1.95, swingR: 0.5 },   // a hand at the ear
  think: { roll: -0.12, pitch: -0.1, yaw: 0.22, eyeH: 0.82, smile: 0.1, mouthW: 0.6, armL: 0.35, swingL: 1.7 },
  talk: { mouthW: 1.15, armL: 0.4, armR: 0.4 },
};

function build() {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = T.PCFSoftShadowMap;
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(25.5, 1, 0.1, 50); camera.position.set(0, 1.75, 9.3); camera.lookAt(0, 1.42, 0);
  const gen = new T.PMREMGenerator(renderer), room = new RoomEnvironment(); scene.environment = gen.fromScene(room, 0.03).texture; scene.environmentIntensity = 0.55; gen.dispose();
  const key = new T.DirectionalLight(0xffffff, 2.1); key.position.set(1.3, 7, 4.2); key.castShadow = true; key.shadow.mapSize.set(1024, 1024); key.shadow.radius = 6; key.shadow.bias = -0.0005; key.shadow.normalBias = 0.03;
  Object.assign(key.shadow.camera, { left: -3, right: 3, top: 4, bottom: -1 }); scene.add(key);
  const blue = new T.PointLight(0x0ea5e9, 26); blue.position.set(-3.6, 2.6, -1.6); scene.add(blue);
  const pink = new T.PointLight(0xd946ef, 26); pink.position.set(3.6, 2.4, -1.6); scene.add(pink);

  const shell = new T.MeshPhysicalMaterial({ color: 0xf3f6fb, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.12 });
  const grey = new T.MeshPhysicalMaterial({ color: 0x46566f, roughness: 0.45, metalness: 0.35, clearcoat: 0.4 });
  const glass = new T.MeshPhysicalMaterial({ color: 0x030817, roughness: 0.16, clearcoat: 0.7, clearcoatRoughness: 0.05, envMapIntensity: 0.35 });
  const glow = new T.MeshStandardMaterial({ color: 0x05070c, emissive: 0x22d3ee, emissiveIntensity: 1, roughness: 0.4 });
  const cyan = new T.MeshPhysicalMaterial({ color: 0x0ea5e9, roughness: 0.32, clearcoat: 1 }), magenta = new T.MeshPhysicalMaterial({ color: 0xd946ef, roughness: 0.32, clearcoat: 1 });
  const mesh = (geo, mat, parent, x, y, z) => { const m = new T.Mesh(geo, mat); m.position.set(x || 0, y || 0, z || 0); m.castShadow = m.receiveShadow = true; parent.add(m); return m; };

  const bot = new T.Group(); scene.add(bot);
  const feet = [-1, 1].map((s) => mesh(new RoundedBoxGeometry(0.44, 0.22, 0.6, 5, 0.1), grey, bot, s * 0.31, 0.11, 0.06));
  const trunk = new T.Group(); trunk.position.y = 0.2; bot.add(trunk);
  mesh(new RoundedBoxGeometry(1.06, 0.78, 0.8, 6, 0.27), shell, trunk, 0, 0.42, 0);
  const heart = mesh(new T.SphereGeometry(0.085, 24, 16), glow, trunk, 0, 0.45, 0.385); heart.scale.z = 0.5; heart.castShadow = false;
  mesh(new T.CylinderGeometry(0.17, 0.2, 0.2, 24), grey, trunk, 0, 0.86, 0);
  const arms = [-1, 1].map((s) => {
    const a = new T.Group(); a.position.set(s * 0.56, 0.66, 0.02); trunk.add(a);
    mesh(new T.SphereGeometry(0.13, 24, 16), grey, a); mesh(new T.CapsuleGeometry(0.095, 0.26, 6, 16), shell, a, 0, -0.24, 0); mesh(new T.SphereGeometry(0.15, 24, 18), s < 0 ? cyan : magenta, a, 0, -0.5, 0); return a;
  });
  const head = new T.Group(); head.position.y = 0.9; trunk.add(head);
  mesh(new RoundedBoxGeometry(2.1, 1.62, 1.34, 8, 0.5), shell, head, 0, 0.84, 0);
  mesh(new RoundedBoxGeometry(1.72, 1.22, 0.3, 8, 0.145), grey, head, 0, 0.84, 0.565);
  mesh(new RoundedBoxGeometry(1.64, 1.14, 0.3, 8, 0.145), glass, head, 0, 0.84, 0.6);
  [-1, 1].forEach((s) => {
    const c = mesh(new T.CylinderGeometry(0.34, 0.38, 0.24, 48), s < 0 ? cyan : magenta, head, s * 1.13, 0.84, 0); c.rotation.z = -s * PI / 2;
    const r = mesh(new T.TorusGeometry(0.2, 0.032, 12, 48), glow, head, s * 1.255, 0.84, 0); r.rotation.y = PI / 2; r.castShadow = false;
  });
  const band = mesh(new T.TorusGeometry(1.14, 0.075, 16, 64, PI), grey, head, 0, 0.92, 0); band.scale.y = 0.79;
  const antenna = new T.Group(); antenna.position.set(0, 1.82, 0); head.add(antenna);
  mesh(new T.CylinderGeometry(0.028, 0.04, 0.32, 12), grey, antenna, 0, 0.14, 0); const bulb = mesh(new T.SphereGeometry(0.1, 24, 16), glow, antenna, 0, 0.36, 0); bulb.castShadow = false;

  const face = document.createElement("canvas"); face.width = 768; face.height = 512;
  const tex = new T.CanvasTexture(face); tex.colorSpace = T.SRGBColorSpace; tex.anisotropy = 4;
  const screen = new T.Mesh(new T.PlaneGeometry(1.56, 1.04), new T.MeshBasicMaterial({ map: tex, transparent: true, toneMapped: false, depthWrite: false })); screen.position.set(0, 0.84, 0.756); head.add(screen);
  const ground = new T.Mesh(new T.PlaneGeometry(12, 12), new T.ShadowMaterial({ opacity: 0.42 })); ground.rotation.x = -PI / 2; ground.receiveShadow = true; scene.add(ground);

  // Little things that float up: stars, z's and question dots.
  const sprite = (draw) => { const c = document.createElement("canvas"); c.width = c.height = 96; const g = c.getContext("2d"); g.fillStyle = "#fff"; g.translate(48, 48); draw(g); return new T.CanvasTexture(c); };
  const pics = { excited: sprite((g) => star(g, 40)), happy: sprite((g) => { g.beginPath(); g.moveTo(0, 32); g.bezierCurveTo(-58, -8, -26, -48, 0, -18); g.bezierCurveTo(26, -48, 58, -8, 0, 32); g.fill(); }),
    sleepy: sprite((g) => { g.font = "bold 78px sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("z", 0, 0); }), think: sprite((g) => { g.beginPath(); g.arc(0, 0, 24, 0, 7); g.fill(); }) };
  const bits = Array.from({ length: 14 }, () => { const s = new T.Sprite(new T.SpriteMaterial({ transparent: true, depthWrite: false, toneMapped: false })); s.visible = false; s.life = 0; scene.add(s); return s; });
  return { renderer, scene, camera, bot, feet, trunk, arms, head, antenna, glow, face, tex, pics, bits, heart };
}

function star(g, r) { g.beginPath(); for (let i = 0; i < 10; i++) { const a = -PI / 2 + i * PI / 5, q = i % 2 ? r * 0.5 : r; g.lineTo(cos(a) * q, sin(a) * q); } g.closePath(); g.lineJoin = "round"; g.fill(); }

// ---------- the face: two glowing eyes and a mouth, drawn from numbers so every look can turn into every other ----------
function drawFace(r, p, blink, ex, ey, open, color) {
  const g = r.face.getContext("2d"), css = "#" + color.getHexString(T.SRGBColorSpace); g.clearRect(0, 0, 768, 512);
  g.fillStyle = g.strokeStyle = css; g.shadowColor = css; g.shadowBlur = 34; g.lineCap = "round";
  const h = max(12, 196 * p.eyeH * (1 - blink)), w = 134 * p.eyeW, round = 1 - min(1, max(0, p.star));
  [-1, 1].forEach((s) => {
    g.save(); g.translate(384 + s * 150 + ex, 208 + ey);
    if (round > 0.02) {
      g.save(); g.scale(round, round); g.beginPath();
      if (p.doze > 0.5) { g.lineWidth = 17; g.moveTo(-w * 0.46, -8); g.quadraticCurveTo(0, 34 * p.doze, w * 0.46, -8); g.stroke();  // asleep: closed lids
      } else if (p.joy > 0.02) {  // the lower lid rises until only an arc is left
        const j = p.joy, H = h * (1 - 0.35 * j), lift = H * 0.95 * j; g.moveTo(-w / 2, H / 2); g.bezierCurveTo(-w / 2, -H * 0.72, w / 2, -H * 0.72, w / 2, H / 2);
        g.bezierCurveTo(w * 0.36, H / 2 - lift, -w * 0.36, H / 2 - lift, -w / 2, H / 2); g.lineJoin = "round"; g.lineWidth = 16; g.fill(); g.stroke();
      } else if (p.brow > 0.02) {  // the outer side of the upper lid hangs down
        const d = h * 0.5 * p.brow, q = min(34, h / 3); g.lineJoin = "round"; g.lineWidth = q * 2; g.moveTo(-s * (w / 2 - q), -h / 2 + q); g.lineTo(s * (w / 2 - q), min(h / 2 - q, -h / 2 + q + d)); g.lineTo(s * (w / 2 - q), h / 2 - q); g.lineTo(-s * (w / 2 - q), h / 2 - q); g.closePath(); g.fill(); g.stroke();
      } else { g.roundRect(-w / 2, -h / 2, w, h, min(56, h / 2)); g.fill(); }
      g.restore();
    }
    if (p.star > 0.02) { g.scale(p.star, p.star); star(g, 108); }
    g.restore();
  });
  g.save(); g.translate(384 + ex * 0.6, 384 + ey * 0.5); g.shadowBlur = 24; const mw = 52 * p.mouthW, o = max(open, p.mouthO);
  if (o > 0.06) { g.beginPath(); g.ellipse(0, 0, mw * (0.62 + 0.3 * (1 - p.mouthO)) , 6 + 34 * o, 0, 0, 7); g.fill(); }
  else { g.lineWidth = 15; g.beginPath(); g.moveTo(-mw, -p.smile * 12); g.quadraticCurveTo(0, p.smile * 36, mw, -p.smile * 12); g.stroke(); }
  g.restore();
  r.tex.needsUpdate = true;
}

function start() {
  const r = build(), pos = { ...BASE }, vel = {}, color = new T.Color(MOODS.sleepy.glow), aim = new T.Color();
  Object.keys(pos).forEach((k) => { vel[k] = 0; });
  let last = 0, t = 0, blinkAt = 2, blink = 0, hop = 0, hopV = 0, mood = "", doing = "", spawn = 0, look = [0, 0], eye = [0, 0], turn = 0, mouse = 0, shown = 0, size = 0, squash = 0, squashV = 0;
  document.addEventListener("pointermove", (e) => { const b = canvas.getBoundingClientRect(); if (!b.width) return; look = [max(-1, min(1, (e.clientX - b.left - b.width / 2) / 500)), max(-1, min(1, (e.clientY - b.top - b.height * 0.4) / 400))]; mouse = t; });
  host.addEventListener("click", () => { hopV = 3.4; });

  function step(dt) {
    t += dt; const still = calmMotion.matches ? 0 : 1, m = host.dataset.mood || "calm", d = host.dataset.doing || "";
    if (m !== mood) { if (mood && still && /happy|surprised|excited/.test(m)) hopV = 3.6; mood = m; }
    if (d !== doing) { doing = d; if (d) blink = 1; }
    const want = { ...BASE, ...MOODS[mood], ...DOING[doing] };
    if (doing === "talk" && MOODS[mood]) { want.pitch = MOODS[mood].pitch || 0; want.eyeH = MOODS[mood].eyeH || 1; }
    // small living movements on top of the pose
    if (still) {
      const slow = mood === "sleepy" ? 0.55 : 1; want.sink += 0.018 * sin(t * 1.9 * slow); want.roll += 0.018 * sin(t * 0.8); want.armL += 0.04 * sin(t * 1.9); want.armR += 0.04 * sin(t * 1.9 + 0.6);
      if (doing === "talk") { want.pitch += 0.055 * sin(t * 6.3); want.yaw += 0.1 * sin(t * 2.1); want.swingR = 0.55 + 0.45 * sin(t * 3.9); want.armR += 0.25 + 0.25 * sin(t * 3.1); want.swingL = 0.3 + 0.3 * sin(t * 3.1 + 1); }
      if (doing === "listen") want.roll += 0.03 * sin(t * 3); if (doing === "think") want.swingL += 0.12 * sin(t * 7);
      if (!doing && mood === "excited") { want.armL += 0.35 * sin(t * 13); want.armR += 0.35 * sin(t * 13 + PI); want.roll += 0.12 * sin(t * 6.5); if (hop <= 0 && hopV === 0) hopV = 2.6; }
      if (!doing && mood === "happy") { want.armR = 2.35 + 0.35 * sin(t * 11); want.roll += 0.06 * sin(t * 4); }
      if (!doing && mood === "worried") want.yaw += 0.14 * sin(t * 5);
    }
    for (const k in pos) { const stiff = /^(arm|swing)/.test(k) ? 95 : /^(eye|doze|joy|brow|star|smile|mouth)/.test(k) ? 210 : 70, damp = 2 * Math.sqrt(stiff) * (/^(pitch|roll|yaw|arm|swing)/.test(k) ? 0.62 : 0.85); vel[k] += ((want[k] - pos[k]) * stiff - vel[k] * damp) * dt; pos[k] += vel[k] * dt; }
    // hop, then squash like a rubber toy on landing
    if (hopV || hop > 0) { hopV -= 15 * dt; hop += hopV * dt; if (hop <= 0) { squashV = -min(4, abs(hopV)) * 0.55; hop = 0; hopV = 0; } }
    squashV += (-squash * 190 - squashV * 13) * dt; squash += squashV * dt;
    // eyes: follow the mouse for a moment, otherwise look where companion.js says
    const css = (n) => parseFloat(host.style.getPropertyValue(n)) || 0, follow = t - mouse < 2.5 && !doing && mood !== "sleepy", tx = follow ? look[0] * 34 : css("--ex") * 4.2, ty = follow ? look[1] * 26 : css("--ey") * 4.2, soft = 1 - Math.exp(-dt * 11);
    eye[0] += (tx - eye[0]) * soft; eye[1] += (ty - eye[1]) * soft; turn += ((follow ? look[0] * 0.38 : css("--ex") * 0.02) - turn) * (1 - Math.exp(-dt * 5));
    if (t > blinkAt) { blink = 1; blinkAt = t + 2.2 + random() * 3.6; } blink = max(0, blink - dt * 6.5);
    const lid = mood === "sleepy" || pos.joy > 0.5 || pos.star > 0.5 ? 0 : sin(min(1, blink) * PI) * 0.94;

    r.bot.position.y = hop; r.trunk.position.y = 0.2 - pos.sink + hop * 0.06; r.trunk.scale.set(1 - squash * 0.5, 1 + squash, 1 - squash * 0.5);
    r.head.rotation.set(pos.pitch + eye[1] * 0.002, pos.yaw + turn, pos.roll); r.trunk.rotation.y = (pos.yaw + turn) * 0.28; r.trunk.rotation.z = pos.roll * 0.22; r.antenna.rotation.z = -vel.roll * 0.16 - pos.roll * 0.4 + (still ? 0.05 * sin(t * 2.4) : 0); r.antenna.rotation.x = -vel.pitch * 0.12;
    r.arms[0].rotation.set(-pos.swingL, 0, -pos.armL); r.arms[1].rotation.set(-pos.swingR, 0, pos.armR);
    r.feet.forEach((f, i) => { f.position.y = 0.11 - (hop > 0.02 ? 0.04 : 0); f.rotation.x = hop > 0.02 ? 0.35 : 0; f.rotation.y = (i ? 1 : -1) * 0.12; });
    aim.set((MOODS[mood] || MOODS.calm).glow); color.lerp(aim, 1 - Math.exp(-dt * 7)); r.glow.emissive.copy(color); r.glow.emissiveIntensity = 1.05 * pos.lamp * (doing === "listen" ? 1.2 + 0.6 * sin(t * 9) : 1);
    drawFace(r, pos, lid, eye[0], eye[1], doing === "talk" ? min(1, max(0, css("--open") - 0.15)) : 0, color);
    floaters(dt, doing === "think" ? "think" : doing ? "" : mood, still);
  }
  function floaters(dt, what, still) {
    spawn -= dt; const pic = still && r.pics[what];
    if (pic && spawn <= 0) {
      spawn = { excited: 0.16, happy: 0.5, sleepy: 1.1, think: 0.42 }[what]; const s = r.bits.find((x) => !x.visible);
      if (s) { const side = random() < 0.5 ? -1 : 1, near = what === "sleepy" || what === "think"; s.material.map = pic; s.material.needsUpdate = true; s.material.color.copy(color); s.visible = true; s.life = 0; s.long = what === "sleepy" ? 2.4 : 1.5; s.big = near ? 0.26 : 0.2 + random() * 0.14; s.position.set(near ? 0.75 : side * (1.25 + random() * 0.25), near ? 2.65 : 1.3 + random() * 1.1, near ? 0.6 : 0.4); s.v = [near ? 0.28 : side * 0.22, near ? 0.32 : 0.6]; }
    }
    r.bits.forEach((s) => { if (!s.visible) return; s.life += dt / s.long; if (s.life >= 1) { s.visible = false; return; } s.position.x += s.v[0] * dt; s.position.y += s.v[1] * dt; s.scale.setScalar(s.big * (0.5 + 0.6 * s.life)); s.material.opacity = sin(s.life * PI) * 0.95; });
  }
  function fit() { const w = canvas.clientWidth, q = min(2, window.devicePixelRatio || 1), n = Math.round(w * q); if (!w || n === size) return; size = n; r.renderer.setPixelRatio(q); r.renderer.setSize(w, w, false); }
  function frame(now) {
    requestAnimationFrame(frame);
    if (document.hidden || !canvas.offsetParent) { last = 0; return; }        // not on screen: no work at all
    if (now - shown < (document.hasFocus() ? 15 : 32)) return; shown = now;    // the game is in front: 30 pictures a second are enough
    let dt = min(0.1, last ? (now - last) / 1000 : 0.016); last = now; fit();
    while (dt > 0) { const s = min(dt, 1 / 60); step(s, dt); dt -= s; }
    r.renderer.render(r.scene, r.camera);
  }
  canvas.addEventListener("webglcontextlost", () => { host.dataset.no3d = "1"; });
  requestAnimationFrame(frame);
}

let started = false;
function choose() {  // 3D is only loaded into the graphics card once somebody wants to see it
  const want = host.dataset.look !== "2d";
  if (want && !started && !host.dataset.no3d) { try { start(); started = true; } catch (e) { host.dataset.no3d = "1"; } }
  host.classList.toggle("is3d", want && started && !host.dataset.no3d);
}
if (host && canvas) { new MutationObserver(choose).observe(host, { attributes: true, attributeFilter: ["data-look", "data-no3d"] }); choose(); }
