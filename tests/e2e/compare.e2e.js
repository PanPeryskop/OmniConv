const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = `
import sys
sys.path.insert(0, '.')
from tests import contract_files as files
folder = sys.argv[1]
old = files.contract(20)
new = files.changed(old, ['percent', 'fee', 'must', 'cell_price', 'removed', 'moved', 'place'])
files.pdf(old, f'{folder}/umowa-1.pdf')
files.pdf(new, f'{folder}/umowa-2.pdf', size=10)
files.pdf(files.changed(old, ['place']), f'{folder}/umowa-3.pdf')
small = files.Contract(blocks=[('text', 'Umowa o dzieło nr 7'), ('text', 'Kara umowna wynosi 5% wartości zlecenia za każdy dzień zwłoki.'), ('text', 'Strony ustalają zasady wspólnej pracy w biurze.')])
files.pdf(small, f'{folder}/mala.pdf', size=14, header=False)
files.scan(files.pdf(files.Contract(blocks=[(kind, text.replace('5%', '15%')) for kind, text in small.blocks]), f'{folder}/spare.pdf', size=14, header=False), f'{folder}/skan.pdf')
open(f'{folder}/a.txt', 'w', encoding='utf-8').write('Termin zapłaty wynosi 14 dni.')
open(f'{folder}/b.html', 'w', encoding='utf-8').write('<p>Termin zapłaty wynosi 30 dni.</p>')
`;
const says = sentence => [{ text: JSON.stringify({ sentence }) }];

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'compare-'));
    execFileSync(PYTHON, ['-c', MAKE, folder]);
    const file = name => path.join(folder, name);
    const lm = await startFakeLm({ rules: [{ match: 'only in the older version: 5%', steps: says('Kara umowna wynosi 15% zamiast 5%.') }, { match: 'only in the older version: 48', steps: says('Wynagrodzenie zmieniono z 48 500,00 zł na 46 500,00 zł.') }, { match: '<difference>', steps: says('Ta zmiana jest bezpieczna i bez znaczenia.') }], port: Number(process.env.FAKE_LM_PORT || 1287) });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5087), env: { ...lm.env, CUDA_VISIBLE_DEVICES: '-1', OCR_DEVICE: 'cpu' } });
    const browser = await chromium.launch();
    try {
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        page.on('response', response => { if (response.status() >= 400 && response.url().includes('/api/')) problems.push(`${response.status()} ${response.url()}`); });
        await answerDialogs(page);
        const shot = async name => { if (SHOTS) { await page.waitForTimeout(700); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
        const compare = async (...names) => {
            await page.goto(`${app.url}/compare`);
            for (const name of names) await page.setInputFiles('#compareInput', file(name));
            await page.waitForSelector('#compareResult:not(.hidden)', { timeout: 120000 });
        };
        const group = name => page.locator(`[data-group="${name}"] [data-change]`);

        await compare('umowa-1.pdf', 'umowa-2.pdf');
        check(await group('important').count() === 5 && await group('words').count() === 1 && await group('layout').count() === 1, 'the changes are in groups');
        check(/7 zmian: ważne: 5, słowa: 1, tylko układ: 1/.test(await page.innerText('#compareSummary')), 'the summary names the groups');
        check(await page.locator('[data-group="layout"][open]').count() === 0, 'the layout is folded');
        const first = group('important').filter({ hasText: '15%' });
        check(/5%\s*→\s*15%/.test(await first.innerText()), 'an important change shows both values');
        await first.scrollIntoViewIfNeeded();
        await page.waitForFunction(() => [...document.querySelectorAll('.is-full.is-current img, .is-full img')].filter(image => image.complete && image.naturalWidth).length > 1);
        check(await first.locator('.compare-crop').count() === 2 && await first.locator('.compare-crop i').count() >= 2, 'both pages are cut out next to the change');
        await page.waitForSelector('.compare-about');
        check(await page.locator('.compare-about').count() === 2 && !/bezpieczna|bez znaczenia/.test(await page.innerText('#compareList')), 'only checked sentences are shown');
        check(await page.locator('#compareDescribe.hidden').count() === 1, 'the changes are described once');
        await shot('compare-described');
        await page.click('#compareNext');
        await page.click('#compareNext');
        check(await page.locator('#compareView i.is-current').count() > 0 && /2 \/ 7/.test(await page.innerText('#comparePlace')), 'the arrows show the change in the document');
        await shot('compare-document');

        for (const [format, sign] of [['docx', 'PK'], ['pdf', '%PDF']]) {
            const [download] = await Promise.all([page.waitForEvent('download'), page.click(`#compareSave_${format}`)]);
            const target = file(`lista.${format}`);
            await download.saveAs(target);
            check(download.suggestedFilename() === `umowa-2_zmiany.${format}` && fs.readFileSync(target).toString('latin1').startsWith(sign), `the list is saved as ${format}`);
            if (SHOTS) fs.copyFileSync(target, path.join(SHOTS, `lista.${format}`));
        }

        await page.click('#compareSwap');
        await page.waitForFunction(() => /15%\s*→\s*5%/.test(document.getElementById('compareList').innerText));
        check(!/15% zamiast 5%/.test(await page.innerText('#compareList')), 'swapped sides do not keep old sentences');
        await page.reload();
        await page.waitForSelector('#compareResult:not(.hidden)');
        check(/15%\s*→\s*5%/.test(await page.innerText('#compareList')), 'the result is still there after a reload');

        for (const theme of ['dark', 'light']) {
            await page.emulateMedia({ colorScheme: theme });
            await page.evaluate(name => { document.documentElement.dataset.theme = name; }, theme);
            await page.setViewportSize({ width: 390, height: 800 });
            await page.evaluate(() => scrollTo(0, document.getElementById('compareSummary').getBoundingClientRect().top + scrollY - 90));
            await shot(`compare-phone-${theme}`);
            check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `the list fits on a phone (${theme})`);
            await page.setViewportSize({ width: 1280, height: 900 });
            await shot(`compare-${theme}`);
        }

        await compare('umowa-1.pdf', 'umowa-3.pdf');
        check(/Nie znaleziono zmian w liczbach, datach i warunkach\. Sprawdź też listę słów\./.test(await page.innerText('#compareHint')), 'no important changes are said carefully');
        await shot('compare-none');
        await compare('umowa-1.pdf', 'umowa-1.pdf');
        check(/Nie znaleziono różnic w tekście/.test(await page.innerText('#compareSummary')), 'the same files have no differences');

        await compare('a.txt', 'b.html');
        check(/14 dni\s*→\s*30 dni/.test(await page.innerText('#compareList')), 'text and a web page are compared');

        await compare('mala.pdf', 'skan.pdf');
        check(/5%\s*→\s*15%/.test(await group('important').innerText()), 'a scan is compared with a PDF');
        check(/odczytane z obrazu: 1/.test(await page.innerText('#compareHint')), 'the pages read from a picture are named');
        await shot('compare-scan');

        for (const names of [['mala.pdf', 'umowa-1.pdf'], ['b.html', 'mala.pdf']]) {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', names.map(file));
            await page.waitForSelector('#batchArea:not(.hidden) .file-item');
            await page.fill('#startWish', 'porównaj');
            await page.press('#startWish', 'Enter');
            await page.waitForSelector('#compareResult:not(.hidden)', { timeout: 120000 });
            check((await page.innerText('#compareResult')).includes(names[1]), `files from the start page are compared: ${names.join(', ')}`);
        }

        await page.goto(`${app.url}/jobs`);
        await page.waitForSelector('a[href^="/review/"]');
        check(/Porównanie dwóch dokumentów/.test(await page.innerText('main, body')), 'the comparison is on the list of jobs');
        await shot('compare-jobs');
        await page.locator('a[href^="/review/"]').first().click();
        await page.waitForSelector('#compareResult:not(.hidden)');
        check(page.url().includes('/compare?review='), 'the list of jobs opens the result');
        check(!problems.length, `the page has no errors ${problems.join('; ')}`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().catch(error => { console.error(error); process.exit(1); });
