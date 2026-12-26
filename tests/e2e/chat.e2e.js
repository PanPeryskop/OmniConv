const path = require('path');
const { chromium, devices } = require('playwright');
const { answerDialogs, startApp, startFakeLm, check, FIXTURES } = require('./helpers');

const FACT = 'The lighthouse was built in 1867 by two brothers from Gdansk.';
const NOTES = `Chapter 1\n${'The coast is long and quiet in winter. '.repeat(40)}\n${FACT}\nChapter 2\n${'Fishing boats leave the harbour before dawn. '.repeat(40)}`;
const QUOTE = { passage: 2, quote: FACT };
const reply = (answer, quotes = [QUOTE], found = true) => ({ text: JSON.stringify({ found, overview: false, answer, quotes }) });
const RULES = [
    { match: '<question>\\s*Kto ', steps: [reply('Zbudowali ją **dwaj bracia** z Gdańska:\n- w 1867 roku\n- na wybrzeżu <img src=x onerror=alert(1)>')] },
    { match: '<question>\\s*Wzory', steps: [reply(['- **RSI**:', '  - Dostarcza informacji o sile ruchu ceny.', '  - Formuła:', '    - $RS = \\frac{\\text{średnia wzrostów}}{\\text{średnia spadków}}$', '    - $RSI = 100 - (100/(1 + RS))$', '  - Poziomy:', '    - $\\text{RSI} \\text{ od } 70 \\text{ wzwyż: instrument wykupiony.', '    - $\\text{RSI} \\text{ wokół } 50: brak trendu.', '- **Koniec**'].join('\n'))] },
    { match: '<question>\\s*Ile ', steps: [reply('Dokument tego nie podaje.', [], false)] },
    { match: '<question>\\s*Zepsuj', steps: [{ text: 'nothing' }] },
    { match: '<question>\\s*Streść', steps: [reply('Latarnia i **wybrzeże**.')] },
    { match: '^<material>\\s*\\[1\\] \\(Budowa', steps: [{ text: JSON.stringify({ title: 'Latarnia na wybrzeżu', summary: 'Latarnię zbudowano w 1867 roku.' }) }] },
    { match: '^<material>\\s*\\[1\\] \\(document', steps: [{ text: JSON.stringify({ sections: [{ title: 'Budowa latarni', text: '- **Latarnia** powstała w 1867 roku\n- kosztowała 4500', passages: [2] }], stressed: [{ text: 'Rok budowy będzie na egzaminie.', passages: [2] }], terms: [{ term: 'Latarnia', meaning: 'Znak dla statków.' }] }) }] }
];

