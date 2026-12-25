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

async function unplugged(browser, url, shots) {
    const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 390, height: 844 } });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', error => problems.push(error.message));
    await page.addInitScript(() => {
        window.tracks = [];
        navigator.mediaDevices.getUserMedia = async () => {
            if (window.noMicrophone) throw new DOMException('gone', 'NotFoundError');
            const sound = new AudioContext();
            const tone = sound.createOscillator();
            const target = sound.createMediaStreamDestination();
            tone.connect(target);
            tone.start();
            window.tracks.push(target.stream.getAudioTracks()[0]);
            return target.stream;
        };
    });
    const pull = () => page.evaluate(() => {
        const track = window.tracks.at(-1);
        track.stop();
        track.dispatchEvent(new Event('ended'));
    });
    const time = () => page.textContent('#liveTime');
    await page.goto(`${url}/recordings?tool=live`);
    await page.click('#liveStart');
    await page.waitForFunction(() => /0:0[2-9]/.test(document.getElementById('liveTime').textContent));
    await pull();
    await page.waitForFunction(() => /odłączony/.test(document.getElementById('liveState').textContent), null, { timeout: 5000 });
    const stopped = await time();
    check(await page.textContent('#livePause') === 'Wznów', 'a disconnected microphone stops the recording and says so');
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the warning fits on a phone');
    if (shots) await page.screenshot({ path: `${shots}/live-unplugged.png` });
    await page.evaluate(() => { window.noMicrophone = true; });
    await page.click('#livePause');
    await page.waitForSelector('#livePause:not([disabled])');
    check(/odłączony/.test(await page.textContent('#liveState')) && await time() === stopped, 'without a microphone the recording waits');
    await page.evaluate(() => { window.noMicrophone = false; });
    await page.click('#livePause');
    await page.waitForFunction(before => document.getElementById('liveTime').textContent > before, stopped);
    check(await page.textContent('#livePause') === 'Pauza' && !/odłączony/.test(await page.textContent('#liveState')), 'the recording goes on with a new microphone');
    await pull();
    await page.waitForFunction(() => /odłączony/.test(document.getElementById('liveState').textContent));
    const sent = page.waitForResponse(response => response.url().endsWith('/finish'));
    await page.click('#liveEnd');
    check((await sent).ok(), 'what was recorded can still be finished');
    check(!problems.length, `no errors while recording (${problems.join('; ')})`);
    await context.close();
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

        await page.goto(`${app.url}/recordings?tool=live`);
        await page.waitForSelector('#liveUpload');
        await shot('live-upload');
        await page.selectOption('#liveLanguage', 'de');
        await page.setInputFiles('#liveFiles', [lecture, { ...lecture, name: 'Wykład 6.wav' }]);
        await page.waitForSelector('#lectureMarks[open]');
        check(await page.getAttribute('[data-tool="lecture"]', 'aria-checked') === 'true', 'a recording from a voice recorder is taken where lectures are recorded');
        check(await page.inputValue('#stepsOptions [data-option="language"] select') === 'de', 'the chosen language goes with the recording');
        await page.waitForSelector('#lectureMark:not([disabled])');
        await page.evaluate(() => { document.getElementById('lectureSound').currentTime = 4.2; });
        await page.click('#lectureMark');
        await page.evaluate(() => { document.getElementById('lectureSound').currentTime = 1; });
        await page.click('#lectureMark');
        await page.keyboard.press('w');
        check((await page.locator('#lectureMarkList [data-go]').allTextContents()).join() === '▶ 0:01,▶ 0:04', 'the star keeps moments in order, once each');
        await page.selectOption('#lectureFile', '1');
        await page.waitForSelector('#lectureMark:not([disabled])');
        check(await page.locator('#lectureMarkList li').count() === 0 && await page.textContent('#lectureMarksCount') === '2', 'each recording has its own moments');
        await page.selectOption('#lectureFile', '0');
        await page.click('#lectureMarkList [data-drop="0"]');
        await page.click('#lectureMarkList [data-go="0"]');
        check(Math.abs(await page.evaluate(() => document.getElementById('lectureSound').currentTime) - 4.2) < 1, 'a moment can be heard again');
        await shot('lecture-marks');
        await page.click('[data-tool="transcript"]');
        check(await page.isHidden('#lectureMarks') && await page.evaluate(() => document.getElementById('lectureSound').paused), 'other tools have no moments and the sound stops');
        await page.click('[data-tool="lecture"]');
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        await page.waitForURL('**/chat**', { timeout: 30000 });
        await page.waitForSelector('.note-stressed');
        check(/Zaznaczone przez Ciebie/.test(await page.textContent('.note-stressed')) && (await page.locator('.note-stressed .note-place').allTextContents()).join() === '▶ 0:04', 'the moment is in the note');
        await shot('lecture-marks-note');

        await page.goto(`${app.url}/recordings`);
        await page.setInputFiles('#stepsInput', { name: 'dyktafon.wma', mimeType: 'audio/x-ms-wma', buffer: Buffer.alloc(3000, 7) });
        await page.click('#lectureMarks summary');
        await page.waitForFunction(() => /odtworzyć/.test(document.getElementById('lectureSoundState').textContent));
        check(await page.isDisabled('#lectureMark'), 'a recording that cannot be played says so');

        await page.goto(`${app.url}/recordings`);
        await page.setInputFiles('#stepsInput', lecture);
        await page.waitForSelector('#stepsStart:not([disabled])');
        check(await page.evaluate(() => !document.getElementById('lectureMarks').open), 'marking does not get in the way');
        await page.click('#stepsStart');
        await page.waitForFunction(() => /notatk/i.test(document.getElementById('stepsStatus').textContent));
        await page.click('#stepsCancel');
        await page.waitForSelector('#stepsSetup:not(.hidden)');
        check(await page.isEnabled('#stepsStart'), 'after cancelling the file is still there');
        await page.click('[data-tool="transcript"]');
        check(!/slajdy/.test(await page.textContent('#stepsSource .drop-heading')), 'other tools keep their own words');

        await unplugged(browser, app.url, SHOTS);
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
        await page.setInputFiles('#stepsInput', lecture);
        await page.click('#lectureMarks summary');
        await page.waitForSelector('#lectureMark:not([disabled])');
        await page.click('#lectureMark');
        check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'marking fits on a phone');
        await shot('lecture-marks-phone');
        const asked = [];
        page.on('dialog', async dialog => { asked.push(dialog.type()); await dialog.accept(); });
        await page.goto(`${app.url}/recordings`);
        check(asked.join() === 'beforeunload', 'leaving with unsaved moments asks first');
        check(!problems.length, `no errors on the page (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
