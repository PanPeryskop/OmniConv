const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { startApp, startFakeLm, check } = require('./helpers');

const text = (name, content, mimeType = 'text/plain') => ({ name, mimeType, buffer: Buffer.from(content) });
const TABLE = 'Imię;Kod;Kwota\nŻółć;00123;1 234,50\nŚwit;01234;-5,00\n';

async function main() {
    const lm = await startFakeLm();
    const app = await startApp({ env: lm.env });
    const browser = await chromium.launch();
    try {
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 390, height: 844 }, acceptDownloads: true });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        const look = async name => process.env.LOOK && page.screenshot({ path: path.join(process.env.LOOK, `${name}.png`), fullPage: true });
        const fits = async name => check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} fits a phone`);

        const convert = async (file, format, ready = async () => {}) => {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', file);
            await page.waitForSelector('#convertBtn', { state: 'visible' });
            await page.click(`[data-format="${format}"]`);
            await ready();
            await page.click('#convertBtn');
            await page.waitForSelector('#downloadSection:not(.hidden)');
            const [download] = await Promise.all([page.waitForEvent('download'), page.click('#downloadBtn')]);
            return { name: download.suggestedFilename(), data: fs.readFileSync(await download.path()) };
        };

        const local = await convert(text('dane.tsv', TABLE.replaceAll(';', '\t')), 'csv', async () => {
            check(await page.inputValue('#choiceBox select') === 'local', 'a Polish page offers the Polish kind of CSV');
            await look('csv-options');
            await fits('the choice of CSV');
        });
        check(local.name === 'dane.csv' && local.data.toString('utf8').includes('Żółć;00123;1234,50'), 'a Polish CSV has semicolons and commas');
        const standard = await convert(text('dane.tsv', TABLE.replaceAll(';', '\t')), 'csv', () => page.selectOption('#choiceBox select', 'standard'));
        check(standard.data.toString('utf8').includes('Żółć,00123,1234.50'), 'a standard CSV has commas and dots');
        const printed = await convert(text('dane.csv', TABLE), 'pdf', async () => check(!await page.isVisible('#choiceOptions'), 'the choice belongs only to CSV'));
        check(printed.data.subarray(0, 5).toString() === '%PDF-', 'a table becomes a PDF');
        await look('csv-done');

        const word = await convert(text('strona.html', '<h1>Żółta łódź</h1><p>Tekst</p><script>x()</script>', 'text/html'), 'docx', () => look('html-options'));
        check(word.data.subarray(0, 2).toString() === 'PK', 'a web page becomes a Word file');

        const old = { name: 'notatka.txt', mimeType: 'text/plain', buffer: Buffer.from([0x5a, 0x61, 0xbf, 0xf3, 0xb3, 0xe6, 0x20, 0x67, 0xea, 0x9c, 0x6c, 0xb9, 0x0a]) };
        const read = await convert(old, 'html');
        check(read.data.toString('utf8').includes('Zażółć gęślą'), 'old Polish letters are recognised');

        const notebook = JSON.stringify({ nbformat: 4, metadata: {}, cells: [{ cell_type: 'markdown', source: '# Zeszyt' }, { cell_type: 'code', source: '%time\nprint(1)', outputs: [] }] });
        const code = await convert(text('zeszyt.ipynb', notebook, 'application/json'), 'py', () => look('ipynb-options'));
        check(code.name === 'zeszyt.py' && /# %time\r?\nprint\(1\)/.test(code.data.toString('utf8')), 'a notebook becomes a Python file');

        const picture = await convert(text('ikona.svg', '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 12"><rect width="9" height="9"/></svg>', 'image/svg+xml'), 'png', async () => {
            await page.selectOption('#choiceBox select', 'small');
            await look('svg-options');
            await fits('the size of a drawing');
        });
        check(picture.data.readUInt32BE(16) === 1024 && picture.data.readUInt32BE(20) === 512, 'a drawing gets the chosen size');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [text('a.csv', TABLE), text('b.tsv', TABLE.replaceAll(';', '\t'))]);
        await page.waitForFunction(() => document.querySelectorAll('.file-item').length === 2);
        await look('csv-batch');
        await fits('a list of tables');
        await page.click('#startBatchBtn');
        await page.waitForSelector('#batchComplete:not(.hidden)');
        check(/2 z 2/.test(await page.textContent('#batchCompleteText')), 'several tables are converted at once');

        const notes = await convert(text('dziennik.log', 'Zażółć gęślą jaźń'), 'html', async () => {
            check(await page.textContent('#fileName') === 'dziennik.txt', 'a text with an unknown ending opens as TXT');
            await look('known-by-content');
        });
        check(notes.name === 'dziennik.html', 'the recognised file is converted');

        const packed = { name: 'paczka.7z', mimeType: '', buffer: Buffer.from('377abcaf271c0004', 'hex') };
        const program = { name: 'setup.exe', mimeType: '', buffer: Buffer.from('4d5a90000300', 'hex') };
        await page.goto(app.url);
        await page.setInputFiles('#fileInput', packed);
        await page.waitForSelector('#errorMessage:not(.hidden)');
        check(/archiwum 7Z.*Wyodrębnij wszystkie/.test(await page.textContent('#errorText')) && await page.isVisible('#errorFormats'), 'a 7Z archive gets advice');
        await look('refused-7z');
        await fits('the advice');
        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [text('a.log', 'Tekst'), program]);
        await page.waitForSelector('.file-item');
        await page.getByText('Pominięto setup.exe. To program albo instalator.').waitFor();
        check(await page.locator('.file-item').count() === 1, 'a program is passed over in a list');
        await look('refused-batch');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', text('notatka.txt', 'Mitochondria wytwarzają energię.'));
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        check(await page.textContent('#fileName') === 'notatka.txt' && !await page.isVisible('#errorMessage'), 'a TXT file is taken on the start page');
        await look('txt-start');
        await page.click('.start-option[href^="/anki"]');
        await page.waitForURL('**/anki**');
        await page.getByText('notatka.txt').first().waitFor();
        await look('txt-cards');

        check(!problems.length, `no page errors (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().catch(error => { console.error(error); process.exit(1); });
