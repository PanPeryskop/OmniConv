const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const PORT = Number(process.env.E2E_PORT || 5491);
const PAGES = ['/', '/settings', '/pdf', '/forms', '/anki', '/invoices', '/letters', '/jobs', '/chat', '/youtube'];

const look = () => {
    const root = getComputedStyle(document.documentElement);
    const read = name => root.getPropertyValue(name).trim();
    return { mode: document.documentElement.dataset.theme, accent: read('--accent-primary'), ground: read('--bg-primary'), last: read('--bg-tertiary'), text: read('--text-muted'), page: getComputedStyle(document.body).backgroundColor, bar: document.querySelector('meta[name="theme-color"]').content };
};

async function main() {
    const app = await startApp({ port: PORT });
    const browser = await chromium.launch();
    const problems = [];
    async function open(options = {}) {
        const page = await (await browser.newContext({ locale: 'pl-PL', colorScheme: 'light', viewport: { width: 1280, height: 900 }, ...options })).newPage();
        page.on('pageerror', error => problems.push(error.message));
        page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
        return page;
    }
    const pick = (page, name) => page.locator(`[data-colour="${name}"]`).click();
    const settled = page => page.waitForTimeout(450);
    try {
        const page = await open();
        await page.addInitScript(() => addEventListener('pagereveal', event => { window.moved = Boolean(event.viewTransition); }));
        await page.goto(`${app.url}/settings`);
        const before = await page.evaluate(look);
        check(before.accent === '#000000' && before.ground === '#ffffff', 'the look stays as it was until a colour is chosen');
        check(await page.locator('[data-colour]').count() === 7 && await page.locator('[data-colour="graphite"] input').isChecked(), 'six themes and an own colour can be chosen');
        const seen = [];
        for (const name of ['ocean', 'forest', 'plum', 'clay', 'rose']) {
            await pick(page, name);
            await settled(page);
            const now = await page.evaluate(look);
            const enough = await page.evaluate(({ accent, ground, last, text }) => [accent, text].every(one => [ground, last].every(two => OmniPalette.contrast(one, two) >= 4.5)), now);
            check(enough && now.bar === now.ground, `${name} has enough contrast`);
            seen.push(now.accent);
            if (SHOTS) await page.screenshot({ path: `${SHOTS}/theme-${name}.png` });
        }
        check(new Set(seen).size === 5, 'every theme is different');
        await pick(page, 'plum');
        await settled(page);
        const light = await page.evaluate(look);
        await page.click('#themeToggle');
        await settled(page);
        const dark = await page.evaluate(look);
        check(dark.mode === 'dark' && dark.accent !== light.accent && dark.ground !== light.ground, 'the colour has its own dark shades');
        await page.locator('a[href="/pdf"]').first().click();
        await page.waitForURL('**/pdf');
        const next = await page.evaluate(look);
        check(next.accent === dark.accent && next.mode === 'dark', 'the choice is kept on the next page');
        check(await page.evaluate(() => window.moved === true), 'pages change smoothly');

        for (const path of PAGES) {
            await page.goto(app.url + path);
            await page.waitForTimeout(150);
            if (SHOTS) await page.screenshot({ path: `${SHOTS}/themed${path.replace('/', '-')}-dark.png` });
        }
        await page.goto(`${app.url}/settings`);
        await page.locator('#paletteOwn').fill('#ffee00');
        await page.waitForTimeout(100);
        const own = await page.evaluate(look);
        check(await page.locator('[data-colour="own"]').evaluate(node => node.classList.contains('is-chosen')) && own.accent !== dark.accent, 'an own colour can be chosen');
        await page.click('#themeToggle');
        await settled(page);
        const yellow = await page.evaluate(look);
        check(await page.evaluate(({ accent, ground }) => OmniPalette.contrast(accent, ground) >= 4.5, yellow), `a bright yellow is darkened on a light page (${yellow.accent})`);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/theme-own.png` });

        const other = await page.context().newPage();
        await other.goto(`${app.url}/`);
        await pick(page, 'forest');
        await other.waitForFunction(old => getComputedStyle(document.documentElement).getPropertyValue('--accent-primary').trim() !== old, yellow.accent);
        check(true, 'other open tabs follow');
        await other.close();

        await settled(page);
        const start = await page.evaluate(() => document.documentElement.dataset.theme);
        const button = await page.locator('#themeToggle').boundingBox();
        const point = [button.x + button.width / 2, button.y + button.height / 2];
        await page.mouse.click(...point);
        await page.mouse.click(...point);
        await settled(page);
        check(await page.evaluate(() => document.documentElement.dataset.theme) === start, 'two quick clicks are both counted');
        const link = await page.locator('.nav-link[href="/pdf"]').boundingBox();
        await page.mouse.click(...point);
        await page.waitForTimeout(60);
        await page.mouse.click(link.x + link.width / 2, link.y + link.height / 2);
        await page.waitForURL('**/pdf', { timeout: 3000 });
        check(true, 'a click works while the colour is spreading');
        await page.mouse.click(link.x + link.width / 2, link.y + link.height / 2);
        await page.waitForLoadState();
        const home = await page.locator('.brand-link').boundingBox();
        await page.locator('.nav-link[href="/chat"], a[href="/chat"]').first().evaluate(node => node.click());
        await page.waitForURL('**/chat', { waitUntil: 'commit' });
        await page.waitForFunction(() => window.moved);
        await page.mouse.click(home.x + 12, home.y + 12);
        await page.waitForURL(url => url.pathname === '/', { timeout: 3000 });
        check(true, 'a click works while pages are changing');

        const calm = await open({ reducedMotion: 'reduce' });
        await calm.addInitScript(() => {
            addEventListener('pagereveal', event => { window.moved = Boolean(event.viewTransition); });
            const old = Document.prototype.startViewTransition;
            Document.prototype.startViewTransition = function start(...args) { window.spread = true; return old.apply(this, args); };
        });
        await calm.goto(`${app.url}/settings`);
        await calm.click('#themeToggle');
        check(await calm.evaluate(() => document.documentElement.dataset.theme === 'dark' && !window.spread), 'nothing moves when the system asks for less motion');
        await calm.locator('a[href="/pdf"]').first().click();
        await calm.waitForURL('**/pdf');
        check(await calm.evaluate(() => window.moved === false), 'pages change at once then');

        const phone = await open({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
        await phone.goto(`${app.url}/settings`);
        for (const lang of ['pl', 'en', 'de', 'es']) {
            await phone.evaluate(value => i18n.setLanguage(value), lang);
            await phone.waitForTimeout(150);
            const sizes = await phone.evaluate(() => ({ fits: document.documentElement.scrollWidth <= innerWidth, small: [...document.querySelectorAll('.palette-swatch')].filter(node => node.offsetWidth < 44 || node.offsetHeight < 44).length, names: [...document.querySelectorAll('.palette-swatch input')].map(node => node.getAttribute('aria-label')) }));
            check(sizes.fits && !sizes.small && sizes.names.every(name => name && !name.startsWith('palette_')), `the colours fit a phone in ${lang}: ${sizes.names.join(', ')}`);
            if (SHOTS) await phone.locator('#appearance').screenshot({ path: `${SHOTS}/theme-phone-${lang}.png` });
        }
        check(!problems.length, `no page errors ${problems.join('; ')}`);
    } catch (error) {
        console.error(error);
        process.exitCode = 1;
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
