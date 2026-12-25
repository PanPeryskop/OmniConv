const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = "import sys, pymupdf\ndoc = pymupdf.open()\nfor text in ('Wstep do wykladu', 'Entropia to miara nieporzadku w ukladzie', 'Znowu o entropii i cieple'):\n    doc.new_page().insert_text((60, 90), text)\ndoc.save(sys.argv[1])";

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'find-'));
    const pdf = path.join(folder, 'wyklad.pdf');
    execFileSync(PYTHON, ['-c', MAKE, pdf]);
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5087) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png` }) : null);
        const search = async question => {
            await page.keyboard.press('Control+k');
            await page.waitForSelector('.find-dialog[open]');
            const answer = page.waitForResponse(response => response.url().includes(`/api/find?q=${encodeURIComponent(question)}`));
            await page.fill('.find-head input', question);
            await answer;
            await page.waitForTimeout(100);
        };

        await page.goto(app.url);
        const uploaded = await page.request.post(`${app.url}/api/anki/sources`, { multipart: { file: { name: 'wyklad.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(pdf) } } });
        const file = (await uploaded.json()).data.file_id;
        await page.request.post(`${app.url}/api/library`, { data: { title: 'Fizyka', file_ids: [file] } });
        const cards = Array.from({ length: 30 }, (_, index) => ({ id: `k${index}`, type: 'basic', front: index === 27 ? 'Czym jest entropia?' : `Pytanie ${index}`, back: 'Odpowiedź', key: false }));
        await page.request.put(`${app.url}/api/anki/decks/deck-fizyka`, { data: { title: 'Kolos z fizyki', state: { cards, sources: [], view: 'review' } } });

        await page.keyboard.press('Control+k');
        await page.waitForSelector('.find-dialog[open]');
        check(await page.locator('.find-option').count() === 19, 'an empty search shows where to go');
        await shot('find-empty');
        await page.keyboard.press('Escape');
        check(await page.locator('.find-dialog[open]').count() === 0, 'Escape closes the search');

        await search('entropia');
        await shot('find-results');
        const list = await page.innerText('.find-list');
        check(/str\. 2/.test(list) && /str\. 3/.test(list), 'both pages are found');
        check(/fiszki: 1/.test(list), 'the card is found');
        check(await page.locator('.find-place mark').count() >= 3, 'the words are marked');
        await page.click('.find-place:has-text("str. 3")');
        await page.waitForSelector('.anki-dialog[open] .anki-page img');
        check(/page\/3/.test(await page.getAttribute('.anki-page img', 'src')), 'the page of the document opens');
        await shot('find-opened');
        await page.click('.anki-dialog [data-close]');

        await search('entropia');
        await page.click('.find-place:has-text("Czym jest")');
        await page.waitForSelector('.anki-card.is-open[data-id="k27"]');
        check(true, 'the card opens in its deck');

        await search('ustaw');
        await page.keyboard.press('Enter');
        await page.waitForURL('**/settings');
        check(true, 'Enter opens a page');

        await page.keyboard.press('Control+k');
        await page.waitForSelector('.find-dialog[open] .find-option');
        await page.keyboard.type('przepisy');
        await page.keyboard.press('Enter');
        await page.waitForURL('**/recipes');
        check(true, 'Enter pressed at once waits for the right results');

        await page.setViewportSize({ width: 390, height: 780 });
        await page.click('#hamburgerBtn');
        await page.click('#findOpen');
        await page.fill('.find-head input', 'entropia');
        await page.waitForSelector('.find-place');
        await page.waitForTimeout(200);
        check(await page.evaluate(() => document.querySelector('.find-dialog').scrollWidth <= innerWidth), 'the search fits a phone');
        await shot('find-phone');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        fs.rmSync(folder, { recursive: true, force: true });
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
