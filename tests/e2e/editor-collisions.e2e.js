const { chromium } = require('playwright');
const { startApp, openEditor, answerDialogs, check } = require('./helpers');

const LONG = 'Bardzo długi tekst, który potrzebuje znacznie więcej miejsca. '.repeat(20);
const notice = page => page.$eval('#peNotice', el => (el.classList.contains('hidden') ? '' : el.querySelector('span').textContent));

async function append(page, text) {
    await page.waitForSelector('.pe-page[data-page="0"]:not(.loading):not(.stale) .pe-block');
    await page.click('.pe-page[data-page="0"] .pe-block[data-b="1"]');
    await page.waitForSelector('.pe-text-box');
    await page.keyboard.press('Control+End');
    await page.keyboard.insertText(text);
    await page.click('.pe-page[data-page="0"]', { position: { x: 5, y: 5 } });
    await page.waitForFunction(() => !document.querySelector('.pe-text-box'));
    await page.waitForSelector('.pe-page[data-page="0"]:not(.loading):not(.stale) .pe-block');
}

(async () => {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5192) });
    const browser = await chromium.launch();
    try {
        for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
            const page = await browser.newPage({ viewport, locale: 'pl-PL' });
            await answerDialogs(page);
            const errors = await openEditor(page, app.url);
            await append(page, ' Jeszcze jedno zdanie.');
            check(await notice(page) === '', `${viewport.width}: text that has room raises no warning`);
            await page.click('#peUndo');
            await append(page, LONG);
            await page.waitForFunction(() => !document.querySelector('#peNotice').classList.contains('hidden'));
            check(await notice(page) === 'Tekst nachodzi na inny tekst.', `${viewport.width}: the warning names the text below`);
            await page.click('#peNotice [data-notice="0"]');
            await page.waitForSelector('.pe-page[data-page="0"]:not(.loading):not(.stale) .pe-block');
            check(await notice(page) === '', `${viewport.width}: smaller letters solve it`);
            check(errors.length === 0, `no page errors (${errors.join('; ')})`);
            await page.close();
        }
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
