const { chromium } = require('playwright');
const path = require('path');
const { execFileSync } = require('child_process');
const { answerDialogs, startApp, check, FIXTURES, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const WORDS = "import sys, docx; print(len(' '.join(p.text for p in docx.Document(sys.argv[1]).paragraphs).split()))";
const words = file => Number(execFileSync(PYTHON, ['-c', WORDS, file]).toString());

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5094) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const scan = path.join(FIXTURES, 'pe_scan.pdf');
        const result = async () => {
            const [file] = await Promise.all([page.waitForEvent('download'), page.click('#downloadBtn')]);
            return words(await file.path());
        };

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', scan);
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('#convertBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)');
        check(await page.isVisible('#resultOcr') && await result() === 0, 'a scan changed to Word without text offers to read it');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/scan-word.png` });
        await page.click('#resultOcr');
        await page.waitForSelector('#conversionProgress:not(.hidden)');
        await page.waitForSelector('#downloadSection:not(.hidden)', { timeout: 120000 });
        const found = await result();
        check(found > 5, `one click gives a Word file with text (${found} words)`);
        check(await page.isHidden('#resultOcr'), 'a file with text does not offer it again');

        await page.click('#convertAnother');
        await page.setInputFiles('#fileInput', path.join(FIXTURES, 'pe_test.pdf'));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('#convertBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)', { timeout: 60000 });
        check(await page.isHidden('#resultOcr'), 'a PDF with text does not offer it');

        await page.goto(`${app.url}/pdf`);
        await page.setInputFiles('#pdfInput', scan);
        await page.click('.tool-card[data-tool="convert"]');
        await page.click('#toolRun');
        await page.waitForSelector('#pdfResult:not(.hidden)');
        await page.click('#pdfResultOcr');
        await page.waitForSelector('.tool-options.active[data-tool="ocr"]');
        check(await page.getAttribute('[data-group="ocrOutput"] .choice.active', 'data-value') === 'docx', 'the PDF page opens OCR with the same format');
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
