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

async function quickFile(browser, url) {
    for (const [address, name, kept] of [['/recordings', 'wyklad.wma', '#lectureMarks'], ['/recipes', 'umowa.pdf', '#stepsSetup'], ['/repair', 'umowa.pdf', '#stepsSetup']]) {
        const page = await browser.newPage();
        await page.route('**/api/steps', async route => {
            await new Promise(done => { setTimeout(done, 1200); });
            await route.continue();
        });
        await page.goto(`${url}${address}`, { waitUntil: 'commit' });
        await page.waitForLoadState('domcontentloaded');
        await page.setInputFiles('#stepsInput', { name, mimeType: 'application/octet-stream', buffer: Buffer.alloc(3000, 7) });
        const taken = await page.waitForSelector(`${kept}:not(.hidden)`, { timeout: 5000 }).catch(() => null);
        check(taken && await page.isVisible(kept), `a file chosen before ${address} is ready is taken`);
        await page.close();
    }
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
    await page.route('**/api/youtube/info', route => route.fulfill(ok({ title: 'Film', platform: 'YouTube', formats: [], duration: 5 })));
    await page.route('**/api/youtube/cancel/*', route => {
        cancelled.push(route.request().url().split('/').pop());
        return route.fulfill(ok({}));
    });
    let release;
    const held = new Promise(resolve => { release = resolve; });
    await page.route('**/api/youtube/download', async route => {
        await held;
        return route.fulfill(ok({ job_id: 'new-job' }));
    });
    await page.route('**/api/youtube/status/*', route => route.fulfill(ok({ status: cancelled.length ? 'cancelled' : 'downloading', progress: 1 })));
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

async function playlist(browser, url) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const missing = [{ number: 2, title: 'Private film' }, { number: 7, title: 'A very long title of a lecture that was removed by its author '.repeat(3) }];
    await page.route('**/api/youtube/info', route => route.fulfill(ok({ title: 'Lectures', is_playlist: true, playlist_count: 9, platform: 'YouTube', entries: [] })));
    await page.route('**/api/youtube/download', route => route.fulfill(ok({ job_id: 'list' })));
    let found = { missing, wanted: 9 };
    await page.route('**/api/youtube/status/*', route => route.fulfill(ok({ status: 'completed', filename: 'Lectures.zip', ...found })));
    const run = async () => {
        await page.goto(`${url}/youtube?url=${encodeURIComponent('https://www.youtube.com/playlist?list=x')}`);
        await page.waitForSelector('#videoInfo:not(.hidden)');
        await page.click('#downloadBtn');
        await page.waitForSelector('#resultSection:not(.hidden)');
    };
    await run();
    const shown = await page.innerText('#missingFilms');
    check(shown.includes('2') && shown.includes('9') && shown.includes('2. Private film'), 'a playlist names the films that are missing');
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the list of missing films fits a phone');
    if (process.env.E2E_SHOTS) await page.screenshot({ path: path.join(process.env.E2E_SHOTS, 'playlist.png') });
    found = {};
    await run();
    check(await page.isHidden('#missingFilms'), 'a full playlist has no list of missing films');
    await page.close();
}

async function collections(browser, url) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await page.goto(`${url}/chat`);
    const make = title => page.evaluate(async name => {
        const post = (path, json) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(json) }).then(res => res.json());
        return (await post('/api/library', { title: name, file_ids: [] })).data.id;
    }, title);
    const first = await make('First');
    const second = await make('Second');
    const names = id => page.evaluate(async at => (await (await fetch(`/api/library/${at}`)).json()).data.files.map(file => file.filename), id);
    let release;
    const held = new Promise(resolve => { release = resolve; });
    let uploads = 0;
    await page.route('**/api/anki/sources', async route => {
        uploads += 1;
        if (uploads === 1) await held;
        return route.continue();
    });
    const open = async id => {
        await page.click(`[data-library="${id}"]`);
        await page.waitForSelector('#libraryOpen:not(.hidden)');
    };
    await page.reload();
    await open(first);
    await page.setInputFiles('#chatInput', ['one', 'two'].map(name => ({ name: `${name}.md`, mimeType: 'text/markdown', buffer: Buffer.from(`Text of the file ${name}.`) })));
    await page.waitForFunction(() => document.querySelector('.uploading'));
    await page.click('#libraryBack');
    await open(second);
    release();
    await page.waitForFunction(() => !document.querySelector('.uploading'));
    check((await names(first)).join() === 'one.md,two.md' && !(await names(second)).length, 'files land in the collection they were added to');
    check(await page.inputValue('#libraryTitle') === 'Second' && !await page.locator('#chatSources .anki-source').count(), 'the other collection stays open and unchanged');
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
        const results = await Promise.allSettled([changedFile, quickFile, editor, cards, downloads, playlist, collections].map(test => test(browser, app.url)));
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
