const { chromium } = require('playwright');
const { startApp, openEditor, answerDialogs, check } = require('./helpers');

const READY = '.pe-page[data-page="0"]:not(.loading):not(.stale)';
const annots = page => page.evaluate(async () => (await PdfEditor.bridge.layout(0)).annots);

async function drag(page, from, to) {
    await page.mouse.move(...from);
    await page.mouse.down();
    await page.mouse.move((from[0] + to[0]) / 2, (from[1] + to[1]) / 2, { steps: 4 });
    await page.mouse.move(...to, { steps: 4 });
    await page.mouse.up();
}

(async () => {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5193) });
    const browser = await chromium.launch();
    try {
        for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
            const page = await browser.newPage({ viewport, locale: 'pl-PL' });
            await answerDialogs(page);
            const errors = await openEditor(page, app.url);
            await page.waitForSelector(`${READY} .pe-block`);
            for (const op of [{ kind: 'arrow', rect: [120, 300, 260, 340] }, { kind: 'line', rect: [120, 300, 260, 340] }, { kind: 'ink', points: [[[120, 300], [200, 340], [260, 310]]] }]) {
                await page.evaluate(change => PdfEditor.bridge.apply([{ type: 'annot', page: 0, color: '#2563eb', width: 3, ...change }]), op);
                await page.waitForSelector(`${READY} .pe-annot.movable`);
                const [before] = await annots(page);
                const box = await page.locator(`${READY} .pe-annot.movable`).boundingBox();
                const middle = [box.x + box.width / 2, box.y + box.height / 2];
                await drag(page, middle, [middle[0] + 60, middle[1] + 80]);
                await page.waitForFunction(() => PdfEditor.bridge.ops().length === 2);
                await page.waitForSelector(`${READY} .pe-annot.selected`);
                const [after] = await annots(page);
                check(after.rect[0] > before.rect[0] + 10 && after.rect[1] > before.rect[1] + 10, `${viewport.width}: ${op.kind} moves with the mouse`);
                await page.keyboard.press('ArrowRight');
                await page.waitForFunction(() => PdfEditor.bridge.ops().length === 3);
                const [nudged] = await annots(page);
                check(nudged.rect[0] > after.rect[0] + 0.5, `${viewport.width}: ${op.kind} moves with the keyboard`);
                for (let step = 0; step < 3; step++) await page.click('#peUndo');
                await page.waitForFunction(() => !document.querySelector('.pe-page[data-page="0"] .pe-annot'));
            }
            check(errors.length === 0, `no page errors (${errors.join('; ')})`);
            await page.close();
        }
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
