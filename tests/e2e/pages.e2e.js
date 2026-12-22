const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5071) });
    const browser = await chromium.launch();
    try {
        const context = await browser.newContext({ locale: 'en-US' });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });

        await page.goto(`${app.url}/api/docs`);
        await page.waitForSelector('.swagger-ui .opblock');
        check(!problems.length, `API docs work with the policy (${problems.join('; ')})`);

        await page.goto(`${app.url}/static/offline.html`);
        await Promise.all([page.waitForNavigation(), page.click('#retry')]);
        check(!problems.length, 'the offline page can reload itself');

        await page.goto(`${app.url}/anki`);
        const formula = await page.evaluate(async () => {
            const box = document.body.appendChild(document.createElement('div'));
            box.textContent = '\\(\\frac{a}{b}\\)';
            const script = document.createElement('script');
            script.src = '/static/vendor/mathjax/tex-svg.js';
            await new Promise((resolve, reject) => { script.onload = resolve; script.onerror = reject; document.head.append(script); });
            await MathJax.startup.promise;
            await MathJax.typesetPromise([box]);
            return Boolean(box.querySelector('svg'));
        });
        check(formula && !problems.length, `formulas are drawn with the policy (${problems.join('; ')})`);

        const reply = data => ({ contentType: 'application/json', body: JSON.stringify({ success: true, data }) });
        const search = { ready: false, broken: true, progress: null, size: 3511504284 };
        let polls = 0;
        await page.route('**/api/search/status', route => route.fulfill(reply(search)));
        await page.route('**/api/search/model', route => route.fulfill(reply({ job_id: 'search' })));
        await page.route('**/api/anki/jobs/search', route => {
            polls += 1;
            if (polls > 2) Object.assign(search, { ready: true, size: 0 });
            return route.fulfill(reply({ status: polls > 2 ? 'completed' : 'processing', progress: 40 }));
        });
        await answerDialogs(page);
        await page.goto(`${app.url}/settings#ai`);
        await page.waitForFunction(() => /damaged.*3\.5 GB/.test(document.querySelector('#searchStatus')?.textContent));
        check(await page.isVisible('#searchAction'), 'damaged search models can be downloaded again');
        search.broken = false;
        await page.reload();
        await page.waitForFunction(() => /3\.5 GB/.test(document.querySelector('#searchStatus')?.textContent));
        if (process.env.E2E_SHOTS) await page.locator('#search').screenshot({ path: `${process.env.E2E_SHOTS}/settings-search.png` });
        await page.click('#searchAction');
        await page.waitForFunction(() => /40%/.test(document.querySelector('#searchStatus')?.textContent));
        check(await page.textContent('#searchAction') === 'Cancel', 'a download of the search models can be cancelled');
        await page.waitForFunction(() => /Ready/.test(document.querySelector('#searchStatus')?.textContent));
        check(await page.isHidden('#searchAction') && !problems.length, `search models are ready after the download (${problems.join('; ')})`);

        const framed = await context.newPage();
        await framed.setContent(`<iframe src="${app.url}/settings"></iframe>`);
        await framed.waitForTimeout(500);
        const inside = framed.frames()[1];
        check(!(await inside.$('#clearAllBtn').catch(() => null)), 'other sites cannot show the app in a frame');
        await framed.close();

        await page.goto(`${app.url}/sharepoint`);
        await page.fill('#urlInput', 'not a link');
        await page.click('#fetchBtn');
        check(await page.waitForSelector('#toastContainer > *', { timeout: 3000 }), 'SharePoint buttons respond');
        await page.setViewportSize({ width: 1366, height: 800 });
        await page.goto(`${app.url}/settings`);
        await page.evaluate(() => { const select = document.getElementById('languageSelect'); select.value = 'pl'; select.dispatchEvent(new Event('change')); });
        await page.waitForFunction(() => document.querySelector('.nav-link[href="/chat"]')?.textContent.trim() === 'Czat z plikami');
        check(await page.evaluate(() => document.documentElement.lang) === 'pl', 'language can be changed');
        await page.evaluate(() => i18n.setLanguage('system'));
        check(await page.evaluate(() => i18n.currentLang) === 'en', 'the language can follow the system again');

        await page.goto(app.url);
        const upload = (name, content) => page.setInputFiles('#fileInput', { name, mimeType: 'application/octet-stream', buffer: Buffer.from(content) });
        await upload('notes.md', '# Title\n\ntext');
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        await page.click('#convertBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)');
        check(await page.evaluate(() => document.activeElement.id) === 'downloadBtn', 'focus goes to the download button');

        await page.goto(app.url);
        await upload('broken.pdf', '%PDF-1.7 nothing');
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        await page.click('#convertBtn');
        await page.waitForSelector('#errorMessage:not(.hidden)');
        check(/damaged/.test(await page.textContent('#errorText')), 'a damaged PDF is named');
        check(!(await page.isVisible('#tryAgain')) && await page.evaluate(() => document.activeElement.id) === 'errorAnother', 'another file is suggested instead of a retry');

        const phone = await browser.newContext({ locale: 'en-US', viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true });
        const small = await phone.newPage();
        await small.goto(`${app.url}/pdf`);
        await small.setInputFiles('#pdfInput', path.join(FIXTURES, 'pe_test.pdf'));
        await small.tap('.tool-card[data-tool="organize"]');
        await small.waitForSelector('#organizeGrid .page-thumb');
        const outside = await small.$$eval('#organizeGrid .page-thumb', cards => cards.filter(card => {
            const edge = card.getBoundingClientRect().right;
            return [...card.querySelectorAll('button')].some(button => button.getBoundingClientRect().right > edge);
        }).length);
        check(outside === 0, 'page buttons fit in their tile on a phone');
        check(await small.isHidden('[data-tool="organize"] .keys-hint'), 'a phone does not show keyboard shortcuts');
        await phone.close();

        const send = () => fetch(`${app.url}/api/capabilities`, { headers: { Origin: 'moz-extension://aaaa' } }).then(answer => answer.status);
        check(await send() === 403, 'an extension waits for permission');
        await page.goto(app.url);
        await page.click('.toast-actions .btn-ghost');
        await page.waitForSelector('.toast-actions', { state: 'detached' });
        check(await send() === 403, 'an extension can be refused');
        await page.goto(`${app.url}/settings#extension`);
        await page.waitForSelector('#extensionRow:not(.hidden)');
        await page.click('.toast-actions .btn-primary');
        await page.waitForFunction(() => /can use OmniConv/.test(document.getElementById('extensionHint')?.textContent));
        check(await send() === 200, 'it works after it is allowed');
        const retention = await page.getAttribute('#retentionSelect + .cselect-trigger', 'aria-label');
        check(/^Keep converted files for.*:/.test(retention), `the list has a name (${retention})`);
        check(!problems.length, `nothing was blocked (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
