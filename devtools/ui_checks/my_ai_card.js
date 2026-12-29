// The "Teach your own AI" card. Start GamePilot with GAMEPILOT_BOT_MMORPG_DATA set to a folder with premium/jobs/job_*.json
// (one of them named job_live.json, still training). node my_ai_card.js http://127.0.0.1:8811 <pictures> <jobs folder>
const { chromium } = require('playwright'), fs = require('fs'), path = require('path');
const [url, out, jobs] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2 });
  const errs = []; p.on('pageerror', e => errs.push(e.message)); let bad = 0; const ok = (n, v) => { if (!v) bad++; console.log(v ? 'ok  ' : 'FAIL', n); };
  await p.goto(url + '/app'); await p.click('.nav-item[data-screen="games"]'); await p.waitForSelector('#gmTrain li');
  ok('works without WebClone', await p.isVisible('#gmNeed') && await p.isVisible('#gmBot'));
  ok('one button: Install', (await p.textContent('#gmBot')) === 'Install');
  ok('running training shows its round', /Round 2 of 6/.test(await p.textContent('#gmTrain')) && /training right now/.test(await p.textContent('#gmBotText')));
  ok('finished ones show score and guessing', /Right \d+% of the time in its test. Guessing gets \d+%/.test(await p.textContent('#gmTrain')));
  await p.screenshot({ path: out + '/my-ai.png' });
  const f = path.join(jobs, 'job_live.json'), d = JSON.parse(fs.readFileSync(f)); d.progress.epoch = 5; fs.writeFileSync(f, JSON.stringify(d));
  await p.waitForFunction(() => /Round 5 of 6/.test(document.getElementById('gmTrain').textContent), null, { timeout: 9000 }); ok('updates by itself', true);
  await p.route('**/games/my-ai', async r => { const res = await r.fetch(); const j = await res.json(); j.installed = true; r.fulfill({ json: j }); });
  await p.evaluate(() => window.dispatchEvent(new Event('focus'))); await p.waitForFunction(() => document.getElementById('gmBot').textContent === 'Open'); ok('back from installing: Open', true);
  await p.setViewportSize({ width: 390, height: 844 }); ok('fits a narrow window', await p.evaluate(() => { const c = document.querySelector('.gm-app'); return c.scrollWidth <= c.clientWidth + 1; }));
  ok('no page errors', !errs.length); if (errs.length) console.log(errs); await b.close(); process.exit(bad ? 1 : 0);
})().catch(e => { console.error(String(e).slice(0, 500)); process.exit(1); });
