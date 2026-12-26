const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = `
import sys, pymupdf
for name, number in (('faktura', '525-000-91-56'), ('czysta', '525-000-91-57')):
    with pymupdf.open() as doc:
        page = doc.new_page()
        for row, line in enumerate(('Biuro rachunkowe Nowak', f'NIP: {number}', 'Do zaplaty: 805,04 PLN', 'Termin zaplaty: 14.11.2026')):
            page.insert_text((60, 90 + row * 40), line, fontsize=16)
        page.get_pixmap(dpi=200).save(f'{sys.argv[1]}/{name}.png')
`;
const READ = "import sys, docx; print('\\n'.join(p.text for p in docx.Document(sys.argv[1]).paragraphs))";
const LAYER = "import sys, pymupdf; print(pymupdf.open(sys.argv[1])[0].get_text())";

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'ocr-review-'));
    execFileSync(PYTHON, ['-c', MAKE, folder]);
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5094) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const convert = async (name, format) => {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', path.join(folder, `${name}.png`));
            await page.waitForSelector('#formatSelection:not(.hidden)');
            await page.evaluate(value => document.querySelector(`[data-format="${value}"]`).click(), format);
            await page.click('#convertBtn');
            await page.waitForSelector('#downloadSection:not(.hidden)', { timeout: 120000 });
        };
        const saved = async (selector, script) => {
            const [file] = await Promise.all([page.waitForEvent('download'), page.click(selector)]);
            return execFileSync(PYTHON, ['-X', 'utf8', '-c', script, await file.path()]).toString();
        };

        await convert('czysta', 'ocr-docx');
        check(await page.isHidden('#resultReviews'), 'a good scan is ready without anything to check');
        check(/525-000-91-57/.test(await saved('#downloadBtn', READ)), 'the Word file has the text');

        await convert('faktura', 'ocr-docx');
        check(/1 miejsce do sprawdzenia/.test(await page.innerText('#resultReviews')), 'a wrong check digit waits beside the finished file');
        check(/525-000-91-56/.test(await saved('#downloadBtn', READ)), 'the file can be taken at once');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/ocr-result.png` });
        await page.click('#resultReviews a');
        await page.waitForSelector('.review-sheet i');
        check(/Strona 1/.test(await page.innerText('.review-item.is-current:not(.is-leaving)')) && /cyfr/.test(await page.innerText('.review-item.is-current:not(.is-leaving) .review-reason')), 'the place has its page and reason');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/ocr-review.png` });

        await page.setViewportSize({ width: 390, height: 800 });
        await page.reload();
        await page.waitForSelector('.review-snippet');
        await page.waitForFunction(() => document.querySelector('.review-snippet')?.naturalWidth > 0);
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the list fits on a phone, with the cut out line');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/ocr-review-phone.png` });
        await page.click('.review-item.is-current:not(.is-leaving) [data-action="edit"]');
        await page.fill('.review-input', 'NIP: 525-000-91-57');
        await page.click('.review-item.is-current:not(.is-leaving) [data-action="save"]');
        await page.waitForFunction(() => !document.querySelector('.review-item.is-unsure.is-open'));
        check(/Zapisz poprawiony plik/.test(await page.innerText('#reviewApply')), 'the button says what it saves');
        const fixed = await saved('#reviewApply', READ);
        check(/525-000-91-57/.test(fixed) && /805,04/.test(fixed), 'the saved Word file has the correction');

        await page.setViewportSize({ width: 1280, height: 860 });
        await convert('faktura', 'ocr-pdf');
        check(/525-000-91-56/.test(await saved('#downloadBtn', LAYER)) && await page.isVisible('#resultReviews'), 'a searchable PDF has its places to check too');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
