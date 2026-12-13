const { chromium, devices } = require('playwright');
(async () => {
  const [base, out] = process.argv.slice(2);
  const b = await chromium.launch();
  const pc = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; pc.on('pageerror', e => errs.push('pc ' + e));
  await pc.goto(base + '/app', { waitUntil: 'networkidle' });
  await pc.click('.nav-item[data-screen="guide"]'); await pc.waitForTimeout(500);
  await pc.getByRole('button', { name: /demo picture/i }).click(); await pc.waitForTimeout(2500);  // a demo session
  await pc.evaluate(() => { document.getElementById('gPremium').open = true; document.getElementById('gPremium').dispatchEvent(new Event('toggle')); });
  await pc.waitForTimeout(800);
  await pc.selectOption('#gMobAddr', '127.0.0.1');
  await pc.click('#gMobToggle'); await pc.waitForFunction(() => !document.getElementById('gMobOnBox').hidden, null, { timeout: 15000 });
  console.log('pc msg:', await pc.textContent('#gMobMsg'));
  await pc.click('#gMobPair'); await pc.waitForSelector('#gMobCode img');
  const url = await pc.evaluate(async () => { const r = await fetch('/guide/mobile', { headers: { 'X-GamePilot-Guide': '1' } }); return null; });
  await pc.locator('#gMobTitle').scrollIntoViewIfNeeded();
  await pc.screenshot({ path: out + '/pc-link-phone.png', fullPage: true });
  // the "phone": the QR's URL (read from the API the PC page used)
  const pair = await pc.evaluate(async () => (await (await fetch('/guide/mobile/pair', { method: 'POST', headers: { 'X-GamePilot-Guide': '1' } })).json()));
  const ctx = await b.newContext({ ...devices['iPhone 13'], ignoreHTTPSErrors: true });  // test-only: real phones pin the fingerprint
  const ph = await ctx.newPage(); ph.on('pageerror', e => errs.push('phone ' + e));
  await ph.goto(pair.url); await ph.waitForTimeout(500);
  console.log('phone shows security code:', await ph.textContent('#fp'), '| pc says:', pair.fingerprint);
  await ph.screenshot({ path: out + '/phone-1-link.png' });
  await ph.fill('#name', "Ruslan's phone"); await ph.click('#pairBtn');
  await ph.waitForSelector('#vWait:not([hidden])'); await ph.screenshot({ path: out + '/phone-2-approve.png' });
  await pc.waitForSelector('#gMobList button:has-text("Allow")', { timeout: 10000 });
  await pc.screenshot({ path: out + '/pc-approve.png', fullPage: true });
  await pc.click('#gMobList button:has-text("Allow")');
  await ph.waitForSelector('#vTalk:not([hidden])', { timeout: 15000 }); await ph.waitForTimeout(800);
  console.log('phone ready:', await ph.textContent('#ready'), '|', await ph.textContent('#game'));
  await ph.fill('#q', 'Hey GamePilot, where is my objective?'); await ph.click('#typeForm button');
  await ph.waitForFunction(() => !/Looking/.test(document.getElementById('caption').textContent), null, { timeout: 15000 });
  console.log('phone answer:', await ph.textContent('#caption'));
  await ph.screenshot({ path: out + '/phone-3-answer.png' });
  await pc.waitForTimeout(3500); console.log('pc devices:', await pc.textContent('#gMobList'));
  await pc.click('#gMobList button:has-text("Remove")'); await pc.waitForTimeout(500);
  await ph.click('#replay'); await ph.waitForTimeout(800); console.log('after revoke, phone:', await ph.textContent('#err'));
  console.log('errors', errs); await b.close();
})().catch(e => { console.error(e); process.exit(1); });
