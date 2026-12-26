const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

const PDF = fs.readFileSync(path.join(FIXTURES, 'pe_test.pdf'));
const file = (name, buffer = PDF) => ({ name, mimeType: 'application/octet-stream', buffer });

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5092) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const offline = address => page.route(address, route => route.abort());
        const online = address => page.unroute(address);
        const again = () => page.click('.toast-actions .btn-primary');

        for (const [address, setup] of [['/', '#formatSelection'], ['/compress', '#compressionSettings']]) {
            await page.goto(app.url + address);
            await offline('**/api/upload');
            await page.setInputFiles('#fileInput', file('umowa.pdf'));
            await page.waitForSelector('#errorMessage:not(.hidden)');
            check(await page.isVisible('#tryAgain'), `${address}: a lost connection offers another try`);
            await page.click('#tryAgain');
            await page.waitForSelector('#errorMessage:not(.hidden)');
            await online('**/api/upload');
            await page.click('#tryAgain');
            await page.waitForSelector(`${setup}:not(.hidden)`);
            check(await page.textContent('#fileName') === 'umowa.pdf', `${address}: the same file is sent without choosing it again`);
        }

        await page.goto(`${app.url}/pdf`);
        await offline('**/api/upload');
        await page.setInputFiles('#pdfInput', file('umowa.pdf'));
        await page.waitForSelector('.toast-actions');
        await online('**/api/upload');
        await again();
        await page.waitForSelector('#toolGroups .tool-card');
        await page.click('.tool-card[data-tool="merge"]');
        await offline('**/api/upload');
        await page.setInputFiles('#mergeInput', [file('drugi.pdf'), file('trzeci.pdf')]);
        await page.waitForSelector('.toast-actions');
        await online('**/api/upload');
        await again();
        await page.waitForSelector('#mergeList .merge-item:nth-child(3)');
        check(true, 'the PDF page sends the same files again');

        await page.goto(`${app.url}/listen`);
        await page.waitForFunction(() => document.getElementById('stepsInput').accept.includes('.pdf'));
        await offline('**/api/upload');
        await page.setInputFiles('#stepsInput', file('umowa.pdf'));
        await page.waitForSelector('.toast-actions');
        await online('**/api/upload');
        await again();
        await page.waitForSelector('#stepsStart:not(:disabled)');
        check(true, 'tools send the same file again');

        for (const [address, input, ready] of [['/anki', '#ankiInput', '#ankiSources .anki-source'], ['/chat', '#chatInput', '#chatSources > *']]) {
            await page.goto(app.url + address);
            await offline('**/api/anki/sources');
            await page.setInputFiles(input, file('umowa.pdf'));
            await page.waitForSelector('.toast-actions');
            await online('**/api/anki/sources');
            await again();
            await page.waitForSelector(ready);
            check(true, `${address}: the same file is sent again`);
        }

        const tab = address => page.click(`.sub-nav a[href="${address}"]`);
        await page.goto(app.url);
        await page.setInputFiles('#fileInput', file('umowa.pdf'));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await tab('/compress');
        await page.waitForSelector('#compressionSettings:not(.hidden)');
        check(await page.textContent('#fileName') === 'umowa.pdf', 'Compress takes the file from Convert');
        await tab('/');
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(await page.textContent('#fileName') === 'umowa.pdf', 'Convert gets it back');
        await tab('/recipes');
        await page.waitForSelector('#stepsFiles .steps-file');
        await page.goBack();
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(!new URL(page.url()).search, 'the back button also keeps the file');

        await page.click('#removeFile');
        await page.setInputFiles('#fileInput', file('opis.md', Buffer.from('# Opis')));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await tab('/compress');
        await page.waitForSelector('#uploadZone:not(.hidden)');
        await page.waitForFunction(() => !location.search);
        await page.waitForTimeout(300);
        check(await page.isHidden('#errorMessage'), 'a file that cannot be compressed waits without an error');
        await tab('/');
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(await page.textContent('#fileName') === 'opis.md', 'and returns with the user');

        await page.click('#removeFile');
        await tab('/compress');
        await page.waitForSelector('#uploadZone:not(.hidden)');
        check(new URL(page.url()).pathname === '/compress' && !(await page.isVisible('#compressionSettings')), 'a removed file does not come back');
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
