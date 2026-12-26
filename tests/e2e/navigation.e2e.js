const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const FIRST = ['/', '/pdf', '/recordings', '/youtube', '/chat', '/anki', '/jobs'];
const file = (name, content = '%PDF-1.4') => ({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(content) });
const PICTURE = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

async function fits(browser, url, locale) {
    for (const width of [1280, 1440, 768, 390]) {
        const context = await browser.newContext({ locale, viewport: { width, height: 850 }, hasTouch: width < 500, isMobile: width < 500 });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        for (const path of ['/', '/scan', '/youtube']) {
            await page.goto(url + path);
            await page.waitForFunction(() => document.querySelector('.nav-link span').textContent && document.querySelector('.sub-nav a').textContent);
            const seen = await page.evaluate(() => ({
                wide: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                rows: new Set([...document.querySelectorAll('.sub-nav a')].map(tab => Math.round(tab.getBoundingClientRect().top))).size,
                menu: document.querySelector('.nav-links').getClientRects().length ? new Set([...document.querySelectorAll('.nav-link')].map(link => Math.round(link.getBoundingClientRect().height))).size : 1,
                over: document.querySelector('.nav-links').getClientRects().length ? document.querySelector('.nav-links').getBoundingClientRect().right > document.querySelector('.nav-tools').getBoundingClientRect().left : false
            }));
            if (seen.wide || seen.rows > (width === 768 ? 2 : 1) || seen.menu !== 1 || seen.over) problems.push(`${path} ${JSON.stringify(seen)}`);
            if (SHOTS && path !== '/youtube') await page.screenshot({ path: `${SHOTS}/place-${locale.slice(0, 2)}-${width}${path === '/' ? '-home' : '-scan'}.png` });
        }
        if (width < 500) {
            await page.tap('#hamburgerBtn');
            await page.waitForTimeout(400);
            if (SHOTS) await page.screenshot({ path: `${SHOTS}/place-${locale.slice(0, 2)}-menu.png` });
            if (await page.$$eval('.nav-link', links => links.some(link => link.getBoundingClientRect().bottom > innerHeight))) problems.push('the menu does not fit');
        }
        check(!problems.length, `${locale} ${width}: the menu and the tabs fit (${problems.join('; ')})`);
        await context.close();
    }
}

async function main() {
    const app = await startApp();
    const browser = await chromium.launch();
    try {
        await Promise.all(['en-US', 'pl-PL', 'de-DE', 'es-ES'].map(locale => fits(browser, app.url, locale)));
        const page = await (await browser.newContext({ locale: 'en-US' })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await page.goto(app.url);
        check(JSON.stringify(await page.$$eval('.nav-link', links => links.map(link => link.getAttribute('href')))) === JSON.stringify(FIRST), 'the menu lists the seven sections');

        await page.click('#startAll');
        const groups = await page.$$eval('.start-group', titles => titles.map(title => title.textContent));
        check(groups.join('|') === 'Files|PDF & documents|Recordings|Download|Learning and questions', `the list of actions has the same sections (${groups.join(', ')})`);

        await page.keyboard.press('Control+k');
        await page.keyboard.type('workfl');
        await page.waitForSelector('.find-option[href^="/recipes"]');
        check(true, 'search finds a page by its new name');
        await page.keyboard.press('Escape');

        await page.goto(`${app.url}/scan`);
        await page.click('.hero-link a');
        await page.waitForURL('**/pile');
        check(await page.textContent('.sub-nav .active') === 'Scans', 'the pile of scans is a part of Scans');

        const ready = { '/photo': '#photoStage', '/check': '#stepsFiles .steps-file', '/recordings': '#stepsFiles .steps-file', '/repair': '#stepsFiles .steps-file' };
        for (const [path, given] of [['/photo', file('photo.png', PICTURE)], ['/check', file('photo.png', PICTURE)], ['/repair', file('photo.png', PICTURE)]]) {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', given);
            await page.waitForSelector('#formatSelection:not(.hidden)');
            await page.click(`.sub-nav a[href="${path}"]`);
            await page.waitForSelector(ready[path], { state: 'visible' });
            await page.click('.sub-nav a[href="/"]');
            await page.waitForSelector('#formatSelection:not(.hidden)');
            check(await page.textContent('#fileName') === given.name, `the file goes to ${path} and comes back`);
        }

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', file('lecture.mp3', 'ID3'));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('.nav-link[href="/recordings"]');
        await page.waitForSelector('#stepsFiles .steps-file');
        check(true, 'a recording goes to Recordings from the menu');
        await page.click('.nav-link[href="/"]');
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(await page.textContent('#fileName') === 'lecture.mp3', 'and comes back');
        await page.click('.nav-link[href="/"]');
        await page.waitForSelector('#uploadZone:not(.hidden)');
        check(true, 'the section that is open starts again without the file');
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