async function run(browser, url, name, options) {
    const context = await browser.newContext({ ...options, locale: 'pl-PL' });
    const page = await context.newPage();
    const errors = [];
    const shot = step => process.env.SHOTS && page.screenshot({ path: path.join(process.env.SHOTS, `chat-${name}-${step}.png`) });
    page.on('pageerror', error => errors.push(error.message));
    await answerDialogs(page);
    await page.addInitScript(() => localStorage.setItem('lang', 'pl'));
    await page.goto(`${url}/chat`);
    await shot(1);
    check(await page.isHidden('#chatForm'), `${name}: no question field without a file`);
    await page.setInputFiles('#chatInput', { name: 'latarnia.txt', mimeType: 'text/plain', buffer: Buffer.from(NOTES) });
    await page.waitForSelector('.chat-chip');
    check(await page.isDisabled('#chatSend'), `${name}: an empty question cannot be sent`);
    await shot(2);

    const ask = async question => {
        const count = await page.locator('.chat-turn').count();
        await page.fill('#chatQuestion', question);
        await page.click('#chatSend');
        await page.waitForSelector(`.chat-turn[data-turn="${count}"][aria-busy="false"]`);
        return page.locator(`.chat-turn[data-turn="${count}"]`);
    };
    const first = await ask('Kto zbudował latarnię?');
    check((await first.locator('li strong, strong').first().textContent()) === 'dwaj bracia' && (await first.locator('.chat-answer li').count()) === 2, `${name}: bold text and a list`);
    check((await first.locator('img').count()) === 0, `${name}: HTML in the answer stays text`);
    check((await first.locator('.chat-quote q').textContent()) === FACT, `${name}: the quote is shown`);
    check((await first.locator('.chat-quote span').textContent()).includes('Chapter 1'), `${name}: the quote has its chapter`);
    await shot(3);
    await first.locator('.chat-quote').click();
    await page.waitForSelector('.anki-dialog[open] mark');
    check((await page.textContent('.anki-dialog mark')) === FACT, `${name}: the place in the document opens`);
    await shot(4);
    await page.click('.anki-dialog [data-close]');

    const formulas = await ask('Wzory na RSI?');
    await formulas.locator('mjx-container').nth(1).waitFor();
    const lines = await formulas.locator('.chat-answer li').evaluateAll(items => items.map(item => [Number(item.dataset.level || 0), item.textContent]));
    check(lines.map(([level]) => level).join('') === '011221220', `${name}: the list keeps its three levels (${lines.map(line => line.join(' ')).join(' | ')})`);
    check(lines[6][1] === 'RSI od 70 wzwyż: instrument wykupiony.' && lines[7][1] === 'RSI wokół 50: brak trendu.', `${name}: a formula that was not closed is shown as words (${lines[6][1]})`);
    check((await formulas.locator('mjx-container').count()) === 2 && (await formulas.locator('mjx-merror, [data-mjx-error]').count()) === 0, `${name}: good formulas are drawn`);
    await formulas.locator('.chat-answer').screenshot({ path: process.env.E2E_SHOTS ? path.join(process.env.E2E_SHOTS, `formulas-${name}.png`) : undefined });

    const missing = await ask('Ile kosztował bilet?');
    check((await missing.locator('.chat-quote').count()) === 0 && (await missing.locator('.is-warning').count()) === 0, `${name}: a missing answer has no warning`);
    const failed = await ask('Zepsuj odpowiedź');
    check(await failed.locator('.is-error').isVisible() && await failed.locator('[data-retry]').isVisible(), `${name}: an error can be retried`);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: fits the screen`);
    await shot(5);
    await page.fill('#chatQuestion', 'Niewysłane');
    await page.waitForTimeout(400);
    await page.reload();
    await page.waitForSelector('.chat-turn[data-turn="3"]');
    check((await page.inputValue('#chatQuestion')) === 'Niewysłane', `${name}: the conversation and the draft survive a reload`);
    await page.click('#chatClear');
    check((await page.locator('.chat-turn').count()) === 0, `${name}: a new conversation is empty`);
    await page.click('#chatSuggestions .chat-chip');
    await page.waitForSelector('.chat-turn[aria-busy="false"] .chat-answer strong');
    check((await page.locator('.chat-turn').count()) === 1, `${name}: a new conversation starts from an example`);
    await page.selectOption('#chatTalkPick', { label: 'Kto zbudował latarnię?' });
    await page.waitForSelector('.chat-turn[data-turn="3"]');
    check((await page.locator('#chatTalkPick option').count()) === 2, `${name}: the old conversation is still there`);

    await page.click('[data-tab="note"]');
    await shot(7);
    await page.click('#noteCreate');
    await page.waitForSelector('.note-section');
    check((await page.textContent('.note h2')) === 'Latarnia na wybrzeżu' && (await page.locator('.note-section li').count()) === 2, `${name}: a note is written`);
    check((await page.textContent('.note-section .is-warning')).includes('4500'), `${name}: a number from nowhere is marked`);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: the note fits the screen`);
    await shot(8);
    await page.locator('.note-section .note-place').first().click();
    await page.waitForSelector('.anki-dialog[open] .anki-excerpt');
    await page.click('.anki-dialog [data-close]');
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('[data-export="docx"]')]);
    check(file.suggestedFilename().endsWith('.docx'), `${name}: the note is saved as a Word file`);
    await page.fill('#libraryTitle', 'Wybrzeże');
    await page.press('#libraryTitle', 'Enter');
    await page.reload();
    await page.waitForSelector('.note-section');
    check((await page.inputValue('#libraryTitle')) === 'Wybrzeże', `${name}: the name and the note survive a reload`);
    await page.click('#libraryBack');
    await page.waitForSelector('#libraryList .anki-source-name');
    check((await page.textContent('#libraryList .anki-source-name')) === 'Wybrzeże', `${name}: the collection is in the library`);
    await shot(9);
    await page.click('[data-library]');
    await page.waitForSelector('.chat-turn');
    await page.click('#libraryBack');
    const before = await page.locator('[data-library-remove]').count();
    await page.click('[data-library-remove]');
    await page.waitForFunction(count => document.querySelectorAll('[data-library-remove]').length === count - 1, before);
    check(true, `${name}: the collection is deleted`);

    await page.goto(`${url}/pdf`);
    await page.setInputFiles('#pdfInput', path.join(FIXTURES, 'pe_test.pdf'));
    await page.waitForSelector('#pdfAskCurrent[href*="file="]');
    await shot(6);
    await page.click('#pdfAskCurrent');
    await page.waitForSelector('.chat-chip');
    check((await page.textContent('.anki-source-name')) === 'pe_test.pdf' && page.url() === `${url}/chat`, `${name}: the PDF comes from the tools`);
    await page.click('#chatCards');
    await page.waitForSelector('#ankiSources .anki-source');
    check((await page.textContent('#ankiSources .anki-source-name')) === 'pe_test.pdf', `${name}: the file goes on to flashcards`);
    check(!errors.length, `${name}: ${errors.join('; ') || 'no errors'}`);
    await context.close();
}

(async () => {
    const lm = await startFakeLm({ port: Number(process.env.FAKE_LM_PORT || 5313), rules: RULES });
    const app = await startApp({ port: Number(process.env.E2E_PORT || 5113), env: lm.env });
    const browser = await chromium.launch();
    try {
        const { defaultBrowserType, ...phone } = devices['iPhone 13'];
        await run(browser, app.url, 'desktop', { viewport: { width: 1280, height: 900 } });
        await run(browser, app.url, 'phone', phone);
    } finally {
        await browser.close();
        app.stop();
        lm.stop();
    }
})().catch(error => {
    console.error(error);
    process.exit(1);
});
