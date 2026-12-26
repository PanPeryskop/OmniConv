const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');
const { answerDialogs, PYTHON, ROOT, startApp, startFakeLm, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const WISH = 'z tych plików wybierz faktury, ponumeruj je i połącz w jeden PDF';
const PAPERS = { 'a1.pdf': 'Faktura VAT nr 1/2026 Hurtownia Kabel', 'a2.pdf': 'Umowa najmu lokalu w Łodzi', 'a3.pdf': 'Faktura VAT nr 3/2026 Biuro Papier', 'a4.pdf': 'Faktura VAT nr 4/2026 Sklep Lampa' };
const text = value => ({ text: JSON.stringify(value) });
const fits = (answer, quote) => [text({ is: 'x', wanted: 'x', same: 'yes', quote, fits: answer })];
const option = (name, value) => ({ name, value });
const RULES = [
    { match: '<wish>[^<]*wybierz faktury', steps: [text({ steps: [{ id: 'choose', options: [option('about', 'faktury')] }, { id: 'rename', options: [option('way', 'number')] }, { id: 'merge', options: [] }], not_covered: '' })] },
    { match: '<document>\\s*Faktura VAT', steps: fits('yes', 'Faktura VAT nr') },
    { match: '<document>\\s*Umowa', steps: fits('no', 'Umowa najmu') },
];
const MAKE = 'import json, sys, pymupdf\nfor name, text in json.loads(sys.argv[2]).items():\n    doc = pymupdf.open(); doc.new_page().insert_htmlbox((50, 50, 550, 750), text); doc.save(f"{sys.argv[1]}/{name}")';

async function main() {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'order-'));
    execFileSync(PYTHON, ['-c', MAKE, folder, JSON.stringify(PAPERS)], { cwd: ROOT });
    fs.writeFileSync(path.join(folder, 'zly.pdf'), 'to nie jest pdf');
    const files = [...Object.keys(PAPERS), 'zly.pdf'].map(name => path.join(folder, name));
    const lm = await startFakeLm({ rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5093), env: lm.env });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);
        await page.goto(app.url);
        await page.fill('#startWish', WISH);
        await page.setInputFiles('#fileInput', files);
        await page.waitForSelector('#batchArea:not(.hidden) .file-item');
        check(await page.inputValue('#startWish') === WISH, 'the words stay when files come after them');
        const card = page.locator('#startBest [data-action="order"]');
        await card.waitFor();
        check(await page.locator('#startBest a').first().getAttribute('data-action') === 'order', 'a longer wish is offered as an order');
        await shot('order-start');
        await card.click();
        await page.waitForURL(/\/recipes/);
        await page.waitForSelector('.recipe-step[data-step="merge"]', { timeout: 15000 }).catch(async error => { throw new Error(`${page.url()} ${await page.innerText('#recipeWishNote')} ${problems} ${error.message}`); });
        check((await page.locator('.recipe-step').evaluateAll(rows => rows.map(row => row.dataset.step))).join() === 'choose,rename,merge', 'the plan of steps appears by itself');
        check(await page.locator('.steps-file').count() === 5 && await page.inputValue('#recipeWish') === WISH, 'the files and the words came along');
        check(/faktury/.test(await page.locator('.recipe-step').first().innerText()), 'the condition can be read');
        await shot('order-plan');
        await page.click('#stepsTry');
        await page.waitForSelector('#stepsResult:not(.hidden)');
        check(/próba na 2 z 5/.test(await page.innerText('#stepsResultNote')), 'the trial says how many files it took');
        check(/wszystkie 5/.test(await page.innerText('#stepsAll')), 'everything can follow the trial');
        await shot('order-trial');
        await page.click('#stepsAll');
        await page.waitForFunction(() => /Wybrane pliki: 3 z 5/.test(document.querySelector('#stepsResultNote').textContent) && document.querySelector('#stepsResult').offsetParent);
        const note = await page.innerText('#stepsResultNote');
        check(/zly\.pdf/.test(note), `the file that could not be read is named (${note})`);
        check(!await page.isVisible('#stepsAll') && /\.pdf/.test(await page.innerText('#stepsResultNames')), 'the result is one PDF');
        await page.setViewportSize({ width: 390, height: 800 });
        await shot('order-result-phone');
        check(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'the result fits on a phone');
        await page.goto(`${app.url}/recipes?wish=${encodeURIComponent(WISH)}`);
        await page.waitForSelector('.recipe-step[data-step="merge"]');
        check(!page.url().includes('wish'), 'an order without files is planned too');
        check(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'the plan fits on a phone');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
