const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5097) });
    const browser = await chromium.launch();
    try {
        const problems = [];
        for (const [name, viewport] of [['computer', { width: 1280, height: 860 }], ['phone', { width: 390, height: 844 }]]) {
            const page = await (await browser.newContext({ locale: 'pl-PL', viewport })).newPage();
            page.on('pageerror', error => problems.push(error.message));
            await answerDialogs(page);
            await page.goto(`${app.url}/anki`);
            await page.setInputFiles('#ankiInput', path.join(FIXTURES, 'pe_test.pdf'));
            await page.waitForSelector('#ankiGenerate:visible');
            const top = await page.evaluate(() => Math.round(document.getElementById('ankiGenerate').getBoundingClientRect().bottom + scrollY));
            check(top <= viewport.height, `${name}: the button is on the first screen (${top} px)`);
            check(await page.isHidden('#ankiType'), `${name}: the options are folded`);
            check(/Pytanie i odpowiedź · .+ · /.test(await page.textContent('#ankiChosen')), `${name}: the choices are written in one line`);
            if (SHOTS) await page.screenshot({ path: `${SHOTS}/anki-${name}.png`, fullPage: true });
            await page.click('#ankiSetupMore summary');
            await page.click('#ankiType [data-value="cloze"]');
            await page.click('#ankiAmount [data-value="manual"]');
            await page.fill('#ankiCount', '0');
            const written = await page.textContent('#ankiChosen');
            check(!/Pytanie i odpowiedź/.test(written), `${name}: the line follows the choices (${written})`);
            await page.click('#ankiSetupMore summary');
            await page.click('#ankiGenerate');
            check(await page.isVisible('#ankiCount'), `${name}: a wrong number opens the options`);
            await page.waitForFunction(() => localStorage.getItem('omniconv_anki_options') === 'open');
            await page.reload();
            await page.setInputFiles('#ankiInput', path.join(FIXTURES, 'pe_test.pdf'));
            await page.waitForSelector('#ankiType:visible');
            check(true, `${name}: open options stay open`);
            await page.context().close();
        }
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
