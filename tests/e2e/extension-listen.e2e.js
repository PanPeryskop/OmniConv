const fs = require('fs');
const http = require('http');
const path = require('path');
const { startApp, startFakeLm, check, allowExtension } = require('./helpers');
const { startFirefox, sleep, ORIGIN } = require('./firefox');

const FILM = process.env.FILM ? fs.readFileSync(process.env.FILM) : tone(16, 440);
const TYPE = process.env.FILM ? 'video/webm' : 'audio/wav';
const FACT = 'Latarnię zbudowali w 1867 roku dwaj bracia z Gdańska.';
const HEARD = 'W sekundzie 6 słychać ton 440 Hz.';
const answer = (text, quote) => ({ text: JSON.stringify({ found: true, overview: false, answer: text, quotes: [{ passage: 1, quote }] }) });
const RULES = [
    { match: '<question>\\s*Co słychać', steps: [answer('Słychać ton.', HEARD)] },
    { match: 'Latarnię zbudowali', steps: [{ text: JSON.stringify({ cards: [{ front: 'Kto zbudował latarnię?', back: 'Dwaj bracia z Gdańska', quote: FACT, passage: 1 }] }) }] }
];

function tone(seconds, frequency, rate = 22050) {
    const sound = Buffer.alloc(44 + seconds * rate * 2);
    sound.write('RIFF', 0);
    sound.writeUInt32LE(sound.length - 8, 4);
    sound.write('WAVEfmt ', 8);
    [[16, 16, 4], [1, 20, 2], [1, 22, 2], [rate, 24, 4], [rate * 2, 28, 4], [2, 32, 2], [16, 34, 2]].forEach(([value, at, size]) => sound.writeUIntLE(value, at, size));
    sound.write('data', 36);
    sound.writeUInt32LE(sound.length - 44, 40);
    for (let index = 0; index < seconds * rate; index += 1) sound.writeInt16LE(Math.round(Math.sin(2 * Math.PI * frequency * index / rate) * 9000), 44 + index * 2);
    return sound;
}

const film = source => `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Film o tonie</title></head><body><h1>Film o tonie</h1><p>Opis filmu, który jest na tej stronie i ma kilka słów więcej.</p><div id="box"></div>
<script>const media = document.createElement('video'); media.controls = true; const show = src => { media.src = src; document.querySelector('#box').attachShadow({ mode: 'open' }).append(media); };
${source}; window.media = media;</script></body></html>`;

function serve(pages) {
    const server = http.createServer((req, res) => {
        const { pathname } = new URL(req.url, 'http://x');
        if (pathname.startsWith('/film.')) return res.writeHead(200, { 'Content-Type': TYPE, 'Content-Length': FILM.length }).end(FILM);
        const page = pages[pathname];
        return page ? res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(page()) : res.writeHead(404).end();
    });
    return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${server.address().port}`, stop: () => server.close() })));
}

(async () => {
    const shot = (page, name) => (process.env.E2E_SHOTS ? page.shot(path.join(process.env.E2E_SHOTS, `listen-${name}.png`)) : null);
    const other = await serve({});
    const extension = process.env.FILM ? 'webm' : 'wav';
    const site = await serve({
        '/strumien': () => film(`fetch('/film.${extension}').then(res => res.blob()).then(blob => show(URL.createObjectURL(blob)))`),
        '/plik': () => film(`show('${other.url}/film.${extension}')`),
        '/artykul': () => `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Latarnia morska</title></head><body><h1>Latarnia</h1><p id="fact">${FACT}</p><p>${'Wybrzeże jest zimą długie i ciche. '.repeat(20)}</p></body></html>`
    });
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
        await page.run(() => window.media.play());
        await panel.click('#useFilm');
        await panel.until(() => /Słucham · 0:0[4-9]/.test(document.querySelector('#listenState').textContent));
        await panel.until(() => document.querySelector('#listenText').textContent.length > 10);
        await shot(panel, 'on');
        check(process.env.FILM || (await text(panel, '#listenText')).includes('440 Hz'), `words appear while the film plays (${await text(panel, '#listenText')})`);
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
        if (process.env.FILM) return;
        await ask(panel, 'Co słychać?');
        await panel.until(() => document.querySelector('.turn .quote'));
        check(/^0:1[234]$/.test(await text(panel, '.quote small')), `quote names the moment (${await text(panel, '.quote small')})`);
        await panel.click('.quote');
        check(await page.until(() => window.media.currentTime > 10 && !window.media.paused), 'quote plays the film from that moment');

        const direct = await fx.open(`${site.url}/plik`);
        await direct.activate();
        await panel.until(() => !document.querySelector('#newChat').hidden);
        await panel.click('#newChat');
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
        other.stop();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
