const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const SITE = 'https://pc.example.ts.net';
const visible = (page, selector) => page.evaluate(query => Boolean(document.querySelector(query)?.getClientRects().length), selector);

async function open(browser, app, state, options = {}) {
    const context = await browser.newContext({ locale: 'en-US', ...options });
    const page = await context.newPage();
    await page.route('**/api/network', async route => {
        const response = await route.fetch();
        const body = await response.json();
        Object.assign(body.data, state);
        await route.fulfill({ response, json: body });
    });
    await page.goto(`${app.url}/settings#phone`);
    await page.waitForFunction(() => document.getElementById('installHint')?.textContent);
    return page;
}

const offer = page => page.evaluate(() => {
    const event = new Event('beforeinstallprompt', { cancelable: true });
    window.installAsked = 0;
    event.prompt = () => { window.installAsked += 1; };
    event.userChoice = Promise.resolve({ outcome: 'accepted' });
    window.dispatchEvent(event);
    return event.defaultPrevented;
});

const shot = async (page, name) => {
    await page.evaluate(() => document.getElementById('installRow').scrollIntoView({ block: 'center', behavior: 'instant' }));
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
};

async function main() {
    const app = await startApp();
    const browser = await chromium.launch();
    const phone = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
    try {
        const local = await open(browser, app, { local: true, install_url: SITE });
        const session = await local.context().newCDPSession(local);
        const { errors } = await session.send('Page.getAppManifest');
        const { installabilityErrors } = await session.send('Page.getInstallabilityErrors');
        const problems = installabilityErrors.map(item => item.errorId).filter(id => id !== 'in-incognito');
        check(!errors.length && !problems.length, `Chrome accepts the app (${[...errors.map(item => item.message), ...problems].join(', ')})`);
        check((await local.textContent('#installHint')).includes(SITE), 'the computer names the address for the phone');
        await local.click('#installQrToggle');
        await local.locator('#installQr :is(canvas, img):visible').first().waitFor();
        check(await visible(local, '#installQr'), 'the QR code is shown');
        await shot(local, 'install-computer');

        const none = await open(browser, app, { local: true, install_url: null });
        check(/tailscale serve/.test(await none.textContent('#installHint')) && !await visible(none, '#installQrToggle'), 'without https the missing step is named');

        const android = await open(browser, app, { local: false, install_url: SITE }, phone);
        check(!await visible(android, '#navInstall') && !await visible(android, '#installRow [data-install]'), 'no button before the browser is ready');
        check(await offer(android), 'the own banner of the browser is held back');
        check(await visible(android, '#installRow [data-install]'), 'the button is in the settings');
        await shot(android, 'install-phone');
        const outside = await android.evaluate(() => [...document.querySelectorAll('.settings-row .btn')].filter(button => {
            const inner = button.getBoundingClientRect();
            return inner.width && inner.right > button.closest('.settings-panel').getBoundingClientRect().right;
        }).map(button => button.textContent));
        check(!outside.length, `all buttons fit on a phone (${outside.join(', ')})`);
        await android.click('#installRow [data-install]');
        check(await android.evaluate(() => window.installAsked) === 1 && !await visible(android, '#installRow [data-install]'), 'a tap asks the browser once');

        const iphone = await open(browser, app, { local: false, install_url: SITE }, { ...phone, userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1' });
        check(/Share/.test(await iphone.textContent('#installHint')), 'an iPhone gets the steps for Safari');
    } finally {
        await browser.close();
        app.stop();
    }
}

main().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
