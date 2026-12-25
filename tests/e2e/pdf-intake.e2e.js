const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;

function picture(page) {
    return page.evaluate(() => {
        const canvas = Object.assign(document.createElement('canvas'), { width: 600, height: 800 });
        const context = canvas.getContext('2d');
        context.fillStyle = '#ffffff';
        context.fillRect(0, 0, 600, 800);
        context.fillStyle = '#000000';
        context.font = '40px sans-serif';
        context.fillText('Umowa najmu', 60, 100);
        return canvas.toDataURL('image/png').split(',')[1];
    });
}

function drop(page, files) {
    return page.evaluate(list => {
        const data = new DataTransfer();
        list.forEach(([name, type, content]) => data.items.add(new File([Uint8Array.from(atob(content), char => char.charCodeAt(0))], name, { type })));
        document.dispatchEvent(new DragEvent('drop', { dataTransfer: data, bubbles: true, cancelable: true }));
    }, files);
}

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5091) });
    const browser = await chromium.launch();
    try {
        const page = await (await browser.newContext({ locale: 'pl-PL', viewport: { width: 1280, height: 860 } })).newPage();
        const problems = [];
        page.on('pageerror', error => problems.push(error.message));
        await answerDialogs(page);
        await page.goto(`${app.url}/pdf`);
        const photo = ['kartka.png', 'image/png', await picture(page)];
        const notes = ['notatki.pdf', 'application/pdf', fs.readFileSync(path.join(FIXTURES, 'pe_test.pdf')).toString('base64')];
        const text = ['opis.md', 'text/markdown', Buffer.from('# Opis\n\nTekst').toString('base64')];
        const song = ['piosenka.mp3', 'audio/mpeg', Buffer.from('x').toString('base64')];
        const names = () => page.locator('#mergeList .merge-item-name').allTextContents();
        const toasts = () => page.locator('.toast-message').allTextContents();

        await drop(page, [photo, notes, song]);
        await page.waitForSelector('#mergeList .merge-item:nth-child(2)');
        check((await names()).join() === 'kartka.pdf,notatki.pdf', 'a photo dropped with a PDF becomes a PDF and keeps its place');
        check((await toasts()).some(line => /Zamieniono na PDF: kartka\.png/.test(line)), 'the page says what was changed to PDF');
        check((await toasts()).some(line => /Pominięto: piosenka\.mp3/.test(line)), 'the page names a file it cannot use');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/pdf-intake.png` });

        await drop(page, [text]);
        await page.waitForSelector('#mergeList .merge-item:nth-child(3)');
        check((await names())[2] === 'opis.pdf', 'a document dropped on an open file joins the list to merge');
        await page.click('#toolRun');
        await page.waitForSelector('#pdfResult:not(.hidden)');
        check(true, 'the files are merged');

        await page.evaluate(() => sessionStorage.clear());
        await page.goto(`${app.url}/pdf`);
        await drop(page, [song]);
        await page.waitForSelector('.toast-message');
        check(await page.isVisible('#pdfDrop') && !(await page.locator('#pdfDrop.uploading').count()), 'a file that cannot be used leaves the page as it was');
        await drop(page, [text]);
        await page.waitForSelector('#toolGroups .tool-card');
        check(await page.textContent('#pdfFileName') === 'opis.pdf', 'one document opens as a PDF');

        await page.click('.tool-card[data-tool="organize"]');
        await page.setInputFiles('#organizeInsertInput', { name: photo[0], mimeType: photo[1], buffer: Buffer.from(photo[2], 'base64') });
        await page.waitForSelector('#organizeGrid .page-thumb:nth-child(2)');
        check(true, 'a photo can be added as a page');

        await page.click('#pdfChange');
        await page.setInputFiles('#pdfInput', { name: 'zepsute.docx', mimeType: 'application/octet-stream', buffer: Buffer.from('nothing') });
        await page.waitForFunction(() => [...document.querySelectorAll('.toast-message')].some(line => /Nie udało się zamienić zepsute\.docx/.test(line.textContent)));
        check(await page.isVisible('#pdfDrop .drop-content'), 'a damaged document is named and the page waits for another file');
        check(!problems.length, `no errors on the page (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
