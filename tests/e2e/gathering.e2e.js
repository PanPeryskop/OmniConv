const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium, devices } = require('playwright');
const { answerDialogs, startApp, startFakeLm, check } = require('./helpers');

const ROOT = path.resolve(__dirname, '../..');
const PYTHON = process.env.E2E_PYTHON || 'python';
const text = value => ({ text: JSON.stringify(value) });
const NOTES = [
    'Entropia to, jak już mówiliśmy, miara nieuporządkowania układu.', 'Prąd elektryczny to uporządkowany ruch ładunków.', 'Napięcie w gniazdku wynosi 230 V.',
    ...Array.from({ length: 90 }, (_, index) => `Stała materiałowa numer ${index + 101} dla próbki z laboratorium wynosi ${index + 12},5 kg i zależy od temperatury otoczenia oraz od wilgotności powietrza w pomieszczeniu.`)
].join('\n');
const SHOP = 'Klient może odstąpić od umowy w ciągu 14 dni od jej podpisania.';
const TERMS = 'Od umowy klient może odstąpić w ciągu 30 dni od podpisania.';
const PRICES = [['Bilet normalny do zoo kosztuje 40 zł.', 'Bilet ulgowy do zoo kosztuje 25 zł.']];
const CONTROL = 'Próba kontrolna ma liczyć czterdzieści osób i musi być dobrana wiekiem.';
const REVIEW = 'Bez próby kontrolnej recenzent odrzuci wnioski z badania.';
const SCHOOL = 'Próba kontrolna została zebrana w szkole w Lublinie.';
const fact = said => ({ passage: 1, quote: said, sentence: said });
const RULES = [
    { match: '^<outline>\\s*\\S.*Nowe|^<outline>.*<question>', steps: [text({ question: 'Próba kontrolna', scope: 'one_topic', terms: ['próba', 'kontrola', 'grupa', 'badanie', 'osoby', 'wiek', 'recenzent', 'szkoła'] })] },
    { match: '^<outline>\\s*Wymagania', steps: [text({ facts: [{ number: 1, section: 'Zebranie danych' }] })] },
    { match: '^<material>\\s*1\\. Próba kontrolna', steps: [text({ sections: [{ title: 'Wymagania', facts: [1] }, { title: 'Ocena pracy', facts: [2] }], intro: [{ text: 'Próba kontrolna ma liczyć czterdzieści osób.', facts: [1] }] })] },
    { match: '^<material>.*zebrana w szkole.*<question>', steps: [text({ facts: [fact(SCHOOL)] })] },
    { match: '^<material>.*recenzent odrzuci.*<question>', steps: [text({ facts: [fact(CONTROL), fact(REVIEW)] })] },
    { match: 'Sentence: Bilet', steps: [text({ first_about: 'x', second_about: 'y', first_value: '40 zł', second_value: '25 zł', verdict: 'other_scope' })] },
    { match: '^<first>\\s*File: Regulamin.*30 dni.*<second>', steps: [text({ first_about: 'x', second_about: 'x', first_value: '30 dni', second_value: '14 dni', verdict: 'conflict' })] },
    { match: '^<first>\\s*File: Umowa.*14 dni.*<second>', steps: [text({ how_both_could_be_true: '', both_can_be_true: false })] },
    { match: '1\\. Entropia', steps: [text({ items: [{ number: 1, weight: 3, label: '', short: 'Entropia to miara nieuporządkowania układu.' }, { number: 2, weight: 2, label: '', short: '' }, { number: 3, weight: 3, label: '', short: '' }] })] },
    { match: '<material>\\s*\\d+\\. ', steps: [text({ items: [] })] },
];

function physics() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'physics-'));
    execFileSync(PYTHON, ['-c', 'import sys; from tests.gathering_files import physics_pdf; open(sys.argv[1], "wb").write(physics_pdf())', path.join(folder, 'a.pdf')], { cwd: ROOT, stdio: 'ignore' });
    return fs.readFileSync(path.join(folder, 'a.pdf'));
}

