const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] }); const p = await b.newPage({ viewport: { width: 1400, height: 1000 } });
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.addInitScript(() => { window.__played = 0; const P = HTMLMediaElement.prototype.play; HTMLMediaElement.prototype.play = function () { window.__played++; return P.call(this); }; });
  const t = async id => (await p.textContent(id)).replace(/\s+/g, ' ').trim();
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.evaluate(() => localStorage.clear()); await p.reload();
  await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(800);
  await p.selectOption('#gQLang', 'it'); await p.uncheck('#gQHandsFree'); await p.check('#gQConsent');
  console.log('advanced language follows:', await p.inputValue('#gLang'));
  await p.click('#gQDemo'); await p.waitForSelector('#gPlay:not([hidden])', { timeout: 60000 });
  await p.fill('#gQuestion', 'Dove devo andare?'); await p.click('#gAskBtn');
  await p.waitForSelector('.g-msg.guide >> nth=1', { timeout: 90000 }); await p.waitForTimeout(6000);
  console.log('answer:', (await t('#gCaption')).slice(0, 200), '| audio clips:', await p.evaluate(() => window.__played));
  await p.click('#gStopBtn'); await p.reload(); await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(500);
  console.log('remembered after reload:', await p.inputValue('#gQLang'), '| page errors:', errs); await b.close();
})();
