const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5471);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6471);
const MAKE = `
import sys, pymupdf
folder = sys.argv[1]
def make(name, pages):
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page()
        for row, line in enumerate(lines):
            page.insert_text((60, 90 + row * 24), line, fontsize=12)
    doc.save(f'{folder}/{name}')
make('faktura.pdf', [['Sprzedawca: Biuro Nowak', 'Data wystawienia: 5.03.2026', 'Do zaplaty: 805,04 zl', 'Rabat: brak']])
make('zeszyt.pdf', [[f'Notatka {n}'] for n in range(1, 6)])
`;
const cell = (value, kind, unit, quote) => ({ value, kind, unit, quote, passage: 1 });
const ROWS = JSON.stringify({ rows: [{ c1: cell('2026-03-05', 'date', '', 'Data wystawienia: 5.03.2026'), c2: cell('805.04', 'number', 'PLN', 'Do zaplaty: 805,04 zl'), c3: cell('Zmyslona Firma', 'text', '', 'Sprzedawca: Biuro Nowak'), c4: cell('12', 'number', '', 'Rabat: brak') }] });

function slowReader() {
    const state = { asked: 0, delay: 0 };
    const server = http.createServer((request, response) => {
        const send = data => { response.setHeader('Content-Type', 'application/json'); response.end(JSON.stringify(data)); };
        if (request.method === 'GET') return send({ models: ['google/gemma-4-26b-a4b-qat', 'qwen/qwen3-vl-8b'].map(key => ({ key, capabilities: { vision: true }, loaded_instances: [{ id: key }] })) });
        request.resume();
        request.on('end', () => {
            if (!request.url.endsWith('/chat')) return send({});
            state.asked += 1;
            setTimeout(() => send({ output: [{ type: 'message', content: `Notatka ${state.asked}` }] }), state.asked === 4 ? state.delay : 0);
        });
    });
    return new Promise(resolve => server.listen(LM_PORT, '127.0.0.1', () => resolve({ state, stop: () => { server.closeAllConnections(); server.close(); } })));
}

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'review-'));
    const env = { E2E_FOLDER: path.join(folder, 'home'), E2E_REVIEW: '1' };
    execFileSync(PYTHON, ['-c', MAKE, folder]);
    let lm = await startFakeLm({ rules: [{ match: '<columns>', steps: [{ text: ROWS }] }], port: LM_PORT });
    const lmEnv = lm.env;
    let app = await startApp({ port: PORT, env: { ...env, ...lmEnv } });
    const browser = await chromium.launch();
    const restart = async () => {
        const gone = new Promise(resolve => app.child.once('exit', resolve));
        app.child.kill('SIGKILL');
        await gone;
        app = await startApp({ port: PORT, env: { ...env, ...lmEnv } });
    };
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = async name => {
            if (!SHOTS) return;
            for (const theme of ['light', 'dark']) {
                await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                await page.waitForTimeout(350);
                await page.screenshot({ path: `${SHOTS}/${name}-${theme}.png` });
            }
        };
        const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
        const summary = () => page.innerText('#reviewSummary');
        const label = () => page.innerText('.review-item.is-current:not(.is-leaving) .review-label');

        await page.goto(`${app.url}/table`);
        await page.setInputFiles('#stepsInput', path.join(folder, 'faktura.pdf'));
        await page.fill('#tableColumns', 'data, kwota, sprzedawca, rabat');
        await page.click('#stepsStart:not([disabled])');
        await page.waitForSelector('#tableResult:not(.hidden)');
        await shot('table');
        await restart();
        await page.goto(`${app.url}/jobs`);
        await page.waitForSelector('.job-resume');
        check(/2 miejsca do sprawdzenia/.test(await page.innerText('.jobs-list')), 'the table waits in Jobs after a sudden end');
        await shot('jobs-review');
        await page.click('.job-row:has-text("faktura.pdf") .job-resume');
        await page.waitForSelector('.review-sheet i');
        check(await page.locator('.review-item').count() === 2 && /Zostały 2 miejsca/.test(await summary()), 'only unsure places are shown at first');
        check(await label() === 'sprzedawca', 'the first unsure place is open');
        await shot('review');
        await page.keyboard.press('ArrowDown');
        check(await label() === 'rabat', 'arrows move through the list');
        await page.keyboard.press('ArrowUp');
        await page.click('[data-action="edit"]');
        await page.fill('.review-input', 'Biuro Nowak');
        await page.keyboard.press('Enter');
        check(await label() === 'rabat' && /Zostało 1 miejsce/.test(await summary()), 'a correction opens the next place');
        await page.click('[data-action="reject"]');
        check(/Wszystko sprawdzone/.test(await summary()), 'everything is decided');
        await page.click('#reviewUndo');
        check(/Zostało 1 miejsce/.test(await summary()), 'the last decision is undone');
        await page.click('#reviewSure');
        await page.waitForSelector('#reviewSure.hidden', { state: 'attached' });
        check(/Zostało 1 miejsce/.test(await summary()), 'approving certain places leaves the unsure one');
        await restart();
        await page.reload();
        await page.waitForSelector('.review-sheet i');
        check(/Zostało 1 miejsce/.test(await summary()) && await page.locator('.review-item').count() === 1, 'decisions are there after a restart');
        await page.focus('.review-item.is-current:not(.is-leaving) .review-card');
        await page.keyboard.press('Enter');
        check(/Wszystko sprawdzone/.test(await summary()), 'Enter approves');
        await page.click('[data-filter="all"]');
        check(await page.locator('.review-item').count() === 4 && await page.locator('.review-item.is-edited').count() === 1, 'all places can be shown');
        const [download] = await Promise.all([page.waitForEvent('download'), page.click('#reviewApply')]);
        await download.saveAs(path.join(folder, 'made.xlsx'));
        const row = execFileSync(PYTHON, ['-c', 'import sys, openpyxl; print([str(cell.value) for cell in openpyxl.load_workbook(sys.argv[1]).worksheets[0][2]])', path.join(folder, 'made.xlsx')]).toString();
        check(/805\.04/.test(row) && /Biuro Nowak/.test(row), 'the corrected table is saved as Excel');

        await page.goto(`${app.url}/jobs`);
        await page.click('.job-row:has-text("umowa") .job-resume');
        await page.waitForSelector('.review-sheet i');
        await page.waitForSelector('.review-choice');
        await page.waitForTimeout(400);
        await shot('choices');
        await page.keyboard.press('2');
        check(await page.getAttribute('.review-choice[data-index="1"]', 'aria-checked') === 'true', 'a number key chooses an answer');
        await page.keyboard.press('Enter');
        check(await label() === 'Kaucja', 'the chosen answer is approved');
        await page.keyboard.press('Enter');
        check(await label() === 'Kaucja' && await page.locator('.review-item.is-current:not(.is-leaving).is-open').count() === 1, 'a place without a value waits for a choice');
        await page.keyboard.press('1');
        await page.keyboard.press('Enter');
        check(/onerror/.test(await label()), 'text from the file is shown as text');
        await shot('foreign-text');
        check(await page.locator('#review img[src="x"]').count() === 0 && !await page.evaluate(() => window.hacked), 'text from the file does not become a part of the page');
        await page.click('[data-filter="all"]');
        await page.click('.review-item[data-id="term"] .review-row');
        await page.click('.review-item[data-id="term"] [data-action="reject"]');
        check(await page.locator('.review-item[data-id="term-note"].is-blocked').count() === 1, 'a dependent place is switched off too');
        await page.click('.review-item[data-id="term-note"] .review-row');
        check(/zależy/.test(await page.innerText('.review-item[data-id="term-note"]')) && await page.locator('[data-action="accept"]').count() === 0, 'the reason is explained');
        await shot('blocked');
        await page.keyboard.press('Control+z');
        await page.waitForFunction(() => !document.querySelector('.is-blocked'));
        check(true, 'Ctrl+Z brings both back');
        await page.click('.review-item[data-id="account"] .review-row');
        await page.waitForFunction(() => /2 \/ 2/.test(document.getElementById('reviewPageNumber').textContent));
        await page.click('[data-zoom="1"]');
        await page.waitForTimeout(400);
        check(await page.evaluate(() => { const box = document.querySelector('.review-sheet i').getBoundingClientRect(), frame = document.getElementById('reviewPages').getBoundingClientRect(); return box.left >= frame.left && box.right <= frame.right && box.top >= frame.top && box.bottom <= frame.bottom; }), 'the place stays in view after zooming');

        await page.setViewportSize({ width: 390, height: 844 });
        await page.reload();
        await page.waitForSelector('.review-card');
        check(await page.locator('.review-card:visible').count() === 1 && await page.locator('.review-row:visible').count() === 0, 'a phone shows one card at a time');
        await page.waitForSelector('.review-snippet');
        await page.waitForTimeout(400);
        await shot('phone-card');
        check(await fits(), 'the card fits on a phone');
        const small = await page.evaluate(() => [...document.querySelectorAll('#review button, #review a')].filter(node => node.offsetParent && (node.getBoundingClientRect().height < 43.99 || node.getBoundingClientRect().width < 43.99)).map(node => node.outerHTML.slice(0, 80)));
        check(!small.length, `buttons are at least 44 points (${small.join(' ')})`);
        await page.click('[data-show="list"]');
        await page.click('[data-filter="all"]');
        await shot('phone-list');
        check(await page.locator('.review-row:visible').count() > 1 && await fits(), 'the list is shown on request');
        await page.click('.review-item[data-id="term"] .review-row');
        check(await page.getAttribute('#review', 'data-shown') === 'card' && await label() === 'Termin zapłaty', 'a place from the list opens as a card');
        await page.waitForTimeout(400);
        await shot('phone-card-quote');
        await page.click('[data-show="page"]');
        await page.waitForSelector('.review-sheet i:visible');
        await page.waitForTimeout(400);
        await shot('phone-page');
        check(await fits(), 'the page fits on a phone');
        await page.setViewportSize({ width: 1280, height: 900 });
        await page.goto(`${app.url}/review/nothing`);
        await page.waitForSelector('#reviewProblem:not(.hidden)');
        check(/już nie ma/.test(await page.innerText('#reviewProblem')), 'a missing list says so');

        lm.stop();
        await new Promise(resolve => setTimeout(resolve, 500));
        const reader = await slowReader();
        lm = { stop: reader.stop };
        reader.state.delay = 60000;
        await page.goto(`${app.url}/scan`);
        await page.click('[data-tool="handwriting"]');
        await page.setInputFiles('#stepsInput', path.join(folder, 'zeszyt.pdf'));
        await page.click('#stepsStart:not([disabled])');
        for (let turn = 0; turn < 200 && reader.state.asked < 4; turn += 1) await page.waitForTimeout(100);
        check(reader.state.asked === 4, 'three pages are read and the fourth has begun');
        await restart();
        await page.goto(`${app.url}/jobs`);
        await page.waitForSelector('.is-interrupted');
        check(/Przerwane, 3 z 5/.test(await page.innerText('.is-interrupted')), 'the interrupted job says how much is done');
        await shot('jobs-interrupted');
        await page.setViewportSize({ width: 390, height: 844 });
        await shot('phone-jobs-interrupted');
        check(await fits(), 'the interrupted job fits on a phone');
        await page.waitForTimeout(1000);
        check(reader.state.asked === 4, 'nothing starts by itself');
        reader.state.delay = 0;
        await page.click('.is-interrupted [data-action="resume"]');
        await page.waitForSelector('.job-row.is-completed:has-text("zeszyt.pdf")', { timeout: 60000 });
        check(reader.state.asked === 6, 'only the missing pages are read');

        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
        fs.rmSync(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
