const { chromium } = require('playwright');
const path = require('path');
const { answerDialogs, startApp, check, FIXTURES } = require('./helpers');

const SHOTS = process.env.E2E_SHOTS;
const ASKED = {
    pl: {
        połącz: 'merge', 'polacz pdfy': 'merge', 'łączenie plików': 'merge', hasło: 'protect', haslem: 'protect', 'usuń hasło': 'unlock', ocr: 'ocr', tłumacz: 'translate',
        'przetłumacz umowę na polski': 'translate', zmniejsz: 'compress', 'zmniejszenie zdjęć': 'compress', 'przetłumacz pdf': 'translate_pdf', napisy: 'subtitles', 'podpisać umowę': 'sign', fiszki: 'cards',
        obroc: 'organize', youtube: 'youtube', merge: 'merge', 'pdf na word': 'to_word', 'word na pdf': 'to_pdf', 'mp3 z filmu': 'to_mp3', 'skan na word': 'scan_word', 'sterta skanów': 'pile', 'rozdziel stos kartek': 'pile'
    },
    en: { join: 'merge', passwords: 'protect', ocr: 'ocr', translate: 'translate', 'shrink video': 'compress', 'rotate a page': 'organize', 'pile of papers': 'pile' },
    de: { zusammenfuegen: 'merge', zusammenfügen: 'merge', passwort: 'protect', ocr: 'ocr', übersetzen: 'translate', verkleinern: 'compress', 'stapel scans': 'pile' },
    es: { unir: 'merge', contrasena: 'protect', ocr: 'ocr', traducir: 'translate', reducir: 'compress', 'pila de papeles': 'pile' }
};

async function main() {
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5093) });
    const browser = await chromium.launch();
    try {
        const problems = [];
        const open = async (language, viewport = { width: 1280, height: 860 }) => {
            const page = await (await browser.newContext({ locale: language, viewport })).newPage();
            page.on('pageerror', error => problems.push(error.message));
            await answerDialogs(page);
            return page;
        };
        const pdf = path.join(FIXTURES, 'pe_test.pdf');

        for (const [language, asked] of Object.entries(ASKED)) {
            const page = await open(language);
            await page.goto(`${app.url}/jobs`);
            const wrong = await page.evaluate(list => Object.entries(list).map(([words, id]) => [words, id, OmniActions.find(words)[0]?.id]).filter(([, id, found]) => id !== found), asked);
            check(!wrong.length, `${language}: words lead to the right action (${JSON.stringify(wrong)})`);
            check(await page.evaluate(() => !OmniActions.find('entropia').length && !OmniActions.find('na').length), `${language}: other words lead to none`);
            await page.context().close();
        }

        const page = await open('pl');
        const search = async words => {
            await page.keyboard.press('Control+k');
            await page.waitForSelector('.find-dialog[open]');
            const answer = page.waitForResponse(response => response.url().includes(`/api/find?q=${encodeURIComponent(words)}`));
            await page.fill('.find-head input', words);
            await answer;
            await page.waitForSelector('.find-option');
        };
        await page.goto(app.url);
        await search('tłumacz');
        await page.waitForFunction(() => /LM Studio/.test(document.querySelector('.find-option small')?.textContent));
        check(true, 'an action that cannot work now says why');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/find-action.png` });
        await page.keyboard.press('Escape');

        await search('hasło');
        await page.keyboard.press('Enter');
        await page.waitForURL('**/pdf**');
        await page.waitForFunction(() => /Zabezpiecz hasłem/.test(document.querySelector('.hero-description').textContent));
        check(true, 'the PDF page says what comes after the file');
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/action-next.png` });
        await page.setInputFiles('#pdfInput', pdf);
        await page.waitForSelector('.tool-options.active[data-tool="protect"]');
        check(true, 'the chosen tool opens with the file');
        await search('obróć');
        await page.keyboard.press('Enter');
        await page.waitForSelector('.tool-options.active[data-tool="organize"]');
        check(true, 'with a file already open the tool opens at once');
        await search('podpis');
        await page.keyboard.press('Enter');
        await page.waitForSelector('#pdfEditor:not(.hidden)[data-tool="sign"]');
        check(true, 'signing opens the editor with the signature tool');

        await page.keyboard.press('Escape');
        await page.goto(`${app.url}/?format=txt`);
        await page.setInputFiles('#fileInput', pdf);
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(await page.getAttribute('.format-option.active', 'data-format') === 'txt', 'the wanted format is chosen');
        await search('tłumacz');
        await page.keyboard.press('Enter');
        await page.waitForURL('**/?format=translate');
        await page.setInputFiles('#fileInput', { name: 'notatka.md', mimeType: 'text/markdown', buffer: Buffer.from('# Umowa') });
        await page.waitForSelector('#translateOptions:not(.hidden) .settings-row');
        check(await page.getAttribute('.format-option.active', 'data-format') === 'translate', 'a document goes straight to translation');
        await page.click('#removeFile');
        await page.setInputFiles('#fileInput', pdf);
        await page.waitForSelector('#translateOptions:not(.hidden) .settings-row');
        check(await page.getAttribute('.format-option.active', 'data-format') === 'translate', 'a whole PDF can be translated too');
        for (const [question, id] of [['wypełnij wniosek', 'forms'], ['uszkodzony plik', 'repair'], ['edytor tłumacz', 'translate_pdf']]) {
            await search(question);
            check(await page.getAttribute('.find-dialog [data-action]', 'data-action') === id, `"${question}" leads to ${id}`);
            await page.keyboard.press('Escape');
        }
        await page.goto(`${app.url}/?format=txt`);
        await page.setInputFiles('#fileInput', pdf);
        await page.waitForSelector('#formatSelection:not(.hidden)');
        await page.click('#removeFile');
        await page.setInputFiles('#fileInput', { name: 'a.mp3', mimeType: 'audio/mpeg', buffer: Buffer.from('x') });
        await page.waitForSelector('#formatSelection:not(.hidden)');
        check(await page.getAttribute('.format-option.active', 'data-format') !== 'txt', 'a format that does not fit the file is not forced');
        check(!problems.length, `no errors on the pages (${problems.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
}

main().catch(error => {
    console.error(error);
    process.exit(1);
});
