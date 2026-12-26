const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON, ROOT } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5481);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6481);
const MAKE = `
import sys
sys.path.insert(0, sys.argv[2])
from docx import Document
from tests.fakes.translation_files import sheet_file, word_file
word_file(sys.argv[1] + '/umowa.docx')
sheet_file(sys.argv[1] + '/koszty.xlsx')
doc = Document()
line = doc.add_paragraph('LICZBA: do 5 stycznia zapłać ')
line.add_run('150 zł').bold = True
line.add_run(' na konto biura.')
for text in ('POMIJA to zdanie, bo model nie odpowiada.', 'Kot śpi na dachu.', 'Najemca płaci czynsz.'):
    doc.add_paragraph(text)
doc.save(sys.argv[1] + '/pismo.docx')
from tests.fakes import page_files
for name, data in (('umowa.pdf', page_files.data_of(page_files.contract(2))), ('zdjecie.jpg', page_files.picture_of(page_files.contract(), kind='JPEG')), ('skan.pdf', page_files.data_of(page_files.scan_of(page_files.contract())))):
    with open(sys.argv[1] + '/' + name, 'wb') as file:
        file.write(data)
`;

const TEXTS = [
    ['notatki.md', '# Kot *mały*\n\nKot pije mleko.\n'],
    ['strona.html', '<!DOCTYPE html><html lang="pl"><title>Kot</title><p>Kot <b>mały</b> śpi.</p></html>'],
    ['napisy.srt', '1\n00:00:01,000 --> 00:00:04,000\nKot pije mleko.\n']
];

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'translate-'));
    execFileSync(PYTHON, ['-c', MAKE, folder, ROOT]);
    TEXTS.forEach(([name, text]) => fs.writeFileSync(path.join(folder, name), text));
    const lm = await startFakeLm({ port: LM_PORT });
    const app = await startApp({ port: PORT, env: { E2E_FOLDER: path.join(folder, 'home'), ...lm.env } });
    const browser = await chromium.launch();
    try {
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
        const shot = async name => {
            for (const width of [1280, 390]) {
                await page.setViewportSize({ width, height: 900 });
                await page.waitForTimeout(100);
                if (!await fits()) console.log(await page.evaluate(() => [...document.querySelectorAll('body *')].filter(node => node.getBoundingClientRect().right > innerWidth + 1).slice(0, 8).map(node => `${node.tagName}.${node.className} ${Math.round(node.getBoundingClientRect().right)}`)));
                check(await fits(), `${name} fits in ${width} px`);
                if (!SHOTS) continue;
                for (const theme of ['light', 'dark']) {
                    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                    await page.waitForTimeout(300);
                    await page.screenshot({ path: `${SHOTS}/${name}-${width}-${theme}.png`, fullPage: true });
                }
            }
            await page.setViewportSize({ width: 1280, height: 900 });
        };

        await page.goto(`${app.url}/glossaries`);
        await page.fill('#glossaryName', 'Umowy');
        const rows = page.locator('.glossary-term');
        await rows.nth(0).locator('[name=term]').fill('najemca');
        await rows.nth(0).locator('[name=translation]').fill('tenant');
        await rows.nth(1).locator('[name=term]').fill('OmniConv');
        await rows.nth(1).locator('[type=checkbox]').check();
        await shot('glossary');
        await page.click('#glossaryForm [type=submit]');
        await page.waitForFunction(() => document.querySelector('#glossarySelect').selectedOptions[0].text === 'Umowy (2)');
        check(true, 'a glossary is saved');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', path.join(folder, 'pismo.docx'));
        await page.click('#formatGrid [data-format=translate]');
        await page.waitForSelector('#translateOptions .step-form');
        check(await page.inputValue('#translateOptions [data-option=target] select') === 'pl', 'the language of the page is chosen first');
        await page.selectOption('#translateOptions [data-option=target] select', 'en');
        await page.selectOption('#translateOptions [data-option=glossary] select', { label: 'Umowy' });
        await page.click('#translateOptions summary');
        await shot('options');
        await page.click('#convertBtn');
        await page.waitForSelector('#downloadSection:not(.hidden)');
        check((await page.innerText('#outputFilename')).startsWith('pismo_tlumaczenie.docx'), 'the result has a clear name');
        check((await page.innerText('#resultNote')).includes('Miejsca do sprawdzenia: 3'), 'the number of doubts is told');
        await shot('result');

        await page.click('#resultReviews a');
        await page.waitForSelector('.review-item.is-current:not(.is-leaving) .review-value');
        check(await page.locator('.review-value .review-tag').count() === 2, 'marks are shown as small labels');
        check((await page.innerText('.review-item.is-current:not(.is-leaving) .review-reason')).includes('Liczby'), 'the reason is told');
        await shot('review');
        await page.click('.review-item.is-current:not(.is-leaving) [data-action=edit]');
        await page.fill('.review-item.is-current:not(.is-leaving) textarea', 'By 5 January pay <1>150 zł</1> to the office account.');
        await page.click('.review-item.is-current:not(.is-leaving) [data-action=save]');
        const [download] = await Promise.all([page.waitForEvent('download'), page.click('#reviewApply')]);
        check(download.suggestedFilename().startsWith('pismo_tlumaczenie'), 'the corrected file is saved');

        await page.goto(`${app.url}/glossaries`);
        await page.waitForFunction(() => document.querySelector('#memoryCount').textContent.includes(': 1.'));
        check(true, 'the corrected sentence is remembered');
        await page.click('#memoryClear');
        await page.waitForFunction(() => document.querySelector('#memoryClear').disabled);

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [path.join(folder, 'pismo.docx'), path.join(folder, 'umowa.docx')]);
        await page.selectOption('.file-group-select', 'translate');
        await page.waitForSelector('.file-group-options .step-form');
        await page.selectOption('.file-group-options [data-option=target] select', 'en');
        await shot('batch');
        await page.click('#batchActions .btn-primary');
        await page.waitForSelector('#batchComplete:not(.hidden)');
        check(await page.locator('.file-item-status.done').count() === 2, 'many files are translated at once');
        check(await page.locator('.file-item-actions a[href^="/review/"]').count() === 1, 'places to check are linked');
        await shot('batch-done');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', [...TEXTS.map(([name]) => name), 'koszty.xlsx'].map(name => path.join(folder, name)));
        check(await page.locator('.file-group').count() === 4, 'pages, sheets, subtitles and notes have their own groups');
        for (const select of await page.locator('select.file-group-select').all()) await select.selectOption('translate', { force: true });
        await page.waitForFunction(() => document.querySelectorAll('.file-group-options .step-form').length === 4);
        for (const select of await page.locator('.file-group-options [data-option=target] select').all()) await select.selectOption('en');
        await shot('batch-texts');
        await page.click('#batchActions .btn-primary');
        await page.waitForSelector('#batchComplete:not(.hidden)');
        check(await page.locator('.file-item-status.done').count() === 4, 'pages, sheets, subtitles and notes are translated');
        for (const [language, word] of [['de', 'Übersetzung'], ['es', 'Traducción'], ['en', 'Translation']]) {
            await page.evaluate(value => i18n.setLanguage(value), language);
            await page.waitForFunction(value => document.querySelector('.file-group-select').selectedOptions[0].text === value, word);
            await shot(`batch-texts-${language}`);
        }
        await page.evaluate(() => i18n.setLanguage('pl'));
        await page.goto(`${app.url}/about`);
        await shot('about');

        const choose = async (name, output, form) => {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', path.join(folder, name));
            await page.click('#formatGrid [data-format=translate]');
            await page.waitForSelector('#translateOptions .step-form');
            await page.selectOption('#translateOptions [data-option=target] select', 'en');
            const outputs = await page.locator('#translateOptions [data-option=output] option').evaluateAll(found => found.map(option => option.value));
            await page.selectOption('#translateOptions [data-option=output] select', output);
            check(await page.inputValue('#translateOptions [data-option=target] select') === 'en', 'choosing the file kind keeps the language');
            if (form) await page.selectOption('#translateOptions [data-option=form] select', form);
            return outputs;
        };
        const translate = async (stem, extension) => {
            const name = `${stem}.${extension}`;
            await page.click('#convertBtn');
            await page.waitForSelector('#downloadSection:not(.hidden)', { timeout: 90000 });
            const made = await page.innerText('#outputFilename');
            check(new RegExp(`^${stem}(_\\d+)?\\.${extension}\\b`).test(made), `${name} is made`);
        };
        check((await choose('umowa.pdf', 'docx')).join() === 'pdf,docx', 'a PDF becomes a PDF or Word');
        check((await page.locator('#translateOptions [data-option=form] option').evaluateAll(found => found.map(option => option.value))).join() === 'same,below,beside', 'Word has its own arrangements');
        await page.waitForSelector('#translateOptions .preset-hint');
        await shot('pdf-options');
        for (const language of ['en', 'de', 'es', 'pl']) {
            await page.evaluate(value => i18n.setLanguage(value), language);
            await shot(`pdf-options-${language}`);
        }
        await translate('umowa_tlumaczenie', 'docx');
        check((await page.innerText('#resultNote')).length > 20, 'the simple layout is told');
        await shot('pdf-word-result');
        await choose('umowa.pdf', 'pdf', 'pages');
        check(await page.locator('#translateOptions .preset-hint:visible').count() === 0, 'a PDF needs no extra models');
        await translate('umowa_tlumaczenie', 'pdf');
        check((await choose('zdjecie.jpg', 'picture')).join() === 'docx,pdf,picture', 'a photo becomes Word, a PDF or the same picture');
        await shot('photo-options');
        await translate('zdjecie_tlumaczenie', 'jpg');
        await choose('zdjecie.jpg', 'docx');
        await translate('zdjecie_tlumaczenie', 'docx');
        await page.click('#resultReviews a');
        await page.waitForSelector('.review-item.is-current:not(.is-leaving)');
        await page.waitForTimeout(1500);
        await shot('photo-review');
        await page.goto(app.url);
        await page.setInputFiles('#fileInput', ['umowa.pdf', 'skan.pdf', 'zdjecie.jpg'].map(name => path.join(folder, name)));
        await page.locator('.file-group-select').first().selectOption('translate');
        await page.locator('select.file-group-select').last().selectOption('translate');
        await page.waitForFunction(() => document.querySelectorAll('.file-group-options .step-form').length === 2);
        for (const select of await page.locator('.file-group-options [data-option=target] select').all()) await select.selectOption('en');
        await shot('batch-pages');
        await page.click('#batchActions .btn-primary');
        await page.waitForSelector('#batchComplete:not(.hidden)', { timeout: 120000 });
        check(await page.locator('.file-item-status.done').count() === 3, 'PDF files, scans and photos are translated at once');

        await page.goto(`${app.url}/recipes`);
        await page.waitForFunction(() => document.querySelector('#recipeAdd')?.querySelector('[value=translate]'));
        await page.selectOption('#recipeAdd', 'translate');
        await page.waitForSelector('.recipe-step[data-step=translate]');
        if (!await page.locator('.recipe-step details[open]').count()) await page.click('.recipe-step summary');
        await shot('recipe');
        check(problems.length === 0, `no errors on the pages ${problems.join('; ')}`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().then(() => process.exit(0)).catch(error => {
    console.error(error);
    process.exit(1);
});
