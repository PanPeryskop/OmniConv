const fs = require('fs');
const path = require('path');
const { startApp, startFakeLm, check, allowExtension } = require('./helpers');
const { ORIGIN, startChrome } = require('./chrome');
const { RULES, startFilms } = require('./films');

(async () => {
    const shot = (page, name) => (process.env.E2E_SHOTS ? page.screenshot({ path: path.join(process.env.E2E_SHOTS, `chrome-${name}.png`) }) : null);
    const site = await startFilms();
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5319), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5119), env: { ...lm.env, E2E_SPEECH: 'fake' } });
    const chrome = await startChrome({ language: 'pl', theme: 'dark', serverUrl: app.url, notifications: false });
    const { context, worker, control } = chrome;
    const jobs = () => control.evaluate(async () => (await browser.storage.local.get('jobs')).jobs || []);
    const finished = async (match, count = 1) => {
        for (let attempt = 0; attempt < 150; attempt += 1) {
            const found = (await jobs()).filter(job => match(job) && ['done', 'error'].includes(job.status));
            if (found.length >= count) return found[0];
            await control.waitForTimeout(200);
        }
        throw new Error(`No finished job: ${JSON.stringify(await jobs()).slice(0, 600)}`);
    };
    const open = async address => {
        const page = await context.newPage();
        await page.goto(`${site.url}${address}`);
        await page.bringToFront();
        return page;
    };
    const tell = message => control.evaluate(value => browser.runtime.sendMessage(value), message);
    const tabOf = address => control.evaluate(async url => (await browser.tabs.query({})).find(tab => tab.url === url), `${site.url}${address}`);
    try {
        await control.waitForSelector('#testResult.bad');
        const waits = await control.textContent('#testResult');
        check(waits.includes('nie zna jeszcze tego dodatku'), `the extension waits for permission like in Firefox (${waits})`);
        await allowExtension(app, ORIGIN);
        await control.click('#testServer');
        await control.waitForSelector('#testResult.ok');
        const keys = await control.$$eval('.shortcut', rows => rows.map(row => row.textContent));
        check(keys.length === 6 && keys.filter(text => /Alt\+Shift/.test(text)).length === 4, `shortcuts are set (${keys.join(', ')})`);
        const menus = await worker.evaluate(() => new Promise(done => chrome.contextMenus.update('cards-selection', {}, () => done(!chrome.runtime.lastError))));
        check(menus, 'right-click menu is ready');

        const article = await open('/artykul');
        const item = { kind: 'selection', url: `${site.url}/artykul`, title: 'Latarnia morska', text: await article.textContent('#fact') };
        await tell({ type: 'make-cards', payload: { item } });
        const card = await finished(job => job.kind === 'clip');
        check(card.title === 'Kto zbudował latarnię?', `selected sentence becomes a card (${card.error || card.text})`);
        await tell({ type: 'open-app', page: `/anki?deck=${card.deckId}` });
        const deck = await context.waitForEvent('page', { predicate: page => page.url().includes('/anki'), timeout: 10000 }).catch(() => context.pages().find(page => page.url().includes('/anki')));
        await deck.waitForSelector('.anki-card');
        check(true, 'the deck opens in the app of the same browser');
        await deck.close();

        await tell({ type: 'save-article', tabId: (await tabOf('/artykul')).id, target: 'md' });
        const saved = await finished(job => job.formatLabel === 'MD');
        const files = await control.evaluate(() => browser.downloads.search({}));
        check(saved.status === 'done' && files.length === 1, `article is saved (${saved.error || saved.filename})`);
        check(files[0].state === 'complete' && fs.readFileSync(files[0].filename, 'utf8').includes('Latarnię zbudowali'), 'saved file has the text');

        const slide = await open('/slajd');
        await slide.evaluate(() => scrollTo(0, 500));
        await tell({ type: 'snip', tabId: (await tabOf('/slajd')).id });
        await slide.waitForSelector('#omniconv-area', { state: 'attached' });
        await slide.mouse.move(60, 100);
        await slide.mouse.down();
        await slide.mouse.move(400, 150);
        await slide.mouse.move(760, 190);
        await slide.mouse.up();
        const read = await finished(job => job.kind === 'ocr');
        check(/MITOCHONDRIA\s*PRODUCE\s*ENERGY/.test(read.text), `text is read from the picked area (${read.error || read.text})`);
        check(read.statusText === 'Skopiowano', `text is copied (${read.statusText})`);

        const page = await open('/strumien');
        await page.click('h1');
        await page.waitForFunction(() => window.media.readyState > 2);
        const panel = await context.newPage();
        await panel.setViewportSize({ width: 360, height: 760 });
        await panel.goto(`${ORIGIN}/sidebar.html`);
        await page.bringToFront();
        await panel.waitForSelector('#useFilm:not([hidden])');
        await page.evaluate(() => { window.media.play(); });
        await panel.evaluate(() => document.querySelector('#useFilm').click());
        await panel.waitForFunction(() => /440 Hz/.test(document.querySelector('#listenText')?.textContent), null, { timeout: 20000 });
        await shot(panel, 'listen');
        check(await page.evaluate(() => !window.media.paused && !window.media.muted), 'the film still plays while the panel listens');
        await panel.waitForFunction(() => /0:09|0:1/.test(document.querySelector('#listenState')?.textContent), null, { timeout: 20000 });
        await panel.evaluate(() => document.querySelector('#listenDone').click());
        await panel.waitForFunction(() => document.querySelector('.subject-item small')?.textContent.startsWith('Nagranie'), null, { timeout: 20000 });
        await panel.evaluate(() => {
            document.querySelector('#question').value = 'Co słychać?';
            document.querySelector('#question').dispatchEvent(new Event('input'));
            document.querySelector('#send').click();
        });
        await panel.waitForSelector('.turn .quote');
        check(/^0:0[67]$/.test(await panel.textContent('.quote small')), `answer names the moment of the film (${await panel.textContent('.quote small')})`);

        const popup = await context.newPage();
        await popup.setViewportSize({ width: 380, height: 600 });
        await popup.goto(`${ORIGIN}/popup.html`);
        await popup.waitForSelector('.tab.active');
        await shot(popup, 'popup');
        await control.bringToFront();
        await control.evaluate(async () => {
            const { id } = await browser.windows.getCurrent();
            document.querySelector('h1, h2').addEventListener('click', () => OC.openPanel(id), { once: true });
        });
        await control.click('h1, h2');
        await control.waitForFunction(async () => (await browser.runtime.getContexts({ contextTypes: ['SIDE_PANEL'] })).length === 1, null, { timeout: 10000 });
        check(true, 'side panel opens after a click');
        check(!chrome.errors.length, `no extension errors (${chrome.errors.join('; ')})`);
    } catch (error) {
        console.error(context.pages().map(page => page.url()), JSON.stringify(await jobs().catch(() => [])).slice(0, 900), chrome.errors);
        throw error;
    } finally {
        await chrome.stop();
        app.stop();
        lm.stop();
        site.stop();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
