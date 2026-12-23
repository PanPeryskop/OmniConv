const path = require('path');
const { startApp, startFakeLm, check, allowExtension } = require('./helpers');
const { startFirefox, sleep, ORIGIN } = require('./firefox');
const { RULES, startFilms } = require('./films');

async function hasSoundCard() {
    const context = new AudioContext();
    Promise.resolve(context.resume()).catch(() => null);
    for (let step = 0; step < 30 && !context.currentTime; step += 1) await new Promise(done => setTimeout(done, 100));
    const works = context.currentTime > 0;
    context.close();
    return works;
}

(async () => {
    const shot = (page, name) => (process.env.E2E_SHOTS ? page.shot(path.join(process.env.E2E_SHOTS, `listen-${name}.png`)) : null);
    const site = await startFilms();
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5317), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5117), env: { ...lm.env, E2E_SPEECH: process.env.E2E_SPEECH || 'fake' } });
    const fx = await startFirefox({ settings: { language: 'pl', theme: process.env.THEME || 'dark', serverUrl: app.url, notifications: false } });
    const text = (panel, selector) => panel.run(query => document.querySelector(query).textContent.trim(), selector);
    const ask = (panel, question) => panel.run(value => {
        document.querySelector('#question').value = value;
        document.querySelector('#question').dispatchEvent(new Event('input'));
        document.querySelector('#send').click();
    }, question);
    try {
        await fx.control.run(async url => { await fetch(`${url}/api/jobs`, { credentials: 'include' }); }, app.url);
        await allowExtension(app, ORIGIN);
        const page = await fx.open(`${site.url}/strumien`);
        await page.activate();
        await page.until(() => window.media.readyState > 2);
        const panel = await fx.open(`${fx.base}/sidebar.html`);
        await panel.size(360, 760);
        await page.activate();
        await panel.until(() => document.querySelector('.subject-title')?.textContent === 'Film o tonie');
        await panel.until(() => !document.querySelector('#useFilm').hidden);
        check(await text(panel, '#useFilm') === 'Posłuchaj filmu', 'a film without a file is offered for listening');
        const playFilm = async () => {
            await page.run(() => window.media.play());
            await panel.click('#useFilm');
            await panel.until(() => /Słucham · 0:0[4-9]/.test(document.querySelector('#listenState').textContent));
            await panel.until(() => document.querySelector('#listenText').textContent.length > 10);
            await shot(panel, 'on');
            check(process.env.FILM || /4[234]0 Hz/.test(await text(panel, '#listenText')), `words appear while the film plays (${await text(panel, '#listenText')})`);
            await page.run(() => window.media.pause());
            await panel.until(() => /Czekam na film/.test(document.querySelector('#listenHint').textContent));
            const before = await text(panel, '#listenState');
            await page.run(() => { window.media.currentTime = 11; return window.media.play(); });
            await panel.until(old => document.querySelector('#listenState').textContent !== old, before);
            await panel.until(() => document.querySelector('.subject-item small')?.textContent.startsWith('Nagranie'));
            check(await panel.run(() => document.querySelector('#listen').hidden && document.querySelectorAll('.subject-item').length === 1 && document.querySelector('#otherTab').hidden), 'the film is kept by itself when it ends');
            await shot(panel, 'kept');
            const kept = await fx.control.run(async () => Object.values(await browser.storage.session.get()).find(value => value.items)?.items[0]);
            check(kept.anchors.length === 2 && Math.abs(kept.anchors[1][1] - 11) < 1, `a jump in the film is remembered (${JSON.stringify(kept.anchors)})`);
            if (process.env.FILM) return false;
            await ask(panel, 'Co słychać?');
            await panel.until(() => document.querySelector('.turn .quote'));
            check(/^0:1[234]$/.test(await text(panel, '.quote small')), `quote names the moment (${await text(panel, '.quote small')})`);
            await panel.click('.quote');
            check(await page.until(() => window.media.currentTime > 10 && !window.media.paused), 'quote plays the film from that moment');
            return true;
        };
        const sound = await page.run(hasSoundCard);
        if (!sound) console.log('  skipped - playing the film, this computer has no sound card');
        if (sound && !await playFilm()) return;

        const direct = await fx.open(`${site.url}/plik`);
        await direct.activate();
        if (sound) {
            await panel.until(() => !document.querySelector('#newChat').hidden);
            await panel.click('#newChat');
        }
        await panel.until(() => document.querySelector('#useFilm').textContent.trim() === 'Zapytaj o film' && !document.querySelector('#useFilm').hidden);
        await panel.click('#useFilm');
        await panel.until(() => document.querySelector('.subject-item small')?.textContent === 'Nagranie');
        await ask(panel, 'Co słychać?');
        await panel.until(() => /Słucham nagrania: 40%/.test(document.querySelector('.turn-state')?.textContent));
        await panel.until(() => document.querySelector('.turn .quote'));
        check(true, 'a film kept as a file is read whole, without playing');
        await panel.click('.quote');
        check(await direct.until(() => !window.media.paused), 'its quote plays the film too');

        const article = await fx.open(`${site.url}/artykul`);
        await article.activate();
        await article.run(() => getSelection().selectAllChildren(document.querySelector('#fact')));
        const make = () => fx.control.run(async () => {
            const [tab] = (await browser.tabs.query({})).filter(item => item.url.endsWith('/artykul'));
            const selected = await browser.scripting.executeScript({ target: { tabId: tab.id }, func: () => String(getSelection()) });
            return browser.runtime.sendMessage({ type: 'make-cards', payload: { item: { kind: 'selection', url: tab.url, title: tab.title, text: selected[0].result } } });
        });
        const finished = async id => {
            for (let attempt = 0; attempt < 100; attempt += 1) {
                const job = await fx.control.run(async wanted => (await browser.storage.local.get('jobs')).jobs.find(item => item.id === wanted), id);
                if (['done', 'error'].includes(job.status)) return job;
                await sleep(200);
            }
            throw new Error('No card');
        };
        const card = await finished(await make());
        check(card.title === 'Kto zbudował latarnię?' && card.statusText === 'Dodane fiszki: 1', `selected sentence becomes a card (${card.error || card.text})`);
        const again = await finished(await make());
        check(again.statusText === 'Ta fiszka jest już w talii' && again.deckId === card.deckId, 'the same sentence is not added twice');
        const popup = await fx.open(`${fx.base}/popup.html`);
        await popup.size(380, 600);
        await popup.click('.tab[data-tab="queue"]');
        await popup.until(() => document.querySelectorAll('.job').length === 2);
        await shot(popup, 'card');
        await popup.click('.job [title="Otwórz talię"]');
        const deck = await fx.findTab(url => url.startsWith(`${app.url}/anki`));
        await deck.until(() => document.querySelectorAll('.anki-card').length === 1);
        await deck.click('.anki-card [data-toggle]');
        const link = await deck.until(() => document.querySelector('.anki-card-source a')?.href);
        check(link.startsWith(`${site.url}/artykul#:~:text=Latarni%C4%99%20zbudowali`), `card links to the sentence (${link})`);
        await shot(deck, 'deck');
        await deck.run(() => {
            const field = document.querySelector('.anki-card textarea');
            field.value = 'Kto postawił latarnię?';
            field.dispatchEvent(new Event('input', { bubbles: true }));
        });
        await sleep(3500);
        const decks = await deck.run(async () => (await (await fetch('/api/anki/decks')).json()).data.decks);
        check(decks.length === 1 && decks[0].id === card.deckId && decks[0].cards === 1, `an edited card stays in the same deck (${JSON.stringify(decks)})`);
        await article.run(() => { document.querySelector('#fact').textContent = 'Latarnię zbudowali w 1867 roku dwaj bracia z Gdańska. Jej wieża ma 27 metrów.'; getSelection().selectAllChildren(document.querySelector('#fact')); });
        await finished(await make());
        await deck.run(() => document.dispatchEvent(new Event('visibilitychange')));
        await deck.until(() => document.querySelectorAll('.anki-card').length === 2);
        check(await deck.run(() => document.querySelector('.anki-card').textContent.includes('Kto postawił latarnię?')), 'a new card joins the deck that is open');
        const errors = fx.logs.filter(entry => entry.level === 'error' && /moz-extension/.test(JSON.stringify(entry.stackTrace || '')));
        check(!errors.length, `no extension errors (${errors.map(entry => entry.text).join('; ')})`);
    } catch (error) {
        console.error((await fx.contexts()).map(item => item.url), app.child.logs().slice(-1500));
        console.error(fx.logs.map(entry => entry.text).slice(-10));
        throw error;
    } finally {
        await fx.stop();
        app.stop();
        lm.stop();
        site.stop();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
