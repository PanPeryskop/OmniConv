const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { PYTHON, startApp, openEditor, check } = require('./helpers');

const DOCUMENT = `
import sys, pymupdf
doc = pymupdf.open()
for number in range(12):
    page = doc.new_page(width=500, height=700)
    page.insert_htmlbox((60, 60, 440, 400), f'<p>Umowa numer {number + 1}. Wykonawca to Jan <b>Kowalski</b>.</p><p>Pan Kowalski mieszka w Gdyni, a Kowalskiemu nic nie grozi.</p>', css='body{font-family:sans-serif;font-size:12pt} p{margin:16pt 0}')
    page.insert_text((30, 400), 'Kopia Kowalski', rotate=90)
doc.save(sys.argv[1])
`;
const PICTURE = 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAYAAACNMs+9AAAAFUlEQVR42mNk+M9Qz0AEYBxVSF+FAAhKDveksOjmAAAAAElFTkSuQmCC';
const ready = number => `.pe-page[data-page="${number}"]:not(.loading):not(.stale)`;
const layout = (page, number = 0) => page.evaluate(id => PdfEditor.bridge.layout(id), number);
const ops = page => page.evaluate(() => PdfEditor.bridge.ops());
const text = data => data.blocks.map(block => block.lines.map(line => line.spans.map(span => span.t).join('')).join(' ')).join(' | ');

async function send(page, type, name, mime) {
    await page.evaluate(([kind, file, format, data]) => {
        const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
        const transfer = new DataTransfer();
        transfer.items.add(new File([bytes], file, { type: format }));
        if (kind === 'paste') {
            document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: transfer, bubbles: true, cancelable: true }));
            return;
        }
        const target = document.querySelector('.pe-page[data-page="0"]');
        const box = target.getBoundingClientRect();
        const place = { clientX: box.left + box.width / 2, clientY: box.top + box.height * 0.6, bubbles: true, cancelable: true, dataTransfer: transfer };
        ['dragenter', 'dragover', 'drop'].forEach(step => target.dispatchEvent(new DragEvent(step, place)));
    }, [type, name, mime, PICTURE]);
}

