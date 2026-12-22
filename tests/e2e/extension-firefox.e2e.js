const fs = require('fs');
const http = require('http');
const path = require('path');
const { startApp, startFakeLm, check, FIXTURES, allowExtension } = require('./helpers');
const { startFirefox, sleep, ORIGIN } = require('./firefox');

const FACT = 'Latarnię zbudowali w 1867 roku dwaj bracia z Gdańska.';
const FILLER = 'Wybrzeże jest zimą długie i ciche, a łodzie rybackie wypływają z portu przed świtem. '.repeat(6);
const ARTICLE = `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Latarnia morska</title></head><body>
<nav><ul><li><a href="/">Strona główna portalu z wiadomościami</a></li></ul></nav>
<div class="cookie-banner"><p>Używamy ciasteczek, aby poprawić działanie strony.</p></div>
<div class="page"><div class="content">
<h1>Latarnia morska</h1><p>${FILLER}</p>
<h2>Historia</h2><p>${FACT.replace('dwaj bracia', '<b>dwaj</b> <a href="#b">bracia</a><sup><a href="#1">[1]</a></sup>')} ${FILLER}</p>
<ul><li>wieża<ul><li>cegła</li></ul></li><li>światło</li></ul>
<h2>Wymiary</h2><table><tr><th>Część</th><th>Metry</th></tr><tr><td>Wieża</td><td>27</td></tr></table>
<p>Wzór to <math alttext="E=mc^2"><mi>E</mi></math> i *gwiazdka*.</p><p style="display:none">Ukryty akapit, którego nie widać na stronie.</p>
<p>${FILLER}</p></div></div>
<aside><p>Zobacz też inne polecane artykuły z naszego portalu.</p></aside><footer><p>Wszelkie prawa zastrzeżone przez portal.</p></footer></body></html>`;
const FILES = `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Materiały do zajęć</title></head><body><main><h1>Materiały</h1>
<p><a href="/a.pdf">Wykład pierwszy</a> <a href="/b.pdf?x=1">Wykład drugi</a> <a href="/notatki.txt">Notatki</a> <a href="/slajdy.pptx">Slajdy</a> <a href="/oceny.xlsx">Oceny</a> <a href="/mod/resource/view.php?id=5">Skrypt<span class="accesshide"> Plik</span></a> <a href="/inna">Inna strona</a></p></main></body></html>`;
const BIG = '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Slajd</title></head><body style="margin:0"><p style="font:700 34px Arial;margin:120px 80px">MITOCHONDRIA PRODUCE ENERGY</p></body></html>';
const answer = (text, passage, quote) => ({ text: JSON.stringify({ found: true, overview: false, answer: text, quotes: quote ? [{ passage, quote }] : [] }) });
const RULES = [
    { match: '<question>\\s*Kto ', steps: [answer('Zbudowali ją **dwaj bracia**:\n- w 1867 roku\n- wzór \\(H_{2}O\\) <img src=x onerror=alert(1)>\n3. trzeci\n  - w środku\n4. czwarty', 2, FACT)] },
    { match: '<question>\\s*Co ', steps: [answer('Tu są oba źródła.')] }
];

