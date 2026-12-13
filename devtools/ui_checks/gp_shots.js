const { chromium } = require('playwright');
(async () => {
  const [base, out, tag] = process.argv.slice(2);
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto(base + '/app', { waitUntil: 'networkidle' });
  await p.waitForTimeout(800);
  await p.screenshot({ path: `${out}/${tag}-dashboard.png` });
  await p.click('.nav-item[data-screen="guide"]'); await p.waitForTimeout(1200);
  await p.screenshot({ path: `${out}/${tag}-guide.png`, fullPage: true });
  for (const s of ['autopilot','safety','models']) { await p.click(`.nav-item[data-screen="${s}"]`); await p.waitForTimeout(300); await p.screenshot({ path: `${out}/${tag}-${s}.png` }); }
  console.log('page errors', errs.length, errs.slice(0,3));
  await b.close();
})();
