const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5611);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6611);
const ROOT = path.join(__dirname, '..', '..');
const MAKE = `
import json, os, sys
sys.path.insert(0, os.getcwd())
from datetime import date, timedelta
from pathlib import Path
from tests import letter_files as files
from tests.invoice_files import paper_pdf
folder = Path(sys.argv[1])
recent = (date.today() - timedelta(4)).strftime('%d.%m.%Y')
decision = files.DECISION.replace('3 grudnia 2026', recent)
first, second = decision.split('Pouczenie\\n')
for name, text in {'strona-1': first, 'strona-2': second, 'rozne': decision.replace('14 dni', '30 dni'), 'falszywe': files.FAKE, 'nakaz': files.ORDER.replace('1 grudnia 2026', recent), 'obce': files.ENGLISH, 'dwa': 'Finanzamt Musterstadt\\n04.12.2026\\nBescheid\\nGegen diesen Bescheid können Sie innerhalb eines Monats nach Bekanntgabe Einspruch einlegen.\\nBitte zahlen Sie 300,00 EUR bis spätestens 15.01.2099 auf das Konto der Behörde.\\n', 'kwoty': files.DEMAND.replace('W przypadku', 'Kwota do zapłaty: 500,00 zł.\\n\\nW przypadku')}.items():
    (folder / f'{name}.pdf').write_bytes(paper_pdf(text))
row = {f'c{number}': {'value': value, 'kind': 'text', 'unit': '', 'quote': quote, 'passage': 1} for number, (value, quote) in enumerate([
    ('Prezydent Miasta Testowo', 'Prezydent Miasta Testowo'), ('WSL.7140.12.2026', 'Znak sprawy: WSL.7140.12.2026'), ('2030-01-01', 'Termin to 1 stycznia 2030 r.'), ('', ''), ('', ''), ('2030-01-01', 'Masz czas do 1 stycznia 2030 r.'), ('', ''), ('', '')], 1)}
sys.stdout.reconfigure(encoding='utf-8')
print(json.dumps({'reply': json.dumps({'rows': [row]}, ensure_ascii=False)}))
`;
const DOC = `
import sys, docx
sys.stdout.reconfigure(encoding='utf-8')
print('\\n'.join(paragraph.text for paragraph in docx.Document(sys.argv[1]).paragraphs))
`;

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'letters-'));
    const made = JSON.parse(execFileSync(PYTHON, ['-c', MAKE, folder], { cwd: ROOT, encoding: 'utf8' }));
    const file = name => path.join(folder, name);
    const lm = await startFakeLm({ rules: [{ match: '<columns>', steps: [{ text: made.reply }] }], port: LM_PORT });
    const app = await startApp({ port: PORT, env: { E2E_FOLDER: file('home'), ...lm.env } });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = async name => {
            for (const width of [1280, 390]) {
                await page.setViewportSize({ width, height: width > 500 ? 900 : 844 });
                await page.waitForTimeout(250);
                check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} fits in ${width} px`);
                if (!SHOTS) continue;
                for (const theme of ['light', 'dark']) {
                    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                    await page.waitForTimeout(300);
                    await page.screenshot({ path: `${SHOTS}/${name}-${width}-${theme}.png`, fullPage: true });
                }
            }
            await page.setViewportSize({ width: 1280, height: 900 });
        };
        const read = async (...names) => {
            await page.goto(`${app.url}/letters`);
            await page.evaluate(() => sessionStorage.clear());
            await page.reload();
            await page.setInputFiles('#stepsInput', names.map(name => file(`${name}.pdf`)));
            await page.waitForSelector('#stepsStart:not([disabled])');
            await page.click('#stepsStart');
            await page.waitForSelector('#letterView:not(.hidden)');
        };
        const view = () => page.innerText('#letterView');
        const day = back => page.evaluate(days => {
            const date = new Date();
            date.setDate(date.getDate() - days);
            return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
        }, back);
        const receive = async (back, way = 'hand') => {
            await page.selectOption('#letterWay', way);
            await page.fill('#letterDay', await day(back));
            await page.click('text=Policz ostatni dzień');
            await page.waitForSelector('#letterWhen :text("Zmień dzień odbioru")');
        };

        await page.goto(`${app.url}/letters`);
        await page.click('#letterCalc summary');
        await page.fill('#calcStart', '2026-12-11');
        await page.click('#letterCalcForm button[type=submit]');
        await page.waitForSelector('#calcResult .letter-day');
        check(/28 grudnia 2026/.test(await page.innerText('#calcResult')), 'the calculator moves a holiday to the next working day');
        check(/To nie porada prawna/.test(await page.innerText('.letter-note')), 'the note is always there');
        await shot('letters-start');

        await read('strona-1', 'strona-2');
        check(/Decyzja urzędu/.test(await view()) && /Kiedy odebrano to pismo/.test(await view()), 'the page asks for the day of receipt');
        check(/14 dni od odbioru pisma/.test(await page.innerText('#letterWhen')) && !/Ostatni dzień/.test(await view()), 'without the day there is no date');
        check(!/2030/.test(await view()), 'a date made up by the model is nowhere');
        await shot('letters-ask');
        await receive(2);
        check(/Ostatni dzień: /.test(await page.innerText('#letterWhen')) && /art\. 129 § 2 KPA/.test(await view()), 'the day and its basis are shown');
        await shot('letters-dated');
        const [calendar] = await Promise.all([page.waitForEvent('download'), page.click('text=Dodaj do kalendarza')]);
        await calendar.saveAs(file('termin.ics'));
        check(/BEGIN:VALARM/.test(fs.readFileSync(file('termin.ics'), 'utf8')) && /\.ics$/.test(calendar.suggestedFilename()), 'the calendar file has reminders');
        const [draft] = await Promise.all([page.waitForEvent('download'), page.click('text=Szkic odpowiedzi (Word)')]);
        await draft.saveAs(file('szkic.docx'));
        const text = execFileSync(PYTHON, ['-c', DOC, file('szkic.docx')], { encoding: 'utf8' });
        check(/Odwołanie od decyzji/.test(text) && /WSL\.7140\.12\.2026/.test(text) && /\[imię i nazwisko\]/.test(text), 'the draft has facts and blanks');
        await page.click('.letter-facts .invoice-show >> nth=0');
        await page.waitForSelector('.anki-dialog[open] img');
        await page.keyboard.press('Escape');
        await page.reload();
        await page.waitForSelector('#letterView:not(.hidden)');
        check(/Ostatni dzień: /.test(await page.innerText('#letterWhen')), 'the answer is back after a reload');
        check(await page.locator('#letterView a[href^="/forms?file="]').count() === 1, 'a form can be filled next');

        await read('rozne');
        await receive(2);
        check(/Pismo podaje inny termin niż przepisy/.test(await view()) && await page.locator('.letter-terms li').count() === 2, 'the letter and the law are both shown');
        await shot('letters-differs');
        await page.click('text=Zmień dzień odbioru');
        await page.fill('#letterDay', await day(60));
        await page.click('text=Policz ostatni dzień');
        await page.waitForSelector('text=Ten dzień już minął');
        check(/art\. 58 KPA/.test(await view()), 'a missed day is told calmly with a way back');
        await shot('letters-late');

        await read('falszywe');
        check(/Polski urząd podaje zagraniczne konto/.test(await view()) && /Numer weź z innego miejsca/.test(await view()), 'strange things are named');
        check(!/prawdziwe|fałszywe|oszust/i.test(await view()), 'the letter is not judged');
        await shot('letters-strange');

        await read('nakaz');
        check(await page.locator('#letterPlace').count() === 1, 'a payment order asks where it was received');
        await read('kwoty');
        check(/Jest kilka: 412,50 zł; 500,00 zł/.test(await view()), 'two amounts are a choice');
        await page.click('.invoice-choices button >> nth=1');
        await page.click('text=Zapisz i oznacz jako sprawdzone');
        await page.waitForFunction(() => /500,00 zł/.test(document.querySelector('.letter-facts').innerText) && !/Jest kilka/.test(document.querySelector('.letter-facts').innerText));
        await shot('letters-chosen');
        await read('obce');
        check(/Polskie przepisy nie są tu używane/.test(await view()) && !/KPA|KPC/.test(await view()), 'a foreign letter gets no Polish rules');

        await read('dwa');
        check(/15 stycznia 2099/.test(await view()) && /jeszcze termin, którego aplikacja nie umie policzyć/.test(await view()), 'a time that cannot be counted is not hidden by another date');

        for (const [language, word] of [['en', 'Until when'], ['de', 'Bis wann'], ['es', 'Hasta cuándo']]) {
            await page.evaluate(value => i18n.setLanguage(value), language);
            await page.waitForFunction(wanted => [...document.querySelectorAll('.invoice-card h3')].some(node => node.textContent === wanted), word);
            check(!/letters_|\{\w+\}|undefined|NaN/.test(await page.innerText('#toolsArea')), `${language}: every text is translated`);
        }
        check(problems.length === 0, `no page errors ${problems.join(' | ')}`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
        fs.rmSync(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