async function collection(page, url, title, files) {
    const ids = [];
    for (const [name, mimeType, buffer] of files) {
        const made = await page.request.post(`${url}/api/anki/sources`, { multipart: { file: { name, mimeType, buffer } } });
        ids.push((await made.json()).data.file_id);
    }
    return (await (await page.request.post(`${url}/api/library`, { data: { title, file_ids: ids } })).json()).data.id;
}

async function pageFor(browser, name, options, theme = 'dark') {
    const page = await (await browser.newContext({ ...options, locale: 'pl-PL', acceptDownloads: true })).newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await answerDialogs(page);
    await page.addInitScript(value => { localStorage.setItem('lang', 'pl'); localStorage.setItem('theme-preference', value); }, theme);
    page.shot = step => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `gathering-${name}-${step}.png`), fullPage: !step.startsWith('sheet') || name === 'desktop' && step === 'sheet' });
    page.fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    page.problems = errors;
    return page;
}

async function sheet(page, url, name, library) {
    await page.goto(`${url}/chat?library=${library}&tab=gather`);
    if (name === 'desktop') await page.waitForSelector('#gatherStart:not([disabled])');
    if (name === 'desktop') {
        check(await page.locator('#gatherFileList input').count() === 2, `${name}: files can be chosen`);
        await page.click('#gatherStart');
    }
}

async function readySheet(page, url, name, library) {
    await sheet(page, url, name, library);
    if (name !== 'desktop') await page.waitForSelector('#gatherBody:not(.hidden)');
    await page.waitForFunction(() => /Mieści się|Nie mieści/.test(document.querySelector('[data-fit]')?.textContent || ''));
    const body = page.locator('#gatherBody');
    check(await body.locator('sup', { hasText: '-27' }).count() === 1 && await body.locator('.gather-formula').count() === 1, `${name}: indexes and a fraction look like in the file`);
    check(await body.locator('.gather-item', { hasText: 'Entropia to miara nieuporządkowania' }).count() === 1, `${name}: a long sentence is shorter`);
    check(/Mieści się na kartce/.test(await body.locator('[data-fit]').innerText()), `${name}: the first choice fits`);
    check(await page.fits(), `${name}: the sheet fits the screen`);
    await page.shot('sheet');
    await body.locator('.gather-item', { hasText: 'Entropia' }).locator('.note-place').click();
    await page.waitForSelector('.anki-dialog[open] mark');
    check((await page.textContent('.anki-dialog mark')).includes('Entropia'), `${name}: a click opens the place`);
    await page.click('.anki-dialog [data-close]');
}

async function choosing(page, name) {
    const fit = page.locator('[data-fit]');
    await page.evaluate(() => document.querySelectorAll('[data-pick]').forEach(box => { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }));
    await page.waitForFunction(() => /Nie mieści/.test(document.querySelector('[data-fit]').textContent));
    check(await page.isDisabled('[data-print="pdf"]'), `${name}: too many items cannot be printed`);
    const over = Number((await fit.innerText()).match(/(\d+)$/)[1]);
    const before = await page.locator('[data-pick]:checked').count();
    await page.shot('sheet-over');
    await page.click('[data-fit-trim]');
    await page.waitForFunction(() => /^Mieści/.test(document.querySelector('[data-fit]').textContent));
    check(before - await page.locator('[data-pick]:checked').count() === over, `${name}: exactly the counted items are removed`);
    for (const format of ['pdf', 'docx']) {
        const [download] = await Promise.all([page.waitForEvent('download'), page.click(`[data-print="${format}"]`)]);
        check(download.suggestedFilename().endsWith(`.${format}`), `${name}: ${format} is saved`);
    }
}

async function checks(page, url, name) {
    await page.goto(`${url}/chat?tab=gather&gather=check`);
    if (name === 'desktop') {
        await page.waitForSelector('#gatherStart:not([disabled])');
        check(await page.locator('#libraryTabs button:visible').count() === 2 && await page.isHidden('[data-gather="sheet"]'), `${name}: all files can be compared`);
        await page.click('#gatherStart');
    }
    await page.waitForSelector('.gather-pair');
    const pairs = page.locator('.gather-pair');
    check(await pairs.count() === 1 && (await pairs.locator('mark').allInnerTexts()).sort().join() === '14 dni,30 dni', `${name}: only the true difference is shown, side by side`);
    check(/Lista może być niepełna/.test(await page.innerText('#gatherBody')), `${name}: the list does not promise too much`);
    check(await page.fits(), `${name}: the pairs fit the screen`);
    await page.shot('check');
    await pairs.locator('.note-place', { hasText: 'Regulamin' }).click();
    await page.waitForSelector('.anki-dialog[open] mark');
    check((await page.textContent('.anki-dialog mark')).includes('30 dni'), `${name}: a click opens the place of the difference`);
    await page.click('.anki-dialog [data-close]');
}

