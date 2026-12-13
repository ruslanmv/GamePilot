const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--use-file-for-fake-audio-capture=' + process.env.MIC] });
  const ctx = await b.newContext({ permissions: ['microphone'] }); const p = await ctx.newPage(); const errs = [], asks = [];
  p.on('pageerror', e => errs.push(e.message)); p.on('request', r => { if (r.url().endsWith('/guide/voice/ask')) asks.push(1); });
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.evaluate(() => localStorage.clear()); await p.reload();
  await p.waitForSelector('#gQGame option', { state: 'attached' }); await p.waitForTimeout(800); await p.check('#gQConsent');
  await p.click('#gQDemo'); await p.waitForSelector('#gPlay:not([hidden])', { timeout: 60000 });
  await p.waitForTimeout(20000);  // two loops of: 3 s silence, a 120 ms click, 6 s silence
  console.log('20 s of silence and clicks -> voice questions sent:', asks.length, '| state:', (await p.textContent('#gHfState')).trim());
  await p.click('#gStopBtn'); console.log('page errors:', errs); await b.close();
})();
