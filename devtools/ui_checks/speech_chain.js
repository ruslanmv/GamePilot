const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required'] }); const p = await b.newPage();
  const errs = [], speak = [], ext = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('request', r => { const u = new URL(r.url()); if (!['127.0.0.1','localhost'].includes(u.hostname) && u.protocol.startsWith('http')) ext.push(r.url()); if (u.pathname === '/guide/speak') speak.push(JSON.parse(r.postData()).text); });
  await p.addInitScript(() => { window.__played = []; const P = HTMLMediaElement.prototype.play; HTMLMediaElement.prototype.play = function () { window.__played.push(Date.now()); return P.call(this); }; });
  await p.goto('http://127.0.0.1:8765/app#guide'); await p.waitForSelector('#gPlatform option', { state: 'attached' });
  await p.selectOption('#gSource', 'fixture:north_east');
  await p.click('[data-goto="2"] >> nth=0');
  await p.check('#gVoiceOn'); await p.fill('#gVoiceUrl', 'http://127.0.0.1:8799'); await p.fill('#gVoiceKey', 'dddddddddddddddd');
  await p.click('.g-pane[data-pane="2"] [data-goto="3"]');
  await p.click('#gStartBtn'); await p.waitForSelector('#gPlay:not([hidden])');
  await p.fill('#gQuestion', 'Where is my objective?'); await p.click('#gAskBtn');
  await p.waitForSelector('.g-msg.guide >> nth=1'); await p.waitForTimeout(2500);
  const ans = await p.textContent('#gCaption');
  console.log('answer:', ans); console.log('fetched after first:', speak); console.log('audio plays:', (await p.evaluate(() => window.__played)).length);
  // barge-in: start another answer and mute immediately -> chain must stop
  await p.fill('#gQuestion', 'And then?'); await p.click('#gAskBtn'); await p.waitForSelector('.g-msg.guide >> nth=2');
  await p.click('#gMuteBtn'); const n = speak.length; await p.waitForTimeout(1500);
  console.log('speak requests after mute:', speak.length - n);
  await p.click('#gStopBtn');
  console.log('page errors:', errs, '| external:', ext); await b.close();
})();
