const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = `
import sys, pymupdf
folder = sys.argv[1]
lines = [f'Paragraf {n}. Strony ustalaja warunki numer {n * 7} oraz zasady wspolpracy w tym zakresie.' for n in range(1, 80)]
def make(name, lines, per=28):
    doc = pymupdf.open()
    for start in range(0, len(lines), per):
        page = doc.new_page()
        for row, line in enumerate(lines[start:start + per]):
            page.insert_text((60, 90 + row * 24), line, fontsize=11)
    doc.save(f'{folder}/{name}')
make('umowa-1.pdf', lines)
new = list(lines)
new[3] = new[3].replace('zasady', 'terminy')
new.insert(12, 'Termin platnosci wynosi 14 dni od podpisania umowy.')
del new[60]
make('umowa-2.pdf', new)
make('faktura.pdf', ['Sprzedawca: Biuro Nowak', 'Data wystawienia: 5.03.2026', 'Do zaplaty: 805,04 zl', 'Kontakt: Jan Kowalski, PESEL 44051401359, tel. 601 202 303', 'Adres: ul. Lipowa 3/7, 30-059 Krakow'])
make('regulamin.pdf', [f'Paragraf {n} regulaminu opisuje zwykle zasady wspolpracy stron.' for n in range(1, 2001)], 30)
`;
const cell = (value, kind, unit, quote) => ({ value, kind, unit, quote, passage: 1 });
const ROWS = JSON.stringify({ rows: [{ c1: cell('2026-03-05', 'date', '', 'Data wystawienia: 5.03.2026'), c2: cell('805.04', 'number', 'PLN', 'Do zaplaty: 805,04 zl'), c3: cell('Zmyslona Firma', 'text', '', 'Sprzedawca: Biuro Nowak') }] });
const LONG = JSON.stringify({ rows: [{ c1: cell('zwykle zasady', 'text', '', 'opisuje zwykle zasady wspolpracy stron'), c2: cell('', 'text', '', ''), c3: cell('', 'text', '', '') }] });
const NAMES = JSON.stringify({ items: [{ text: 'Jan Kowalski', kind: 'person' }] });

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'documents-'));
    execFileSync(PYTHON, ['-c', MAKE, folder]);
    const file = name => path.join(folder, name);
    const lm = await startFakeLm({ rules: [{ match: '<columns>.*regulaminu', steps: [{ text: LONG }] }, { match: '<columns>', steps: [{ text: ROWS }] }, { match: '<text>', steps: [{ text: NAMES }] }], port: Number(process.env.FAKE_LM_PORT || 1285) });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5085), env: lm.env });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png` }) : null);

        await page.goto(`${app.url}/compare`);
        await shot('compare-start');
        await page.setInputFiles('#compareInput', file('umowa-1.pdf'));
        await page.waitForFunction(() => /drugą/.test(document.getElementById('compareHeading')?.textContent));
        await page.setInputFiles('#compareInput', file('umowa-2.pdf'));
        await page.waitForSelector('#compareResult:not(.hidden)');
        check(/3 zmiany/.test(await page.innerText('#compareSummary')), 'the changes are counted');
        check(await page.locator('#compareList li').count() === 3, 'the changes are listed');
        await page.click('#compareNext');
        await page.click('#compareNext');
        check(await page.locator('#compareRight i.is-current').count() > 0, 'a change is shown on the page');
        await page.waitForTimeout(700);
        await shot('compare');
        await page.hover('#compareRight');
        await page.mouse.wheel(0, 1500);
        await page.waitForTimeout(500);
        check(Math.abs(await page.evaluate(() => document.getElementById('compareLeft').scrollTop - document.getElementById('compareRight').scrollTop)) < 80, 'both sides move together');
        await page.reload();
        await page.waitForSelector('#compareResult:not(.hidden)');
        check(true, 'the comparison is still there after a reload');
        await page.setViewportSize({ width: 390, height: 800 });
        await page.waitForTimeout(300);
        await shot('compare-phone');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the comparison fits on a phone');
        await page.setViewportSize({ width: 1280, height: 900 });

        await page.goto(`${app.url}/table`);
        await page.setInputFiles('#stepsInput', file('faktura.pdf'));
        await page.waitForSelector('#tableColumns:visible');
        check(await page.isDisabled('#stepsStart'), 'a table needs columns');
        await page.fill('#tableColumns', 'data, kwota, sprzedawca');
        await page.waitForSelector('#stepsStart:not([disabled])');
        await shot('table-setup');
        await page.click('#stepsStart');
        await page.waitForSelector('#tableResult:not(.hidden)');
        check(/1 wiersz/.test(await page.innerText('#tableSummary')) && /1 wartość/.test(await page.innerText('#tableSummary')), 'an invented value is marked');
        await shot('table');
        await page.click('#tableBody td:nth-child(3) button');
        await page.waitForSelector('.anki-dialog[open] img');
        await page.waitForTimeout(500);
        await shot('table-place');
        await page.click('.anki-dialog [data-close]');
        const [download] = await Promise.all([page.waitForEvent('download'), page.click('#tableExport')]);
        check(download.suggestedFilename().endsWith('.xlsx'), 'the table is downloaded as Excel');
        await page.setViewportSize({ width: 390, height: 800 });
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the table fits on a phone');
        await page.goto(`${app.url}/table`);
        await page.setInputFiles('#stepsInput', file('regulamin.pdf'));
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        await page.waitForSelector('#tablePartial:not(.hidden)', { timeout: 60000 });
        check(/regulamin\.pdf: przeczytano \d+ z 67 stron/.test(await page.innerText('#tablePartialList')), 'a long file says how much of it was read');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the message fits on a phone');
        await shot('table-partial-phone');
        await page.click('#tableWhole');
        await page.waitForSelector('#tableResult.hidden', { state: 'attached' });
        await page.waitForSelector('#tableResult:not(.hidden)', { timeout: 60000 });
        check(await page.isHidden('#tablePartial'), 'the rest of the file is read on request');
        await page.setViewportSize({ width: 1280, height: 900 });

        await page.goto(`${app.url}/pdf`);
        await page.setInputFiles('#pdfInput', file('faktura.pdf'));
        await page.click('.more-tools summary');
        await page.click('.tool-card[data-tool="hide"]');
        await shot('private-setup');
        await page.click('#toolRun');
        await page.waitForSelector('#privateFound:not(.hidden)');
        check(await page.locator('[data-match]').count() === 4, 'personal data is found');
        await shot('private-found');
        await page.click('[data-peek="0"]');
        await page.waitForTimeout(500);
        await shot('private-peek');
        await page.click('#privatePeekClose');
        await page.uncheck('[data-kind="phone"]');
        check(/3 miejsca/.test(await page.innerText('#toolRun')), 'a match can stay');
        await page.click('#toolRun');
        await page.waitForSelector('#pdfResult:not(.hidden)');
        await shot('private-done');
        const [clean] = await Promise.all([page.waitForEvent('download'), page.click('#pdfResultDownload')]);
        await clean.saveAs(file('clean.pdf'));
        const text = execFileSync(PYTHON, ['-c', 'import sys, pymupdf; print(pymupdf.open(sys.argv[1])[0].get_text())', file('clean.pdf')]).toString();
        check(!/Kowalski|44051401359|Lipowa/.test(text) && /601 202 303/.test(text), 'the data is gone from the file');

        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
        fs.rmSync(folder, { recursive: true, force: true });
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
