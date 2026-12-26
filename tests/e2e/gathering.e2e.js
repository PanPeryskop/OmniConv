const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium, devices } = require('playwright');
const { PYTHON, answerDialogs, startApp, startFakeLm, check } = require('./helpers');

const ROOT = path.resolve(__dirname, '../..');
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
const ENGINE = 'Sprawność silnika Carnota zależy tylko od temperatur obu zbiorników.';
const GROUP = 'Grupa badana musi liczyć co najmniej 60 osób i być dobrana losowo.';
const RETURN = 'Zwrot kaucji następuje w ciągu 30 dni od zdania mieszkania.';
const RULES_OF_HEAT = Array.from({ length: 12 }, (_, index) => `Zasada ${'abcdefghijkl'[index].repeat(4)}owa opisuje zjawisko ${'mnoprstuwxyz'[index].repeat(5)}ne w gazach.`);
const SPOKEN = [ENGINE, GROUP, RETURN, ...RULES_OF_HEAT];
const OWN = ['gr. badana: dobór losowy', 'Zwrot kaucji następuje w ciągu 14 dni od zdania mieszkania.', 'bilans energii U = Q + W'];
const nothing = { line: 0, quote: '', verdict: 'missing', lacking: '' };
const fact = said => ({ passage: 1, quote: said, sentence: said });
const RULES = [
    { match: '^<material>\\s*1\\. Sprawność silnika Carnota(?!.*<question>)', steps: [text({ facts: SPOKEN.map((sentence, index) => ({ number: index + 1, sentence, kind: index < 3 ? 'condition' : 'rule', weight: index < 3 ? 3 : 2 })) })] },
    { match: '^<material>.*<question>\\s*1\\. Sprawność silnika Carnota', steps: [{ ...text({ facts: [{ number: 1, ...nothing }, { number: 2, line: 1, quote: 'gr. badana: dobór losowy', verdict: 'partly', lacking: 'co najmniej 60 osób' }, ...[3, 4, 5, 6].map(number => ({ number, ...nothing }))] }), delay: 1 }] },
    { match: '^<material>.*<question>\\s*1\\. Zasada', steps: [text({ facts: [1, 2, 3, 4, 5, 6].map(number => ({ number, ...nothing })) })] },
    { match: '^<material>.*<question>\\s*(?:Zasada|Sprawność silnika)', steps: [text(nothing)] },
    { match: '^<first>.*Zwrot kaucji.*30 dni.*<second>', steps: [text({ first_about: 'x', second_about: 'x', first_value: '30 dni', second_value: '14 dni', verdict: 'conflict' })] },
    { match: '^<first>.*Zwrot kaucji.*14 dni.*<second>', steps: [text({ how_both_could_be_true: '', both_can_be_true: false })] },
    { match: '^<outline>\\s*\\S.*Nowe|^<outline>.*<question>', steps: [text({ question: 'Próba kontrolna', scope: 'one_topic', terms: ['próba', 'kontrola', 'grupa', 'badanie', 'osoby', 'wiek', 'recenzent', 'szkoła'] })] },
    { match: '^<outline>\\s*Wymagania', steps: [text({ facts: [{ number: 1, section: 'Zebranie danych' }] })] },
    { match: '^<material>\\s*1\\. Próba kontrolna', steps: [text({ sections: [{ title: 'Wymagania', facts: [1] }, { title: 'Ocena pracy', facts: [2] }], intro: [{ text: 'Próba kontrolna ma liczyć czterdzieści osób.', facts: [1] }] })] },
    { match: '^<material>.*zebrana w szkole.*<question>', steps: [text({ facts: [fact(SCHOOL)] })] },
    { match: '^<material>.*recenzent odrzuci.*<question>', steps: [text({ facts: [fact(CONTROL), fact(REVIEW)] })] },
    { match: 'Sentence: Bilet', steps: [text({ first_about: 'x', second_about: 'y', first_value: '40 zł', second_value: '25 zł', verdict: 'other_scope' })] },
    { match: '^<first>\\s*File: Regulamin.*30 dni.*<second>', steps: [text({ first_about: 'x', second_about: 'x', first_value: '30 dni', second_value: '14 dni', verdict: 'conflict' })] },
    { match: '^<first>\\s*File: Umowa.*14 dni.*<second>', steps: [text({ how_both_could_be_true: '', both_can_be_true: false })] },
    { match: '^<document>.*Próba losowa', steps: [text({ kind: 'article', authors: [{ given: 'Anna', family: 'Kowalska' }, { given: 'Jan', family: 'Nowak' }], editors: [], title: 'Próba losowa w badaniach', container: 'Przegląd Badań', publisher: 'PWN', place: '', edition: '', year: '2021', volume: '12', issue: '3', pages: '45-58' })] },
    { match: '^<document>.*Zapiski', steps: [text({ kind: 'other', authors: [], editors: [], title: '', container: '', publisher: '', place: '', edition: '', year: '', volume: '', issue: '', pages: '' })] },
    { match: '1\\. Entropia', steps: [text({ items: [{ number: 1, weight: 3, label: '', short: 'Entropia to miara nieuporządkowania układu.' }, { number: 2, weight: 2, label: '', short: '' }, { number: 3, weight: 3, label: '', short: '' }] })] },
    { match: '<material>\\s*\\d+\\. ', steps: [text({ items: [] })] },
];

