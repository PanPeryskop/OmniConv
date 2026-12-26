const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES, withoutModel } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5095) });
    const browser = await chromium.launch();
    try {
        const problems = [];
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } });
        const page = await context.newPage();
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const pdf = path.join(FIXTURES, 'pe_test.pdf');
        const other = path.join(FIXTURES, 'pe_scan.pdf');
        const shown = () => page.$$eval('#startBest .start-option', links => links.map(link => link.dataset.action));
        const wish = async words => {
            await page.fill('#startWish', words);
            await page.waitForTimeout(250);
            return shown();
        };
        const shot = async name => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };

        await withoutModel(context);
        await page.goto(app.url);
        check(!(await shown()).length, 'the start is calm: a file or one field');
        check(/Konwertuj/.test(await page.textContent('.hero-description')), 'the usual description stays');
        await shot('start');
        check((await wish('hasło')).join() === 'protect,unlock' || (await shown()).join() === 'unlock,protect', 'words show matching actions');
        check((await wish('pdf')).length === 4, 'at most four actions are shown');
        await wish('qwertyuiop');
        check(await page.isVisible('#startNone'), 'unknown words say that there is no such action');
        await wish('');
        await page.click('#startAll');
        check(await page.$$eval('#startEvery .start-option', links => links.length) === await page.evaluate(() => OmniActions.all().length), 'the rest is under one button');
        await shot('start-all');
        await page.click('#startAll');
        check(await page.isHidden('#startEvery'), 'the list closes again');
        await page.fill('#startWish', 'https://www.youtube.com/watch?v=abc');
        await page.waitForTimeout(250);
        check(await page.getAttribute('#startBest .start-option', 'href') === `/youtube?url=${encodeURIComponent('https://www.youtube.com/watch?v=abc')}`, 'a link leads to downloading');

        await page.click('#startAll');
        await page.waitForSelector('#startEvery .is-off small');
        await page.setInputFiles('#fileInput', pdf);
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check((await shown()).join() === 'compress,edit,split,ocr', 'a chosen file shows four actions that suit it and work now');
        const above = await page.evaluate(() => document.getElementById('convertBtn').getBoundingClientRect().bottom <= document.getElementById('startBox').getBoundingClientRect().top);
        check(above, 'the way to convert stays above them');
        await shot('start-file');
        await wish('txt');
        await page.fill('#startWish', 'excel');
        await page.press('#startWish', 'Enter');
        await page.waitForFunction(() => document.querySelector('.format-option.active').dataset.format === 'xlsx');
        check(true, 'an action that is a format chooses it in place');
        await page.fill('#startWish', 'obrócić');
        await page.press('#startWish', 'Enter');
        await page.waitForSelector('.tool-options.active[data-tool="organize"]');
        check(/pe_test/.test(await page.textContent('#pdfWorkspace, .pdf-workspace')), 'the file goes to the chosen tool');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [pdf, other]);
        await page.waitForSelector('#batchArea:not(.hidden) .file-item');
        await page.waitForFunction(() => document.querySelector('#startBest .start-option')?.dataset.action === 'merge');
        check((await wish('porównaj')).join() === 'compare', 'two documents can be compared');
        await wish('');
        await shot('start-many');
        await page.click('#startBest [data-action="merge"]');
        await page.waitForSelector('.tool-options.active[data-tool="merge"]', { timeout: 30000 });
        check(await page.evaluate(() => document.querySelectorAll('#mergeList > *').length) === 2, 'several files go to joining together');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [pdf, other]);
        await page.waitForSelector('#batchArea:not(.hidden) .file-item');
        await page.fill('#startWish', 'porównaj');
        await page.press('#startWish', 'Enter');
        await page.waitForSelector('#compareResult:not(.hidden)', { timeout: 60000 });
        check(true, 'two files are compared at once');

        const drop = names => page.evaluate(files => {
            const data = new DataTransfer();
            files.forEach(([name, text]) => data.items.add(new File([text], name)));
            document.dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true }));
        }, names);
        const plain = '<?xml version="1.0"?><rss><channel><title>Nowości</title></channel></rss>';
        await page.goto(app.url);
        check((await page.getAttribute('#fileInput', 'accept')).split(',').includes('.xml'), 'the file window shows XML files');
        await drop([['nowosci.xml', plain], ['druga.xml', plain]]);
        await page.waitForURL('**/invoices**', { timeout: 15000 });
        await page.click('#stepsStart:not([disabled])');
        await page.waitForSelector('#invoicesFailed li');
        check(await page.$$eval('#invoicesFailed li', rows => rows.map(row => row.textContent).join('|')) === 'nowosci.xml: Ten plik XML nie jest fakturą z KSeF.|druga.xml: Ten plik XML nie jest fakturą z KSeF.', 'dropped XML files go to the invoices and a plain one gets a clear answer');
        await page.goto(app.url);
        await drop([['nowosci.xml', plain], ['notatki.md', '# Notatki']]);
        await page.waitForSelector('.toast:has-text("Czytaj faktury")');
        await page.waitForSelector('#batchArea:not(.hidden) .file-item, #formatSelection:not(.hidden)');
        check(new URL(page.url()).pathname === '/', 'the other files stay on the start page');
        await page.goto(app.url);
        await page.keyboard.press('Control+k');
        await page.fill('.find-dialog input', 'xml');
        await page.waitForSelector('.find-option[href="/invoices"]');
        await page.keyboard.press('Escape');

        const phone = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 390, height: 844 } })).newPage();
        phone.on('pageerror', error => problems.push(error.message));
        await phone.goto(app.url);
        await phone.click('#startAll');
        check(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'all actions fit a phone');
        await page.route('**/api/abilities', async route => { await new Promise(done => { setTimeout(done, 1500); }); await route.continue(); });
        await page.goto(app.url);
        const known = page.waitForResponse('**/api/abilities');
        await page.setInputFiles('#fileInput', pdf);
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await known;
        await page.waitForFunction(() => [...document.querySelectorAll('#startBest .start-option')].map(link => link.dataset.action).join() === 'compress,edit,split,ocr', null, { timeout: 3000 }).catch(() => null);
        check((await shown()).join() === 'compress,edit,split,ocr', 'what works now comes first also when the file was faster');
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
