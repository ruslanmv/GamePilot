const { chromium } = require('playwright');
(async () => {
  const [base, out] = process.argv.slice(2);
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto(base + '/app', { waitUntil: 'networkidle' });
  await p.click('.nav-item[data-screen="guide"]'); await p.waitForTimeout(800);
  const demo = p.getByRole('button', { name: /demo picture/i }); await demo.click(); await p.waitForTimeout(2500);
  async function ask(q) { await p.fill('#gQuestion', q); await p.press('#gQuestion', 'Enter'); await p.waitForTimeout(1500); return (await p.textContent('#gCaption')).trim(); }
  console.log('Q1 ->', await ask('where is my objective?'));
  console.log('repeat ->', await ask('Hey GamePilot, repeat that'));
  console.log('mute ->', await ask('mute'), '| mute button:', await p.getAttribute('#gMuteBtn', 'aria-pressed'));
  console.log('unmute ->', await ask('unmute'), '| mute button:', await p.getAttribute('#gMuteBtn', 'aria-pressed'));
  console.log('online ->', await ask('I am in GTA Online, help'));
  await p.screenshot({ path: out + '/after-guide-session.png', fullPage: true });
  console.log('page errors', errs);
  await b.close();
})();