const PAPER = 'Przegląd Badań, tom 12, nr 3, 2021, s. 45-58\nDOI: 10.1234/pb.2021.45\n\nPróba losowa w badaniach\n\nAnna Kowalska, Jan Nowak\n\nStreszczenie. Artykuł opisuje dobór osób.';

function physics() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'physics-'));
    execFileSync(PYTHON, ['-c', 'import sys; from tests.gathering_files import physics_pdf; open(sys.argv[1], "wb").write(physics_pdf())', path.join(folder, 'a.pdf')], { cwd: ROOT, stdio: 'ignore' });
    return fs.readFileSync(path.join(folder, 'a.pdf'));
}

function spoken() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'spoken-'));
    execFileSync(PYTHON, ['-c', 'import json, sys, pymupdf; doc = pymupdf.open(); doc.new_page().insert_htmlbox((50, 50, 550, 750), "".join(f"<p>{line}</p>" for line in json.loads(sys.argv[2]))); doc.save(sys.argv[1])', path.join(folder, 'a.pdf'), JSON.stringify(SPOKEN)], { cwd: ROOT, stdio: 'ignore' });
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

async function gaps(page, url, name, library) {
    await page.goto(`${url}/chat?library=${library}&tab=gather&gather=gaps`);
    const body = page.locator('#gatherBody');
    const mine = file => page.locator('.gather-role', { hasText: file }).locator('[data-mine]');
    const need = () => page.locator('#gatherNeed').innerText();
    if (name === 'desktop') {
        await page.waitForSelector('#gatherStart:not([disabled])');
        check(await mine('termo.txt').isChecked() && !await mine('wykład termo.pdf').isChecked(), `${name}: the notes are guessed`);
        await mine('termo.txt').focus();
        await page.keyboard.press('Space');
        check(/Zaznacz co najmniej jeden plik/.test(await need()) && await page.isDisabled('#gatherStart'), `${name}: notes are needed`);
        await page.keyboard.press('Space');
        await mine('wykład termo.pdf').check();
        check(/Zostaw co najmniej jeden plik/.test(await need()) && await page.isDisabled('#gatherStart'), `${name}: material is needed`);
        await mine('wykład termo.pdf').uncheck();
        await page.shot('gaps-setup');
        await page.click('#gatherStart');
        await page.waitForFunction(() => /Szukam w notatkach/.test(document.querySelector('#gatherState').textContent));
        await page.click('#gatherStop');
        await page.waitForSelector('#gatherBody [data-gather-again]');
        await page.click('#gatherBody [data-gather-again]');
    }
    await page.waitForSelector('.gather-gap');
    check(/Sprawdzono: 15\. Masz: 0\. Częściowo: 1\. Brakuje: 13\. Inaczej niż w materiale: 1/.test(await body.innerText()), `${name}: one sentence says how it went`);
    const missing = page.locator('section', { has: page.locator('h3', { hasText: 'Brakuje' }) });
    check(await missing.locator('> .gather-gaps > .gather-gap').count() === 10 && await missing.locator('details:not([open]) .gather-gap').count() === 3 && /Pozostałe: 3/.test(await missing.locator('summary').innerText()), `${name}: ten gaps are shown and the rest is under a button`);
    check(await missing.locator('.gather-gap').first().innerText().then(said => said.includes('Carnota')), `${name}: the most important gap comes first`);
    check(await page.locator('.gather-lacking', { hasText: 'co najmniej 60 osób' }).count() === 1, `${name}: what is only partly written is named`);
    check((await page.locator('.gather-pair mark').allInnerTexts()).join() === '14 dni,30 dni', `${name}: another value is shown apart`);
    const engine = page.locator('.gather-gap', { hasText: 'Carnota' });
    if (name === 'desktop') {
        await engine.locator('[data-tick]').focus();
        await Promise.all([page.waitForResponse(response => response.url().endsWith('/tick')), page.keyboard.press('Space')]);
        for (const format of ['pdf', 'docx']) {
            const [download] = await Promise.all([page.waitForEvent('download'), page.click(`[data-print="${format}"]`)]);
            check(download.suggestedFilename().endsWith(`.${format}`), `${name}: the gaps are saved as ${format}`);
        }
    }
    check(await engine.locator('[data-tick]').isChecked() && await page.locator('.gather-gap.is-done').count() === 1, `${name}: the tick is kept`);
    check(await page.fits(), `${name}: the gaps fit the screen`);
    await page.shot('gaps');
    await engine.locator('.note-place').click();
    await page.waitForSelector('.anki-dialog[open] img');
    check(await page.locator('.anki-dialog img').evaluate(async image => { await image.decode(); return decodeURIComponent(image.src).includes('Carnota') && image.naturalWidth > 0; }), `${name}: a click opens the page of the lecture`);
    await page.click('.anki-dialog [data-close]');
    await page.locator('.gather-gap', { hasText: 'Grupa badana' }).locator('.note-place', { hasText: 'termo.txt' }).last().click();
    await page.waitForSelector('.anki-dialog[open] mark');
    check((await page.textContent('.anki-dialog mark')).includes('dobór losowy'), `${name}: a click opens the line of the notes`);
    await page.click('.anki-dialog [data-close]');
}

