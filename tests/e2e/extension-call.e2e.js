const http = require('http');
const path = require('path');
const { startApp, startFakeLm, check, allowExtension, listen } = require('./helpers');
const { startFirefox, ORIGIN, sleep } = require('./firefox');
const chrome = require('./chrome');

const json = data => [{ text: JSON.stringify(data) }];
const NEVER = { outdated: [], repeated: [], answered: [] };
const RULES = [
    { match: 'decisions, tasks and questions', steps: json({ title: 'Ustalenia o dźwięku', summary: 'Ustalono ton.', ...NEVER }) },
    { match: '^<material>', steps: json({
        sections: [{ title: 'Ton', text: '- Słychać ton', passages: [1] }], decisions: [{ text: 'Zostaje jeden ton', quote: 'W sekundzie 0 słychać ton', passage: 1 }],
        tasks: [{ text: 'Sprawdzić ton', quote: 'W sekundzie 2 słychać ton', passage: 1, who: 'Ja', due: 'do piątku' }], questions: []
    }) }
];
const CALL = `<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Zebranie działu</title></head><body><h1>Zebranie działu</h1><p>To jest strona rozmowy z kilkoma słowami opisu.</p>
<video id="me" muted autoplay></video><script>
window.join = async () => {
    const sound = window.sound = new AudioContext(), tone = sound.createOscillator(), gain = window.gain = sound.createGain(), out = sound.createMediaStreamDestination();
    tone.frequency.value = 1000; gain.gain.value = 0.5; tone.connect(gain); gain.connect(out); tone.start(); await sound.resume();
    const here = window.here = new RTCPeerConnection(), there = window.there = new RTCPeerConnection();
    here.onicecandidate = event => event.candidate && there.addIceCandidate(event.candidate);
    there.onicecandidate = event => event.candidate && here.addIceCandidate(event.candidate);
    there.ontrack = event => { const media = document.createElement('audio'); media.autoplay = true; media.srcObject = new MediaStream([event.track]); document.body.append(media); media.play(); };
    here.addTrack(out.stream.getAudioTracks()[0], out.stream);
    await here.setLocalDescription(await here.createOffer()); await there.setRemoteDescription(here.localDescription);
    await there.setLocalDescription(await there.createAnswer()); await here.setRemoteDescription(there.localDescription);
};
</script></body></html>`;

const shot = (page, name) => (process.env.E2E_SHOTS ? page.shot(path.join(process.env.E2E_SHOTS, `call-${name}.png`)) : null);

async function record({ kind, page, panel, noteTab, stored }) {
    const text = selector => panel.run(query => document.querySelector(query).textContent.trim(), selector);
    await panel.until(() => document.querySelector('.subject-title')?.textContent === 'Zebranie działu');
    check(await panel.run(() => document.querySelector('#useFilm').hidden), `${kind}: nothing is offered before the call`);
    await panel.run(() => listening.ask(current, null));
    check(await panel.run(() => document.querySelector('#callStart').disabled && !document.querySelector('#callJoin').hidden), `${kind}: alone in the call you are told to wait`);
    await shot(panel, `${kind}-alone`);
    await page.run(() => window.join());
    await panel.until(() => !document.querySelector('#callStart').disabled && document.querySelector('#callJoin').hidden);
    check(true, `${kind}: recording can start as soon as somebody is there`);
    await panel.click('#callCancel');
    await panel.until(() => !document.querySelector('#useFilm').hidden && document.querySelector('#useFilm').textContent.trim() === 'Nagraj rozmowę');
    await panel.run(async () => {
        const area = (globalThis.browser || chrome), { id } = await area.windows.getCurrent();
        await area.storage.session.set({ [`call-request:${id}`]: true });
    });
    await panel.until(() => !document.querySelector('#callAsk').hidden);
    check(true, `${kind}: the button in the menu opens the question about recording`);
    await panel.click('#callCancel');
    check(await panel.run(() => document.querySelector('#callAsk').hidden && !document.querySelector('#useFilm').hidden), `${kind}: saying no records nothing`);
    await panel.click('#useFilm');
    check(/Powiedz wszystkim, że nagrywasz/.test(await text('#callAsk')) && await panel.run(() => document.querySelector('#listen').hidden), `${kind}: consent is asked for before anything is recorded`);
    await shot(panel, `${kind}-ask`);
    await panel.click('#callStart');
    await panel.until(() => /Nagrywam · 0:0[4-9]/.test(document.querySelector('#listenState').textContent));
    check(/Hz/.test(await panel.until(() => document.querySelector('#listenText').textContent)), `${kind}: words appear during the call`);
    await page.run(() => { window.gain.gain.value = 0; });
    await sleep(4500);
    const { mine } = await stored();
    check(mine.length >= 1 && mine[0][0] > 3, `${kind}: my words are told apart from the others (${JSON.stringify(mine)})`);
    await shot(panel, `${kind}-on`);
    await panel.click('#listenVoice');
    await panel.until(() => document.querySelector('#listenVoice').textContent === 'Włącz mój mikrofon');
    await sleep(700);
    const quiet = (await stored()).mine.at(-1)[1];
    await sleep(1500);
    check((await stored()).mine.at(-1)[1] === quiet, `${kind}: the microphone can be turned off`);
    await panel.reload();
    await panel.until(() => /Nagrano 0:/.test(document.querySelector('#listenState')?.textContent));
    check(/bezpieczne/.test(await text('#listenHint')), `${kind}: after closing the panel the recording waits`);
    const before = await text('#listenState');
    await page.run(() => { window.gain.gain.value = 0.5; });
    await panel.click('#listenResume');
    await panel.until(old => /Nagrywam/.test(document.querySelector('#listenState').textContent) && document.querySelector('#listenState').textContent.slice(-4) > old.slice(-4), before);
    check(true, `${kind}: the same recording goes on`);
    await panel.click('#listenDone');
    const note = await noteTab();
    await note.until(() => document.querySelector('.note-agreed'));
    const shown = await note.run(() => document.querySelector('.note').innerText);
    check(/(Decyzje|Decisions)[\s\S]*Zostaje jeden ton[\s\S]*(Zadania|Tasks)[\s\S]*Ja: Sprawdzić ton/i.test(shown) && !/do piątku/.test(shown), `${kind}: the note has decisions and tasks, without a made-up time limit (${JSON.stringify(shown.slice(0, 400))})`);
    await shot(note, `${kind}-note`);
    await panel.until(() => document.querySelector('.subject-item small')?.textContent.startsWith('Nagranie'));
    check(true, `${kind}: the call can be asked about`);
}

