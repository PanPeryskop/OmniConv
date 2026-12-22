const { spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');
const { ROOT, PYTHON } = require('./helpers');

const ORIGIN = 'chrome-extension://dncogfgadlkigkipompedeincgnafcjl';

async function startChrome(settings) {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'omniconv-chrome-'));
    const folder = path.join(home, 'extension');
    const built = spawnSync(PYTHON, [path.join(ROOT, 'scripts', 'build_extension.py'), folder], { encoding: 'utf8' });
    if (built.status) throw new Error(built.stderr);
    const binary = process.env.CHROME_EXE ? { executablePath: process.env.CHROME_EXE } : { channel: 'chromium' };
    const context = await chromium.launchPersistentContext(path.join(home, 'profile'), {
        ...binary, headless: true, viewport: { width: 1000, height: 760 }, args: [`--disable-extensions-except=${folder}`, `--load-extension=${folder}`]
    });
    const worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker', { timeout: 20000 });
    const errors = [];
    const watch = page => page.on('pageerror', error => errors.push(error.message));
    worker.on('console', message => message.type() === 'error' && errors.push(message.text()));
    context.on('page', watch);
    context.pages().forEach(watch);
    await worker.evaluate(async values => chrome.storage.local.set({ settings: values }), settings);
    const control = await context.newPage();
    await control.goto(`${ORIGIN}/options.html`);
    async function stop() {
        await context.close();
        fs.rmSync(home, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
    }
    return { context, worker, control, errors, stop };
}

module.exports = { ORIGIN, startChrome };
