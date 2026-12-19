const http = require('http');
const { check } = require('./helpers');
const { startFirefox, sleep } = require('./firefox');

const IDLE_MS = 8000;
const UPLOAD_MS = 14000;
const HEADERS = { 'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*', 'Content-Type': 'application/json' };

function startServer() {
    const server = http.createServer((req, res) => {
        if (req.method === 'OPTIONS') return res.writeHead(204, HEADERS).end();
        const delay = req.url.startsWith('/api/anki/sources') ? UPLOAD_MS : 0;
        req.resume();
        return req.on('end', () => setTimeout(() => res.writeHead(200, HEADERS).end(JSON.stringify({ success: true, data: { file_id: 'slow', chars: 100, status: 'ready' } })), delay));
    });
    return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${server.address().port}`, stop: () => server.close() })));
}

(async () => {
    const server = await startServer();
    const fx = await startFirefox({ settings: { language: 'pl', serverUrl: server.url, notifications: false }, prefs: { 'extensions.background.idle.timeout': IDLE_MS } });
    try {
        const item = { kind: 'selection', title: 'Notatka', url: 'http://example.test/', text: 'Latarnia '.repeat(20) };
        await fx.control.run(payload => browser.runtime.sendMessage({ type: 'start-handoff', payload }), { items: [item], target: 'anki' });
        await sleep(UPLOAD_MS);
        await fx.findTab(url => url.startsWith(`${server.url}/anki?file=slow`), 8000);
        const [job] = await fx.control.run(async () => (await browser.storage.local.get('jobs')).jobs);
        check(job.status === 'done', `a slow upload outlives the idle time of the background (${job.status})`);
        await fx.control.run(async () => {
            const { jobs } = await browser.storage.local.get('jobs');
            await browser.storage.local.set({ jobs: [{ ...jobs[0], id: 'left', status: 'saving', serverJobId: null, downloadId: null }, ...jobs] });
        });
        await sleep(IDLE_MS + 4000);
        await fx.control.run(() => browser.runtime.sendMessage({ type: 'seen' }));
        await sleep(500);
        const left = await fx.control.run(async () => (await browser.storage.local.get('jobs')).jobs.find(other => other.id === 'left'));
        check(left.status === 'error' && left.retryable, `an article save cut off by a restart can be repeated (${left.status})`);
    } finally {
        await fx.stop();
        server.stop();
    }
})().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
