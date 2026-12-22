const path = require('path');
const { chromium } = require('playwright');
const { startApp, check, openEditor } = require('./helpers');

const FIXTURES = path.join(__dirname, '..', 'fixtures');
const SHOTS = process.env.E2E_SHOTS;

async function shot(page, name) {
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: !name.startsWith('editor') });
}

const wide = page => page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
const file = (name, content) => ({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(content) });

async function menu(page, url, phone) {
    const press = selector => page[phone ? 'tap' : 'click'](selector);
    await page.goto(url);
    if (phone) await press('#hamburgerBtn');
    else await page.hover('.nav-link[href="/"]');
    await page.waitForTimeout(400);
    await shot(page, `menu-${phone ? 'phone' : 'desktop'}`);
    check(await page.$$eval('.nav-links > *', links => links.length === 6 && links.every(link => link.matches('a.nav-link'))), 'the menu is a plain list of pages');
    await press('.nav-link[href="/youtube"]');
    await page.waitForURL('**/youtube');
    for (const [start, target] of [['/youtube', '/sharepoint'], ['/', '/compress'], ['/jobs', '/dashboard']]) {
        await page.goto(url + start);
        await press(`.sub-nav a[href="${target}"]`);
        await page.waitForURL(`**${target}`);
    }
    check(true, 'every page has a tab at the top');
}

async function settings(page, url, phone) {
    await page.goto(`${url}/settings`);
    const tabs = await page.$$eval('#settingsMenu a', links => links.map(link => link.hash.slice(1)));
    check(tabs.length >= 6, `the settings are split into pages (${tabs.join(', ')})`);
    for (const tab of tabs) {
        await page[phone ? 'tap' : 'click'](`#settingsMenu a[href="#${tab}"]`);
        await page.waitForSelector(`#settingsMenu a[href="#${tab}"][aria-current]`);
        const shown = await page.$$eval('.settings-panel', panels => panels.filter(panel => panel.offsetParent).map(panel => panel.dataset.section));
        check(shown.length && shown.every(section => section === tab), `the page ${tab} shows only its own settings`);
        check(!await wide(page), `the page ${tab} fits the screen`);
        await shot(page, `settings-${tab}-${phone ? 'phone' : 'desktop'}`);
    }
}

async function alerts(page, url) {
    await page.addInitScript(() => {
        Object.defineProperty(Notification, 'permission', { value: 'granted' });
        Notification.requestPermission = async () => 'granted';
    });
    await page.goto(`${url}/settings`);
    await page.click('#notifyRow');
    await page.waitForFunction(() => OmniJobs.alerts.enabled());
    let polls = 0;
    await page.route('**/api/jobs', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ success: true, data: { server_time: Date.now() / 1000, jobs: [{ id: 'a', kind: 'convert', title: 'raport.docx', src: 'docx', dst: 'pdf', status: polls++ ? 'completed' : 'running', progress: 50 }] } }) }));
    await page.evaluate(async () => {
        await OmniJobs.refresh();
        Object.defineProperty(document, 'hidden', { value: true });
        OmniJobs.alerts.show = async job => { window.told = job.title; };
        await OmniJobs.refresh();
    });
    await page.waitForFunction(() => window.told === 'raport.docx');
    check(true, 'a finished job is announced when the page is hidden');
    await page.unrouteAll();
}

async function pdf(page, url, phone) {
    await page.goto(`${url}/pdf`);
    await page.setInputFiles('#pdfInput', path.join(FIXTURES, 'pe_test.pdf'));
    await page.waitForSelector('.tool-card[data-tool="edit"]');
    const visible = () => page.$$eval('.tool-card', cards => cards.filter(card => card.checkVisibility({ contentVisibilityAuto: true })).length);
    check(await visible() === 6, 'six common tools are shown first');
    await shot(page, `pdf-${phone ? 'phone' : 'desktop'}`);
    await page[phone ? 'tap' : 'click']('.more-tools > summary');
    check(await visible() === 14, 'the other tools open on demand');
    await page[phone ? 'tap' : 'click']('.tool-card[data-tool="watermark"]');
    await page.waitForTimeout(400);
    await shot(page, `watermark-${phone ? 'phone' : 'desktop'}`);
}

