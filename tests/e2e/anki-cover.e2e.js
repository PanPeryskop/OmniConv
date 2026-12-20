const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium, devices } = require('playwright');
const { ROOT, startApp, startFakeLm, check } = require('./helpers');

const PYTHON = process.env.E2E_PYTHON || path.join(ROOT, '.venv', 'Scripts', 'python.exe');

async function run(browser, url, file, name, options) {
    const context = await browser.newContext({ ...options, locale: 'pl-PL' });
    const page = await context.newPage();
    const errors = [];
    const covered = () => page.locator('dialog[open] [data-box].is-covered').count();
    const shot = step => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `cover-${name}-${step}.png`) });
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => localStorage.setItem('lang', 'pl'));
    await page.goto(`${url}/anki`);
    await page.setInputFiles('#ankiInput', file);
    await page.waitForSelector('[data-cover]');
    await page.waitForSelector('#ankiOcclusionsRow');
    check(await page.isVisible('#ankiVisualsRow'), `${name}: the option is offered for a file with pictures`);
    await page.click('[data-cover]');
    await page.waitForSelector('dialog[open] [data-crop]');
    await shot(1);
    await page.locator('dialog[open] [data-crop]').first().click();
    await page.waitForSelector('dialog[open] [data-box]', { timeout: 20000 });
    await page.waitForSelector('[data-cover-save]:not([disabled])');
    check(await covered() === 3, `${name}: the labels chosen by the model are covered`);
    await shot(2);
    await page.locator('[data-box].is-covered').first().click();
    check(await covered() === 2, `${name}: a click uncovers a label`);
    const box = await page.locator('dialog[open] .is-picking img').boundingBox();
    const from = [box.x + box.width * 0.1, box.y + box.height * 0.1];
    const to = [box.x + box.width * 0.3, box.y + box.height * 0.2];
    if (name === 'desktop') {
        await page.mouse.move(...from);
        await page.mouse.down();
        await page.mouse.move(...to, { steps: 5 });
        await page.mouse.up();
        check(await covered() === 3, `${name}: drawing adds a place`);
        await page.locator('[data-box]').last().click();
        check(await covered() === 2, `${name}: a click removes an own place`);
    }
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: the editor fits the screen`);
    await page.click('[data-cover-save]');
    await page.waitForSelector('.anki-card .anki-covered');
    check(await page.locator('.anki-card').count() === 1 && await page.locator('.anki-card .anki-cover').count() === 2, `${name}: the card shows its covered places`);
    check(await page.inputValue('.anki-card [data-field="front"]') === 'Budowa serca', `${name}: the picture has a title`);
    await shot(3);
    await page.click('[data-cover-edit]');
    await page.click('[data-hide="one"]');
    await page.click('[data-cover-save]');
    check(await page.locator('.anki-card .anki-cover').count() === 2, `${name}: changing the card keeps the places`);
    await page.click('[data-mode="preview"]');
    await page.waitForSelector('.anki-flip .is-asked');
    check(await page.locator('.anki-flip .is-asked').count() === 1 && await page.locator('.anki-flip .is-covered').count() === 0, `${name}: the preview asks about one place`);
    const gap = await page.evaluate(() => {
        const [frame, picture] = ['.anki-flip .anki-covered', '.anki-flip .anki-covered img'].map(name => document.querySelector(name).getBoundingClientRect());
        return Math.abs(frame.top - picture.top) + Math.abs(frame.height - picture.height) + Math.abs(frame.width - picture.width);
    });
    check(gap < 2, `${name}: the covers lie exactly on the picture`);
    await shot(4);
    await page.click('.anki-flip');
    await page.waitForSelector('.anki-flip .is-answer');
    check(/Lewy|Prawy|Przegroda/.test(await page.textContent('.anki-flip-back')), `${name}: the back names the place`);
    const [response] = await Promise.all([page.waitForResponse(r => r.url().includes('/api/anki/export')), page.click('#ankiExport')]);
    check((await response.json()).success, `${name}: the card is exported`);
    await page.reload();
    await page.waitForSelector('.anki-covered');
    check(true, `${name}: the card survives a reload`);
    check(!errors.length, `${name}: ${errors.join('; ') || 'no errors'}`);
}

(async () => {
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'cover-')), 'serce.pdf');
    execFileSync(PYTHON, ['-c', 'import sys; from tests.test_anki_occlusion import scheme; open(sys.argv[1], "wb").write(scheme(("Aorta", "Lewy przedsionek", "Prawy przedsionek", "Przegroda")))', file], { cwd: ROOT });
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5322), rules: [{ match: '<labels>', steps: [{ text: JSON.stringify({ kind: 'diagram', title: 'Budowa serca', labels: [1, 2, 3] }) }] }] });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5122), env: lm.env });
    const browser = await chromium.launch();
    try {
        const { defaultBrowserType, ...phone } = devices['iPhone 13'];
        await run(browser, app.url, file, 'desktop', { viewport: { width: 1280, height: 900 } });
        await run(browser, app.url, file, 'phone', phone);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