async function references(page, url, name, library) {
    await page.goto(`${url}/chat?library=${library}&tab=gather&gather=refs`);
    if (name === 'desktop') {
        await page.waitForSelector('#gatherStart:not([disabled])');
        await page.click('#gatherStart');
    }
    const rows = page.locator('.refs-entry');
    await rows.first().waitFor();
    const said = () => page.innerText('[data-refs-list]');
    if (name === 'desktop') {
        const text = await said();
        check(await rows.count() === 2 && text.includes('Kowalska, A. i Nowak, J. (2021). Próba losowa w badaniach. Przegląd Badań, 12(3), 45–58. https://doi.org/10.1234/pb.2021.45'), `${name}: the entry has everything from the file (${text.slice(0, 160)})`);
        check(/Wpisz tytuł/.test(await rows.nth(1).innerText()) && await rows.nth(1).locator('[data-refs-pick]').isDisabled(), `${name}: a file without a title waits for it`);
        await rows.nth(1).locator('summary').click();
        await page.shot('references-form');
        await rows.nth(1).locator('[name="title"]').fill('Zapiski z badań');
        await rows.nth(1).locator('[name="authors"]').fill('Zając, Ewa; Lis, Jan');
        await rows.nth(1).locator('[name="year"]').fill('2020');
        await rows.nth(1).locator('button[type="submit"]').click();
        await page.waitForFunction(() => /Na liście: 2 z 2/.test(document.querySelector('[data-refs-count]').textContent));
        check((await said()).includes('Zając, E. i Lis, J. (2020). Zapiski z badań.'), `${name}: an entry can be completed`);
        await page.selectOption('[data-cite="style"]', 'ieee');
        await page.waitForFunction(() => document.querySelector('[data-refs-list]').textContent.includes('[1]'));
        const numbered = await said();
        check(numbered.includes('[2] A. Kowalska i J. Nowak, “Próba losowa w badaniach,” Przegląd Badań, t. 12, nr 3, s. 45–58, 2021'), `${name}: the style can be changed (${numbered.slice(0, 160)})`);
        const [file] = await Promise.all([page.waitForEvent('download'), page.click('[data-print="bib"]')]);
        check(file.suggestedFilename().endsWith('.bib') && /@article\{kowalska2021proba/.test(fs.readFileSync(await file.path(), 'utf8')), `${name}: BibTeX is saved`);
        await page.click('[data-refs-copy]');
        await page.waitForSelector('.toast');
    } else check(/\[1\] E\. Zając/.test(await said()), `${name}: corrections and the style stay`);
    check(await page.fits(), `${name}: the bibliography fits the screen`);
    await page.shot('references');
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
        const heat = await collection(desktop, app.url, 'Termodynamika', [['wykład termo.pdf', 'application/pdf', spoken()], ['termo.txt', 'text/plain', Buffer.from(OWN.join('\n'))]]);
        await gaps(desktop, app.url, 'desktop', heat);
        const mobile = await pageFor(browser, 'phone', phone, 'light');
        await readySheet(mobile, app.url, 'phone', course);
        await checks(mobile, app.url, 'phone');
        await topicPage(mobile, app.url, 'phone', thesis);
        await gaps(mobile, app.url, 'phone', heat);
        const papers = await collection(desktop, app.url, 'Artykuły', [['pb.txt', 'text/plain', Buffer.from(PAPER)], ['luźne.txt', 'text/plain', Buffer.from('Zapiski bez strony tytułowej.')]]);
        await references(desktop, app.url, 'desktop', papers);
        await references(mobile, app.url, 'phone', papers);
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
