// Games screen, end to end with the real WebClone. Needs a saved wiki called genshin-impact.
// node devtools/ui_checks/games_setup.js http://127.0.0.1:8811 <folder for pictures>
const { chromium } = require('playwright');
const [url, out] = process.argv.slice(2);
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
  const errs = []; p.on('pageerror', e => errs.push(e.message));
  let bad = 0; const ok = (n, v) => { if (!v) bad++; console.log(v ? 'ok  ' : 'FAIL', n); };
  await p.goto(url + '/app'); await p.click('.nav-item[data-screen="games"]');
  await p.waitForSelector('#gmSaved button');
  ok('steps 2-4 wait for a game', await p.isHidden('#gmStep2') && await p.isHidden('#gmStep4'));
  await p.fill('#gmGame', 'Genshin'); await p.click('#gmFind'); await p.click('#gmFound button', { timeout: 45000 });
  ok('saved wiki recognised', await p.isVisible('#gmStep3') && /pages are on this PC/.test(await p.textContent('#gmSaveText')));
  await p.fill('#gmQ', 'how do I heal my characters'); await p.click('#gmAsk'); await p.waitForSelector('#gmHits .gm-hit');
  ok('answers with links', await p.locator('#gmHits a[href^="https://"]').count() > 0);
  await p.click('#gmPlan'); await p.waitForSelector('#gmSteps details'); ok('six things to know', await p.locator('#gmSteps details').count() === 6);
  await p.locator('#gmSteps input').first().check(); ok('progress', (await p.textContent('#gmDone')).startsWith('1 of 6'));
  await p.fill('#gmGoal', 'reach Liyue'); await p.locator('#gmGoal').blur(); await p.waitForFunction(() => /Goal saved/.test(document.getElementById('gmMsg').textContent));
  ok('goal box is one line', (await p.locator('#gmGoal').boundingBox()).height < 60);
  await p.screenshot({ path: out + '/games.png', fullPage: true });
  await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(200);
  ok('no sideways scrolling in the cards on a narrow window', await p.evaluate(() => [...document.querySelectorAll('.gm-card')].every(c => c.scrollWidth <= c.clientWidth + 1)));
  await p.setViewportSize({ width: 1400, height: 900 });
  const pop = p.context().waitForEvent('page', { timeout: 5000 }).catch(() => null);
  await p.click('#gmBot'); const page = await pop; ok('app missing: opens the official download', !!page && /releases\/latest$/.test((await (await p.request.get(url + '/games/status')).json()).bot.page));
  await p.click('#gmGuide'); await p.waitForSelector('#gWiki', { timeout: 5000 }).catch(() => {}); ok('Guide opens with the wiki named', await p.isVisible('#gWiki') && /Genshin Impact/.test(await p.textContent('#gWikiText')));
  await p.screenshot({ path: out + '/guide.png' });
  await p.click('#gWikiOff'); ok('wiki can be turned off', await p.isHidden('#gWiki'));
  await p.reload(); await p.click('.nav-item[data-screen="games"]'); await p.click('#gmSaved button'); await p.click('#gmPlan'); await p.waitForSelector('#gmSteps input');
  ok('goal and progress remembered', await p.inputValue('#gmGoal') === 'reach Liyue' && await p.locator('#gmSteps input').first().isChecked());
  ok('no page errors', !errs.length); if (errs.length) console.log(errs);
  await b.close(); process.exit(bad ? 1 : 0);
})().catch(e => { console.error(String(e).slice(0, 600)); process.exit(1); });
