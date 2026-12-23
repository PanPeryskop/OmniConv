const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { ROOT } = require('./helpers');

const BINARY = process.env.FIREFOX_EXE || (process.platform === 'win32' ? 'C:/Program Files/Mozilla Firefox/firefox.exe' : 'firefox');
const EXTENSION = path.join(ROOT, 'extensions', 'firefox');
const ID = 'omniconv@gad.local';
const UUID = '8a6bd0f6-5a1c-4a5b-9d1e-0c3f1b7e2a11';
const PREFS = {
    'extensions.webextensions.uuids': JSON.stringify({ [ID]: UUID }),
    'browser.shell.checkDefaultBrowser': false,
    'browser.startup.page': 0,
    'browser.aboutwelcome.enabled': false,
    'datareporting.policy.dataSubmissionEnabled': false,
    'datareporting.healthreport.uploadEnabled': false,
    'toolkit.telemetry.enabled': false,
    'app.update.enabled': false,
    'app.normandy.enabled': false,
    'browser.download.folderList': 2,
    'browser.download.useDownloadDir': true,
    'dom.disable_open_during_load': false,
    'media.volume_scale': '0.0',
    'remote.log.level': 'Warn'
};

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function startFirefox({ headless = true, settings = {}, prefs: extra = {}, extension = true } = {}) {
    const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'omniconv-firefox-'));
    const downloads = path.join(profile, 'downloads');
    fs.mkdirSync(downloads);
    const prefs = { ...PREFS, ...extra, 'browser.download.dir': downloads };
    fs.writeFileSync(path.join(profile, 'user.js'), Object.entries(prefs).map(([key, value]) => `user_pref(${JSON.stringify(key)}, ${JSON.stringify(value)});`).join('\n'));
    const args = ['-no-remote', '-profile', profile, '--remote-debugging-port', '0', ...(headless ? ['-headless'] : []), 'about:blank'];
    const child = spawn(BINARY, args, { stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, MOZ_CRASHREPORTER_DISABLE: '1', MOZ_REMOTE_ALLOW_SYSTEM_ACCESS: '1' } });
    const address = await new Promise((resolve, reject) => {
        let output = '';
        const timer = setTimeout(() => reject(new Error(`Firefox did not start: ${output.slice(-500)}`)), 40000);
        child.stderr.on('data', chunk => {
            output += chunk;
            const match = /WebDriver BiDi listening on (ws:\/\/\S+)/.exec(output);
            if (!match) return;
            clearTimeout(timer);
            resolve(match[1]);
        });
        child.on('error', reject);
    });
    const socket = new WebSocket(`${address}/session`);
    await new Promise((resolve, reject) => {
        socket.onopen = resolve;
        socket.onerror = () => reject(new Error('No connection to Firefox'));
    });
    const waiting = new Map();
    const logs = [];
    let counter = 0;
    socket.onmessage = event => {
        const message = JSON.parse(event.data);
        if (message.type === 'event' && message.method === 'log.entryAdded') logs.push(message.params);
        const entry = waiting.get(message.id);
        if (!entry) return;
        waiting.delete(message.id);
        if (message.type === 'error') entry.reject(new Error(`${message.error}: ${message.message}`));
        else entry.resolve(message.result);
    };
    const send = (method, params = {}) => new Promise((resolve, reject) => {
        const id = ++counter;
        waiting.set(id, { resolve, reject });
        socket.send(JSON.stringify({ id, method, params }));
    });

    await send('session.new', { capabilities: { alwaysMatch: { acceptInsecureCerts: true } } });
    await send('session.subscribe', { events: ['log.entryAdded'] });
    if (extension) await send('webExtension.install', { extensionData: { type: 'path', path: EXTENSION } });

    const contexts = async () => (await send('browsingContext.getTree', { maxDepth: 0 })).contexts;

    function tab(context) {
        const page = {
            context,
            goto: url => send('browsingContext.navigate', { context, url, wait: 'complete' }),
            activate: () => send('browsingContext.activate', { context }),
            close: () => send('browsingContext.close', { context }),
            async run(func, ...values) {
                const { result, exceptionDetails } = await send('script.callFunction', {
                    target: { context }, awaitPromise: true, userActivation: true,
                    functionDeclaration: `async (text) => JSON.stringify(await (${func})(...JSON.parse(text)))`,
                    arguments: [{ type: 'string', value: JSON.stringify(values) }]
                });
                if (exceptionDetails) throw new Error(exceptionDetails.text);
                return result.value === undefined ? undefined : JSON.parse(result.value);
            },
            async until(func, ...values) {
                const end = Date.now() + 30000;
                while (Date.now() < end) {
                    const value = await page.run(func, ...values).catch(() => null);
                    if (value) return value;
                    await sleep(150);
                }
                throw new Error(`Timed out: ${func}`);
            },
            click: selector => page.run(query => document.querySelector(query).click(), selector),
            async shot(file) {
                const { data } = await send('browsingContext.captureScreenshot', { context });
                fs.writeFileSync(file, Buffer.from(data, 'base64'));
            },
            async drag(from, to) {
                const move = ([x, y]) => ({ type: 'pointerMove', x, y, duration: 60 });
                await send('input.performActions', {
                    context, actions: [{ type: 'pointer', id: 'mouse', parameters: { pointerType: 'mouse' }, actions: [move(from), { type: 'pointerDown', button: 0 }, move([(from[0] + to[0]) / 2, (from[1] + to[1]) / 2]), move(to), { type: 'pointerUp', button: 0 }] }]
                });
            },
            size: (width, height) => page.until((x, y) => {
                if (document.readyState !== 'complete' || !document.body) return false;
                Object.assign(document.documentElement.style, { width: `${x}px`, height: `${y}px` });
                if (document.body.classList.contains('sidebar')) document.body.style.height = `${y}px`;
                return true;
            }, width, height)
        };
        return page;
    }

    async function open(url) {
        const { context } = await send('browsingContext.create', { type: 'tab' });
        const page = tab(context);
        await page.goto(url);
        return page;
    }

    async function findTab(match, timeout = 30000) {
        const end = Date.now() + timeout;
        while (Date.now() < end) {
            const found = (await contexts()).find(item => match(item.url));
            if (found) return tab(found.context);
            await sleep(200);
        }
        throw new Error(`No tab found: ${(await contexts()).map(item => item.url).join(', ')}`);
    }

    async function stop() {
        await Promise.race([send('browser.close').catch(() => {}), sleep(5000)]);
        socket.close();
        if (child.exitCode === null) {
            await sleep(500);
            child.kill();
        }
        await sleep(500);
        fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
    }

    if (!extension) return { send, open, stop, logs, tabOf: tab };
    const base = `moz-extension://${UUID}`;
    const options = await findTab(url => url.startsWith(base), 8000).catch(() => null) || await open(`${base}/options.html`);
    await options.run(async values => browser.storage.local.set({ settings: values }), settings);
    return { send, open, findTab, tabOf: tab, contexts, stop, logs, downloads, base, control: options };
}

module.exports = { ORIGIN: `moz-extension://${UUID}`, startFirefox, sleep };
