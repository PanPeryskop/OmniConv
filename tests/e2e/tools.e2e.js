const { chromium } = require('playwright');
const { answerDialogs, startApp, startFakeLm, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PLAN = JSON.stringify({ not_covered: '', steps: [{ id: 'scan', options: [{ name: 'look', value: 'gray' }, { name: 'ocr', value: 'false' }] }, { id: 'compress', options: [] }] });

async function picture(page, text) {
    return Buffer.from(await page.evaluate(label => {
        const canvas = document.createElement('canvas');
        canvas.width = 900;
        canvas.height = 1200;
        const pen = canvas.getContext('2d');
        pen.fillStyle = '#fff';
        pen.fillRect(0, 0, 900, 1200);
        pen.fillStyle = '#111';
        pen.font = '48px sans-serif';
        for (let row = 1; row < 14; row += 1) pen.fillText(label, 90, 80 * row);
        return canvas.toDataURL('image/png').split(',')[1];
    }, text), 'base64');
}

async function main() {
    const lm = await startFakeLm({ rules: [{ match: '<wish>', steps: [{ text: PLAN }] }], port: Number(process.env.FAKE_LM_PORT || 1284) });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5084), env: lm.env });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);

        await page.goto(`${app.url}/recordings`);
        await page.waitForSelector('#toolChoice .mode-option');
        await shot('recordings');
        check(await page.locator('#toolChoice .mode-option').count() === 7, 'seven tools for recordings');
        check((await page.getAttribute('#stepsInput', 'accept')).includes('.mp3'), 'a recording can be chosen');
        await page.click('[data-tool="live"]');
        check(await page.isVisible('#liveStart') && await page.isHidden('#stepsSource'), 'a lecture can be recorded');
        await shot('live');
        await page.click('[data-tool="silence"]');
        await page.setInputFiles('#stepsInput', { name: 'a.txt', mimeType: 'text/plain', buffer: Buffer.from('x') });
        check(/a\.txt/.test(await page.textContent('#toastContainer')), 'a wrong file is named');
        await page.setInputFiles('#stepsInput', { name: 'wyklad.mp3', mimeType: 'audio/mpeg', buffer: Buffer.alloc(2000, 1) });
        await page.waitForSelector('#stepsSetup:not(.hidden)');
        await page.click('[data-tool="transcript"]');
        check(await page.isHidden('[data-option="names"]'), 'names are hidden until people are marked');
        await page.click('[data-option="people"] .settings-check');
        check(await page.isVisible('[data-option="names"]'), 'names can be given');
        await shot('recordings-setup');

        const asked = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 390, height: 844 } })).newPage();
        const downloads = [];
        await asked.route('**/api/unbend/model', route => { downloads.push(route.request().url()); return route.abort(); });
        await asked.goto(`${app.url}/scan?tool=scan`);
        await asked.setInputFiles('#stepsInput', [{ name: 'kartka.png', mimeType: 'image/png', buffer: await picture(asked, 'Umowa') }]);
        await asked.waitForSelector('#stepsStart:not([disabled])');
        check(!await asked.isChecked('[data-option="unbend"] input'), 'flattening bent pages is off until asked');
        await asked.click('[data-option="unbend"] .settings-check');
        await asked.click('#stepsStart');
        await asked.waitForSelector('.ask-dialog[open]');
        check(/PaddlePaddle/.test(await asked.textContent('.ask-message')), 'flattening asks before the model is downloaded');
        if (SHOTS) await asked.screenshot({ path: `${SHOTS}/scan-unbend.png` });
        await asked.click('.ask-dialog [data-answer="no"]');
        await asked.waitForSelector('#stepsSetup:not(.hidden)');
        check(downloads.length === 0, 'nothing is downloaded without consent');
        if (SHOTS) await asked.screenshot({ path: `${SHOTS}/scan-unbend-setup.png`, fullPage: true });
        await asked.close();

        await page.goto(`${app.url}/scan?tool=scan`);
        const paper = await picture(page, 'Umowa najmu lokalu');
        await page.waitForSelector('#toolChoice .mode-option');
        await page.setInputFiles('#stepsInput', [{ name: 'jeden.png', mimeType: 'image/png', buffer: paper }, { name: 'dwa.png', mimeType: 'image/png', buffer: paper }]);
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('[data-option="ocr"] .settings-check');
        await page.click('#stepsStart');
        await page.waitForSelector('#stepsResult:not(.hidden)', { timeout: 60000 });
        await shot('scan-result');
        check(/\.pdf$/.test(await page.textContent('#stepsResultNames')), 'photos become one PDF');
        const file = await page.request.get(app.url + await page.getAttribute('#stepsDownload', 'href'));
        check((await file.body()).subarray(0, 4).toString() === '%PDF', 'the PDF can be downloaded');
        check(await page.locator('#stepsNext a').count() > 0, 'the result can be opened in other tools');

        await page.goto(`${app.url}/recipes`);
        await page.waitForSelector('#recipesReady .mode-option');
        await page.click('[data-id="lecture"]');
        check(await page.locator('.recipe-step').count() === 3, 'a ready recipe shows its steps');
        await shot('recipes');
        await page.fill('#recipeWish', 'Zeskanuj kartki i zmniejsz plik');
        await page.press('#recipeWish', 'Enter');
        await page.waitForSelector('.recipe-step[data-step="scan"]');
        check(await page.locator('.recipe-step').count() === 2, 'a wish becomes steps');
        await page.fill('#recipeName', 'Kartka do wysłania');
        await page.click('#recipeSaveButton');
        await page.waitForSelector('#recipesMine .mode-option');
        await page.setInputFiles('#stepsInput', { name: 'kartka.png', mimeType: 'image/png', buffer: paper });
        await page.waitForSelector('#stepsStart:not([disabled])');
        await shot('recipes-setup');
        await page.click('#stepsStart');
        await page.waitForSelector('#stepsResult:not(.hidden)', { timeout: 60000 });
        await page.goto(`${app.url}/jobs`);
        await page.waitForSelector('.job-row');
        await shot('jobs');
        check(/Zestaw kroków · Kartka do wysłania/.test(await page.textContent('[data-jobs-list]')), 'the job has the name of the workflow');
        await page.goto(`${app.url}/recipes`);
        await page.click('#recipesMine .mode-option');
        await page.click('.recipe-step [data-action="down"]');
        check(await page.getAttribute('.recipe-step', 'data-step') === 'compress', 'steps can be moved');
        await page.click('#recipeDelete');
        await page.waitForSelector('#recipesMineBox.hidden', { state: 'attached' });

        await page.goto(app.url);
        await page.setInputFiles('#fileInput', { name: 'noc.png', mimeType: 'image/png', buffer: paper });
        await page.waitForSelector('#convertBtn', { state: 'visible' });
        await shot('convert');
        if (await page.isVisible('#convertTonight')) {
            await page.click('#convertTonight');
            await page.goto(`${app.url}/jobs`);
            await page.waitForFunction(() => /Zacznie o/.test(document.querySelector('[data-jobs-list]')?.textContent));
            check(true, 'a conversion can wait for the night');
        }

        await page.setViewportSize({ width: 360, height: 740 });
        for (const path of ['/recordings', '/recipes', '/scan', '/listen']) {
            await page.goto(app.url + path);
            await page.waitForFunction(() => document.querySelector('.mode-option, #stepsOptions .settings-row'));
            const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
            check(wide <= 0, `${path} fits on a phone (${wide})`);
            await shot(`phone${path.replace('/', '-')}`);
        }
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
