const { chromium } = require('playwright');
const { startApp, check, answerDialogs } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
const answer = data => ({ contentType: 'application/json', body: JSON.stringify({ success: true, data }) });

async function download(browser, url, options) {
    const page = await (await browser.newContext(options)).newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await answerDialogs(page);
    let ready = false, polls = 0;
    await page.route('**/api/ocr/status', route => route.fulfill(answer({ ready, size: 184816144, can_download: true })));
    await page.route('**/api/ocr/model', route => route.fulfill(answer({ job_id: 'models', status: 'processing' })));
    await page.route('**/api/anki/jobs/models', route => {
        ready = ++polls > 2;
        return route.fulfill(answer(ready ? { status: 'completed', progress: 100 } : { status: 'processing', progress: 40 }));
    });
    await page.goto(url);
    await page.setInputFiles('#fileInput', { name: 'scan.png', mimeType: 'image/png', buffer: PIXEL });
    await page.waitForSelector('#formatSelection .format-option', { state: 'attached' });
    const choose = format => page.evaluate(name => document.querySelector(`#formatSelection .format-option[data-format="${name}"]`).click(), format);
    await choose('ocr-docx');
    await page.waitForSelector('#ocrLayoutButton:visible');
    check((await page.textContent('#ocrLayoutButton')).includes('185 MB'), 'the size of the download is shown');
    check(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'the options fit the screen');
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/page-layout-${options.viewport.width}.png`, fullPage: true });
    await choose('ocr-pdf');
    await page.waitForSelector('#ocrLayout', { state: 'hidden' });
    await choose('ocr-xlsx');
    await page.waitForSelector('#ocrLayoutButton:visible');
    check(!await page.isVisible('#useLLM'), 'tables have no correction by AI');
    const before = await page.textContent('#ocrLayoutHint');
    await page.click('#ocrLayoutButton');
    await page.waitForFunction(() => document.querySelector('#ocrLayoutHint').textContent.includes('40%'));
    await page.waitForSelector('#ocrLayoutButton', { state: 'hidden' });
    check(await page.textContent('#ocrLayoutHint') !== before, 'the hint changes after the download');
    check(!errors.length, `no errors on the page ${errors}`);
    await page.close();
}

(async () => {
    const app = await startApp();
    const browser = await chromium.launch();
    for (const options of [{ viewport: { width: 1280, height: 900 } }, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }]) await download(browser, app.url, options);
    await browser.close();
    app.stop();
})().catch(error => {
    console.error(error);
    process.exit(1);
});