async function findAndReplace(page, width) {
    const compact = width < 761;
    if (compact) await page.click('[data-act="open-replace"]');
    else await page.keyboard.press('Control+f');
    await page.waitForSelector('[data-find="replacement"]');
    check(await page.evaluate(() => document.activeElement.dataset.find === 'query'), `${width}: the search field is ready for typing`);
    await page.keyboard.type('Kowalski');
    await page.check('[data-find="whole"]');
    await page.press('[data-find="query"]', 'Enter');
    await page.waitForSelector('.pe-result');
    check(await page.locator('.pe-result').count() === 36, `${width}: every match is listed`);
    check((await page.locator('.pe-result-text').first().textContent()).includes('Jan Kowalski'), `${width}: a match shows the words around it`);
    await page.press('[data-find="query"]', 'Enter');
    check(await page.locator('.pe-hit.current').count() === 1, `${width}: Enter goes to the next match`);
    await page.uncheck('.pe-result >> nth=0 >> [data-find="pick"]');
    check((await page.textContent('[data-find="replace"]')).includes('35'), `${width}: an unticked match is not counted`);
    await page.fill('[data-find="replacement"]', 'Nowak');
    await page.click('button[data-find="replace"]');
    await page.waitForSelector('.pe-sheet strong >> text=/Zamieniono 23/');
    check((await page.textContent('#peSheet')).includes('12 '), `${width}: turned text is reported`);
    const first = await layout(page);
    check(text(first).includes('Kowalski') && text(first).includes('Pan Nowak') && text(first).includes('Kowalskiemu'), `${width}: only chosen whole words change`);
    const bold = (await layout(page, 11)).blocks.flatMap(block => block.lines.flatMap(line => line.spans)).filter(span => span.b).map(span => span.t.trim());
    check(bold.join() === 'Nowak', `${width}: the new word is bold like the old one`);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/replaced-${width}.png` });
    await page.click('[data-sheet="close"]');
    await page.click('#peUndo');
    check((await ops(page)).length === 0, `${width}: one undo takes everything back`);
}

async function keyboard(page) {
    await page.keyboard.press('Control+s');
    await page.waitForSelector('.toast');
    check(await page.isVisible('#pdfEditor'), 'Ctrl+S without changes keeps the editor open');
    await page.evaluate(() => document.querySelector('#peScroll').scrollTo(0, 0));
    await page.keyboard.press('PageDown');
    await page.waitForFunction(() => document.querySelector('#peScroll').scrollTop > 400);
    await page.keyboard.press('PageUp');
    await page.waitForFunction(() => document.querySelector('#peScroll').scrollTop < 5);
    check(true, 'PageDown and PageUp scroll the document');
    await page.keyboard.press('End');
    await page.waitForFunction(() => document.querySelector('#pePagePill').textContent.startsWith('12 /'));
    await page.click('#pePagePill button');
    await page.keyboard.type('5');
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('#pePagePill').textContent.startsWith('5 /'));
    check(true, 'a typed page number opens that page');
    await page.keyboard.press('Home');
    await page.waitForFunction(() => document.querySelector('#pePagePill').textContent.startsWith('1 /'));
    await page.keyboard.press('?');
    await page.waitForSelector('.pe-keys');
    check(await page.locator('.pe-keys kbd').count() > 15, 'the question mark shows the shortcuts');
    await page.keyboard.press('Escape');
    check(!await page.isVisible('.pe-keys'), 'Escape closes the shortcuts');
}

async function pictures(page) {
    await send(page, 'paste', 'a.png', 'image/png');
    await page.waitForSelector(`${ready(0)} .pe-image.selected`);
    check((await ops(page)).length === 1, 'a pasted image lands on the page');
    await page.keyboard.press('Control+c');
    await page.keyboard.press('Control+v');
    await page.waitForFunction(() => PdfEditor.bridge.ops().length === 2);
    await page.waitForSelector(`${ready(0)} .pe-image.selected`);
    check((await layout(page)).images.length === 2, 'copy and paste of an object still works');
    await send(page, 'drop', 'b.png', 'image/png');
    await page.waitForFunction(() => PdfEditor.bridge.ops().length === 3);
    await page.waitForSelector(`${ready(0)} .pe-image.selected`);
    const [x0, , x1, y1] = (await layout(page)).images.at(-1).bbox;
    check(Math.abs((x0 + x1) / 2 - 250) < 3 && y1 > 400, 'a dropped image lands under the pointer');
    await send(page, 'drop', 'other.pdf', 'application/pdf');
    await page.waitForTimeout(300);
    check(await page.isVisible('#pdfEditor') && (await ops(page)).length === 3, 'another dropped file does not close the work');
    for (let step = 0; step < 3; step++) await page.click('#peUndo');
}

async function shapes(page, width) {
    await page.click('.pe-tool[data-tool="shape"]');
    await page.click('[data-act="paint"][data-value="fill"]');
    await page.click('[data-act="fill"][data-value="#16a34a"]');
    const box = await page.locator('.pe-page[data-page="0"]').boundingBox();
    await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.45);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.7, box.y + box.height * 0.6, { steps: 5 });
    await page.mouse.up();
    await page.click('.pe-tool[data-tool="edit"]');
    await page.waitForSelector(`${ready(0)} .pe-annot`);
    check((await layout(page)).annots[0].fill === '#16a34a', `${width}: a shape can be drawn with a fill`);
    await page.click('.pe-annot');
    await page.click('[data-act="style-fill"][data-value="#f97316"]');
    await page.click('[data-act="paint"][data-value="stroke"]');
    await page.click('[data-act="style-ink"][data-value="#2563eb"]');
    await page.click('[data-act="style-width"][data-value="5"]');
    await page.waitForSelector(`${ready(0)} .pe-annot.selected`);
    await page.evaluate(() => {
        const select = document.querySelector('[data-act="style-opacity"]');
        select.value = '0.5';
        select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await page.waitForFunction(async () => (await PdfEditor.bridge.layout(0)).annots[0].opacity === 0.5);
    await page.waitForSelector(`${ready(0)} .pe-annot.selected`);
    const [shape] = (await layout(page)).annots;
    check([shape.color, shape.fill, shape.width].join() === '#2563eb,#f97316,5', `${width}: colour, fill, width and opacity change and the shape stays selected`);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/shape-${width}.png` });
    while ((await ops(page)).length) await page.click('#peUndo');
}

async function turnedText(page, width, touch) {
    const box = await page.locator(`${ready(0)} .pe-fixed`).boundingBox();
    const at = [box.x + box.width / 2, box.y + box.height / 2];
    if (touch) await page.touchscreen.tap(...at);
    else await page.mouse.move(...at);
    await page.waitForSelector('.pe-tip');
    const tip = await page.locator('.pe-tip').boundingBox();
    check((await page.textContent('.pe-tip')).includes('obrócony') && tip.x >= 0 && tip.x + tip.width <= width, `${width}: turned text says why it cannot be changed`);
    const bar = await page.locator('#peDock').boundingBox();
    check(tip.y + tip.height <= bar.y, `${width}: the toolbar does not cover the explanation`);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/turned-${width}.png` });
}

(async () => {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'editor-tools-'));
    const file = path.join(folder, 'umowa.pdf');
    execFileSync(PYTHON, ['-c', DOCUMENT, file]);
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5196) });
    const browser = await chromium.launch();
    try {
        for (const [width, height] of [[1280, 900], [390, 844]]) {
            const touch = width < 761;
            const context = await browser.newContext({ viewport: { width, height }, locale: 'pl-PL', hasTouch: touch });
            const page = await context.newPage();
            const errors = await openEditor(page, app.url, file);
            await page.waitForSelector(`${ready(0)} .pe-block`);
            await turnedText(page, width, touch);
            await findAndReplace(page, width);
            await page.evaluate(() => document.querySelector('#peScroll').scrollTo(0, 0));
            await page.waitForSelector(`${ready(0)} .pe-block`);
            await shapes(page, width);
            if (!touch) {
                await pictures(page);
                await keyboard(page);
            }
            check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}: nothing sticks out of the screen`);
            check(errors.length === 0, `${width}: no page errors (${errors.join('; ')})`);
            await context.close();
        }
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