async function topicPage(page, url, name, library) {
    await page.goto(`${url}/chat?library=${library}&tab=gather&gather=topic`);
    const body = page.locator('#gatherBody');
    if (name === 'desktop') {
        await page.waitForSelector('#gatherTopic');
        check(await page.isDisabled('#gatherStart'), `${name}: a topic is needed`);
        await page.fill('#gatherTopic', 'Próba kontrolna w akustyce');
        await page.press('#gatherTopic', 'Enter');
        await page.waitForSelector('.gather-fact');
        check(await body.locator('h3').allInnerTexts().then(titles => titles.join()) === 'Wymagania,Ocena pracy', `${name}: the page has sections`);
        check(/akustyce/.test(await body.innerText()), `${name}: a word that no file has is named`);
        const added = (await (await page.request.post(`${url}/api/anki/sources`, { multipart: { file: { name: 'Nowe.txt', mimeType: 'text/plain', buffer: Buffer.from(SCHOOL) } } })).json()).data.file_id;
        const known = (await (await page.request.get(`${url}/api/library/${library}`)).json()).data.files.map(file => file.file_id);
        await page.request.put(`${url}/api/library/${library}`, { data: { file_ids: [...known, added] } });
        await body.locator('[data-gather-again]').click();
    }
    await page.waitForSelector('.gather-fresh');
    check(await page.locator('.gather-fresh').count() === 1 && /Nowe od ostatniego razu: 1/.test(await body.innerText()), `${name}: what came from the new file is marked`);
    check(await page.locator('.gather-fact').count() === await page.locator('.gather-fact:has(.note-place)').count(), `${name}: every sentence has a place`);
    check(await page.fits(), `${name}: the page fits the screen`);
    await page.shot('topic');
    await page.locator('.gather-fact', { hasText: 'recenzent' }).locator('.note-place').click();
    await page.waitForSelector('.anki-dialog[open] mark');
    check((await page.textContent('.anki-dialog mark')).includes('recenzent'), `${name}: a click opens the place of the sentence`);
    await page.click('.anki-dialog [data-close]');
}

(async () => {
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 6152), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5152), env: lm.env });
    const browser = await chromium.launch();
    try {
        const { defaultBrowserType, ...phone } = devices['iPhone 13'];
        const desktop = await pageFor(browser, 'desktop', { viewport: { width: 1280, height: 900 } });
        await desktop.goto(`${app.url}/chat`);
        const course = await collection(desktop, app.url, 'Fizyka', [['wykład.pdf', 'application/pdf', physics()], ['notatki.txt', 'text/plain', Buffer.from(NOTES)]]);
        await readySheet(desktop, app.url, 'desktop', course);
        await choosing(desktop, 'desktop');
        await collection(desktop, app.url, 'Sklep', [['Umowa.txt', 'text/plain', Buffer.from(`${SHOP}\n${PRICES[0][0]}`)], ['Regulamin.txt', 'text/plain', Buffer.from(`${TERMS}\n${PRICES[0][1]}`)]]);
        await checks(desktop, app.url, 'desktop');
        const thesis = await collection(desktop, app.url, 'Praca', [['Konsultacje.txt', 'text/plain', Buffer.from(`${CONTROL}\n${REVIEW}`)]]);
        await topicPage(desktop, app.url, 'desktop', thesis);
        const mobile = await pageFor(browser, 'phone', phone, 'light');
        await readySheet(mobile, app.url, 'phone', course);
        await checks(mobile, app.url, 'phone');
        await topicPage(mobile, app.url, 'phone', thesis);
        for (const page of [desktop, mobile]) check(!page.problems.length, page.problems.join('; ') || 'no errors');
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
})().catch(error => {
    console.error(error);
    process.exit(1);
});