async function firefox(app, site) {
    const fx = await startFirefox({ settings: { language: 'pl', theme: 'dark', serverUrl: app.url, notifications: false }, prefs: { 'intl.accept_languages': 'pl', 'media.navigator.streams.fake': true, 'media.navigator.permission.disabled': true, 'media.peerconnection.ice.obfuscate_host_addresses': false, 'media.peerconnection.ice.loopback': true, 'media.autoplay.default': 0 } });
    try {
        await fx.control.run(async url => { await fetch(`${url}/api/jobs`, { credentials: 'include' }); }, app.url);
        await allowExtension(app, ORIGIN);
        const page = await fx.open(`${site}/rozmowa`);
        if (!await page.run(() => Promise.race([new AudioContext().resume().then(() => true), new Promise(done => setTimeout(done, 5000, false))]))) {
            check(process.env.CI, 'firefox: only a CI computer may have no sound card');
            console.log('  skipped - firefox: no sound card here, Chrome checks the call');
            return;
        }
        const panel = await fx.open(`${fx.base}/sidebar.html`);
        await panel.size(360, 760);
        await page.activate();
        panel.reload = async () => { await panel.goto(`${fx.base}/sidebar.html`); await panel.size(360, 760); await page.activate(); };
        const stored = () => fx.control.run(async () => Object.values(await browser.storage.session.get()).find(value => value.listen).listen);
        await record({ kind: 'firefox', page, panel, stored, noteTab: () => fx.findTab(url => url.includes('/chat')) });
        const errors = fx.logs.filter(entry => entry.level === 'error' && /moz-extension/.test(JSON.stringify(entry.stackTrace || '')));
        check(!errors.length, `firefox: no extension errors (${errors.map(entry => entry.text).join('; ')})`);
    } catch (error) {
        console.error(fx.logs.map(entry => entry.text).slice(-10));
        throw error;
    } finally {
        await fx.stop();
    }
}

async function chromium(app, site) {
    const cr = await chrome.startChrome({ language: 'pl', theme: 'dark', serverUrl: app.url, notifications: false }, ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required']);
    const wrap = page => ({
        run: (func, ...values) => page.evaluate(`(${func})(...${JSON.stringify(values)})`),
        until: async (func, ...values) => {
            const end = Date.now() + 30000;
            while (Date.now() < end) {
                const value = await page.evaluate(`(${func})(...${JSON.stringify(values)})`).catch(() => null);
                if (value) return value;
                await sleep(150);
            }
            throw new Error(`Timed out: ${func}`);
        },
        click: selector => page.evaluate(query => document.querySelector(query).click(), selector),
        shot: file => page.screenshot({ path: file })
    });
    try {
        await cr.control.evaluate(async url => { await fetch(`${url}/api/jobs`, { credentials: 'include' }); }, app.url);
        await allowExtension(app, chrome.ORIGIN);
        const tab = await cr.context.newPage();
        await tab.goto(`${site}/rozmowa`);
        const side = await cr.context.newPage();
        await side.setViewportSize({ width: 360, height: 760 });
        await side.goto(`${chrome.ORIGIN}/sidebar.html`);
        await tab.bringToFront();
        const panel = { ...wrap(side), reload: async () => { await side.reload(); await tab.bringToFront(); } };
        const stored = () => cr.control.evaluate(async () => Object.values(await chrome.storage.session.get()).find(value => value.listen).listen);
        const noteTab = async () => {
            for (let attempt = 0; attempt < 200; attempt += 1) {
                const found = cr.context.pages().find(page => page.url().includes('/chat'));
                if (found) return wrap(found);
                await sleep(200);
            }
            throw new Error('No note tab');
        };
        await record({ kind: 'chrome', page: wrap(tab), panel, stored, noteTab });
        check(!cr.errors.length, `chrome: no extension errors (${cr.errors.join('; ')})`);
    } finally {
        await cr.stop();
    }
}

(async () => {
    const wanted = process.env.CALL_BROWSER;
    const server = http.createServer((req, res) => res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(CALL));
    const site = await listen(server);
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5318), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5118), env: { ...lm.env, E2E_SPEECH: 'fake' } });
    try {
        if (wanted !== 'chrome') await firefox(app, site);
        if (wanted !== 'firefox') await chromium(app, site);
    } catch (error) {
        console.error(app.child.logs().slice(-1500));
        throw error;
    } finally {
        app.stop();
        lm.stop();
        server.close();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
