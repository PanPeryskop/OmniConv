const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');
const { answerDialogs, PYTHON, ROOT, startApp, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const MAKE = `
import sys
from pathlib import Path
from tests import broken_files as broken
folder = Path(sys.argv[1])
for name, data in {
    'umowa.docx': broken.cut(broken.docx(), 0.5), 'skrypt.pdf': broken.cut(broken.pdf(True), 0.3), 'strony.pdf': broken.cut(broken.pdf(), 0.5),
    'dane.xlsx': broken.cut(broken.xlsx(), 0.8), 'paczka.zip': broken.cut(broken.archive(), 0.5), 'foto.jpg': broken.cut(broken.picture(1), 0.5),
}.items():
    (folder / name).write_bytes(data)
good = broken.recording(folder / 'dobry.mp4')
(folder / 'przerwany.mp4').write_bytes(broken.interrupted(good))
`;

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'repair-'));
    execFileSync(PYTHON, ['-W', 'ignore', '-c', MAKE, folder], { cwd: ROOT });
    const file = name => path.join(folder, name);
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5087) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);
        const result = async () => {
            await page.waitForSelector('#stepsResult:not(.hidden)', { timeout: 60000 });
            return page.textContent('#stepsResultNote');
        };

        for (const [name, format, wanted] of [['umowa.docx', 'pdf', /Odzyskane akapity: 360\..*Utracone obrazy: 3\./], ['foto.jpg', 'png', /Brakuje około \d+% obrazu/]]) {
            await page.goto(app.url);
            await page.setInputFiles('#fileInput', file(name));
            await page.waitForSelector('#convertBtn', { state: 'visible' });
            await page.click(`[data-format="${format}"]`);
            await page.click('#convertBtn');
            await page.waitForSelector('#errorMessage:not(.hidden)', { timeout: 60000 });
            check(await page.isVisible('#errorRepair'), `${name}: a damaged file can be repaired`);
            await shot(`error-${name}`);
            await page.click('#errorRepair');
            const note = await result();
            check(wanted.test(note), `${name}: the report says what is lost (${note})`);
            check(/naprawiony/.test(await page.textContent('#stepsResultNames')), 'the new file has its own name');
            await shot(`result-${name}`);
        }

        await page.goto(`${app.url}/pdf`);
        await page.setInputFiles('#pdfInput', file('skrypt.pdf'));
        await page.click('.toast-actions .btn-primary');
        check(/Odzyskane strony: 3\. Nie wiadomo/.test(await result()), 'a PDF that does not open is repaired');

        await page.goto(`${app.url}/pdf`);
        await page.setInputFiles('#pdfInput', file('strony.pdf'));
        await page.waitForSelector('[data-open-tool="repair"]');
        await shot('pdf-tools');
        await page.click('.more-tools summary');
        check(await page.isVisible('.tool-card[data-tool="repair"]'), 'PDF tools have a repair tile');
        await page.click('[data-open-tool="repair"]');
        check(/Odzyskane strony: 5 z 10\. Brakuje stron: 6-10\./.test(await result()), 'missing pages are named');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', file('paczka.zip'));
        await page.click('.toast-actions .btn-primary');
        check(/Odzyskane całe pliki: 6\./.test(await result()), 'a damaged archive is repaired');

        await page.goto(`${app.url}/repair`);
        await page.waitForFunction(() => document.querySelector('#stepsInput').accept.includes('.xlsx'));
        await shot('repair');
        await page.setInputFiles('#stepsInput', [file('dane.xlsx'), file('umowa.docx')]);
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        const note = await result();
        check(/dane\.xlsx: .*Odzyskane wiersze: 1001\./.test(note) && /umowa\.docx: /.test(note), 'every file has its own report');

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', file('przerwany.mp4'));
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        await page.click('[data-format="mp3"]');
        await page.click('#convertBtn');
        await page.waitForSelector('#errorRepair:not(.hidden)', { timeout: 60000 });
        await page.click('#errorRepair');
        await page.waitForSelector('#stepsError:not(.hidden)', { timeout: 60000 });
        check(/tego samego telefonu/.test(await page.textContent('#stepsErrorText')), 'an interrupted film asks for a good one');
        await shot('film-sample');
        await page.click('#stepsBack');
        await page.setInputFiles('#stepsInput', file('dobry.mp4'));
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        const film = await result();
        check(/złożono od nowa. Długość: 0:0[45]/.test(film) && /za wzór/.test(film), `the film is put together again (${film})`);
        check(/przerwany_naprawiony\.mp4/.test(await page.textContent('#stepsResultNames')) && !/dobry/.test(await page.textContent('#stepsResultNames')), 'only the mended film is given back');
        await shot('film-result');

        await page.setViewportSize({ width: 390, height: 800 });
        await shot('phone-result');
        const wide = () => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        check(await wide() <= 0, 'the report fits on a phone');
        await page.goto(`${app.url}/repair`);
        await page.waitForFunction(() => document.querySelector('#stepsInput').accept.includes('.xlsx'));
        check(await wide() <= 0, 'the page fits on a phone');
        await shot('phone-repair');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        fs.rmSync(folder, { recursive: true, force: true });
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
