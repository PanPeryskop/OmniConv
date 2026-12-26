const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = path.resolve(__dirname, '../..');
const PYTHON = process.env.E2E_PYTHON || (process.platform === 'win32' ? path.join(ROOT, '.venv', 'Scripts', 'python.exe') : path.join(ROOT, '.venv', 'bin', 'python'));
const FIXTURES = path.join(ROOT, 'tests', 'fixtures');
const SCRATCH = fs.mkdtempSync(path.join(os.tmpdir(), 'omniconv-e2e-'));
const children = [];

Object.assign(process.env, { TMP: SCRATCH, TEMP: SCRATCH, TMPDIR: SCRATCH });
process.on('exit', () => {
    children.forEach(child => child.kill());
    try {
        fs.rmSync(SCRATCH, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
    } catch (err) {
        console.error(`Could not remove ${SCRATCH}: ${err.message}`);
    }
});

function answerDialogs(page, answer = 'yes') {
    return page.addInitScript(choice => {
        new MutationObserver(() => document.querySelector('.ask-dialog[open] [data-answer="' + choice + '"]')?.click())
            .observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['open'] });
    }, answer);
}

async function withoutModel(context) {
    await context.route('**/api/abilities', async route => {
        const response = await route.fetch().catch(error => {
            if (!/closed|disposed/.test(error.message)) throw error;
        });
        if (!response) return;
        const body = await response.json();
        body.data.abilities.filter(ability => ability.reason === 'weak' || /_lm$/.test(ability.offer?.kind || '')).forEach(ability => Object.assign(ability, {
            state: 'start_lm', reason: 'lm_offline', offer: { kind: 'start_lm' }, text: 'ability_why_lm_offline', details: {}
        }));
        await route.fulfill({ response, json: body });
    });
}

async function waitFor(url, child, timeout = 90000) {
    const until = Date.now() + timeout;
    while (Date.now() < until && child.exitCode === null) {
        try {
            const res = await fetch(url, { signal: AbortSignal.timeout(10000) });
            if (res.ok) return;
        } catch {}
        await new Promise(r => setTimeout(r, 250));
    }
    throw new Error(`${child.exitCode === null ? 'Timed out waiting for' : 'The program stopped before it opened'} ${url}\n${child.logs()}`);
}

function launch(args, env) {
    const child = spawn(PYTHON, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ['ignore', 'ignore', 'pipe'] });
    let errors = '';
    child.stderr.on('data', chunk => { errors = (errors + chunk).slice(-4000); });
    child.logs = () => errors;
    children.push(child);
    return child;
}

async function startApp({ port = Number(process.env.E2E_PORT || 5099), env = {} } = {}) {
    const child = launch([path.join('tests', 'e2e', 'serve.py'), String(port)], { LMSTUDIO_API_URL: 'http://127.0.0.1:9/api/v1/chat', ...env });
    const url = `http://127.0.0.1:${port}`;
    await waitFor(`${url}/pdf`, child);
    return { url, child, stop: () => child.kill() };
}

async function startFakeLm({ rules = [], port = Number(process.env.FAKE_LM_PORT || 1234) } = {}) {
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'fake-lm-')), 'rules.json');
    fs.writeFileSync(file, JSON.stringify(rules));
    const child = launch([path.join('tests', 'fakes', 'fake_lm.py'), String(port)], { FAKE_LM_RULES: file });
    await waitFor(`http://127.0.0.1:${port}/api/v1/models`, child);
    const env = { LMSTUDIO_API_URL: `http://127.0.0.1:${port}/api/v1/chat` };
    return { child, port, env, rulesFile: file, setRules: next => fs.writeFileSync(file, JSON.stringify(next)), stop: () => child.kill() };
}

async function openEditor(page, url, fixture = 'pe_test.pdf', { touch = false } = {}) {
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(`${url}/pdf`);
    await page.setInputFiles('#pdfInput', path.resolve(FIXTURES, fixture));
    const card = '.tool-card[data-tool="edit"]';
    await page.waitForSelector(card);
    if (touch) await page.tap(card);
    else await page.click(card);
    await page.waitForSelector('#pdfEditor:not(.hidden) .pe-page');
    await page.waitForFunction(() => typeof PdfEditor !== 'undefined' && PdfEditor.bridge.session()?.digest);
    return errors;
}

function check(condition, message) {
    if (!condition) throw new Error(`Assertion failed: ${message}`);
    console.log(`  ok - ${message}`);
}

function listen(server) {
    return new Promise((resolve, reject) => {
        const attempt = left => {
            const failed = error => (left ? attempt(left - 1) : reject(error));
            server.once('error', failed);
            server.listen(20000 + Math.floor(Math.random() * 20000), '127.0.0.1', () => {
                server.off('error', failed);
                resolve(`http://127.0.0.1:${server.address().port}`);
            });
        };
        attempt(20);
    });
}

async function allowExtension(app, origin) {
    await fetch(`${app.url}/api/capabilities`, { headers: { Origin: origin } });
    await fetch(`${app.url}/api/settings/extensions`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"allow":true}' });
}

module.exports = { answerDialogs, ROOT, PYTHON, allowExtension, FIXTURES, startApp, startFakeLm, openEditor, check, listen, waitFor, withoutModel };
