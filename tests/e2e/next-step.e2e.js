const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES, withoutModel } = require('./helpers');

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5096) });
    const browser = await chromium.launch();
    try {
        const problems = [];
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } });
        await withoutModel(context);
        const page = await context.newPage();
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const steps = async () => {
            await page.waitForSelector('#nextSteps:not(.hidden)', { timeout: 60000 });
            return page.$$eval('#nextSteps a', links => links.map(link => [link.dataset.action, link.textContent]));
        };

        await Promise.all([page.waitForResponse(response => response.url().endsWith('/api/abilities')), page.goto(app.url)]);
        await page.setInputFiles('#fileInput', path.join(FIXTURES, 'pe_test.pdf'));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('#convertBtn');
        const word = await steps();
        check(word.length > 1 && word.length <= 4 && word.at(-1)[0] === 'convert', `a Word result gets at most four next steps (${JSON.stringify(word)})`);
        check(await page.textContent('#nextSteps span') === 'Co dalej?', 'they are named by what they do');
        await page.click('#nextSteps [data-action="merge"]');
        await page.waitForSelector('.tool-options.active[data-tool="merge"]', { timeout: 60000 });
        check(true, 'a Word result can go straight to joining into a PDF');

        await Promise.all([page.waitForResponse(response => response.url().endsWith('/api/abilities')), page.goto(`${app.url}/compress`)]);
        await page.setInputFiles('#fileInput', path.join(FIXTURES, 'pe_test.pdf'));
        await page.waitForSelector('#compressBtn:visible');
        await page.click('#compressBtn');
        await page.click('#resultMore summary');
        const small = await steps();
        check(!small.some(([id]) => id === 'compress') && small.some(([id]) => id === 'edit'), `what was just done is not offered again (${JSON.stringify(small)})`);
        await page.click('#nextSteps [data-action="edit"]');
        await page.waitForSelector('#pdfEditor:not(.hidden)');
        check(true, 'the result opens in the editor');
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