async function batch(page, url) {
    await page.goto(url);
    await page.setInputFiles('#fileInput', [file('a.mp4', 'x'), file('b.mp4', 'x'), file('c.mp3', 'x'), file('d.png', 'x')]);
    await page.waitForSelector('.file-group');
    const choose = (group, value) => page.evaluate(([name, format]) => {
        const box = document.querySelector(`.file-group .type-${name}`).closest('.file-group');
        const select = box.querySelector('.file-group-select');
        select.value = format;
        select.dispatchEvent(new Event('change'));
    }, [group, value]);
    await choose('video', 'gif');
    await choose('audio', 'speech-txt');
    await choose('image', 'ocr-txt');
    check(await page.locator('.file-group-options').count() === 3, 'files in a list have their own options');
    await page.fill('.file-group-options input[max="60"]', '4');
    await page.keyboard.press('Tab');
    await page.waitForTimeout(300);
    await shot(page, 'batch');
    let sent = null;
    await page.route('**/api/upload', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ success: true, data: { file_id: 'x' } }) }));
    await page.route('**/api/speech/status', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ success: true, data: { ready: true, size: 0 } }) }));
    await page.route('**/api/convert', route => {
        const body = route.request().postDataJSON();
        if (body.output_format === 'gif') sent = body.options;
        return route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ success: false, error: { code: 'err_generic' } }) });
    });
    await page.click('#startBatchBtn');
    await page.waitForSelector('#batchComplete:not(.hidden)');
    check(sent?.max_duration === 4 && sent.width === 480, `the options reach the server (${JSON.stringify(sent)})`);
    await page.unrouteAll();
}

async function rules(page, url, problems) {
    await page.addInitScript(() => document.addEventListener('securitypolicyviolation', event => console.log(`blocked ${event.violatedDirective} ${event.blockedURI} ${event.sourceFile}`)));
    page.on('console', message => { if (/^blocked /.test(message.text())) problems.push(message.text()); });
    for (const name of ['', 'compress', 'youtube', 'sharepoint', 'pdf', 'chat', 'anki', 'jobs', 'dashboard', 'settings', 'about', 'api/docs']) {
        await page.goto(`${url}/${name}`);
        await page.waitForTimeout(150);
        if (name === 'youtube' || name === 'api/docs') await shot(page, name.replace('/', '-'));
    }
    await page.goto(url);
    const early = await page.evaluate(() => [typeof io, typeof QRCode]);
    check(early.every(type => type === 'undefined'), 'the QR code and the live connection are loaded only when needed');
    await page.evaluate(() => loadScript('qr'));
    check(await page.evaluate(() => typeof QRCode) === 'function', 'the QR code loads on demand');
}

async function main() {
    const app = await startApp();
    let browser = null;
    const problems = [];
    try {
        browser = await chromium.launch();
        const locale = process.env.E2E_LOCALE || 'en-US';
        for (const phone of [false, true]) {
            const context = await browser.newContext(phone
                ? { locale, viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true }
                : { locale, viewport: { width: 1366, height: 800 } });
            const page = await context.newPage();
            page.on('pageerror', error => problems.push(error.message));
            await menu(page, app.url, phone);
            await settings(page, app.url, phone);
            await pdf(page, app.url, phone);
            if (!phone) await batch(page, app.url);
            if (!phone) await alerts(page, app.url);
            if (!phone) await rules(page, app.url, problems);
            await openEditor(page, app.url);
            const outside = await page.$$eval('.pe-tool', tools => tools.filter(tool => {
                const box = tool.getBoundingClientRect();
                return box.left < 0 || box.right > innerWidth || box.bottom > innerHeight;
            }).length);
            check(outside === 0, 'every editor tool is on the screen');
            await page.waitForFunction(() => [...document.querySelectorAll('.pe-page img')].some(image => image.complete && image.naturalWidth));
            await shot(page, `editor-${phone ? 'phone' : 'desktop'}`);
            await context.close();
        }
        check(!problems.length, `no page errors (${problems.join('; ')})`);
    } finally {
        await browser?.close();
        app.stop();
    }
}

main().catch(error => { console.error(error); process.exit(1); });
