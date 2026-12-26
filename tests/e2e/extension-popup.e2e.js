const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');
const { check, listen } = require('./helpers');

const FOLDER = path.resolve(__dirname, '../../extensions/firefox');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json' };

function shim({ url, media }) {
    const nothing = { addListener() {} };
    window.browser = {
        runtime: { getURL: name => `/${name}`, sendMessage: async () => null, onMessage: nothing },
        i18n: { getMessage: key => key, getUILanguage: () => 'pl' },
        storage: {
            local: { get: async () => ({ settings: { language: 'pl', serverUrl: 'http://127.0.0.1:5000', browserCookies: true } }), set: async () => {} },
            session: { get: async () => ({}), set: async () => {} },
            managed: { get: async () => ({}) },
            onChanged: nothing
        },
        commands: { getAll: async () => [{ name: 'open', description: 'Open', shortcut: 'Alt+O' }] },
        permissions: { contains: async () => true, request: async () => true, remove: async () => true },
        cookies: { getAll: async () => [{ name: 'a', value: 'b', domain: '.example.com', path: '/', secure: true }] },
        tabs: { query: async () => [{ id: 1, url, title: 'Strona' }] },
        scripting: {
            executeScript: async ({ func, args = [] }) => {
                const holder = document.createElement('div');
                holder.innerHTML = media;
                document.body.append(holder);
                const real = document.querySelector.bind(document);
                const all = document.querySelectorAll.bind(document);
                document.querySelector = query => holder.querySelector(query);
                document.querySelectorAll = query => holder.querySelectorAll(query);
                try {
                    return [{ result: func(...args) }];
                } finally {
                    document.querySelector = real;
                    document.querySelectorAll = all;
                    holder.remove();
                }
            }
        }
    };
}

const CASES = [
    { name: 'unsupported page', error: { category: 'unsupported' }, media: '<video></video>', empty: true, sent: [false] },
    { name: 'blocked page without a video', error: { category: 'auth' }, media: '<p>Text</p><iframe src="about:blank"></iframe>', empty: true, tools: true, sent: [false] },
    { name: 'blocked page with a video', error: { category: 'auth' }, media: '<video></video>', text: 'zaloguj się', sent: [false, true] },
    { name: 'known site that needs a login', error: { category: 'auth', platform: 'instagram' }, media: '', tools: true, text: 'zaloguj się', sent: [false, true] },
    { name: 'missing video on a known site', error: { category: 'not_found', platform: 'tiktok' }, media: '', tools: true, text: 'Nie ma takiego filmu', sent: [false] }
];

(async () => {
    const server = http.createServer((req, res) => {
        const file = path.join(FOLDER, path.normalize(req.url.split('?')[0]));
        if (!file.startsWith(FOLDER) || !fs.existsSync(file)) return res.writeHead(404).end();
        res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
        fs.createReadStream(file).pipe(res);
    });
    const origin = await listen(server);
    const browser = await chromium.launch();
    try {
        await Promise.all(CASES.map(async item => {
            const page = await browser.newPage({ viewport: { width: 400, height: 600 } });
            const errors = [];
            const sent = [];
            page.on('pageerror', error => errors.push(error.message));
            await page.addInitScript(shim, { url: 'https://www.example.com/page', media: item.media });
            await page.route('http://127.0.0.1:5000/**', route => {
                const request = route.request();
                const headers = { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Credentials': 'true', 'Access-Control-Allow-Headers': 'content-type' };
                if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
                if (!request.url().endsWith('/api/youtube/info')) return route.fulfill({ status: 200, headers, json: { success: true, data: {} } });
                sent.push('cookies' in request.postDataJSON());
                return route.fulfill({ status: 400, headers, json: { success: false, error: 'English text', ...item.error } });
            });
            await page.goto(`${origin}/popup.html`);
            await page.waitForSelector('.tab.active');
            check(await page.getAttribute('.tab.active', 'data-tab') === (item.tools ? 'tools' : 'media'), `${item.name}: first tab`);
            if (item.tools) await page.click('.tab[data-tab="media"]');
            await page.waitForSelector('#mediaAsk:not([hidden])');
            check(!sent.length, `${item.name}: the address is not sent before a click`);
            await page.click('#checkPage');
            await page.waitForSelector(item.empty ? '#mediaEmpty:not([hidden])' : '#infoError:not([hidden])', { timeout: 10000 });
            check(await page.isVisible('#mediaEmpty') === !!item.empty, `${item.name}: empty state`);
            check(await page.isVisible('#infoError') === !item.empty, `${item.name}: error`);
            if (item.text) check((await page.textContent('#infoErrorText')).includes(item.text), `${item.name}: text`);
            check(JSON.stringify(sent) === JSON.stringify(item.sent), `${item.name}: cookies ${JSON.stringify(sent)}`);
            check(!errors.length, `${item.name}: ${errors.join('; ') || 'no errors'}`);
            if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `popup-${CASES.indexOf(item)}.png`) });
        }));
        await Promise.all([['https://meet.google.com/abc-defg-hij', true], ['https://teams.microsoft.com/v2/', true], ['https://meet.google.com/', false], ['https://www.example.com/meet', false]].map(async ([url, shown]) => {
            const page = await browser.newPage({ viewport: { width: 400, height: 600 } });
            await page.addInitScript(shim, { url, media: '' });
            await page.addInitScript(() => {
                window.done = [];
                window.close = () => window.done.push('closed');
                window.browser.storage.session.set = async values => { window.done.push(...Object.keys(values).filter(key => key.startsWith('call-request'))); };
                window.browser.sidebarAction = { open: async () => { window.done.push('panel'); } };
            });
            await page.route('http://127.0.0.1:5000/**', route => route.abort());
            await page.goto(`${origin}/popup.html`);
            await page.waitForSelector('.tab.active');
            check(await page.isVisible('#recordCall') === shown, `${url}: recording a call is ${shown ? 'the first button' : 'not offered'}`);
            if (!shown) return;
            await page.click('#recordCall');
            await page.waitForFunction(() => window.done.includes('closed'));
            check((await page.evaluate(() => window.done.join())).replace(/:.*?,/, ',') === 'call-request,panel,closed', `${url}: one click opens the panel with the question`);
        }));
        const options = await browser.newPage();
        await options.addInitScript(shim, { url: '', media: '' });
        await options.route('http://127.0.0.1:5000/**', route => route.abort());
        await options.goto(`${origin}/options.html`);
        await options.waitForSelector('.shortcut');
        const lines = await options.$$eval('.panel .field', fields => fields.map(field => [getComputedStyle(field).borderTopWidth !== '0px', !!field.previousElementSibling?.matches('.field, .shortcuts')]));
        check(lines.length > 10 && lines.every(([line, wanted]) => line === wanted), 'options: lines only between fields');
    } finally {
        await browser.close();
        server.close();
    }
})().catch(error => {
    console.error(error);
    process.exit(1);
});
