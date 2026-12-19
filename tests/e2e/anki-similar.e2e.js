const path = require('path');
const { chromium, devices } = require('playwright');
const { startApp, startFakeLm, check } = require('./helpers');

const CARDS = [
    ['Co to jest fotosynteza roślin?', 'Wytwarzanie cukrów przy udziale światła'],
    ['Kiedy zbudowano zamek?', 'W 1350 roku'],
    ['Czym jest fotosynteza u roślin?', 'Wytwarzaniem cukrów przy użyciu światła'],
    ['Jaka rzeka płynie przez Kraków?', 'Wisła'],
    ['Ile nóg ma pająk?', 'Osiem'],
    ['Która rzeka płynie przez miasto Kraków?', 'Rzeka Wisła'],
    ['Kto napisał Lalkę?', 'Bolesław Prus']
].map(([front, back], index) => ({ id: `c${index}`, uid: `u${index}`, type: 'basic', front, back, source: { file: '', page: null } }));
const VERDICT = { pairs: [{ pair: 1, repeated: true }, { pair: 2, repeated: true }] };

async function run(browser, url, name, options) {
    const context = await browser.newContext({ ...options, locale: 'pl-PL' });
    const page = await context.newPage();
    const errors = [];
    const shot = step => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `similar-${name}-${step}.png`) });
    const cards = page.locator('.anki-card');
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => localStorage.setItem('lang', 'pl'));
    await page.goto(`${url}/anki`);
    await page.evaluate(([deck, state]) => fetch(`/api/anki/decks/${deck}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Test', state }) }), [`deck-${name}`, { cards: CARDS, sources: [], deck: 'Test', cardType: 'basic' }]);
    await page.goto(`${url}/anki?deck=deck-${name}`);
    await page.click('#ankiFindSimilar');
    await page.waitForSelector('.anki-group');
    check(await page.locator('.anki-group').count() === 2 && await cards.count() === 4, `${name}: two groups of repeats`);
    check(/Powtórki \(4\)/.test(await page.evaluate(() => document.getElementById('ankiFilter').selectedOptions[0].textContent)), `${name}: the list shows only repeats`);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: fits the screen`);
    await shot(1);
    await page.click('[data-id="c2"] [data-delete]');
    check(await page.locator('.anki-group').count() === 1 && await cards.count() === 2, `${name}: a solved group disappears`);
    await page.click('#ankiUndoBtn');
    check(await page.locator('.anki-group').count() === 2, `${name}: undo brings it back`);
    await page.click('[data-keep="c0"]');
    await page.click('[data-keep="c3"]');
    check(await page.locator('.anki-group').count() === 0 && await cards.count() === CARDS.length, `${name}: kept cards are no longer shown as repeats`);
    check(!errors.length, `${name}: ${errors.join('; ') || 'no errors'}`);
    await context.close();
}

(async () => {
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5314), rules: [{ match: '<pairs>', steps: [{ text: JSON.stringify(VERDICT) }] }] });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5114), env: lm.env });
    const browser = await chromium.launch();
    try {
        const { defaultBrowserType, ...phone } = devices['iPhone 13'];
        await run(browser, app.url, 'desktop', { viewport: { width: 1280, height: 900 } });
        await run(browser, app.url, 'phone', phone);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
