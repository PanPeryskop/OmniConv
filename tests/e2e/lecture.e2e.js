const { chromium } = require('playwright');
const { answerDialogs, startApp, startFakeLm, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const json = data => [{ text: JSON.stringify(data), delay: 1.5 }];
const RULES = [
    { match: '^<material>\\s*\\[1\\] \\(Dźwięki', steps: json({ title: 'Dźwięki z wykładu', summary: 'Wykład był o dźwiękach.' }) },
    { match: '^<material>', steps: json({ sections: [{ title: 'Dźwięki', text: '- Słychać jeden **ton**', passages: [1] }], stressed: [], terms: [{ term: 'Ton', meaning: 'Dźwięk o jednej wysokości.' }] }) }
];

function recording(seconds) {
    const samples = seconds * 16000;
    const file = Buffer.alloc(44 + samples * 2);
    file.write('RIFF', 0);
    file.writeUInt32LE(36 + samples * 2, 4);
    file.write('WAVEfmt ', 8);
    file.writeUInt32LE(16, 16);
    file.writeUInt16LE(1, 20);
    file.writeUInt16LE(1, 22);
    file.writeUInt32LE(16000, 24);
    file.writeUInt32LE(32000, 28);
    file.writeUInt16LE(2, 32);
    file.writeUInt16LE(16, 34);
    file.write('data', 36);
    file.writeUInt32LE(samples * 2, 40);
    for (let at = 0; at < samples; at += 1) file.writeInt16LE(Math.round(Math.sin(at / 6) * 9000), 44 + at * 2);
    return file;
}

async function main() {
    const lm = await startFakeLm({ rules: RULES, port: Number(process.env.FAKE_LM_PORT || 1286) });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5094), env: { ...lm.env, E2E_SPEECH: 'fake' } });
    const browser = await chromium.launch();
    const lecture = { name: 'Wykład 5.wav', mimeType: 'audio/wav', buffer: recording(6) };
    const slides = { name: 'slajdy.md', mimeType: 'text/markdown', buffer: Buffer.from('# Ton\n\nTon to dźwięk o jednej wysokości.') };
    try {
        const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 900 } });
        const page = await context.newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        const shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);

        await page.goto(`${app.url}/recordings`);
        await page.waitForSelector('#toolChoice .mode-option');
        check(await page.getAttribute('[data-tool="lecture"]', 'aria-checked') === 'true', 'a note is the first choice');
        check(/slajdy/.test(await page.textContent('#stepsSource .drop-heading')), 'the page says that slides can be added');
        await shot('lecture');
        await page.setInputFiles('#stepsInput', [lecture, slides]);
        await page.waitForSelector('#stepsStart:not([disabled])');
        check(await page.isHidden('#stepsTonight'), 'there is no night button for a note');
        await shot('lecture-setup');
        await page.click('#stepsStart');
        await page.waitForSelector('#stepsProgress:not(.hidden)');
        await page.waitForFunction(() => /notatk/i.test(document.getElementById('stepsStatus').textContent));
        await shot('lecture-progress');
        check(await page.getAttribute('#stepsProgress .job-bg-hint a', 'href') === '/chat', 'the page says where the note will be');
        await page.goto(`${app.url}/recordings`);
        await page.waitForSelector('#stepsProgress:not(.hidden)');
        check(true, 'the work is still visible after coming back');
        await page.waitForURL('**/chat**', { timeout: 30000 });
        await page.waitForSelector('.note-section');
        check(await page.textContent('.note h2') === 'Dźwięki z wykładu', 'the note opens by itself');
        check(await page.inputValue('#libraryTitle') === 'Wykład 5' && await page.locator('#chatSources .anki-source').count() === 2, 'the recording and the slides are next to the note');
        await shot('lecture-note');
        await page.locator('.note-section .note-place').first().click();
        await page.waitForSelector('.anki-dialog[open]');
        check(true, 'the place in the recording opens');

        await page.goto(`${app.url}/recordings`);
        await page.setInputFiles('#stepsInput', lecture);
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        await page.waitForFunction(() => /notatk/i.test(document.getElementById('stepsStatus').textContent));
        await page.click('#stepsCancel');
        await page.waitForSelector('#stepsSetup:not(.hidden)');
        check(await page.isEnabled('#stepsStart'), 'after cancelling the file is still there');
        await page.click('[data-tool="transcript"]');
        check(!/slajdy/.test(await page.textContent('#stepsSource .drop-heading')), 'other tools keep their own words');

        lm.stop();
        await page.click('[data-tool="lecture"]');
        await page.click('#stepsStart');
        await page.waitForURL('**/chat**', { timeout: 30000 });
        await page.waitForSelector('#chatAlert:not(.hidden)');
        check(await page.locator('#chatSources .anki-source').count() === 1 && /LM Studio/.test(await page.textContent('#chatAlertText')), 'without a model the text is kept and the reason is shown');

        await page.setViewportSize({ width: 360, height: 740 });
        await page.goto(`${app.url}/recordings`);
        await page.waitForSelector('#toolChoice .mode-option');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits on a phone');
        await shot('lecture-phone');
        check(!problems.length, `no errors on the page (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
