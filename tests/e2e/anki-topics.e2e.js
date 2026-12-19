const path = require('path');
const { chromium, devices } = require('playwright');
const { startApp, startFakeLm, check } = require('./helpers');

const SUBJECTS = ['Volcanoes', 'Volcanoes', 'Volcanoes', 'Glaciers', 'Glaciers', 'Rivers', 'Rivers', 'Rivers'];
const NOTES = SUBJECTS.map((name, index) => `${name} note ${index}. ${`${name} shape the surface of the planet over a long time. `.repeat(30)}`).join('\n');
const TOPICS = { topics: [{ start: 1, title: 'Volcanoes' }, { start: 4, title: 'Glaciers' }, { start: 6, title: 'Rivers' }] };

async function run(browser, url, name, options) {
    const page = await (await browser.newContext({ ...options, locale: 'pl-PL' })).newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => localStorage.setItem('lang', 'pl'));
    await page.goto(`${url}/anki`);
    await page.setInputFiles('#ankiInput', { name: 'notatki.txt', mimeType: 'text/plain', buffer: Buffer.from(NOTES) });
    await page.waitForSelector('[data-topics]');
    if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `topics-${name}-1.png`) });
    await page.click('[data-topics]');
    await page.waitForSelector('.anki-chapters[open] [data-chapter="2"]', { timeout: 20000 });
    check(await page.locator('[data-topics]').count() === 0, `${name}: the button is gone`);
    check((await page.locator('.anki-chapters [data-chapter]').count()) === 3, `${name}: three topics`);
    await page.uncheck('[data-chapter="0"]');
    check(/2.*3/.test(await page.textContent('.anki-chapters summary')), `${name}: two of three selected`);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: fits the screen`);
    if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `topics-${name}-2.png`) });
    await page.reload();
    await page.waitForSelector('.anki-chapters');
    check(!(await page.isChecked('[data-chapter="0"]')) && await page.isChecked('[data-chapter="1"]'), `${name}: the choice survives a reload`);
    check(!errors.length, `${name}: ${errors.join('; ') || 'no errors'}`);
}

(async () => {
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5312), rules: [{ match: 'outline', steps: [{ text: JSON.stringify(TOPICS) }] }] });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5112), env: lm.env });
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
