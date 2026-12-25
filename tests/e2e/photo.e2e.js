const { chromium } = require('playwright');
const { startApp, check } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;

async function open(browser, app, tool, options = {}) {
    const context = await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 1000 }, ...options });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', error => problems.push(error.message));
    page.on('console', message => { if (/Content Security Policy|Refused to/i.test(message.text())) problems.push(message.text()); });
    await page.goto(`${app.url}/photo?tool=${tool}`);
    await page.waitForSelector(`#photoKinds .active[data-kind="${tool}"]`);
    return { page, problems, context };
}

const drawn = async (page, name, writing = false) => {
    const data = await page.evaluate(ink => {
        const canvas = Object.assign(document.createElement('canvas'), { width: 1200, height: 800 });
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = ink ? '#eeeae0' : '#4a9a58';
        ctx.fillRect(0, 0, 1200, 800);
        ctx.fillStyle = '#d22828';
        ctx.strokeStyle = '#1d2f8f';
        ctx.lineWidth = 10;
        ctx.beginPath();
        if (ink) {
            ctx.moveTo(300, 420);
            ctx.bezierCurveTo(400, 100, 450, 700, 560, 350);
            ctx.bezierCurveTo(600, 250, 650, 600, 900, 380);
            ctx.stroke();
        } else {
            ctx.arc(600, 400, 180, 0, 7);
            ctx.fill();
        }
        return canvas.toDataURL('image/png').split(',')[1];
    }, writing);
    return { name, mimeType: 'image/png', buffer: Buffer.from(data, 'base64') };
};

const pixels = (page, url, points) => page.evaluate(async ([address, places]) => {
    const image = new Image();
    image.src = address;
    await image.decode();
    const canvas = Object.assign(document.createElement('canvas'), { width: image.width, height: image.height });
    const ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0);
    return places.map(([x, y]) => [...ctx.getImageData(x, y, 1, 1).data]);
}, [url, points]);

const near = (color, wanted) => wanted.every((value, at) => Math.abs(color[at] - value) < 30);

async function place(page, x, y) {
    const box = await page.locator('#photoCanvas').boundingBox();
    const scale = Math.min(box.width / 1200, box.height / 800);
    return [box.x + (box.width - 1200 * scale) / 2 + x * scale, box.y + (box.height - 800 * scale) / 2 + y * scale];
}

async function drag(page, from, to) {
    await page.locator('#photoCanvas').scrollIntoViewIfNeeded();
    await page.mouse.move(...await place(page, ...from));
    await page.mouse.down();
    await page.mouse.move(...await place(page, ...to), { steps: 8 });
    await page.mouse.up();
}

const idle = page => page.waitForSelector('#photoBusy', { state: 'hidden', timeout: 60000 });

