const { spawnSync } = require('child_process');
const path = require('path');
const { chromium } = require('playwright');
const { startApp, check, PYTHON, ROOT } = require('./helpers');
const { startFirefox, sleep } = require('./firefox');

const shown = selector => Boolean(document.querySelector(selector)?.getClientRects().length);
const loaded = () => document.querySelectorAll('#retentionSelect option').length > 0;

async function chrome(fx, func) {
    const { contexts } = await fx.send('browsingContext.getTree', { maxDepth: 0, 'moz:scope': 'chrome' });
    for (const item of contexts) {
        const value = await fx.tabOf(item.context).run(func).catch(() => null);
        if (value) return value;
    }
    return null;
}

async function waitInBrowser(fx, func) {
    for (let attempt = 0; attempt < 100; attempt++) {
        const value = await chrome(fx, func);
        if (value) return value;
        await sleep(200);
    }
    throw new Error(`Timed out in the browser window: ${func}`);
}

spawnSync(PYTHON, [path.join(ROOT, 'scripts', 'build_extension.py')], { stdio: 'inherit' });

(async () => {
    const app = await startApp();
    const fx = await startFirefox({ extension: false });
    const browser = await chromium.launch();
    try {
        const version = (await (await fetch(`${app.url}/api/settings`)).json()).data.extension_version;
        if (!version) return console.log('skipped: there is no signed extension file');
        const page = await fx.open(`${app.url}/settings#extension`);
        await page.activate();
        await page.until(loaded);
        check(await page.run(shown, '#extensionInstall'), 'desktop Firefox can add the extension');
        check((await page.run(() => document.querySelector('#extensionInstallHint').textContent)).includes(version), 'the version is named');
        await page.run(() => document.querySelector('#extensionPanel').scrollIntoView({ block: 'center', behavior: 'instant' }));
        if (process.env.SHOTS) await page.shot(`${process.env.SHOTS}/extension-install.png`);
        await page.click('#extensionInstall');
        const question = await waitInBrowser(fx, () => {
            const popup = document.querySelector('#addon-webext-permissions-notification, #addon-install-blocked-notification');
            if (!popup?.button) return null;
            const id = popup.id;
            popup.button.click();
            return id;
        });
        if (/blocked/.test(question)) await waitInBrowser(fx, () => {
            const popup = document.querySelector('#addon-webext-permissions-notification');
            if (!popup?.button) return null;
            popup.button.click();
            return true;
        });
        const installed = await waitInBrowser(fx, async () => (await window.AddonManager.getAddonByID('omniconv@gad.local'))?.version);
        check(installed === version, `Firefox installed the extension (${question}, ${installed})`);

        const other = async options => {
            const context = await browser.newContext(options);
            const tab = await context.newPage();
            await tab.goto(`${app.url}/settings#extension`);
            await tab.waitForFunction(loaded);
            const visible = await tab.evaluate(shown, '#extensionInstall');
            await context.close();
            return visible;
        };
        check(!await other({}), 'other browsers do not see the button');
        const chrome = await browser.newPage({ locale: 'pl-PL' });
        await chrome.goto(`${app.url}/settings#extension`);
        await chrome.waitForFunction(loaded);
        await chrome.waitForSelector('#chromeRow:not(.hidden)');
        check(/extensions[\\/]build[\\/]chrome$/.test(await chrome.textContent('#chromeFolder')), 'Chrome gets three steps with the folder to choose');
        if (process.env.E2E_SHOTS) await chrome.screenshot({ path: `${process.env.E2E_SHOTS}/chrome-steps.png` });
        await chrome.close();
        check(!await other({ userAgent: 'Mozilla/5.0 (Android 15; Mobile; rv:140.0) Gecko/140.0 Firefox/140.0', isMobile: true, hasTouch: true }), 'Firefox on a phone does not see the button');
        check(!await other({ userAgent: 'Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0', isMobile: true, hasTouch: true }), 'nor does a phone that asks for the desktop page');
    } finally {
        await browser.close();
        await fx.stop();
        app.stop();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
