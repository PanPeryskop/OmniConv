const path = require('path');
const { chromium } = require('playwright');
const { startApp, openEditor, check } = require('./helpers');

const ok = data => ({ json: { success: true, data } });
const FIXTURE = path.join(__dirname, '..', 'fixtures', 'pe_test.pdf');

async function changedFile(browser, url) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const cancelled = [];
    await page.route('**/api/cancel/*', route => {
        cancelled.push(route.request().url().split('/').pop());
        return route.fulfill(ok({}));
    });
    let jobs = 0;
    let finished = false;
    await page.route('**/api/pdf/process', route => route.fulfill(ok({ job_id: `old-${++jobs}` })));
    await page.route('**/api/status/*', route => route.fulfill(ok(finished
        ? { status: 'completed', progress: 100, filename: 'old.pdf', job_id: 'old-1', result_file_id: 'old-result' }
        : { status: 'processing', progress: 10 })));
    await page.goto(`${url}/pdf`);
    await page.setInputFiles('#pdfInput', FIXTURE);
    await page.click('.more-tools > summary');
    await page.click('.tool-card[data-tool="metadata"]');
    await page.click('#toolRun');
    await page.waitForSelector('#pdfProgress:not(.hidden)');
    await page.waitForTimeout(700);
    await page.click('#pdfChange');
    await page.setInputFiles('#pdfInput', FIXTURE);
    await page.waitForSelector('.tool-card[data-tool="metadata"]');
    finished = true;
    await page.waitForTimeout(2500);
    check(cancelled.includes('old-1'), 'changing the file cancels the running job');
    check(await page.isHidden('#pdfResult') && await page.isVisible('.tool-card[data-tool="metadata"]'), 'the old result does not land in the new file');
    await page.close();
}

async function editor(browser, url) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = await openEditor(page, url);
    const blocks = page.locator('.pe-page').first().locator('.pe-block');
    const type = async (index, text) => {
        await blocks.nth(index).click();
        await page.waitForSelector('.pe-text-wrap [contenteditable="true"]');
        await page.keyboard.press('End');
        await page.keyboard.type(text);
    };
    const count = () => page.evaluate(() => PdfEditor.bridge.ops().length);
    await page.evaluate(() => PdfEditor.bridge.apply([{ type: 'whiteout', page: 0, rect: [60, 700, 120, 720] }], { label: 'x' }));
    await type(0, ' extra');
    await page.click('#peUndo');
    check(await count() === 1, 'undo takes back only the typed text');
    await page.click('#peRedo');
    check(await count() === 2, 'redo brings the typed text back');
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/pdf/edit/ai', async route => {
        await held;
        return route.fulfill(ok({ text: 'answer for the first block' }));
    });
    await page.route('**/api/pdf/edit/ai/status', route => route.fulfill(ok({ status: 'ok' })));
    await type(0, '');
    await page.click('[data-act="ai"]');
    await page.click('[data-ai="shorter"]:not([disabled])');
    await type(2, '');
    await page.click('[data-act="ai"]');
    release();
    await page.waitForTimeout(800);
    check(await page.locator('[data-ai="result"]').count() === 0, 'the answer for one text is not offered for another');
    await page.keyboard.press('Escape');
    check(errors.length === 0, `no page errors (${errors.join('; ')})`);
    await page.close();
}

async function cards(browser, url) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    let polls = 0;
    await page.route('**/api/anki/jobs/*', route => {
        polls += 1;
        if (polls < 4) return route.abort();
        return route.continue();
    });
    await page.goto(`${url}/anki`);
    await page.setInputFiles('#ankiInput', { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('Volcanoes are mountains. '.repeat(80)) });
    const source = await page.waitForSelector('#ankiSources [data-source], #ankiSources li, .anki-source', { timeout: 10000 });
    check(!!source, 'the source is ready');
    await page.evaluate(() => { document.querySelector('#ankiGenerate').disabled = false; });
    await page.route('**/api/anki/generate', route => route.fulfill(ok({ job_id: 'missing' })));
    await page.click('#ankiGenerate');
    await page.waitForFunction(() => !document.querySelector('#ankiProgress').classList.contains('hidden'));
    for (let i = 0; i < 100 && polls < 3; i++) await page.waitForTimeout(100);
    check(polls >= 3 && await page.isVisible('#ankiProgress'), 'a lost connection does not stop following the job');
    await page.close();
}

async function downloads(browser, url) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const cancelled = [];
    await page.route('**/api/youtube/info', route => route.fulfill({ json: { success: true, title: 'Film', platform: 'YouTube', formats: [], duration: 5 } }));
    await page.route('**/api/youtube/cancel/*', route => {
        cancelled.push(route.request().url().split('/').pop());
        return route.fulfill({ json: { success: true } });
    });
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/youtube/download', async route => {
        await held;
        return route.fulfill({ json: { success: true, job_id: 'new-job' } });
    });
    await page.route('**/api/youtube/status/*', route => route.fulfill({ json: { success: true, status: cancelled.length ? 'cancelled' : 'downloading', progress: 1 } }));
    await page.goto(`${url}/youtube?url=${encodeURIComponent('https://www.youtube.com/watch?v=x')}`);
    await page.waitForSelector('#videoInfo:not(.hidden)');
    await page.locator('#videoInfo button.btn-primary').first().click();
    await page.waitForSelector('#statusArea:not(.hidden)');
    await page.click('#cancelDownload');
    release();
    await page.waitForSelector('#videoInfo:not(.hidden)', { timeout: 10000 });
    check(cancelled.join() === 'new-job', 'cancelling before the job has a number still works');
    await page.close();
}

(async () => {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5115) });
    const browser = await chromium.launch();
    try {
        browser.newPage = (original => async options => {
            const page = await original.call(browser, options);
            page.setDefaultTimeout(12000);
            return page;
        })(browser.newPage);
        const results = await Promise.allSettled([changedFile, editor, cards, downloads].map(test => test(browser, app.url)));
        const errors = results.filter(result => result.status === 'rejected').map(result => result.reason);
        errors.forEach(error => console.error(error));
        check(!errors.length, 'nothing goes wrong');
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(error => {
    console.error(error);
    process.exit(1);
});
