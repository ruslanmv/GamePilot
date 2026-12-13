const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 1300 }, deviceScaleFactor: 2 });
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.waitForSelector('#gPlatform option', { state: 'attached' });
  await p.evaluate(() => { document.getElementById('gPremium').open = true; });
  await p.fill('#gAtUrl', 'http://127.0.0.1:8791'); await p.fill('#gAtToken', 'devtok123'); await p.click('#gAtCheck');
  await p.waitForFunction(() => document.querySelectorAll('#gAtResult li').length > 3, null, { timeout: 40000 });
  for (const li of await p.$$('#gAtResult li')) console.log((await li.innerText()).replace(/\s+/g, ' '));
  await (await p.$('#gPremium')).scrollIntoViewIfNeeded();
  await p.screenshot({ path: './docs/images/ultimate/premium-models.png', fullPage: false });
  console.log('page errors:', errs); await b.close();
})();
