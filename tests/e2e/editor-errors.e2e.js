const path = require('path');
const { chromium } = require('playwright');
const { startApp, startFakeLm, openEditor, answerDialogs, check, FIXTURES } = require('./helpers');

const call = (name, args = {}) => ({ name, args });
const RULES = [{
    match: 'puste strony',
    steps: [
        { tool_calls: [call('page_action', { action: 'insert_blank', page: 1 })] },
        { tool_calls: [call('page_action', { action: 'insert_blank', page: 1 })] },
        { tool_calls: [call('insert_text', { page: 7, x: 72, y: 100, text: 'Nowa strona' })] },
        { tool_calls: [call('finish', { summary: 'Dodane.' })] }
    ]
}];
const PICTURE = path.join(FIXTURES, '..', '..', 'app', 'static', 'icon-192.png');

const ops = page => page.evaluate(() => PdfEditor.bridge.ops());
const order = page => page.evaluate(() => PdfEditor.bridge.session().order);
const toasts = page => page.$$eval('.toast .toast-message', els => els.map(el => el.textContent));

async function lostConnection(page) {
    await page.route('**/api/pdf/edit/page', route => route.abort());
    for (let step = 0; step < 6; step++) {
        await page.evaluate(top => { document.querySelector('#peScroll').scrollTop = top; }, step * 700);
        await page.waitForTimeout(150);
    }
    const shown = (await toasts(page)).filter(text => /połączenia|connection/i.test(text));
    check(shown.length === 1, `a lost connection is reported once (${shown.length})`);
    await page.unroute('**/api/pdf/edit/page');
    await page.waitForFunction(() => [...document.querySelectorAll('.pe-page')].some(el => {
        const box = el.getBoundingClientRect();
        return box.top < innerHeight && box.bottom > 0 && el.querySelector('.pe-img[src]') && el.querySelector('.pe-block, .pe-obj');
    }), null, { timeout: 12000 });
    check(true, 'the page loads by itself when the connection is back');
}

async function blankPages(page) {
    await page.click('#peAgentBtn');
    await page.waitForFunction(() => document.querySelector('.pa-send') && !document.querySelector('.pa-send')?.disabled);
    await page.selectOption('#paScope', 'document');
    await page.fill('.pa-input', 'Dodaj puste strony');
    await page.press('.pa-input', 'Enter');
    await page.waitForFunction(() => document.querySelector('.pa-log')?.textContent.includes('Dodane.'), null, { timeout: 30000 });
    await page.waitForFunction(() => !document.querySelector('.pa.busy'));
    const states = await page.$$eval('.pa-card', els => els.map(el => el.className.match(/is-(\w+)/)[1]));
    check(states.length === 3 && states.every(state => state === 'pending'), `proposed blank pages can be applied (${states})`);
    const before = (await order(page)).length;
    await page.click('[data-pa="apply-all"]');
    await page.waitForFunction(count => PdfEditor.bridge.session().order.length === count, before + 2);
    const text = await page.evaluate(async () => (await PdfEditor.bridge.layout(6)).blocks.flatMap(block => block.lines.flatMap(line => line.spans.map(span => span.t))).join(''));
    check(text === 'Nowa strona', `the text lands on the new page (${text})`);
    await page.click('#peAgentBtn');
    for (let step = 0; step < 3 && (await ops(page)).length; step++) await page.click('#peUndo');
    check((await ops(page)).length === 0, 'the proposals can be undone');
}

async function search(page) {
    await page.click('[data-tool="redact"]');
    await page.click('[data-act="open-find"]');
    await page.fill('[data-find="query"]', 'PESEL');
    await page.click('[data-find="run"]');
    await page.waitForSelector('.pe-result');
    await page.evaluate(() => PdfEditor.bridge.apply([{ type: 'page', action: 'delete', page: 2 }]));
    await page.waitForFunction(() => !document.querySelector('.pe-result'));
    check(await page.inputValue('[data-find="query"]') === 'PESEL', 'old results disappear after a change, the words stay');
    await page.click('#peUndo');
    await page.click('[data-sheet="close"]');
}

async function signature(page) {
    await page.click('[data-tool="sign"]');
    await page.click('[data-act="new-signature"]');
    await page.click('[data-sign="use"]');
    await page.waitForFunction(() => [...document.querySelectorAll('.toast-message')].some(el => /Najpierw narysuj/.test(el.textContent)));
    check(true, 'an empty signature is explained');
    await page.evaluate(() => PdfEditor.bridge.apply([{ type: 'digital_sign', page: 0, rect: [50, 50, 200, 120] }]));
    await page.click('#peSave');
    await page.click('[data-cert="sign"]');
    await page.waitForFunction(() => [...document.querySelectorAll('.toast-message')].some(el => /plik certyfikatu/.test(el.textContent)));
    check(true, 'a missing certificate is explained');
    await page.click('[data-sheet="close"]');
    await page.click('#peUndo');
}

async function latePicture(page) {
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/upload', async route => {
        await held;
        await route.continue();
    });
    await page.click('[data-tool="image"]');
    await page.evaluate(() => { document.querySelector('#peScroll').scrollTop = 0; });
    await page.waitForSelector('.pe-page[data-page="0"]:not(.loading):not(.stale) .pe-block');
    await page.locator('.pe-page[data-page="0"]').click({ position: { x: 200, y: 200 } });
    await Promise.all([page.waitForRequest('**/api/upload', { timeout: 10000 }), page.setInputFiles('#peImageInput', PICTURE)]);
    await page.click('#peClose');
    await page.waitForSelector('#pdfEditor.hidden', { state: 'attached' });
    await page.click('.tool-card[data-tool="edit"]');
    await page.waitForFunction(() => PdfEditor.bridge.session()?.digest);
    release();
    await page.waitForTimeout(1500);
    check((await ops(page)).length === 0, 'a late picture does not land in another document');
}

(async () => {
    const lm = await startFakeLm({ rules: RULES, port: Number(process.env.FAKE_LM_PORT || 5291) });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5191), env: lm.env });
    const browser = await chromium.launch();
    try {
        const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, locale: 'pl-PL' });
        await answerDialogs(page);
        const errors = await openEditor(page, app.url);
        await lostConnection(page);
        await blankPages(page);
        await search(page);
        await signature(page);
        await latePicture(page);
        check(errors.length === 0, `no page errors (${errors.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
