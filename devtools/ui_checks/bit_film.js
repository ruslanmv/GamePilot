// Films Bit's moods frame by frame (30 a second, however slow this machine is).
// node devtools/ui_checks/bit_film.js http://127.0.0.1:8811 <empty folder>, then ffmpeg -framerate 30 -i <folder>/f%04d.jpg bit.mp4
const { chromium } = require('playwright'), fs = require('fs'), [url, out, part, parts] = process.argv.slice(2);
const SCENES = [['sleepy', '', 'Asleep', 66], ['calm', '', 'Awake', 66], ['calm', 'listen', 'Listening', 66], ['calm', 'think', 'Thinking', 66], ['calm', 'talk', 'Talking', 84], ['happy', '', 'Happy', 75], ['excited', '', 'Excited', 84], ['surprised', '', 'Surprised', 54], ['worried', '', 'Worried', 60], ['sad', '', 'Sad', 66]];
(async () => {
  const b = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] }), p = await b.newPage({ viewport: { width: 720, height: 720 } });
  await p.addInitScript(() => { window.jobs = []; window.requestAnimationFrame = f => jobs.push(f); window.clock = 1000; window.tick = ms => { clock += ms; const j = jobs; jobs = []; j.forEach(f => f(clock)); }; Document.prototype.hasFocus = () => true; });
  await p.goto(url + '/app'); await p.click('#navChat'); await p.evaluate(() => { document.getElementById('ccBot').dataset.look = '3d'; }); await p.waitForSelector('.is3d', { state: 'attached' });
  await p.evaluate(() => { const r = document.getElementById('ccBot'); r.style.cssText = 'position:fixed;left:0;top:0;width:720px;max-width:none;z-index:99'; document.body.appendChild(r); const c = window.film = document.createElement('canvas'); c.width = c.height = 720; });
  let n = 0; const from = part ? +part : 0, step = part ? +parts : 1;
  for (let k = 0; k < SCENES.length; k++) {
    const [m, d, t, len] = SCENES[k], mine = k % step === from;
    const shots = await p.evaluate(([m, d, t, len, mine]) => { const e = document.getElementById('ccBot'), c = document.getElementById('ccBot3d'), g = film.getContext('2d'), r = [], S = (k, v) => e.style.setProperty(k, v); e.dataset.mood = m; e.dataset.doing = d; S('--ex', d === 'think' ? '6px' : '0px'); S('--ey', d === 'think' ? '-8px' : '0px');
      for (let i = 0; i < len; i++) { S('--open', d === 'talk' ? .18 + .9 * Math.abs(Math.sin(i * .55) * Math.sin(i * .17 + 1)) : 0); if (!mine && i < len - 30) { continue; } tick(33.34); if (!mine) continue;
        const q = g.createRadialGradient(360, 330, 40, 360, 360, 520); q.addColorStop(0, '#16304f'); q.addColorStop(1, '#070d18'); g.fillStyle = q; g.fillRect(0, 0, 720, 720); g.drawImage(c, 0, 0, 720, 720); g.fillStyle = '#e2e8f0'; g.font = '600 30px sans-serif'; g.textAlign = 'center'; g.fillText(t, 360, 694); r.push(film.toDataURL('image/jpeg', .93).split(',')[1]); }
      return r; }, [m, d, t, len, mine]);
    shots.forEach((s, i) => fs.writeFileSync(out + '/f' + String(n + i).padStart(4, '0') + '.jpg', Buffer.from(s, 'base64'))); n += len;
  }
  await b.close(); console.log('frames', n);
})().catch(e => { console.error(String(e).slice(0, 500)); process.exit(1); });
