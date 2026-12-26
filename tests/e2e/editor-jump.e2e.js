const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { PYTHON, startApp, openEditor, check } = require('./helpers');

const DOCUMENT = `
import sys, pymupdf
doc = pymupdf.open()
for number in range(200):
    doc.new_page(width=500, height=700).insert_text((60, 80), f'Strona {number + 1}')
doc.save(sys.argv[1])
`;

(async () => {
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'editor-jump-')), 'long.pdf');
    execFileSync(PYTHON, ['-c', DOCUMENT, file]);
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5198) });
    const browser = await chromium.launch();
    try {
        const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
        const errors = await openEditor(page, app.url, file);
        await page.waitForSelector('.pe-page[data-page="0"]:not(.loading) .pe-block');
        await page.waitForSelector('.pe-page[data-page="1"]:not(.loading) .pe-block');
        await page.waitForFunction(() => !document.querySelector('.pe-page.loading'));
        const asked = [];
        let running = 0;
        let most = 0;
        await page.route('**/api/pdf/edit/page', async route => {
            asked.push(route.request().postDataJSON().page);
            most = Math.max(most, ++running);
            await new Promise(resolve => setTimeout(resolve, 150));
            await route.continue().catch(() => {});
            running--;
        });
        await page.click('#pePagePill button');
        await page.keyboard.type('180');
        await page.keyboard.press('Enter');
        await page.waitForSelector('.pe-page[data-page="179"]:not(.loading) .pe-block');
        check(asked[0] === 179, `the page that was asked for loads first (${asked.join(', ')})`);
        check(asked.length <= 6, `pages on the way are not loaded (${asked.length})`);
        await page.evaluate(async () => {
            const scroll = document.querySelector('#peScroll');
            for (let step = 0; step < 40; step++) {
                scroll.scrollBy({ top: -2500, behavior: 'instant' });
                await new Promise(resolve => setTimeout(resolve, 25));
            }
        });
        await page.waitForFunction(() => !document.querySelector('.pe-page.loading'));
        check(most <= 3, `at most three pages load at once (${most})`);
        check(asked.length < 30, `fast scrolling skips the pages in between (${asked.length})`);
        check(errors.length === 0, `no page errors (${errors.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
