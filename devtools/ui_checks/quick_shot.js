const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
  await p.route('**/guide/devices', async r => { const res = await r.fetch(); const j = await res.json(); j.video = [{ index: 0, name: 'Game Capture HD60 X', likely_capture_card: true }]; r.fulfill({ json: j }); });
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.evaluate(() => localStorage.clear()); await p.reload();
  await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(800); await p.check('#gQConsent');
  await p.screenshot({ path: './docs/images/ultimate/quick-play.png' }); await b.close();
})();
