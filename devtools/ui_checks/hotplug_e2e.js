const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message));
  let plugged = false; const seen = [];
  await p.route('**/guide/devices**', async r => { seen.push(new URL(r.request().url()).search); r.fulfill({ json: { video: plugged ? [{ index: 1, name: 'Game Capture HD60 X', likely_capture_card: true, rank: 2 }] : [], monitors: null, windows: [] } }); });
  const t = async id => (await p.textContent(id)).replace(/\s+/g, ' ').trim();
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.evaluate(() => localStorage.clear()); await p.reload();
  await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(1000);
  console.log('not plugged:', (await t('#gQCaptureText')).slice(0, 60), '| green:', await p.evaluate(() => document.getElementById('gQCapture').classList.contains('ok')));
  const t0 = Date.now(); plugged = true;
  await p.waitForFunction(() => document.getElementById('gQCapture').classList.contains('ok'), null, { timeout: 8000 });
  console.log('plugged in -> green after', ((Date.now() - t0) / 1000).toFixed(1), 's, no click:', (await t('#gQCaptureText')).slice(0, 50));
  plugged = false;
  await p.waitForFunction(() => !document.getElementById('gQCapture').classList.contains('ok'), null, { timeout: 8000 });
  console.log('unplugged -> tile back to not found:', (await t('#gQCaptureText')).slice(0, 40));
  console.log('requests:', JSON.stringify(seen), '| page errors:', errs);
  await b.close();
})();
