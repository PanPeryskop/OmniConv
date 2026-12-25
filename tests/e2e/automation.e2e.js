const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = "import sys, pymupdf; doc = pymupdf.open(); page = doc.new_page(); page.insert_text((60, 90), 'Umowa najmu'); page.get_pixmap().save(sys.argv[1] + '/kartka.png'); doc.save(sys.argv[1] + '/umowa.pdf')";

async function shareTo(page, files, words = '') {
    await page.evaluate(({ files, words }) => {
        const form = document.createElement('form');
        form.method = 'post';
        form.action = '/share';
        form.enctype = 'multipart/form-data';
        const input = document.createElement('input');
        input.type = 'file';
        input.name = 'files';
        input.multiple = true;
        const box = new DataTransfer();
        files.forEach(({ name, data }) => box.items.add(new File([Uint8Array.from(atob(data), letter => letter.charCodeAt(0))], name)));
        input.files = box.files;
        const text = document.createElement('input');
        text.name = 'text';
        text.value = words;
        form.append(input, text);
        document.body.append(form);
        form.submit();
    }, { files, words });
    await page.waitForURL('**/share');
}

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'automation-'));
    const watched = path.join(folder, 'Skany');
    fs.mkdirSync(watched);
    execFileSync(PYTHON, ['-c', MAKE, folder]);
    const read = name => ({ name, data: fs.readFileSync(path.join(folder, name)).toString('base64') });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5086) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);

        await page.route('**/api/local/pick-folder', route => route.fulfill({ status: 400, json: { success: false, error: { code: 'err_watched_picker', message: '' } } }));
        await page.goto(`${app.url}/settings#automation`);
        await page.waitForFunction(() => document.getElementById('nightHour').options.length === 24);
        await shot('automation-empty');
        await page.click('#watchedAdd');
        await page.fill('#watchedPath', watched);
        await page.click('#watchedForm button');
        await page.waitForSelector('.watched-row');
        check(await page.isVisible('.watched-row .is-on'), 'the folder is watched');
        await shot('automation-folder');
        await page.selectOption('.watched-row select', 'step:compress');
        await page.waitForTimeout(400);
        fs.copyFileSync(path.join(folder, 'umowa.pdf'), path.join(watched, 'umowa.pdf'));
        for (let wait = 0; wait < 60 && fs.readdirSync(watched).length < 2; wait += 1) await page.waitForTimeout(500);
        check(fs.readdirSync(watched).some(name => /^umowa_/.test(name)), 'the result is beside the file');
        await page.selectOption('#nightHour', '1');
        await page.waitForTimeout(400);
        await page.setViewportSize({ width: 390, height: 800 });
        await page.reload();
        await page.waitForSelector('.watched-row');
        check(await page.inputValue('#nightHour') === '1', 'the night hour is kept');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the settings fit a phone');
        await shot('automation-phone');
        await page.click('.watched-row button.btn-outline:not(.custom-select button)');
        await page.waitForSelector('.watched-row', { state: 'detached' });

        await page.goto(`${app.url}/share`);
        await page.waitForFunction(() => /Android/.test(document.getElementById('shareAbout')?.textContent));
        await shot('share-empty');
        await page.evaluate(() => navigator.serviceWorker.ready);
        await page.waitForFunction(() => navigator.serviceWorker.controller);
        await shareTo(page, [read('kartka.png'), { ...read('kartka.png'), name: 'żółta kartka.png' }]);
        await page.waitForSelector('#shareChoices:not(.hidden)');
        check(/żółta kartka/.test(await page.innerText('#shareFiles')), 'the shared names are kept');
        await shot('share-files');
        await page.click('#shareChoices a[href*="tool=scan"]');
        await page.waitForSelector('#stepsSetup:not(.hidden)');
        await page.waitForFunction(() => document.querySelectorAll('#stepsFiles li').length === 2);
        check(await page.isEnabled('#stepsStart'), 'the files are ready to scan');
        await page.goto(`${app.url}/share`);
        await shareTo(page, [read('umowa.pdf')]);
        await page.waitForSelector('#shareChoices:not(.hidden)');
        await page.click('#shareChoices a[href^="/?"]');
        await page.waitForFunction(() => document.getElementById('fileName')?.textContent === 'umowa.pdf');
        check(true, 'a shared file opens in the converter');
        await page.goto(`${app.url}/share`);
        await shareTo(page, [], 'Zobacz https://youtu.be/abc');
        await page.waitForSelector('#shareChoices:not(.hidden)');
        check((await page.getAttribute('#shareChoices a', 'href')).endsWith(encodeURIComponent('https://youtu.be/abc')), 'a shared link can be downloaded');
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
