const http = require('http');
const { check } = require('./helpers');
const { startFirefox, sleep } = require('./firefox');

const PAGE = `<!doctype html><title>Menu</title><style>a, img { display: block; width: 200px; height: 40px; margin: 0 }</style>
<body style="margin:0"><a href="/plik.pdf">PDF</a><a href="/film/123">Film</a><a href="/foto.jpg">JPG</a>
<img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="><p style="margin:0;height:200px"></p>`;

async function chrome(fx, func, ...values) {
    const { contexts } = await fx.send('browsingContext.getTree', { 'moz:scope': 'chrome' });
    const { result, exceptionDetails } = await fx.send('script.callFunction', {
        target: { context: contexts[0].context }, awaitPromise: true,
        functionDeclaration: `async (text) => JSON.stringify(await (${func})(...JSON.parse(text)) ?? null)`,
        arguments: [{ type: 'string', value: JSON.stringify(values) }]
    });
    if (exceptionDetails) throw new Error(exceptionDetails.text);
    return JSON.parse(result.value);
}

async function menuAt(fx, page, y) {
    await fx.send('input.performActions', {
        context: page.context, actions: [{ type: 'pointer', id: 'mouse', parameters: { pointerType: 'mouse' }, actions: [{ type: 'pointerMove', x: 20, y }, { type: 'pointerDown', button: 2 }, { type: 'pointerUp', button: 2 }] }]
    });
    await sleep(900);
    const labels = await chrome(fx, async () => {
        const menu = document.getElementById('contentAreaContextMenu');
        const read = root => [...root.children].filter(item => !item.hidden && item.id.startsWith('omniconv')).map(item => ({
            label: item.getAttribute('label'), items: item.menupopup ? read(item.menupopup) : []
        }));
        const found = read(menu);
        menu.hidePopup();
        return found;
    });
    await sleep(200);
    return labels[0]?.items || labels;
}

(async () => {
    const site = http.createServer((req, res) => res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(PAGE));
    await new Promise(resolve => site.listen(0, '127.0.0.1', resolve));
    const fx = await startFirefox({ settings: { language: 'en', serverUrl: 'http://127.0.0.1:9' } });
    try {
        await fx.control.run(async () => { await OC.loadLanguage(); });
        const page = await fx.open(`http://127.0.0.1:${site.address().port}/`);
        await page.activate();
        await sleep(500);
        const names = items => items.map(item => item.label).filter(Boolean);
        const pdf = await menuAt(fx, page, 20);
        const film = await menuAt(fx, page, 60);
        const photo = await menuAt(fx, page, 100);
        const image = await menuAt(fx, page, 140);
        const plain = await menuAt(fx, page, 260);
        for (const [name, items] of Object.entries({ pdf, film, photo, image, plain })) console.log(`  ${name}: ${items.map(item => item.label + (item.items.length ? ` [${names(item.items).join(', ')}]` : '')).join(' | ')}`);
        const downloads = items => names(items).some(label => /^Download/.test(label));
        const converts = items => items.find(item => /^Convert/.test(item.label || ''));
        check(!downloads(pdf) && converts(pdf), 'a link to a PDF offers conversion and no video download');
        check(!names(converts(pdf).items).includes('MP3'), 'a PDF is not offered as music');
        check(downloads(film) && !converts(film), 'a link to a page offers a video download and no conversion');
        check(!downloads(photo) && names(converts(photo).items).includes('PNG'), 'a link to a picture offers pictures');
        check(!downloads(image) && converts(image), 'a picture has its own actions');
        check(!downloads(plain), 'an ordinary page does not offer a video download');
    } finally {
        await fx.stop();
        site.close();
    }
})().catch(error => { console.error(error); process.exit(1); });
