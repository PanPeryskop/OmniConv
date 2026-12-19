const path = require('path');
const { chromium, devices } = require('playwright');
const { startApp, startFakeLm, check } = require('./helpers');
const TEXTS = require('../fixtures/card_text.json');
const GAPS = require('../fixtures/card_gaps.json');

const CARDS = [
    { type: 'basic', front: 'Ile wynosi $E$ w **spoczynku**?', back: '$$E = \\frac{mc^2}{\\sqrt{1 - \\frac{v^2}{c^2}}}$$' },
    { type: 'cloze', text: 'Prawo Ohma: $I = {{c1::\\frac{U}{R_{w}}}}$ dla {{c2::$R_{w} > 0$}}.' },
    { type: 'basic', front: 'Bez wzoru', back: 'Kosztuje $5 albo $10' }
].map((card, index) => ({ id: `c${index}`, uid: `u${index}`, source: { file: '', page: null }, ...card }));

async function run(browser, url, name, options) {
    const context = await browser.newContext({ ...options, locale: 'pl-PL' });
    const page = await context.newPage();
    const errors = [];
    const shot = step => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `format-${name}-${step}.png`) });
    const drawn = (selector, count = 1) => page.waitForFunction(([place, wanted]) => document.querySelectorAll(`${place} mjx-container svg`).length >= wanted, [selector, count]);
    const raw = selector => page.evaluate(place => [...document.querySelectorAll(place)].map(element => element.innerText).join('\n'), selector);
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => localStorage.setItem('lang', 'pl'));
    await page.goto(`${url}/anki`);
    const wrong = await page.evaluate(([texts, gaps]) => [
        ...texts.filter(([text, expected]) => AnkiMath.html(text).replace(/\n/g, '<br>') !== expected).map(([text]) => `${text} -> ${AnkiMath.html(text)}`),
        ...gaps.filter(([text, , count]) => count !== null && AnkiMath.gaps(text).length !== count).map(([text]) => text)
    ], [TEXTS, GAPS]);
    check(!wrong.length, `${name}: the preview follows the same rules as the export ${wrong.join(' | ')}`);
    await page.evaluate(([deck, state]) => fetch(`/api/anki/decks/${deck}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Test', state }) }), [`format-${name}`, { cards: CARDS, sources: [], deck: 'Test', cardType: 'basic' }]);
    await page.goto(`${url}/anki?deck=format-${name}`);
    await drawn('.anki-card-text', 4);
    const list = await raw('.anki-card-text');
    check(!/[\\*]|\$E/.test(list) && list.includes('Kosztuje $5 albo $10'), `${name}: the list shows formulas and leaves prices`);
    check(await page.locator('[data-id="c0"] .anki-card-question b').count() === 1, `${name}: bold works in the list`);
    await shot('list');
    await page.click('[data-id="c2"] [data-toggle]');
    await page.fill('[data-id="c2"] [data-field="front"]', 'Teraz $x^2$ i *kursywa*');
    await drawn('[data-id="c2"] .anki-card-question');
    check(await page.locator('[data-id="c2"] .anki-card-question i').count() === 1 && (await raw('[data-id="c2"] .option-hint')).includes('$x^2$'), `${name}: the card updates while typing`);
    await page.locator('[data-id="c2"]').scrollIntoViewIfNeeded();
    await shot('edit');
    await page.click('[data-mode="preview"]');
    while (await page.isEnabled('#ankiPrev')) await page.click('#ankiPrev');
    await drawn('#ankiFlipFront');
    await page.click('#ankiFlip');
    await drawn('#ankiFlipBack');
    check(!/[\\$*]/.test(await raw('#ankiFlip')), `${name}: a question and a display formula are drawn`);
    await shot('basic');
    await page.click('#ankiNext');
    await drawn('#ankiFlipFront', 2);
    check(!/[\\$]|frac/.test(await raw('#ankiFlipFront')), `${name}: a gap inside a formula is drawn`);
    await shot('gap-question');
    await page.click('#ankiFlip');
    await drawn('#ankiFlipFront', 2);
    await shot('gap-answer');
    await page.click('#ankiNext');
    await page.waitForSelector('#ankiFlipFront mark');
    check(await page.textContent('#ankiFlipFront mark') === '[...]', `${name}: a gap around a formula hides it`);
    check(await page.locator('#ankiPosition').textContent().catch(() => '') !== '' && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: fits the screen`);
    check(!errors.length, `${name}: ${errors.join('; ') || 'no errors'}`);
    await context.close();
}

(async () => {
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5324), rules: [] });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5124), env: lm.env });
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
