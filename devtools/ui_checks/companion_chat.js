// Chat tab, end to end: a stand-in Ollama (no account, no money) answers through GamePilot's real server; the spoken
// answer is a generated tone. node devtools/ui_checks/companion_chat.js http://127.0.0.1:8811 <folder for pictures>
const { chromium } = require('playwright'), http = require('http');
const [url, out] = process.argv.slice(2);
const SAY = [[/joke/, 'Why did the gamer bring a ladder? To reach the next level!', 'happy'], [/did not ask/, 'The yellow marker is close. Take the road on the right.', 'calm'],
  [/WON/, 'YES! You did it! That was amazing!', 'excited'], [/lost/, 'Ouch. That one was hard. Want to try it a calmer way?', 'sad'], [/./, 'Head north-east to the marina. Follow the yellow marker on your little map.', 'calm']];
const ai = http.createServer((q, r) => { let b = ''; q.on('data', d => b += d); q.on('end', () => {
  r.setHeader('Content-Type', 'application/json');
  if (q.url === '/api/tags') return r.end(JSON.stringify({ models: [{ name: 'buddy' }] }));
  const m = JSON.parse(b).messages[1], t = m.content.split('PLAYER QUESTION:').pop(), s = SAY.find(x => x[0].test(t));
  const text = /dominant color/.test(m.content) ? '{"color":"red"}' : JSON.stringify({ answer: s[1], mood: s[2], observed: m.images ? ['a yellow marker on the map'] : ['nonsense'], inferred: [], unknowns: [] });
  setTimeout(() => r.end(JSON.stringify({ model: 'buddy', message: { content: text } })), 500);
}); });
function tone() { const n = 16000 * 2, b = Buffer.alloc(44 + n * 2); b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(16000, 24); b.writeUInt32LE(32000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(9000 * Math.sin(i / 9) * Math.abs(Math.sin(i / 1600))), 44 + i * 2); return b.toString('base64'); }
(async () => {
  await new Promise(r => ai.listen(11999, '127.0.0.1', r));
  const b = await chromium.launch({ args: ['--autoplay-policy=no-user-gesture-required', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] }), p = await b.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
  const errs = []; p.on('pageerror', e => errs.push(e.message)); let bad = 0; const ok = (n, v) => { if (!v) bad++; console.log(v ? 'ok  ' : 'FAIL', n); };
  const mood = () => p.getAttribute('#ccBot', 'data-mood'), doing = () => p.getAttribute('#ccBot', 'data-doing');
  const say = async t => { await p.fill('#ccText', t); await p.keyboard.press('Enter'); await p.waitForFunction(() => document.querySelector('.cc-dots')); const d = await doing(); await p.waitForFunction(() => !document.querySelector('.cc-dots')); return d; };
  await p.goto(url + '/app'); await p.click('#navChat'); await p.waitForFunction(() => document.getElementById('ccGame').options.length > 1);
  ok('2D is what you get first', await p.isVisible('#ccBot svg') && await p.isHidden('#ccBot3d'));
  await p.click('#ccLookLink'); await p.waitForTimeout(300); await p.screenshot({ path: out + '/settings.png' }); await p.check('input[value="3d"]'); await p.click('#navChat'); await p.waitForSelector('#ccBot.is3d'); await p.waitForTimeout(1500);
  ok('3D picked in Settings', await p.isVisible('#ccBot3d') && (await p.locator('#ccBot3d').screenshot()).length > 15000);
  await p.reload(); await p.click('#navChat'); await p.waitForSelector('#ccBot.is3d'); ok('3D is remembered', true);
  await p.click('#navSettings'); await p.check('input[value="2d"]'); await p.click('#navChat'); ok('back to 2D at once', await p.isVisible('#ccBot svg') && await p.isHidden('#ccBot3d')); await p.waitForFunction(() => document.getElementById('ccGame').options.length > 1);
  const flat = await (await b.newContext()).newPage(); await flat.addInitScript(() => { const o = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function (k) { return /webgl/.test(k) ? null : o.apply(this, arguments); }; }); await flat.goto(url + '/app'); await flat.click('#navSettings'); await flat.check('input[value="3d"]'); await flat.waitForTimeout(500);
  ok('a PC without 3D says so', await flat.isVisible('#ccNo3d')); await flat.click('#navChat'); ok('and keeps the drawing', await flat.isVisible('#ccBot svg') && await flat.isHidden('#ccBot3d')); await flat.close();
  ok('Bit sleeps until woken', await mood() === 'sleepy' && await p.isHidden('#ccForm')); await p.screenshot({ path: out + '/chat-1-start.png' });
  await p.click('#ccWake'); await p.waitForSelector('#ccForm:not([hidden])'); await say('hello'); ok('demo says it is a demo', /only a demo/.test(await p.textContent('#ccLog'))); await p.click('#ccEnd');
  await p.waitForSelector('#ccStart:not([hidden])');
  await p.evaluate(() => { const v = (i, x) => { const e = document.getElementById(i); e.value = x; e.dispatchEvent(new Event('change')); }; v('gRoute', 'ollama'); document.getElementById('gModel').value = 'buddy'; document.getElementById('gBaseUrl').value = 'http://127.0.0.1:11999'; });
  await p.click('#ccWake'); await p.waitForSelector('#ccForm:not([hidden])');
  ok('greets with the game', /Grand Theft Auto VI/.test(await p.textContent('#ccLog')));
  ok('thinks while waiting', await say('tell me a joke') === 'think'); ok('happy after a joke', await mood() === 'happy');
  ok('claims to see nothing without the game', !/nonsense/.test(await p.textContent('#ccLog')));
  await p.fill('#ccText', 'a'); await p.keyboard.press('Shift+Enter'); await p.keyboard.type('b c'); ok('Shift+Enter makes a new line, space types a space', await p.inputValue('#ccText') === 'a\nb c'); await p.fill('#ccText', '');
  await p.click('#ccShow'); await p.waitForFunction(() => /found/.test(document.getElementById('ccSourceNote').textContent)); await p.screenshot({ path: out + '/chat-2-connect.png' });
  ok('a webcam is never picked by itself', !/camera/.test(await p.evaluate(() => { const s = document.getElementById('ccSource'); return s.options[s.selectedIndex].text; })));
  await p.selectOption('#ccSource', { label: 'Demo picture (not your game)' }); await p.click('#ccConnect'); await p.waitForFunction(() => document.getElementById('ccPicture').naturalWidth > 0);
  ok('game picture on the page, marked as demo', await p.isVisible('#ccPicture') && await p.isVisible('#ccDemoBadge')); ok('the chat is still there', /ladder/.test(await p.textContent('#ccLog')));
  await say('What should I do now?'); ok('says what it saw', /yellow marker on the map/.test(await p.textContent('#ccLog')));
  await p.screenshot({ path: out + '/chat-3-play.png' });
  await p.click('#ccCoach'); await p.waitForFunction(() => /road on the right/.test(document.getElementById('ccLog').textContent)); ok('coach gives a tip by itself', !/did not ask/.test(await p.textContent('#ccLog'))); await p.click('#ccCoach');
  await say('I WON the race'); ok('excited', await mood() === 'excited'); await p.waitForTimeout(700); await p.screenshot({ path: out + '/chat-4-won.png' });
  await say('i lost again'); ok('feels with you', await mood() === 'sad');
  await p.route('**/guide/ask', async r => { const a = await r.fetch(), j = await a.json(); j.speech = { wav_b64: tone(), rest: [] }; await r.fulfill({ json: j }); });
  await p.fill('#ccText', 'talk to me'); await p.keyboard.press('Enter'); await p.waitForSelector('#ccBot[data-doing=talk]', { timeout: 8000 });
  const open = []; for (let i = 0; i < 12; i++) { open.push(+await p.evaluate(() => document.getElementById('ccBot').style.getPropertyValue('--open'))); await p.waitForTimeout(90); }
  ok('mouth moves with the voice', Math.max(...open) - Math.min(...open) > .4); await p.waitForSelector('#ccBot:not([data-doing=talk])', { timeout: 6000 }); ok('mouth stops with the voice', true);
  await p.click('#ccShow'); await p.waitForSelector('#ccScreen', { state: 'hidden' }); ok('stop showing hides the picture', await p.isHidden('#ccCoach'));
  await p.reload(); await p.click('#navChat'); await p.waitForSelector('#ccForm:not([hidden])'); await p.waitForFunction(() => /lost again/.test(document.getElementById('ccLog').textContent)); ok('conversation survives a reload', true);
  await p.setViewportSize({ width: 700, height: 900 }); ok('no sideways scrolling in a small window', await p.evaluate(() => { const c = document.getElementById('cc'); return c.scrollWidth <= c.clientWidth + 1; }));
  await p.screenshot({ path: out + '/chat-5-small.png' }); await p.setViewportSize({ width: 1400, height: 900 });
  await p.click('#ccEnd'); await p.waitForSelector('#ccStart:not([hidden])'); ok('back to sleep', await mood() === 'sleepy');
  await p.click('#navGuide'); await p.click('#gQDemo'); await p.waitForSelector('#gPlay:not([hidden])'); ok('AI Guide still works by itself', /Guide ready/.test(await p.textContent('#gHistory'))); await p.click('#gStopBtn');
  ok('no page errors', !errs.length); if (errs.length) console.log(errs); await b.close(); ai.close(); process.exit(bad ? 1 : 0);
})().catch(e => { console.error(String(e).slice(0, 700)); process.exit(1); });
