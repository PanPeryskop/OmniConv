const { chromium } = require('playwright');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const LECTURE = [
    'Indeks Giniego mierzy niejednorodność klas w węźle drzewa decyzyjnego.',
    'Dla węzła z jedną klasą indeks Giniego wynosi zero.',
    'Przycinanie drzewa usuwa gałęzie, które nie poprawiają dokładności na nowych danych.'
];
const question = (kind, topic, text, answer, quote, extra = {}) => ({ kind, topic, question: text, answer, wrong_options: [], points: [], passage: 1, quote, ...extra });
const json = data => [{ text: JSON.stringify(data) }];
const concepts = ['Drzewo decyzyjne', 'Indeks Giniego', 'Węzeł drzewa', 'Przycinanie drzewa', 'Dokładność', 'Zbiór danych', 'Klasa', 'Gałąź drzewa', 'Algorytm CART', 'Liść'];
const RULES = [
    { match: '<given>', steps: json({ points: [{ number: 1, met: 'yes' }, { number: 2, met: 'no' }], mistakes: [] }) },
    { match: '<explanation>', steps: json({
        statements: [
            { said: 'Indeks mierzy niejednorodność klas', passage: 1, quote: LECTURE[0], fact: 'Indeks Giniego mierzy niejednorodność klas.', verdict: 'right' },
            { said: 'dla jednej klasy wynosi jeden', passage: 1, quote: LECTURE[1], fact: 'Dla jednej klasy wynosi zero.', verdict: 'wrong' }
        ],
        missing: [{ text: 'Nie ma nic o przycinaniu.', passage: 1, quote: LECTURE[2] }], in_material: true, ask: 'Po co przycina się drzewo?'
    }) },
    { match: '<names>', steps: json({ pairs: [] }) },
    { match: '<task>', steps: json({ questions: [
        question('choice', 'Indeks Giniego', 'Ile wynosi indeks Giniego dla jednej klasy?', 'zero', LECTURE[1], { wrong_options: ['jeden', 'dwa', 'pół'] }),
        question('open', 'Przycinanie', 'Po co przycina się drzewo?', 'Żeby usunąć gałęzie, które nie pomagają na nowych danych.', LECTURE[2], { points: ['Usuwa gałęzie.', 'Chodzi o nowe dane.'] })
    ] }) },
    { match: 'Kolokwium', steps: json({ questions: [{ question: 'Po co przycina się drzewo?', topic: 'Przycinanie drzewa' }, { question: 'Podaj wzór indeksu Giniego.', topic: 'Indeks Giniego' }] }) },
    { match: '<material>', steps: json({ concepts: concepts.map(name => ({ name, meaning: `${name}: krótkie wyjaśnienie z wykładu.` })), links: concepts.slice(1).map((name, index) => ({ first: concepts[index % 3], relation: 'korzysta z', second: name })) }) }
];

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'study-'));
    const lecture = path.join(folder, 'wyklad.txt');
    const past = path.join(folder, 'kolos 2025.txt');
    fs.writeFileSync(lecture, LECTURE.join('\n\n'));
    fs.writeFileSync(past, 'Kolokwium. 1. Po co przycina się drzewo? 2. Podaj wzór indeksu Giniego.');
    const lm = await startFakeLm({ rules: RULES, port: 1299 });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5088), env: lm.env });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);

        await page.goto(`${app.url}/chat`);
        await page.setInputFiles('#chatInput', lecture);
        await page.waitForSelector('#libraryTabs [data-tab="study"]');
        await page.click('[data-tab="study"]');
        await shot('study-setup');
        await page.dblclick('#examStart');
        await page.waitForSelector('.study-question textarea');
        check(await page.locator('.study-question').count() === 2, 'the test has both questions');
        check(/Powstało 2 z \d+ pytań/.test(await page.innerText('#studyBody')), 'a shorter test says so');
        const jobs = (await (await page.request.get(`${app.url}/api/jobs`)).json()).data;
        check(await page.locator('#studyList').isHidden() && !JSON.stringify(jobs).includes('"running"'), 'a double click makes one test');
        check(!/Żeby usunąć/.test(await page.innerText('#studyBody')), 'the right answer is not on the page before checking');
        await page.fill('.study-question textarea', 'Usuwa gałęzie');
        await page.click('.study-option:has-text("jeden")');
        await page.waitForTimeout(900);
        await shot('study-test');
        await page.reload();
        await page.waitForSelector('.study-question textarea');
        check(await page.inputValue('.study-question textarea') === 'Usuwa gałęzie', 'typed answers survive a reload');
        check(await page.locator('.study-option input:checked').count() === 1, 'the chosen option survives a reload');
        await page.click('[data-test-check]');
        await page.waitForSelector('.study-score');
        check(/25%/.test(await page.innerText('.study-score')), 'the score is shown');
        check(await page.locator('.study-topics li').count() === 2, 'every topic has its result');
        await shot('study-result');
        await page.click('.study-question .chat-quote');
        await page.waitForSelector('.anki-dialog[open]');
        check(true, 'the source of a question opens');
        await page.click('.anki-dialog[open] [data-close]');
        await page.click('[data-test-cards]');
        await page.waitForURL('**/anki**');
        await page.waitForSelector('.anki-card');
        check(await page.locator('.anki-card').count() === 2, 'weak questions became cards');
        await page.goBack();

        await page.waitForSelector('#studySheets');
        await page.click('[data-sheet="explain"]');
        await page.fill('#explainTopic', 'Indeks Giniego');
        await page.fill('#explainText', 'Indeks mierzy niejednorodność klas, a dla jednej klasy wynosi jeden.');
        await page.click('#explainStart');
        await page.waitForSelector('.study-review.is-bad');
        check(await page.locator('.study-review').count() === 3, 'mistakes, gaps and known facts are shown');
        await shot('study-explain');

        await page.click('[data-sheet="past"]');
        await page.setInputFiles('#pastInput', past);
        await page.waitForSelector('.past-topics li');
        await page.click('.past-topics summary');
        check(await page.locator('.past-topics [data-place]').count() >= 1, 'a topic leads to the lecture');
        await shot('study-past');
        await page.click('[data-past-test]');
        check(await page.isVisible('#examStart') && await page.isChecked('#examLike'), 'a practice test in the same style can be made');

        await page.click('[data-tab="map"]');
        await page.click('#mapDraw');
        await page.waitForSelector('.map-node');
        check(await page.locator('.map-node').count() === concepts.length, 'every concept is on the map');
        const overlap = await page.evaluate(() => {
            const boxes = [...document.querySelectorAll('.map-node rect')].map(rect => rect.getBoundingClientRect());
            return boxes.some((a, i) => boxes.slice(i + 1).some(b => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1));
        });
        check(!overlap, 'concepts do not cover each other');
        await page.click('.map-node:has-text("Indeks")');
        check(/krótkie wyjaśnienie/.test(await page.innerText('#mapConcept')), 'a concept shows its meaning');
        await shot('study-map');
        await page.click('#mapConcept [data-place]');
        await page.waitForSelector('.anki-dialog[open]');
        check(true, 'a concept opens its place');
        await page.click('.anki-dialog[open] [data-close]');

        await page.setViewportSize({ width: 390, height: 800 });
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the map fits a phone');
        await shot('study-map-phone');
        await page.click('[data-tab="study"]');
        await page.click('#studyList [data-study]').catch(() => {});
        await page.waitForSelector('.study-score');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the result fits a phone');
        await shot('study-phone');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
        fs.rmSync(folder, { recursive: true, force: true });
    }
}

main().catch(error => { console.error(error); process.exit(1); });
