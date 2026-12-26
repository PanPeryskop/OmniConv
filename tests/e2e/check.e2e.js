const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { answerDialogs, startApp, startFakeLm, check, PYTHON } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5473);
const LM_PORT = Number(process.env.FAKE_LM_PORT || 6473);
const ROOT = path.join(__dirname, '..', '..');
const MAKE = `
import os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
import pymupdf
from tests import check_files as files
from tests import check_office_files as office
folder = Path(sys.argv[1])
covered = files.pdf_covered()
(folder / 'umowa.pdf').write_bytes(covered)
with pymupdf.open(stream=covered) as doc:
    doc.save(folder / 'tajna.pdf', encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='tajne', owner_pw='tajne')
(folder / 'foto.jpg').write_bytes(files.jpeg())
office.excel(str(folder / 'ceny.xlsx'))
office.word(str(folder / 'pismo.docx'))
with pymupdf.open() as doc:
    doc.new_page().insert_text((60, 90), 'Zwykla strona')
    doc.set_metadata({})
    doc.save(folder / 'zwykla.pdf')
`;
const READ = `
import os, sys
import pymupdf
sys.stdout.reconfigure(encoding='utf-8')
with pymupdf.open(sys.argv[1]) as doc:
    print(' '.join(page.get_text() for page in doc))
`;

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'check-'));
    execFileSync(PYTHON, ['-W', 'ignore', '-c', MAKE, folder], { cwd: ROOT });
    const lm = await startFakeLm({ rules: [], port: LM_PORT });
    const app = await startApp({ port: PORT, env: { E2E_FOLDER: path.join(folder, 'home'), ...lm.env } });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, acceptDownloads: true })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const file = name => path.join(folder, name);
        const shot = async (name, fullPage = true) => {
            for (const width of [1280, 390]) {
                await page.setViewportSize({ width, height: width > 500 ? 900 : 844 });
                await page.waitForTimeout(250);
                check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name} fits in ${width} px`);
                if (!SHOTS) continue;
                for (const theme of ['light', 'dark']) {
                    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
                    await page.waitForTimeout(300);
                    await page.screenshot({ path: `${SHOTS}/${name}-${width}-${theme}.png`, fullPage });
                }
            }
            await page.setViewportSize({ width: 1280, height: 900 });
        };
        const look = async (...names) => {
            await page.goto(`${app.url}/check`);
            await page.setInputFiles('#stepsInput', names.map(file));
            await page.waitForSelector('#stepsStart:not([disabled])');
            await page.click('#stepsStart');
            await page.waitForSelector('#checkDone:not(.hidden)', { timeout: 60000 });
        };
        const row = (kind, at = 0) => page.locator('.check-file').nth(at).locator(`[data-kind="${kind}"]`);
        const clean = async () => {
            await page.click('#checkClean');
            await page.waitForSelector('#checkReady:not(.hidden)', { timeout: 60000 });
        };
        const save = async name => {
            const [download] = await Promise.all([page.waitForEvent('download'), page.click('#checkDownload')]);
            await download.saveAs(file(name));
            return download.suggestedFilename();
        };

        await page.goto(`${app.url}/check`);
        check(/doc, xls, ppt/.test(await page.innerText('#checkOld')), 'the page says that old Office files are not checked');
        await shot('check-start');
        await look('umowa.pdf');
        const summary = await page.innerText('.check-summary');
        check(/nie widać na pierwszy rzut oka/.test(summary) && /tekst pod ramką/.test(summary), `one sentence says what is hidden (${summary})`);
        check(await page.evaluate(() => document.activeElement.classList.contains('check-summary')), 'the sentence has the focus');
        check(await row('covered').locator('input').isChecked() && !await page.isDisabled('#checkClean'), 'text under a box is chosen from the start');
        check(!await row('behind_picture').locator('input').isChecked() && /szukać ani kopiować/.test(await row('behind_picture').innerText()), 'text behind a picture is left with a sentence about what its loss means');
        await row('covered').locator('summary').click();
        await row('covered').locator('button.check-item').first().click();
        await page.waitForSelector('.check-page i');
        const mark = await page.locator('.check-page i').boundingBox();
        const picture = await page.locator('.check-page img').boundingBox();
        check(mark.x >= picture.x && mark.x + mark.width <= picture.x + picture.width && mark.y > picture.y && mark.y + mark.height < picture.y + picture.height, 'the place is marked on the page');
        await shot('check-pdf');
        const pick = row('covered').locator('input');
        await pick.focus();
        await page.keyboard.press('Space');
        check(!await pick.isChecked() && await page.isDisabled('#checkClean'), 'without a choice there is no copy');
        await page.keyboard.press('Space');
        check(await pick.isChecked() && !await page.isDisabled('#checkClean'), 'the keyboard is enough to choose');
        await clean();
        check(/nie ma już w kopii/.test(await page.innerText('#checkNotes')), 'the result says that the copy was checked');
        await shot('check-ready');
        check(await save('czysta.pdf') === 'umowa_do_wyslania.pdf', 'the copy has a clear name');
        const text = name => execFileSync(PYTHON, ['-W', 'ignore', '-c', READ, file(name)], { cwd: ROOT }).toString();
        check(/Kowalski/.test(text('umowa.pdf')) && !/Kowalski/.test(text('czysta.pdf')), 'covered text is gone from the copy only');
        await pick.click();
        check(await page.locator('#checkReady').isHidden(), 'a new choice needs a new copy');

        await page.click('.check-other');
        check(await page.locator('#stepsSource').isVisible(), 'other files can be checked');

        await look('tajna.pdf');
        await page.fill('.check-password input', 'zle');
        await page.keyboard.press('Enter');
        await page.waitForFunction(() => /Złe hasło/.test(document.querySelector('.check-summary').textContent));
        await shot('check-password');
        await page.fill('.check-password input', 'tajne');
        await page.keyboard.press('Enter');
        await page.waitForSelector('[data-kind="covered"]');
        check(true, 'a file with a password can be opened');

        await look('foto.jpg', 'ceny.xlsx', 'pismo.docx', 'zwykla.pdf');
        check(await page.locator('.check-file').count() === 4, 'every file has its own card');
        check(await row('gps').locator('input').isChecked() && await row('metadata').locator('input').isChecked(), 'the position and the author are chosen from the start');
        check(!await row('hidden_sheets', 1).locator('input').isChecked() && /formuł/.test(await row('hidden_sheets', 1).innerText()), 'a hidden sheet used in formulas has a warning');
        const plain = page.locator('.check-file').nth(3);
        check(/nie ma nic ukrytego/.test(await plain.locator('.check-summary').innerText()) && /Nie sprawdzono/.test(await plain.innerText()), 'a plain file says what was checked and what was not');
        check(!/bezpieczn/.test(await page.innerText('#checkDone')), 'nothing is called safe');
        check(/zwykla\.pdf/.test(await page.innerText('#checkSkipped')), 'a file without a copy is named');
        await shot('check-many');
        await clean();
        check(/\.zip$/.test(await save('wszystko.zip')), 'many files come in one archive');
        await page.evaluate(() => i18n.setLanguage('de'));
        await page.waitForFunction(() => /Die Kopie ist fertig/.test(document.getElementById('checkReadyTitle').textContent));
        check(/Aufnahmeort/.test(await page.locator('.check-file').first().innerText()), 'another language redraws the results');
        await shot('check-german');
        await page.evaluate(() => i18n.setLanguage('pl'));

        await page.goto(`${app.url}/jobs`);
        await page.waitForFunction(() => /Kopia do wysłania/.test(document.body.innerText));
        check(true, 'the copy has a name among the jobs');
        await page.goto(`${app.url}/pdf`);
        await page.setInputFiles('#pdfInput', file('umowa.pdf'));
        await page.click('.more-tools summary');
        await page.locator('.tool-card[data-tool="check"]').click();
        await page.waitForSelector('#checkDone:not(.hidden)', { timeout: 60000 });
        check(/umowa\.pdf/.test(await page.innerText('.check-name')), 'the PDF tools lead here and start at once');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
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
