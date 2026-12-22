const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const CODE = 'REMOTE22';
const HOST = 'phone.test';
const HIDDEN = ['#startPageRow', '#networkRow', '#tailnetRow', '#results', '#search', '#models', '#extensionRow'];

const tabs = page => page.$$eval('#settingsMenu a', links => links.map(link => link.hash));

async function settings(page, url, tab) {
    await page.goto(`${url}/settings#${tab}`);
    await page.waitForFunction(() => document.querySelector('#settingsMenu a') && document.getElementById('installHint')?.textContent);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${new URL(url).hostname}-${tab}-${page.viewportSize().width}.png`, fullPage: true });
}

async function main() {
    const app = await startApp({ env: { E2E_ACCESS_CODE: CODE, OMNICONV_ALLOWED_HOSTS: HOST } });
    const browser = await chromium.launch({ args: [`--host-resolver-rules=MAP ${HOST} 127.0.0.1`] });
    try {
        const remote = app.url.replace('127.0.0.1', HOST);
        const context = await browser.newContext({ locale: 'en-US', viewport: { width: 390, height: 844 }, extraHTTPHeaders: { 'X-OmniConv-Code': CODE } });
        const phone = await context.newPage();
        const errors = [], refused = [];
        phone.on('pageerror', error => errors.push(error.message));
        phone.on('response', response => { if (response.status() === 403) refused.push(response.url()); });
        for (const tab of ['general', 'phone', 'files', 'ai', 'privacy', 'about']) {
            await settings(phone, remote, tab);
            const seen = [];
            for (const selector of HIDDEN) if (await phone.isVisible(selector)) seen.push(selector);
            check(!seen.length, `${tab}: nothing about the computer is shown (${seen.join(', ')})`);
        }
        await phone.waitForFunction(() => document.getElementById('settingsRemoteNote')?.textContent.includes('http://localhost:'));
        check(await phone.isVisible('#settingsRemoteNote'), 'the page says where the rest is');
        check((await tabs(phone)).join() === '#general,#phone,#files,#ai,#privacy,#about', `sections: ${await tabs(phone)}`);
        check(!refused.length, `the page asks for nothing it may not see (${refused.join(', ')})`);

        const asked = await phone.evaluate(async () => {
            try {
                await OmniSpeech.ready(() => null);
            } catch (error) {
                return error.code;
            }
            return null;
        });
        check(asked === 'err_model_local_only', `a phone is told where to download the model (${asked})`);
        check(!errors.length, `no page errors (${errors.join('; ')})`);

        const own = await (await browser.newContext({ locale: 'en-US', viewport: { width: 1280, height: 800 } })).newPage();
        await settings(own, app.url, 'general');
        check(await own.isVisible('#startPageRow'), 'localhost sees the start page');
        await settings(own, app.url, 'files');
        await own.waitForSelector('#results', { state: 'visible' });
        await settings(own, app.url, 'ai');
        check(await own.isVisible('#models') && await own.isVisible('#search'), 'localhost sees the models');
        check(await own.isVisible('#ocr') && !await own.$('#settingsRemoteNote'), 'localhost has no note');
    } finally {
        await browser.close();
        app.stop();
    }
}

main().then(() => process.exit(process.exitCode || 0), error => {
    console.error(error);
    process.exit(1);
});