async function saved(page) {
    const before = await page.getAttribute('#stepsDownload', 'href');
    await page.click('#photoSave');
    await page.waitForFunction(old => !document.querySelector('#stepsResult').classList.contains('hidden') && document.querySelector('#stepsDownload').getAttribute('href') !== old, before, { timeout: 60000 });
    return page.getAttribute('#stepsDownload', 'href');
}

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5571), env: { E2E_PHOTO: '1' } });
    const browser = await chromium.launch();
    try {
        const { page, problems } = await open(browser, app, 'background');
        const shot = (name, target = page) => (SHOTS ? target.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }) : null);
        const answer = async choice => {
            await page.waitForSelector('.ask-dialog[open]');
            const text = await page.textContent('.ask-dialog[open]');
            await page.click(`.ask-dialog[open] [data-answer="${choice}"]`);
            return text;
        };

        await page.setInputFiles('#stepsInput', await drawn(page, 'piłka.png'));
        const asked = await answer('no');
        check(/144\s*MB/.test(asked) && /MIT/.test(asked), 'the size and the license of the model are told before it is downloaded');
        await idle(page);
        check(await page.isVisible('#photoFind') && await page.isHidden('#photoSave'), 'without the model nothing is shown as ready');
        await page.click('#photoFind');
        await answer('yes');
        await page.waitForSelector('#photoSave:not(.hidden)', { timeout: 60000 });
        await idle(page);
        check(/Obejrzyj krawędzie/.test(await page.textContent('#photoSay')), 'the app asks to look at the edges');
        await page.click('[data-tool="remove"]');
        await drag(page, [500, 400], [700, 400]);
        await page.click('[data-tool="add"]');
        await drag(page, [100, 100], [200, 100]);
        await page.$eval('#photoCompare', field => { field.value = 50; field.dispatchEvent(new Event('input', { bubbles: true })); });
        await shot('photo-background');
        await page.keyboard.press('Control+z');
        let colors = await pixels(page, await saved(page), [[600, 400], [600, 300], [150, 100], [1100, 700]]);
        check(colors[0][3] === 0 && near(colors[1], [210, 40, 40]) && colors[1][3] === 255, `the brush takes a piece away (${colors[0]} / ${colors[1]})`);
        check(colors[2][3] === 0 && colors[3][3] === 0, 'an undone stroke is not saved and the background is transparent');
        check(/piłka_bez_tla\.png/.test(await page.textContent('#stepsResultNames')), 'the name tells what was done');
        await page.selectOption('#photoBackdrop', 'color');
        await page.fill('#photoColor', '#0000ff');
        colors = await pixels(page, await saved(page), [[1100, 700]]);
        check(near(colors[0], [0, 0, 255]), 'the background gets a chosen color');

        await page.click('[data-kind="erase"]');
        await page.click('[data-tool="box"]');
        await drag(page, [380, 190], [820, 610]);
        await page.click('#photoErase');
        check(/208\s*MB/.test(await answer('yes')), 'erasing asks for its own model');
        await page.waitForSelector('#photoSave:not(.hidden)', { timeout: 60000 });
        await idle(page);
        await shot('photo-erase');
        colors = await pixels(page, await saved(page), [[600, 400], [1100, 700]]);
        check(near(colors[0], [74, 154, 88]) && String(colors[1]) === '74,154,88,255', `the thing is gone and the rest is the same (${colors.join(' / ')})`);
        await page.click('#photoUndo');
        check(await page.isHidden('#photoSave') && await page.isEnabled('#photoErase'), 'erasing can be undone and the mark comes back');

        await page.click('#photoOther');
        await page.waitForSelector('#stepsSource:not(.hidden)');
        await page.click('[data-kind="signature"]');
        await page.setInputFiles('#stepsInput', await drawn(page, 'kartka.png', true));
        await page.waitForSelector('#photoKeepSign:not(.hidden)', { timeout: 60000 });
        await idle(page);
        await page.click('#photoKeepSign');
        await page.waitForSelector('#photoKept:not(.hidden)');
        await shot('photo-signature');
        const kept = await page.evaluate(() => PdfSign.list().map(item => item.url));
        const paper = await pixels(page, kept[0], [[1, 1]]);
        check(kept.length === 1 && paper[0][3] === 0, 'the signature is waiting for the PDF editor, without paper');

        await page.click('#photoOther');
        await page.click('[data-kind="background"]');
        await page.setInputFiles('#stepsInput', [await drawn(page, 'a.png'), await drawn(page, 'b.png')]);
        await page.waitForSelector('#stepsStart:not([disabled])');
        check(await page.isHidden('#photoEditor') && await page.isVisible('[data-option="backdrop"]'), 'many photos have one list and one choice of background');
        await page.click('#stepsStart');
        await page.waitForSelector('#stepsResult:not(.hidden)', { timeout: 60000 });
        check(/a_bez_tla\.png, b_bez_tla\.png/.test(await page.textContent('#stepsResultNames')), 'many photos are done at once');

        const phone = await open(browser, app, 'erase', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, colorScheme: 'dark' });
        await phone.page.setInputFiles('#stepsInput', await drawn(phone.page, 'telefon.png'));
        await phone.page.waitForFunction(() => document.querySelector('#photoSay').textContent.includes('Zamaluj'));
        await idle(phone.page);
        await phone.page.locator('#photoCanvas').scrollIntoViewIfNeeded();
        const touch = await phone.context.newCDPSession(phone.page);
        const at = async (...points) => Promise.all(points.map(async point => { const [x, y] = await place(phone.page, ...point); return { x, y }; }));
        const send = (type, touchPoints) => touch.send('Input.dispatchTouchEvent', { type, touchPoints });
        await send('touchStart', await at([420, 400]));
        for (const x of [500, 600, 700, 780]) await send('touchMove', await at([x, 400]));
        await send('touchEnd', []);
        check(await phone.page.isEnabled('#photoErase'), 'a finger marks the thing');
        await phone.page.click('#photoUndo');
        const [one, two] = await at([500, 400], [700, 400]);
        await send('touchStart', [{ ...one, id: 0 }]);
        await send('touchStart', [{ ...one, id: 0 }, { ...two, id: 1 }]);
        await send('touchMove', [{ x: one.x - 60, y: one.y, id: 0 }, { x: two.x + 60, y: two.y, id: 1 }]);
        await send('touchEnd', []);
        check(await phone.page.isDisabled('#photoErase'), 'two fingers zoom in and mark nothing');
        const [corner] = await pixels(phone.page, await phone.page.$eval('#photoCanvas', canvas => canvas.toDataURL()), [[5, 5]]);
        check(corner[3] === 255, 'the photo is bigger after zooming in');
        await phone.page.click('#photoZoomFit');
        await send('touchStart', await at([420, 400]));
        for (const x of [500, 600, 700, 780]) await send('touchMove', await at([x, 400]));
        await send('touchEnd', []);
        check(await phone.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the page fits on a phone');
        await shot('photo-phone', phone.page);
        check(![...problems, ...phone.problems].length, `no errors on the pages (${[...problems, ...phone.problems].join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().then(() => process.exit(0), error => { console.error(error); process.exit(1); });
