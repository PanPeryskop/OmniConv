const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5471);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6471);
const ROOT = path.join(__dirname, '..', '..');
const MAKE = `
import os, sys
sys.path.insert(0, os.getcwd())
import pymupdf
from tests.form_files import put, tax_form, word_form
folder = sys.argv[1]
tax_form(f'{folder}/zeznanie.pdf', False)
word_form(f'{folder}/wniosek.docx')
doc = pymupdf.open()
page = doc.new_page()
for row, line in enumerate(['Umowa', 'Ulica: Jasna', 'Kwota zwrotu: 120,50 zł', 'Konto: 61 1090 1014 0000 0712 1981 2874']):
    put(page, 60, 90 + row * 24, line, 12)
doc.save(f'{folder}/umowa.pdf')
`;
const READ = `
import os, sys
sys.path.insert(0, os.getcwd())
from tests.form_files import text_in
sys.stdout.reconfigure(encoding='utf-8')
print(text_in(sys.argv[1]))
`;
const answer = (value, kind, quote) => [{ value, kind, quote, passage: 1 }];
const FOUND = JSON.stringify({
    found: {
        'f5 | C.1. Dane podatnika | 14. Ulica': answer('Jasna', 'text', 'Ulica: Jasna'), 'f15 | D. Zwrot nadpłaty | 24. Kwota zwrotu': answer('120.50', 'number', 'Kwota zwrotu: 120,50 zł'),
        'f16 | D. Zwrot nadpłaty | 25. Uwagi': answer('Zmyślone', 'text', 'Tego nie ma w pliku')
    }
});

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'forms-'));
    execFileSync(PYTHON, ['-c', MAKE, folder], { cwd: ROOT });
    const lm = await startFakeLm({ rules: [{ match: '<fields>', steps: [{ text: FOUND }] }], port: LM_PORT });
    const app = await startApp({ port: PORT, env: { E2E_FOLDER: path.join(folder, 'home'), ...lm.env } });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
        const shot = async name => {
            for (const width of [1280, 390]) {
                await page.setViewportSize({ width, height: width > 500 ? 900 : 844 });
                await page.waitForTimeout(250);
                check(await fits(), `${name} fits in ${width} px`);
                if (!SHOTS) continue;
                for (const theme of ['light', 'dark']) {
                    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                    await page.waitForTimeout(300);
                    await page.screenshot({ path: `${SHOTS}/${name}-${width}-${theme}.png` });
                }
            }
            await page.setViewportSize({ width: 1280, height: 900 });
        };

        await page.goto(`${app.url}/forms`);
        await shot('forms-start');
        await page.setInputFiles('#stepsInput', [path.join(folder, 'zeznanie.pdf'), path.join(folder, 'umowa.pdf')]);
        await page.waitForSelector('#stepsStart:not([disabled])');
        check(/Pliki z odpowiedziami: 1/.test(await page.innerText('#formSources')), 'the second file is a source');
        await page.click('#formDetails');
        await page.waitForSelector('#detailsDialog[open]');
        await page.fill('[name="first_name"]', 'Żaneta');
        await page.fill('[name="surname"]', 'Łącka-Próbna');
        await page.fill('[name="pesel"]', '44051401459');
        await page.fill('[name="street"]', 'Zmyślona');
        await page.fill('[name="iban"]', '61109010140000071219812874');
        await page.click('#detailsSave');
        await page.waitForSelector('#detailsForm [aria-invalid]');
        check(/błędny/.test(await page.innerText('.form-wrong')), 'a wrong number is shown at once');
        await shot('forms-details');
        await page.fill('[name="pesel"]', '44051401458');
        await page.click('#detailsAdd');
        await page.fill('[name="first_name"]', 'Błażej');
        await page.click('#detailsSave');
        await page.waitForSelector('#detailsDialog:not([open])', { state: 'attached' });
        check(await page.locator('#formProfile option').count() === 3 && /Żaneta/.test(await page.locator('#formProfile option:checked').textContent()), 'saved details can be chosen');
        await shot('forms-setup');
        await page.click('#stepsStart');
        await page.waitForSelector('#formsDone:not(.hidden)');
        check(/Znalezione pola: 19/.test(await page.innerText('#formsCount')), 'the fields are counted');
        await shot('forms-done');
        await page.click('#formsReview');
        await page.waitForSelector('.review-sheet i');

        const open = async (label, filter = 'all') => {
            await page.click(`[data-filter="${filter}"]`);
            const row = page.locator('.review-item', { hasText: label }).first();
            if (!await row.evaluate(node => node.classList.contains('is-current'))) await row.locator('.review-row').click();
            await page.waitForTimeout(200);
        };
        await open('14. Ulica', 'unsure');
        const choices = await page.innerText('.review-choices');
        check(/Zmyślona/.test(choices) && /moje dane/.test(choices) && /Jasna/.test(choices) && /umowa\.pdf/.test(choices), 'two sources stand side by side');
        await page.waitForSelector('.review-sheet i');
        check(await page.innerText('#reviewFile') === 'zeznanie.pdf', 'the place in the form is shown first');
        await shot('forms-review');
        await page.click('[data-side="place"]');
        await page.waitForFunction(() => document.getElementById('reviewFile').textContent === 'umowa.pdf' && document.querySelector('.review-sheet i'));
        check(true, 'the place in the source can be shown');
        await page.click('.review-choice:nth-child(2)');
        await page.click('[data-action="accept"]');
        await page.click('#reviewSure');
        await page.waitForSelector('#reviewSure.hidden', { state: 'attached' });
        check(await page.locator('.review-item.is-unsure').count() >= 3, 'account, consent and signature still wait');
        await open('Wyrażam zgodę');
        check(/Niezaznaczone/.test(await page.innerText('.review-item.is-current:not(.is-leaving) .review-value')) && /decydujesz tylko Ty/.test(await page.innerText('.review-item.is-current:not(.is-leaving) .review-reason')), 'a consent is not ticked');
        await shot('forms-consent');
        await page.click('.review-item.is-current:not(.is-leaving) .review-choice:nth-child(1)');
        await page.click('.review-item.is-current:not(.is-leaving) [data-action="accept"]');
        await open('25. Uwagi', 'all');
        check(!/Zmyślone/.test(await page.innerText('.review-list')), 'an answer without a proof is not proposed');
        const [download] = await Promise.all([page.waitForEvent('download'), page.click('#reviewApply')]);
        const made = path.join(folder, 'made.pdf');
        await download.saveAs(made);
        const text = execFileSync(PYTHON, ['-c', READ, made], { cwd: ROOT }).toString();
        check(/zeznanie_wypelniony/.test(download.suggestedFilename()) && /Żaneta/.test(text) && /Jasna/.test(text) && /120,50/.test(text) && !/Zmyślona/.test(text) && !/1090 1014/.test(text), 'only approved answers are in the file');
        await page.click('[data-filter="empty"]');
        await shot('forms-empty');
        await page.goto(`${app.url}/jobs`);
        await shot('forms-jobs');
        await page.goto(`${app.url}/forms`);
        await page.setInputFiles('#stepsInput', path.join(folder, 'wniosek.docx'));
        await page.waitForSelector('#stepsStart:not([disabled])');
        check(await page.locator('#formResult').isHidden(), 'a Word form has no choice of a fixed result');
        await page.click('#stepsStart');
        await page.waitForSelector('#formsDone:not(.hidden)');
        await page.click('#formsReview');
        await page.waitForSelector('.review-excerpt mark');
        await open('PESEL');
        await page.waitForFunction(() => /PESEL: 44051401458/.test(document.querySelector('.review-excerpt').textContent));
        await shot('forms-word');
        await page.click('#reviewSure');
        const [word] = await Promise.all([page.waitForEvent('download'), page.click('#reviewApply')]);
        check(/wniosek_wypelniony.*\.docx/.test(word.suggestedFilename()), 'a Word form gives a Word file');
        for (const lang of ['en', 'de', 'es']) {
            await page.goto(`${app.url}/forms`);
            await page.evaluate(value => i18n.setLanguage ? i18n.setLanguage(value) : null, lang);
            await page.setViewportSize({ width: 390, height: 844 });
            await page.waitForTimeout(200);
            check(await fits(), `the page fits in ${lang}`);
        }
        check(!problems.length, `no page errors ${problems.join('; ')}`);
    } catch (error) {
        console.error(error);
        process.exitCode = 1;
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
