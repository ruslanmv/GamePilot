const { chromium } = require('playwright');
(async () => {
  const mode = process.argv[2];
  const b = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] });
  const p = await b.newPage({ viewport: { width: 1400, height: 1000 }, deviceScaleFactor: 2 });
  const errs = [], ext = [], cmd = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('request', r => { const u = new URL(r.url()); if (!['127.0.0.1','localhost'].includes(u.hostname) && u.protocol.startsWith('http')) ext.push(u.host); if (/\/(command|stop|resume)$/.test(u.pathname)) cmd.push(u.pathname); });
  await p.addInitScript(() => { window.__played = 0; const P = HTMLMediaElement.prototype.play; HTMLMediaElement.prototype.play = function () { window.__played++; return P.call(this); }; });
  if (mode === 'signed') await p.route('**/guide/devices', async r => { const res = await r.fetch(); const j = await res.json(); j.video = [{ index: 7, name: 'Game Capture HD60 X', likely_capture_card: true, obs_virtual_camera: false }]; r.fulfill({ json: j }); });
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.evaluate(() => localStorage.clear()); await p.reload();
  await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(800);
  const t = async id => (await p.textContent(id)).replace(/\s+/g, ' ').trim();
  console.log('quick visible:', await p.isVisible('#gQuick'), '| advanced hidden:', await p.isHidden('#gSetup'));
  console.log('games:', await p.$$eval('#gQGame option', o => o.map(x => x.textContent)));
  console.log('capture:', await t('#gQCaptureText')); console.log('sign:', await t('#gQSignText'), '| pair row visible:', await p.isVisible('#gQPairRow'));
  console.log('play disabled:', await p.isDisabled('#gQPlay'));
  if (mode === 'signed') {
    await p.check('#gQConsent'); console.log('after consent, play disabled:', await p.isDisabled('#gQPlay'));
    await p.screenshot({ path: './docs/images/ultimate/quick-play.png' });
    await p.click('#gQPlay'); await p.waitForFunction(() => /Could not start/.test(document.getElementById('gQStatus').textContent) || !document.getElementById('gPlay').hidden, null, { timeout: 90000 });
    console.log('play with no real card ->', await t('#gQStatus'));
  } else {
    await p.screenshot({ path: (process.env.OUT || '/tmp/ui-checks') + '/quick-unsigned.png' });
  }
  await p.click('#gQDemo'); await p.waitForSelector('#gPlay:not([hidden])', { timeout: 60000 });
  console.log('session started; quick hidden:', await p.isHidden('#gQuick'), '| pill:', await t('#gStateText'));
  await p.fill('#gQuestion', 'Where is my objective?'); await p.click('#gAskBtn');
  await p.waitForSelector('.g-msg.guide >> nth=1', { timeout: 90000 }); await p.waitForTimeout(mode === 'signed' ? 7000 : 500);
  console.log('answer:', (await t('#gCaption')).slice(0, 160), '| audio clips:', await p.evaluate(() => window.__played));
  const st = await p.evaluate(async () => (await fetch('/guide/session')).json());
  console.log('session:', st.provider.label, st.provider.model || '', '| voice:', st.voice.enabled, st.voice.service || '');
  await p.click('#gStopBtn'); await p.waitForTimeout(500);
  console.log('after stop: quick visible:', await p.isVisible('#gQuick'), '| advanced hidden:', await p.isHidden('#gSetup'));
  await p.click('#gQAdvanced'); console.log('advanced toggles open:', await p.isVisible('#gSetup'));
  console.log('page errors:', errs, '| browser to other hosts:', [...new Set(ext)], '| command calls:', cmd);
  await b.close();
})();
