const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5621);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6621);
const ROOT = path.join(__dirname, '..', '..');
const MAKE = `
import os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from tests import pile_files as files
folder = Path(sys.argv[1])
(folder / 'sterta.pdf').write_bytes(files.text_pdf(files.pile()))
(folder / 'duza.pdf').write_bytes(files.text_pdf(files.pile() * 5))
good = files.lease() + files.statement() + [files.Sheet('', blank='white')]
(folder / 'dwustronna.pdf').write_bytes(files.text_pdf(good[::2] + good[1::2][::-1]))
`;
const COUNT = `
import io, sys, zipfile
import pymupdf
with zipfile.ZipFile(sys.argv[1]) as archive:
    print(' '.join(str(pymupdf.open(stream=archive.read(name)).page_count) for name in archive.namelist()))
`;
const RULES = [
    { match: '<start_of_next_page>\\s*Plan piwnicy', steps: [{ text: JSON.stringify({ quote: 'Plan piwnicy', new_document: true }) }] },
    { match: '<start_of_next_page>', steps: [{ text: JSON.stringify({ quote: 'zzz zzz', new_document: false }) }] },
    { match: '<document>.*Faktura VAT nr FV/101/2026', steps: [{ text: JSON.stringify({ name: 'Faktura FV/101/2026 Drukarnia Zmyślona', date: '2026-01-12', date_quote: 'Data wystawienia: 12.01.2026', amount: '', amount_quote: '' }) }] },
    { match: '<document>', steps: [{ text: JSON.stringify({ name: 'Zupełnie inna nazwa', date: '', date_quote: '', amount: '', amount_quote: '' }) }] }
];

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'pile-'));
    execFileSync(PYTHON, ['-W', 'ignore', '-c', MAKE, folder], { cwd: ROOT });
    const lm = await startFakeLm({ rules: RULES, port: LM_PORT });
    const app = await startApp({ port: PORT, env: { E2E_FOLDER: path.join(folder, 'home'), OCR_DEVICE: 'cpu', ...lm.env } });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = async name => {
            for (const width of [1280, 390]) {
                await page.setViewportSize({ width, height: width > 500 ? 900 : 844 });
                await page.waitForTimeout(400);
                check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} fits in ${width} px`);
                if (!SHOTS) continue;
                for (const theme of ['light', 'dark']) {
                    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                    await page.waitForTimeout(250);
                    await page.screenshot({ path: path.join(SHOTS, `pile-${name}-${width}-${theme}.png`) });
                }
            }
            await page.setViewportSize({ width: 1280, height: 900 });
        };
        const groups = () => page.$$eval('.pile-group', list => list.map(group => [...group.querySelectorAll('.pile-page')].map(tile => Number(tile.dataset.page) + 1)));
        const names = () => page.$$eval('.pile-group .pile-name', list => list.map(input => input.value));
        const sums = () => page.textContent('#pileSums');
        const send = async name => {
            await page.goto(`${app.url}/pile`);
            await page.setInputFiles('#stepsInput', path.join(folder, name));
            await page.click('#stepsStart:not([disabled])');
            await page.waitForURL(/\/pile\/\w+/, { timeout: 120000 });
            await page.waitForSelector('.pile-group');
        };
        const saved = () => page.waitForResponse(response => response.request().method() === 'PUT' && response.ok());

        await page.goto(`${app.url}/pile`);
        await shot('start');
        await send('sterta.pdf');
        const first = await groups();
        check(first.length === 14 && first.flat().length === 47, `the pile is cut into documents (${first.map(group => group.length)})`);
        check(await sums() === 'Dokumenty: 14 · strony: 47 · w koszu: 13', await sums());
        check((await names())[0] === '2026-01-12 Faktura FV-101-2026 Drukarnia Zmyślona', 'a name from the model is used when its words are in the document');
        check((await names())[2] === '2026-02-03 Umowa najmu lokalu nr 14-2026', 'a made-up name is replaced with the heading');
        check(/strona 1 z 5/.test(await page.textContent('.pile-group:nth-child(3) .pile-why')), 'every cut says why');
        check(/model zobaczył/.test(await page.textContent('.pile-group:nth-child(13) .pile-why')), 'a cut decided by the model says so');
        check(await page.locator('.pile-group.is-unsure').count() === 1, 'an unsure cut is marked');
        await page.waitForFunction(() => document.querySelector('.pile-sheet img').naturalWidth > 0);
        const loaded = await page.$$eval('.pile-sheet img', images => images.filter(image => image.naturalWidth).length);
        check(loaded < 60, `pictures load while scrolling (${loaded} of 60)`);
        await page.click('#pileNext');
        await page.waitForTimeout(500);
        await shot('unsure');
        check(await page.evaluate(() => document.activeElement.closest('.pile-group')?.classList.contains('is-unsure')), 'the next unsure place is found');

        await Promise.all([saved(), page.click('.pile-group:nth-child(3) [data-gap]')]);
        check((await groups()).length === 15, 'a click between pages splits a document');
        check(await page.evaluate(() => document.activeElement.matches('.pile-group:nth-child(4) .pile-name')), 'the focus goes to the new document');
        await page.focus('.pile-group:nth-child(4) .pile-icon.is-wide');
        await page.keyboard.press('Enter');
        check(JSON.stringify(await groups()) === JSON.stringify(first), 'the keyboard joins them again');
        await page.focus('.pile-group:nth-child(4) .pile-icon');
        await page.keyboard.press('Enter');
        check((await groups())[2].length === 4 && (await groups())[3].length === 3, 'a border moves by one page');
        await page.keyboard.press('Control+z');
        check(JSON.stringify(await groups()) === JSON.stringify(first), 'undo brings it back');

        await page.fill('.pile-group:nth-child(2) .pile-name', 'Druk: ulotki/2026');
        await Promise.all([saved(), page.keyboard.press('Enter')]);
        await page.reload();
        await page.waitForSelector('.pile-group');
        check((await names())[1] === 'Druk- ulotki-2026' || (await names())[1] === 'Druk ulotki-2026', `a new name stays after a reload (${(await names())[1]})`);
        await page.click('.pile-group:nth-child(3) .pile-page');
        await page.waitForFunction(() => document.querySelector('#pileViewImage').naturalWidth > 0);
        await shot('view');
        await page.click('[data-view="next"]');
        check(await page.textContent('#pileViewName') === 'Strona 5', 'the large view goes to the next page of the document');
        await page.click('[data-view="turn"]');
        check(/rotate/.test(await page.getAttribute('#pileViewImage', 'style')), 'a page can be turned');
        await page.click('[data-view="trash"]');
        check(await page.textContent('#pileViewTrash') === 'Przywróć', 'a page in the trash can be brought back');
        await page.click('[data-view="trash"]');
        await page.click('[data-view="trash"]');
        await page.keyboard.press('Escape');
        check(await sums() === 'Dokumenty: 14 · strony: 46 · w koszu: 14', await sums());
        await page.click('#pileTrashPages .pile-thrown:nth-child(2) .btn');
        check((await groups())[2].join() === '3,5,6,8,9', 'it returns to its place');
        await page.locator('#pileTrash').scrollIntoViewIfNeeded();
        await shot('trash');

        const inside = await page.$$eval('.pile-page img', images => images.filter(image => image.naturalWidth).every(image => {
            const [sheet, shown] = [image.parentElement, image].map(element => element.getBoundingClientRect());
            return shown.left > sheet.left - 1 && shown.right < sheet.right + 1 && shown.top > sheet.top - 1 && shown.bottom < sheet.bottom + 1;
        }));
        check(inside, 'turned pages fit their places');
        await page.click('#pileSave');
        await page.waitForSelector('#pileReady:not(.hidden)', { timeout: 120000 });
        check(await page.textContent('#pileReadySum') === '47 stron w plikach + 13 w koszu = 60 w stercie', 'the pages add up');
        const [download] = await Promise.all([page.waitForEvent('download'), page.click('#pileDownload')]);
        const target = path.join(folder, 'wynik.zip');
        await download.saveAs(target);
        const counts = execFileSync(PYTHON, ['-W', 'ignore', '-c', COUNT, target]).toString().trim();
        check(counts === first.map(group => group.length).join(' '), `every document has its pages (${counts})`);
        await page.locator('#pileReady').scrollIntoViewIfNeeded();
        await shot('ready');

        await page.goto(`${app.url}/jobs`);
        await page.waitForSelector('a[href^="/review/"]');
        check(/Sterta skanów/.test(await page.textContent('main')), 'the jobs list knows the pile');
        await page.click('a[href^="/review/"]');
        await page.waitForURL(/\/pile\/\w+/);
        check(true, 'the pile opens again from the jobs list');

        const next = many => page.evaluate(value => OmniActions.after({ output_name: 'skan.pdf', dst: 'scan', many_pages: value, open_in: ['convert'] }).map(action => action.id), many);
        check((await next(true))[0] === 'pile' && !(await next(false)).includes('pile'), 'splitting is offered after a scan with many pages');

        await send('dwustronna.pdf');
        check(await page.isVisible('#pileOffer'), 'a wrong order is only a suggestion');
        await shot('offer');
        await page.click('#pileOfferUse');
        check((await groups()).map(group => group.length).join() === '5,8', 'the suggestion puts the backs in their places');
        check(await page.isHidden('#pileOffer'), 'and goes away');

        await send('duza.pdf');
        const times = await page.evaluate(async () => {
            const long = [];
            new PerformanceObserver(list => long.push(...list.getEntries().map(entry => entry.duration))).observe({ type: 'longtask' });
            const measure = async work => {
                const start = performance.now();
                work();
                document.body.getBoundingClientRect();
                await new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve)));
                return Math.round(performance.now() - start);
            };
            const split = await measure(() => document.querySelector('.pile-group:nth-child(40) [data-gap], [data-gap]').click());
            const undo = await measure(() => document.querySelector('#pileUndo').click());
            for (let top = 0; top < document.body.scrollHeight; top += 600) {
                scrollTo(0, top);
                await new Promise(resolve => setTimeout(resolve, 30));
            }
            return { split, undo, long: Math.round(Math.max(0, ...long)), tiles: document.querySelectorAll('.pile-page').length };
        });
        check(times.tiles === 300 && times.split < 400 && times.undo < 400, `300 pages work smoothly (${JSON.stringify(times)})`);
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
        fs.rmSync(folder, { recursive: true, force: true, maxRetries: 5 });
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
