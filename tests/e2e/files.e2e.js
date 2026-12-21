const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

function sound(name, seconds = 1) {
    const samples = 8000 * seconds;
    const buffer = Buffer.alloc(44 + samples * 2);
    buffer.write('RIFF', 0);
    buffer.writeUInt32LE(36 + samples * 2, 4);
    buffer.write('WAVEfmt ', 8);
    buffer.writeUInt32LE(16, 16);
    buffer.writeUInt16LE(1, 20);
    buffer.writeUInt16LE(1, 22);
    buffer.writeUInt32LE(8000, 24);
    buffer.writeUInt32LE(16000, 28);
    buffer.writeUInt16LE(2, 32);
    buffer.writeUInt16LE(16, 34);
    buffer.write('data', 36);
    buffer.writeUInt32LE(samples * 2, 40);
    for (let i = 0; i < samples; i++) buffer.writeInt16LE(Math.round(Math.sin(i / 4) * 9000), 44 + i * 2);
    return { name, mimeType: 'audio/wav', buffer };
}

async function main() {
    const app = await startApp();
    const browser = await chromium.launch();
    try {
        const context = await browser.newContext({ locale: 'en-US', colorScheme: 'light' });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));

        await page.goto(app.url);
        check(await page.getAttribute('html', 'data-theme') === 'light', 'the theme follows the system');
        await page.emulateMedia({ colorScheme: 'dark' });
        await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
        check(await page.getAttribute('meta[name="theme-color"]', 'content') === '#000000', 'the browser bar follows the theme');

        for (const [locale, heading] of [['pl-PL', 'Przeciągnij'], ['de-DE', 'ablegen']]) {
            const translated = await (await browser.newContext({ locale })).newPage();
            await translated.goto(app.url);
            check((await translated.textContent('.drop-heading')).includes(heading), `the page speaks ${locale}`);
            await translated.context().close();
        }

        const one = sound('one.wav');
        await page.setInputFiles('#fileInput', one);
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        await page.click('[data-format="mp3"]');
        await page.click('#convertBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)');
        check((await page.textContent('#downloadSection')).includes('one.mp3'), 'one file is converted on the main page');

        await page.click('#convertAnother');
        await page.setInputFiles('#fileInput', [sound('two.wav'), sound('three.wav')]);
        await page.waitForFunction(() => document.querySelectorAll('.file-item').length === 2);
        await page.click('#startBatchBtn');
        await page.waitForSelector('#batchComplete:not(.hidden)');
        check(/2 of 2|2 out of 2/.test(await page.textContent('#batchCompleteText')), 'several files are converted on the same page');

        await page.click('#batchAnother');
        check(await page.isVisible('#uploadZone'), 'the page is ready for the next files');

        const redirected = await page.goto(`${app.url}/batch`);
        check(new URL(redirected.url()).pathname === '/', 'the old address leads to the main page');

        await page.goto(`${app.url}/compress`);
        await page.setInputFiles('#fileInput', sound('music.wav', 4));
        await page.waitForSelector('#levelOptions:not(.hidden) [data-level="medium"].active');
        await page.click('[data-level="small"]');
        await page.click('#compressBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)');
        check(true, 'a file is compressed with a ready level');

        await page.goto(`${app.url}/compress`);
        await page.setInputFiles('#fileInput', [sound('a.wav', 4), sound('b.wav', 4)]);
        await page.waitForFunction(() => document.querySelectorAll('.file-item').length === 2);
        await page.click('#startBatchBtn');
        await page.waitForSelector('#batchComplete:not(.hidden)');
        check((await page.textContent('#batchCompleteText')).startsWith('Compressed'), 'several files are compressed at once');

        await page.goto(`${app.url}/anki`);
        check(!await page.isVisible('#ankiOptions'), 'card options wait for the material');
        await page.fill('#ankiText', 'Water boils at 100 degrees.');
        check(await page.isVisible('#ankiOptions'), 'card options appear with the material');

        await page.goto(`${app.url}/sharepoint`);
        check(!await page.isVisible('#cookiePanel'), 'cookies are not asked for at the start');
        await page.route('**/api/sharepoint/info', route => route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ success: false, error: { message: 'login' }, category: 'auth' }) }));
        await page.fill('#urlInput', 'https://example.sharepoint.com/video');
        await page.click('#fetchBtn');
        await page.waitForSelector('#cookiePanel', { state: 'visible' });
        check(true, 'cookies are asked for when the page needs a login');

        await page.goto(`${app.url}/settings`);
        await page.evaluate(() => { document.querySelector('#themeSelect').value = 'light'; document.querySelector('#themeSelect').dispatchEvent(new Event('change')); });
        await page.reload();
        check(await page.getAttribute('html', 'data-theme') === 'light', 'the chosen theme is kept');
        check(await page.locator('#settingsMenu a').count() >= 6, 'the settings menu lists the sections');
        check(!problems.length, `no page errors (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => { console.error(error); process.exit(1); });