function startSite() {
    const pdf = fs.readFileSync(path.join(FIXTURES, 'pe_test.pdf'));
    const pages = { '/artykul': ARTICLE, '/pliki': FILES, '/slajd': BIG };
    const server = http.createServer((req, res) => {
        const { pathname } = new URL(req.url, 'http://x');
        if (pages[pathname]) return res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "default-src 'self'; style-src-attr 'unsafe-inline'" }).end(pages[pathname]);
        if (/\.pdf$/.test(pathname)) return res.writeHead(200, { 'Content-Type': 'application/pdf' }).end(pdf);
        if (pathname === '/mod/resource/view.php') return res.writeHead(303, { Location: '/pluginfile.php/7/skrypt.pdf' }).end();
        if (pathname === '/notatki.txt') return res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' }).end(`${FACT} ${FILLER}`);
        return res.writeHead(404).end();
    });
    return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${server.address().port}`, stop: () => server.close() })));
}

const jobs = control => control.run(async () => (await browser.storage.local.get('jobs')).jobs || []);

async function finished(control, match) {
    for (let attempt = 0; attempt < 200; attempt++) {
        const job = (await jobs(control)).find(match);
        if (job && ['done', 'error'].includes(job.status)) return job;
        await sleep(200);
    }
    throw new Error(`No finished job: ${JSON.stringify(await jobs(control)).slice(0, 600)}`);
}

async function background(fx, page, name) {
    const before = new Set((await fx.contexts()).map(item => item.context));
    await fx.control.run(async url => { await browser.tabs.create({ url, active: false }); }, `${fx.base}/${name}`);
    for (;;) {
        const found = (await fx.contexts()).find(item => !before.has(item.context) && item.url.endsWith(name));
        if (found) return fx.tabOf(found.context);
        await sleep(100);
    }
}

async function popup(fx, page) {
    await page.activate();
    const shown = await background(fx, page, 'popup.html');
    await shown.size(380, 600);
    return shown;
}

(async () => {
    const shot = (page, name) => (process.env.SHOTS ? page.shot(path.join(process.env.SHOTS, `firefox-${name}.png`)) : null);
    const site = await startSite();
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5315), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5115), env: lm.env });
    const fx = await startFirefox({ settings: { language: 'pl', theme: process.env.THEME || 'dark', serverUrl: app.url, notifications: false } });
    const { control } = fx;
    try {
        const article = await fx.open(`${site.url}/artykul`);
        await article.activate();
        const panel = await background(fx, article, 'sidebar.html');
        await panel.size(360, 760);
        await panel.until(() => document.querySelector('.subject-title')?.textContent === 'Latarnia morska');
        await panel.until(() => /czeka na zgodę/.test(document.querySelector('#offlinePill:not([hidden])')?.textContent));
        check(true, 'panel says that the extension waits for permission');
        await allowExtension(app, ORIGIN);
        check(await panel.run(() => document.querySelectorAll('#suggestions .pill').length === 4 && document.querySelector('#send').disabled), 'panel offers example questions for the open page');
        await shot(panel, 'panel-1');
        await panel.run(() => {
            const field = document.querySelector('#question');
            field.value = 'Kto zbudował latarnię?';
            field.dispatchEvent(new Event('input'));
            document.querySelector('#send').click();
        });
        await panel.until(() => document.querySelector('.turn .quote'));
        const shown = await panel.run(() => ({ text: document.querySelector('.answer').textContent, items: document.querySelectorAll('.answer li').length, numbers: [...document.querySelectorAll('.answer ol li')].map(item => item.value).join(), sub: document.querySelector('.formula sub')?.textContent, images: document.querySelectorAll('.answer img').length, place: document.querySelector('.quote small').textContent }));
        check(shown.text.includes('dwaj bracia') && shown.items === 5 && shown.numbers === '3,0,4' && shown.sub === '2' && shown.images === 0, 'answer is formatted and stays plain text');
        check(shown.place === 'Historia', `quote names the heading (${shown.place})`);
        await shot(panel, 'panel-2');
        await panel.click('.quote');
        check(await article.until(() => CSS.highlights.has('omniconv-quote')), 'quote is highlighted on the page');
        check(await article.run(() => getComputedStyle(document.body, '::highlight(omniconv-quote)').backgroundColor) === 'rgb(255, 214, 10)', 'highlight has a color despite the rules of the page');
        check(await article.run(() => [...CSS.highlights.get('omniconv-quote')][0].toString().replace(/\s+/g, ' ')) === FACT.replace('bracia', 'bracia[1]').slice(0, -1), 'highlight covers the whole sentence');

        const files = await fx.open(`${site.url}/pliki`);
        await files.activate();
        await panel.until(() => !document.querySelector('#otherTab').hidden);
        check(await panel.run(() => document.querySelector('#otherTitle').textContent) === 'Materiały do zajęć', 'panel notices another page');
        await panel.run(() => {
            document.querySelector('#otherTab').click();
            document.querySelector('#question').value = 'Co jest w obu miejscach?';
            document.querySelector('#question').dispatchEvent(new Event('input'));
            document.querySelector('#send').click();
        });
        await panel.until(() => document.querySelectorAll('.turn .turn-actions').length === 2);
        check(await panel.run(() => document.querySelectorAll('.subject-item small').length === 2 && [...document.querySelectorAll('.subject-item small')].every(item => /znaków/.test(item.textContent))), 'both pages are read for the second question');
        const stored = await control.run(async () => Object.values(await browser.storage.session.get()).find(value => value.turns));
        check(stored.turns.length === 2 && !stored.job, 'conversation is kept for the window');

        let menu = await popup(fx, article);
        await menu.until(() => document.querySelectorAll('#pageActions .action').length === 3);
        check(await menu.run(() => document.querySelector('.tab.active').dataset.tab === 'tools' && document.querySelectorAll('#saveChips .chip').length === 4), 'popup opens on the page tab when there is no media');
        await shot(menu, 'popup-page');
        await menu.run(() => [...document.querySelectorAll('#saveChips .chip')].find(chip => chip.textContent === 'MD').click());
        const saved = await finished(control, job => job.formatLabel === 'MD');
        check(saved.status === 'done', `article is saved (${saved.error || 'ok'})`);
        const text = fs.readFileSync(saved.localPath, 'utf8');
        const wanted = ['# Latarnia morska', '## Historia', '**dwaj** bracia z', '- wieża\n    - cegła', '| Wieża | 27 |', '\\\\(E=mc^2\\\\)', '\\*gwiazdka\\*'];
        check(wanted.every(part => text.includes(part)), `article keeps its structure (${wanted.filter(part => !text.includes(part)).join(' | ') || 'all parts'})`);
        check(!/ciasteczek|polecane|zastrzeżone|Strona główna|Ukryty|\[1\]/.test(text), 'menus, banners and hidden text are left out');
        await menu.run(() => {
            document.querySelector('.tab[data-tab="tools"]').click();
            [...document.querySelectorAll('#saveChips .chip')].find(chip => chip.textContent === 'EPUB').click();
        });
        const book = await finished(control, job => job.formatLabel === 'EPUB');
        check(book.status === 'done' && fs.readFileSync(book.localPath).subarray(0, 2).toString() === 'PK', `article is saved as EPUB (${book.error || book.filename})`);
        await menu.close();

        menu = await popup(fx, files);
        await menu.until(() => !document.querySelector('#filesBox').hidden);
        await menu.click('#filesHead');
        const rows = await menu.run(() => [...document.querySelectorAll('.file-row:not(.all)')].map(row => row.textContent));
        check(JSON.stringify(rows) === JSON.stringify(['Wykład pierwszyPDF', 'Wykład drugiPDF', 'NotatkiTXT', 'SlajdyPPTX', 'OcenyXLSX', 'Skrypt']), `files are listed (${rows.join(', ')})`);
        const pick = names => menu.run(wantedNames => {
            for (const name of wantedNames) [...document.querySelectorAll('.file-row')].find(row => row.textContent.startsWith(name)).querySelector('input').click();
            return [...document.querySelectorAll('#filesActions button')].filter(button => !button.disabled).map(button => button.textContent);
        }, names);
        check((await pick(['Oceny'])).join() === 'Pobierz', 'a spreadsheet can only be downloaded');
        check((await pick(['Oceny', 'Slajdy'])).join() === 'Zapytaj,Fiszki,Pobierz', 'slides can be asked about and made into flashcards');
        check((await pick(['Slajdy', 'Wykład pierwszy', 'Skrypt'])).join() === 'Zapytaj,Fiszki,Połącz PDF-y,Pobierz', 'PDF files can be merged');
        await shot(menu, 'popup-files');
        await menu.run(() => [...document.querySelectorAll('#filesActions button')].find(button => button.textContent === 'Połącz PDF-y').click());
        const merge = await fx.findTab(url => url.startsWith(`${app.url}/pdf`));
        check(await merge.until(() => document.body.innerText.includes('skrypt.pdf') && document.body.innerText.includes('a.pdf')), 'merge opens with both files');
        await merge.close();
        await menu.run(() => {
            document.querySelector('.tab[data-tab="tools"]').click();
            [...document.querySelectorAll('#filesActions button')].find(button => button.textContent === 'Fiszki').click();
        });
        const cards = await fx.findTab(url => url.startsWith(`${app.url}/anki`));
        check(await cards.until(() => document.querySelectorAll('.anki-source').length === 2), 'flashcards open with both files');
        await cards.close();
        await menu.close();

        await article.activate();
        await panel.click('#openInApp');
        const chat = await fx.findTab(url => url.startsWith(`${app.url}/chat`));
        check(await chat.until(() => [...document.querySelectorAll('#chatSources .anki-source-name')].map(item => item.textContent).join() === 'Latarnia morska.md,Materiały do zajęć.md'), 'conversation sources open in the app');
        await chat.close();

        const slide = await fx.open(`${site.url}/slajd`);
        await slide.activate();
        menu = await popup(fx, slide);
        await menu.until(() => document.querySelectorAll('#pageActions .action').length === 3);
        await menu.run(() => { [...document.querySelectorAll('#pageActions .action')].pop().click(); });
        await slide.until(() => document.querySelector('#omniconv-area'));
        await slide.drag([60, 100], [760, 180]);
        const read = await finished(control, job => job.kind === 'ocr');
        check(read.status === 'done' && /MITOCHONDRIA\s*PRODUCE\s*ENERGY/.test(read.text), `text is read from the picked area (${read.error || read.text})`);
        check(!await slide.run(() => Boolean(document.querySelector('#omniconv-area'))), 'picker is gone afterwards');

        const pdf = await fx.open(`${site.url}/a.pdf`);
        await pdf.activate();
        menu = await popup(fx, pdf);
        await menu.until(() => !document.querySelector('#view-file').hidden && document.querySelectorAll('#fileActions .action').length === 4);
        await shot(menu, 'popup-file');
        check(await menu.run(() => document.querySelector('#fileActions .action').textContent) === 'Zapytaj o ten plik', 'a PDF tab offers questions');
        await menu.close();
        const errors = fx.logs.filter(entry => entry.level === 'error' && String(entry.source?.realm || '') && /moz-extension/.test(JSON.stringify(entry.stackTrace || '')));
        check(!errors.length, `no extension errors (${errors.map(entry => entry.text).join('; ')})`);
    } catch (error) {
        console.error('jobs', JSON.stringify((await jobs(control).catch(() => [])).map(job => [job.kind, job.formatLabel, job.status, job.error])));
        console.error('tabs', (await fx.contexts()).map(item => item.url));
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
