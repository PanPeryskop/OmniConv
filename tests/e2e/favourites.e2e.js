const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5098) });
    const browser = await chromium.launch();
    try {
        const problems = [];
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } })).newPage();
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const shown = () => page.$$eval('#startBest .start-option', links => links.map(link => link.dataset.action).join());
        const search = async () => {
            await page.keyboard.press('Control+k');
            await page.waitForSelector('.find-dialog[open] .find-option');
            return page.$$eval('.find-dialog [data-action]', links => links.map(link => link.dataset.action).join());
        };

        await page.goto(app.url);
        check(await search() === '', 'before the first use there is nothing to show');
        await page.keyboard.press('Escape');
        await page.setInputFiles('#fileInput', path.join(FIXTURES, 'pe_test.pdf'));
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('#convertBtn');
        await page.waitForSelector('#nextSteps:not(.hidden)', { timeout: 60000 });
        await page.click('#convertAnother');
        check(await shown() === 'to_word', 'a finished action is waiting on the start');
        await page.fill('#startWish', 'hasło');
        await page.press('#startWish', 'Enter');
        await page.waitForURL('**/pdf**');
        await page.goto(app.url);
        check((await shown()).split(',').length === 2 && /to_word$/.test(await shown()), 'the last one comes first');

        await page.click('#startAll');
        await page.click('.start-item:has([data-action="sign"]) .start-star');
        check(await page.getAttribute('.start-item:has([data-action="sign"]) .start-star', 'aria-pressed') === 'true', 'a star marks a favourite');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/favourites.png`, fullPage: true });
        await page.reload();
        check(/^sign,/.test(await shown()), 'a favourite stays and comes first');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/favourites-start.png` });
        check(/^sign,/.test(await search()), 'the search shows the same');
        await page.keyboard.press('Escape');
        const kept = await page.evaluate(() => localStorage.getItem('omniconv_actions'));
        check(!/pe_test/.test(kept) && Object.keys(JSON.parse(kept)).join() === 'pinned,recent', `only names of actions are kept (${kept})`);

        await page.goto(`${app.url}/settings`);
        await page.evaluate(() => { location.hash = document.getElementById('clearAllBtn').closest('.settings-panel').id; });
        await page.click('#clearAllBtn');
        await page.waitForFunction(() => !JSON.parse(localStorage.getItem('omniconv_actions')).recent.length);
        check(await page.evaluate(() => OmniActions.mine().map(action => action.id).join()) === 'sign', 'removing all data clears the recent ones and keeps the favourites');
        await page.evaluate(() => localStorage.setItem('omniconv_actions', '{"pinned":"x","recent":["gone",3]}'));
        await page.goto(app.url);
        check(await shown() === '', 'damaged data does no harm');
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
