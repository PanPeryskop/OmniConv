const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const RATE = 16000;

function recording(seconds) {
    const data = Buffer.alloc(44 + seconds * RATE * 2);
    data.write('RIFF', 0);
    data.writeUInt32LE(data.length - 8, 4);
    data.write('WAVEfmt ', 8);
    data.writeUInt32LE(16, 16);
    data.writeUInt16LE(1, 20);
    data.writeUInt16LE(1, 22);
    data.writeUInt32LE(RATE, 24);
    data.writeUInt32LE(RATE * 2, 28);
    data.writeUInt16LE(2, 32);
    data.writeUInt16LE(16, 34);
    data.write('data', 36);
    data.writeUInt32LE(data.length - 44, 40);
    for (let at = 0; at < seconds * RATE; at += 1) {
        const word = Math.sin(at / RATE * 9) > -0.3 ? Math.sin(at * 2 * Math.PI * 220 / RATE) * 5000 : 0;
        data.writeInt16LE(Math.round(word + (Math.random() - 0.5) * 2000), 44 + at * 2);
    }
    return data;
}

async function open(browser, app, options = {}) {
    const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 }, ...options });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', error => problems.push(error.message));
    page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
    await page.goto(`${app.url}/recordings?tool=clean`);
    await page.waitForSelector('#toolChoice .mode-option.active[data-tool="clean"]');
    return { page, problems, context };
}

const wyklad = name => ({ name, mimeType: 'audio/wav', buffer: recording(20) });

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5561), env: { E2E_CLEAN: '1' } });
    const browser = await chromium.launch();
    try {
        const { page, problems } = await open(browser, app);
        const answer = async choice => {
            await page.waitForSelector('.ask-dialog[open]');
            const text = await page.textContent('.ask-dialog[open]');
            await page.click(`.ask-dialog[open] [data-answer="${choice}"]`);
            return text;
        };
        const ready = async () => (await (await page.request.get(`${app.url}/api/clean/status`)).json()).data.ready;
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);

        check(await page.isHidden('#cleanPreview'), 'there is nothing to listen to without a file');
        await page.setInputFiles('#stepsInput', wyklad('wykład.wav'));
        await page.waitForSelector('#cleanPreview:not(.hidden)');
        await page.click('[data-clean="start"]');
        check(/10\s*MB/.test(await answer('no')), 'the size of the model is told before it is downloaded');
        await page.waitForFunction(() => !document.querySelector('[data-clean="start"]').dataset.busy);
        check(!await ready(), 'nothing is downloaded without consent');

        await page.click('[data-clean="start"]');
        await answer('yes');
        await page.waitForSelector('[data-clean="result"]:not(.hidden)', { timeout: 60000 });
        check(await ready(), 'the model is downloaded after consent');
        check(/wykład\.wav, od 0:0\d/.test(await page.textContent('[data-clean="place"]')), 'the place in the recording is told');
        const loaded = side => page.waitForFunction(name => document.querySelector(`audio[data-clean="${name}"]`).readyState > 0, side);
        await loaded('before');
        await loaded('after');
        const lengths = await page.$$eval('#cleanPreview audio', players => players.map(player => player.duration));
        check(lengths.every(length => Math.abs(length - 15) < 0.01), `both samples have 15 seconds (${lengths})`);
        await page.$eval('audio[data-clean="after"]', player => { player.currentTime = 4; });
        await page.click('[data-side="before"]');
        check(await page.isVisible('audio[data-clean="before"]') && await page.isHidden('audio[data-clean="after"]'), 'one side is heard at a time');
        check(await page.$eval('audio[data-clean="before"]', player => player.currentTime) === 4, 'the other side goes on from the same place');
        await shot('clean-preview');

        await page.selectOption('[data-option="strength"] select', 'strong');
        check(await page.isHidden('[data-clean="result"]'), 'an old sample is not shown for another strength');

        await page.setInputFiles('#stepsInput', wyklad('drugi.wav'));
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        await page.waitForSelector('#stepsResult:not(.hidden)', { timeout: 60000 });
        await shot('clean-result');
        const names = await page.textContent('#stepsResultNames');
        check(/wykład_czysty_glos\.wav/.test(names) && /drugi_czysty_glos\.wav/.test(names), `several recordings are cleaned at once (${names.trim()})`);

        const phone = await open(browser, app, { viewport: { width: 390, height: 844 } });
        await phone.page.setInputFiles('#stepsInput', wyklad('jeden.wav'));
        await phone.page.waitForSelector('#stepsStart:not([disabled])');
        await phone.page.click('[data-clean="start"]');
        await phone.page.waitForSelector('[data-clean="result"]:not(.hidden)', { timeout: 60000 });
        check(await phone.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits on a phone');
        if (SHOTS) await phone.page.screenshot({ path: `${SHOTS}/clean-phone.png`, fullPage: true });
        await phone.page.click('#stepsStart');
        await phone.page.waitForSelector('#stepsNext:not(.hidden)', { timeout: 60000 });
        const next = await phone.page.$$eval('#stepsNext a', links => links.map(link => link.dataset.action));
        check(next.length && !['transcript', 'lecture', 'subtitles', 'clean'].some(id => next.includes(id)), `text is not offered from a cleaned recording, only from the original (${next})`);

        await page.goto(`${app.url}/settings`);
        await page.waitForSelector('#packsList [data-pack="clean"]', { state: 'attached' });
        await page.evaluate(() => document.querySelector('#packsList [data-pack="clean"] button').click());
        await answer('yes');
        await page.waitForSelector('#packsList [data-pack="clean"]', { state: 'detached' });
        check(!await ready(), 'the model can be deleted in the settings');
        check(![...problems, ...phone.problems].length, `no errors on the pages (${[...problems, ...phone.problems].join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
