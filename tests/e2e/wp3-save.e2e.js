const { chromium } = require('playwright');
const { startApp, openEditor, check } = require('./helpers');

(async () => {
    const app = await startApp();
    const browser = await chromium.launch();
    try {
        const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
        const errors = await openEditor(page, app.url);
        await page.evaluate(() => PdfEditor.bridge.apply([
            { type: 'whiteout', page: 0, rect: [0, 0, 595, 842] },
            { type: 'whiteout', page: 3, rect: [60, 400, 200, 440] }
        ], { label: 'wp3' }));
        await page.click('#peSave');
        await page.waitForSelector('[data-cover="erase"]');
        check(true, 'saving asks what to do with the covered text');
        const [response] = await Promise.all([
            page.waitForResponse(res => res.url().endsWith('/api/pdf/process')),
            page.click('[data-cover="erase"]')
        ]);
        const jobId = (await response.json()).data.job_id;
        const status = await page.evaluate(async jobId => {
            const seen = [];
            for (let i = 0; i < 100; i++) {
                const res = await fetch(`/api/status/${jobId}`).then(r => r.json());
                const job = res.data || res;
                seen.push(job.progress);
                if (['completed', 'failed', 'cancelled'].includes(job.status)) return { status: job.status, seen };
                await new Promise(resolve => setTimeout(resolve, 100));
            }
            return { status: 'timeout', seen };
        }, jobId);
        check(status.status === 'completed', `save job completes (${status.status})`);
        check(status.seen[status.seen.length - 1] === 100, 'save job reaches 100 %');
        const left = await page.evaluate(async id => {
            const file = await fetch(`/api/jobs/${id}/download`).then(res => res.blob());
            const form = new FormData();
            form.append('file', file, 'saved.pdf');
            const uploaded = await fetch('/api/upload', { method: 'POST', body: form }).then(res => res.json());
            const page = await fetch('/api/pdf/edit/page', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file_id: uploaded.data.file_id, page: 0 }) }).then(res => res.json());
            return page.data.blocks.length;
        }, jobId);
        check(left === 0, 'the covered text is gone from the saved file');
        check(errors.length === 0, `no page errors (${errors.join('; ')})`);
    } finally {
        await browser.close();
        app.stop();
    }
})().catch(err => {
    console.error(err);
    process.exit(1);
});
