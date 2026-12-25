const { chromium } = require('playwright');
const path = require('path');
const { ROOT, FIXTURES, startApp, startFakeLm, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const machine = name => ({ OMNICONV_MACHINE: path.join(ROOT, 'tests', 'machines', `${name}.json`), LLM_MODEL: '', LLM_OCR_MODEL: '', LLM_ANKI_MODEL: '' });

async function visit(browser, app, { width, locale }) {
    const page = await (await browser.newContext({ locale, viewport: { width, height: 844 } })).newPage();
    page.problems = [];
    page.on('pageerror', error => page.problems.push(error.message));
    page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) page.problems.push(message.text()); });
    page.shot = name => (SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);
    page.home = app.url;
    return page;
}

const state = (page, id) => page.getAttribute(`[data-ability="${id}"]`, 'data-state');
const narrow = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

async function settings(page, name) {
    await page.goto(`${page.home}/settings#ai`);
    await page.waitForSelector('[data-ability="compress"]');
    await page.shot(name);
    check(await narrow(page), `${name}: nothing sticks out`);
}

async function main() {
    const port = Number(process.env.E2E_PORT || 5451);
    const browser = await chromium.launch();
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 6451) });
    let app = await startApp({ port, env: { ...lm.env, ...machine('p3_no_lm') } });
    try {
        let page = await visit(browser, app, { width: 1280, locale: 'pl-PL' });
        await settings(page, 'settings-off');
        check(await state(page, 'model') === 'start_lm', 'LM Studio is off');
        check(/RTX 3090, 24 GB · 15 GB RAM · Word · PowerPoint/.test(await page.innerText('#abilitiesComputer')), 'the computer is described');
        check(/Włącz LM Studio/.test(await page.innerText('[data-ability="model"] .btn')), 'one button says what to do');
        await page.selectOption('#abilitiesLevel', 'saving');
        await page.waitForFunction(async () => (await (await fetch('/api/settings')).json()).data.machine_level === 'saving');
        await page.reload();
        await page.waitForSelector('[data-ability="compress"]');
        check(await page.inputValue('#abilitiesLevel') === 'saving', 'the level is kept');
        await page.selectOption('#abilitiesLevel', 'auto');
        await page.click('#abilitiesRefresh');
        await page.waitForFunction(() => !document.getElementById('abilitiesRefresh').disabled);

        await page.goto(`${app.url}/scan?tool=handwriting`);
        await page.waitForSelector('[data-tool="handwriting"].active');
        await page.setInputFiles('#stepsInput', path.resolve(FIXTURES, 'pe_scan.pdf'));
        await page.waitForSelector('#stepsNeeds:not(.hidden)');
        check(/LM Studio nie jest włączone/.test(await page.innerText('#stepsNeeds')), 'handwriting says what is missing before the start');
        await page.waitForSelector('#stepsStart:not([disabled])');
        await page.click('#stepsStart');
        await page.waitForFunction(() => document.activeElement?.id === 'stepsNeeds');
        check(await page.isVisible('#stepsSetup') && !await page.isVisible('#stepsError'), 'the start stays on the same screen');
        await page.shot('handwriting-needs');

        await page.goto(`${app.url}/recipes`);
        await page.fill('#recipeWish', 'zrób notatkę');
        await page.click('#recipePlan');
        await page.waitForSelector('#recipeWishNote.is-error');
        check(/LM Studio nie jest włączone/.test(await page.innerText('#recipeWishNote')), 'the plan answers in Polish');
        check(!page.problems.length, `no page errors ${page.problems}`);
        app.stop();

        await new Promise(resolve => setTimeout(resolve, 1000));
        app = await startApp({ port, env: { ...lm.env, ...machine('p0') } });
        page = await visit(browser, app, { width: 390, locale: 'pl-PL' });
        await settings(page, 'settings-weak-phone');
        check(await state(page, 'model') === 'unavailable', 'a weak computer has no language model');
        await page.goto(`${app.url}/recipes`);
        for (const id of ['transcript', 'note', 'listen']) await page.selectOption('#recipeAdd', id);
        await page.setInputFiles('#stepsInput', path.resolve(FIXTURES, 'pe_test.pdf')).catch(() => null);
        const needs = await page.evaluate(async () => (await (await fetch('/api/steps/check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ steps: [{ id: 'note' }, { id: 'listen' }] }) })).json()).data.needs);
        check(needs.map(need => need.state).join() === 'unavailable,download', 'both gaps are known before the start');
        await page.goto(`${app.url}/scan?tool=handwriting`);
        await page.waitForSelector('[data-tool="handwriting"].active');
        await page.setInputFiles('#stepsInput', path.resolve(FIXTURES, 'pe_scan.pdf'));
        await page.waitForSelector('#stepsNeeds:not(.hidden)');
        await page.shot('needs-phone');
        check(await narrow(page), 'the notice fits a phone');
        check(!page.problems.length, `no page errors ${page.problems}`);

        for (const locale of ['en-US', 'de-DE', 'es-ES']) {
            page = await visit(browser, app, { width: 390, locale });
            await settings(page, `settings-${locale}`);
            check(!/ability_|abilities_|\{\w+\}/.test(await page.innerText('#abilities')), `${locale}: every text is translated`);
        }
        console.log('PASS abilities');
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
