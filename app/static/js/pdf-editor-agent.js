const PdfAgent = (() => {
    const bridge = PdfEditor.bridge;
    const API = '/api/pdf/edit/agent';
    const STORE = 'pe-agent:';
    const SCOPES = ['page', 'pages', 'document', 'selection'];
    const SUGGESTIONS = [
        { key: 'typos', scope: 'page', send: true },
        { key: 'proofread', scope: 'document', send: true },
        { key: 'translate', scope: 'document', send: false },
        { key: 'redact', scope: 'document', send: true },
        { key: 'summary', scope: 'document', send: true }
    ];
    const STICK_PX = 48;
    const FLASH_MS = 1600;
    const SAVE_MS = 250;
    const INPUT_MAX = 160;
    const esc = value => bridge.escapeHtml(value);
    const tr = (key, vars) => bridge.t(key, vars);
    let el = null;
    let chat = null;
    let status = null;
    let stream = null;
    let applied = new Set();
    let pageCache = new Map();
    let chainCache = new Map();
    let stick = true;
    let hovered = null;
    let flashTimer = 0;
    let saveTimer = 0;
    let frame = 0;
    let dirty = new Set();
    let opening = false;

    const {
        cardHtml, emptyHtml, glyph, itemHtml, modelLine, noticeHtml, panelHtml, scopeNote, titleOf, typingHtml
    } = PdfAgentView({
        bridge, currentSelection, errorText, esc, pageNumber, ready, SCOPES, SUGGESTIONS, tr,
        get chat() { return chat; },
        get diffHtml() { return diffHtml; },
        get markdown() { return markdown; },
        get openDependencies() { return openDependencies; },
        get openDependents() { return openDependents; },
        get stateOf() { return stateOf; },
        get status() { return status; },
        get stream() { return stream; }
    });

    function storage() {
        try {
            return window.sessionStorage;
        } catch (err) {
            return null;
        }
    }

    function freshChat(session) {
        return {
            digest: session.digest, fileId: session.fileId, sessionId: null, items: [], proposals: {},
            scope: { kind: 'page', pages: '' }, selection: null, turn: 0, seq: 0, n: 0, draft: ''
        };
    }

    function load(session) {
        try {
            const raw = storage()?.getItem(STORE + session.digest);
            const saved = raw ? JSON.parse(raw) : null;
            if (!saved || !Array.isArray(saved.items)) return freshChat(session);
            const items = saved.items.map(item => (item.type === 'tool' && ['start', 'progress'].includes(item.status) ? { ...item, status: 'stopped' } : { ...item, streaming: false }));
            return { ...freshChat(session), ...saved, items, fileId: session.fileId, digest: session.digest };
        } catch (err) {
            return freshChat(session);
        }
    }

    function persist() {
        clearTimeout(saveTimer);
        saveTimer = 0;
        if (!chat) return;
        try {
            const items = chat.items.map(item => (item.streaming ? { ...item, streaming: false } : item));
            storage()?.setItem(STORE + chat.digest, JSON.stringify({ ...chat, items, draft: el?.input.value ?? chat.draft }));
        } catch (err) {
            return;
        }
    }

    function save() {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(persist, SAVE_MS);
    }

    function forget(digest) {
        try {
            storage()?.removeItem(STORE + digest);
        } catch (err) {
            return;
        }
    }

    function errorText(code, message) {
        const text = code ? tr(code) : '';
        return text && text !== code ? text : message || tr('pa_err_generic');
    }

    const { diffHtml, markdown } = PdfAgentFormat({ esc });

    const { fresh, openDependencies, openDependents, proposals, stateOf } = PdfAgentProposals({
        bridge,
        get applied() { return applied; },
        get chainCache() { return chainCache; },
        get chat() { return chat; },
        get pageCache() { return pageCache; }
    });

    function pageNumber(page) {
        const order = bridge.session()?.order || [];
        const position = order.indexOf(page);
        return position < 0 ? null : position + 1;
    }

    function feedback(id, decision) {
        if (!chat?.sessionId) return;
        bridge.postJson(`${API}/sessions/${encodeURIComponent(chat.sessionId)}/feedback`, { proposal_id: id, decision }).catch(() => null);
    }

    function apply(list, label) {
        const batch = new Set();
        list.forEach(p => {
            openDependencies(p).forEach(q => batch.add(q));
            if (!applied.has(p.id) && !p.rejected) batch.add(p);
        });
        const ordered = [...batch].sort((a, b) => a.seq - b.seq);
        const ready = [];
        ordered.forEach(q => {
            if (fresh(q, ready)) ready.push(q);
        });
        if (!ready.length || (list.length === 1 && ready.length !== ordered.length)) return refreshProposals();
        const ops = ready.flatMap(q => q.ops.map(op => ({ ...op, proposal: q.id })));
        bridge.apply(ops, { label });
        ready.forEach(q => feedback(q.id, 'accepted'));
        flash(ready);
        save();
    }

    function reject(p) {
        const doomed = openDependents(p);
        [p, ...doomed].forEach(q => {
            q.rejected = true;
            q.by = q === p ? null : p.id;
            feedback(q.id, 'rejected');
        });
        if (hovered && [p, ...doomed].some(q => q.id === hovered)) unhover();
        refreshProposals();
        save();
    }

    function flash(list) {
        const last = list[list.length - 1];
        const rects = list.filter(q => q.page === last.page).flatMap(q => q.rects);
        clearTimeout(flashTimer);
        hovered = null;
        bridge.focus(last.page, rects, 'applied');
        flashTimer = setTimeout(() => {
            flashTimer = 0;
            if (!hovered) bridge.clearFocus();
        }, FLASH_MS);
    }

    function show(p) {
        if (bridge.compact()) bridge.side(false);
        clearTimeout(flashTimer);
        bridge.focus(p.page, p.rects, stateOf(p) === 'applied' ? 'applied' : 'proposal');
    }

    function hover(p) {
        if (hovered === p.id) return;
        hovered = p.id;
        clearTimeout(flashTimer);
        bridge.focus(p.page, p.rects, stateOf(p) === 'applied' ? 'applied' : stateOf(p) === 'stale' ? 'error' : 'proposal');
    }

    function unhover() {
        if (!hovered) return;
        hovered = null;
        bridge.clearFocus();
    }

    function ready() {
        return status?.status === 'ok';
    }

    function currentSelection() {
        return bridge.selection() || chat.selection;
    }

    function bulkCount() {
        return proposals().filter(p => stateOf(p) === 'pending').length;
    }

    function render() {
        const slot = bridge.sheetSlot();
        if (!chat || !slot) return;
        const draft = el?.input.value ?? chat.draft ?? '';
        slot.innerHTML = panelHtml();
        const root = slot.querySelector('[data-pa-root]');
        el = {
            slot, root, digest: chat.digest, log: root.querySelector('[data-pa-log]'), input: root.querySelector('.pa-input'),
            send: root.querySelector('[data-pa-send]'), bulk: root.querySelector('[data-pa-bulk]'), note: root.querySelector('[data-pa-note]'),
            notice: root.querySelector('[data-pa-notice]'), model: root.querySelector('[data-pa-model]'), scope: root.querySelector('#paScope'),
            pages: root.querySelector('[data-pa-pages]'), jump: root.querySelector('[data-pa="jump"]'), form: root.querySelector('[data-pa-compose]')
        };
        el.input.value = draft;
        bind(root);
        renderLog();
        renderCompose();
        renderBulk();
        autosize();
        stick = true;
        scrollEnd(true);
    }

    function bind(root) {
        root.addEventListener('click', onClick);
        root.addEventListener('keydown', onKeyDown);
        root.addEventListener('focusin', () => el && (el.note.innerHTML = scopeNote()));
        root.addEventListener('pointerdown', onGrab);
        el.form.addEventListener('submit', e => {
            e.preventDefault();
            stream ? stop() : send(el.input.value);
        });
        el.input.addEventListener('input', () => {
            autosize();
            chat.draft = el.input.value;
            save();
        });
        el.scope.addEventListener('change', () => setScope(el.scope.value));
        el.pages.addEventListener('input', () => {
            chat.scope.pages = el.pages.value;
            save();
        });
        el.log.addEventListener('scroll', onScroll, { passive: true });
        el.log.addEventListener('pointerover', onPointerOver);
        el.log.addEventListener('pointerout', onPointerOut);
        el.log.addEventListener('focusin', onCardFocus);
    }

    function renderLog() {
        if (!el) return;
        el.log.innerHTML = chat.items.length ? chat.items.map(itemHtml).join('') + (stream ? typingHtml() : '') : emptyHtml();
        if (chat.items.length) syncTyping();
    }

    function renderHeader() {
        if (!el) return;
        el.model.innerHTML = modelLine();
        el.notice.innerHTML = noticeHtml();
        if (!chat.items.length) renderLog();
        renderCompose();
    }

    function renderCompose() {
        if (!el) return;
        const busy = !!stream;
        el.send.classList.toggle('stop', busy);
        el.send.innerHTML = busy ? glyph('stop') : glyph('send');
        el.send.setAttribute('aria-label', tr(busy ? 'pa_stop' : 'pa_send'));
        el.send.title = tr(busy ? 'pa_stop' : 'pa_send');
        el.send.disabled = !busy && !ready();
        el.input.disabled = busy;
        el.root.classList.toggle('busy', busy);
    }

    function renderBulk() {
        if (!el) return;
        const count = bulkCount();
        el.bulk.hidden = count < 2;
        el.bulk.innerHTML = count < 2 ? '' : `<span class="pa-bulk-text">${esc(tr('pa_pending', { count }))}</span>
            <button type="button" class="pa-btn primary" data-pa="apply-all">${bridge.icon('check')}<span>${esc(tr('pa_apply_all', { count }))}</span></button>`;
    }

    function autosize() {
        if (!el) return;
        el.input.style.height = 'auto';
        el.input.style.height = `${Math.min(el.input.scrollHeight, INPUT_MAX)}px`;
    }

    function scrollEnd(force) {
        if (!el || (!stick && !force)) return;
        el.log.scrollTop = el.log.scrollHeight;
        el.jump.hidden = true;
    }

    function onScroll() {
        const gap = el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight;
        stick = gap < STICK_PX;
        el.jump.hidden = stick;
    }

    function syncTyping() {
        if (!el) return;
        const typing = el.log.querySelector('[data-key="typing"]');
        const want = !!stream && !stream.textKey;
        if (typing && (!want || typing !== el.log.lastElementChild)) typing.remove();
        if (want && !el.log.querySelector('[data-key="typing"]')) el.log.insertAdjacentHTML('beforeend', typingHtml());
    }

    function place(item) {
        if (!el) return;
        if (el.log.querySelector('.pa-empty')) {
            renderLog();
            scrollEnd();
            return;
        }
        const node = el.log.querySelector(`[data-key="${CSS.escape(item.key)}"]`);
        const html = itemHtml(item);
        if (node) {
            const active = node.contains(document.activeElement) ? document.activeElement.dataset.pa : null;
            node.outerHTML = html;
            if (active) el.log.querySelector(`[data-key="${CSS.escape(item.key)}"] [data-pa="${active}"]`)?.focus({ preventScroll: true });
        } else {
            const typing = el.log.querySelector('[data-key="typing"]');
            if (typing) typing.insertAdjacentHTML('beforebegin', html);
            else el.log.insertAdjacentHTML('beforeend', html);
        }
        syncTyping();
        scrollEnd();
    }

    function push(item) {
        item.key ||= `i${++chat.n}`;
        chat.items.push(item);
        place(item);
        save();
        return item;
    }

    function refreshProposals() {
        pageCache = new Map();
        if (!el || !chat) return;
        chat.items.filter(item => item.type === 'proposal').forEach(item => {
            const node = el.log.querySelector(`[data-key="p:${CSS.escape(item.id)}"]`);
            const p = chat.proposals[item.id];
            if (!node || !p) return;
            const active = node.contains(document.activeElement) ? document.activeElement.dataset.pa : null;
            node.outerHTML = cardHtml(p);
            const next = el.log.querySelector(`[data-key="p:${CSS.escape(item.id)}"]`);
            if (active) (next.querySelector(`[data-pa="${active}"]`) || next.querySelector('[data-pa="show"]'))?.focus({ preventScroll: true });
        });
        renderBulk();
    }

    function updateText(item) {
        dirty.add(item);
        if (frame) return;
        frame = requestAnimationFrame(() => {
            frame = 0;
            const items = [...dirty];
            dirty = new Set();
            items.forEach(next => {
                const node = el?.log.querySelector(`[data-key="${CSS.escape(next.key)}"] .pa-bubble`);
                if (node) node.innerHTML = markdown(next.text);
                else place(next);
            });
            scrollEnd();
        });
    }

    function setScope(kind) {
        if (!SCOPES.includes(kind)) return;
        chat.scope.kind = kind;
        if (kind === 'selection') chat.selection = bridge.selection() || chat.selection;
        if (el) {
            if (el.scope.value !== kind) el.scope.value = kind;
            el.pages.hidden = kind !== 'pages';
            el.note.innerHTML = scopeNote();
            if (kind === 'pages') el.pages.focus();
        }
        save();
    }

    function parsePages(text, order) {
        const ids = [];
        String(text || '').split(/[,;\s]+/).forEach(part => {
            const m = part.match(/^(\d+)(?:\s*[-\u2013]\s*(\d+))?$/);
            if (!m) return;
            const from = Number(m[1]);
            const to = Number(m[2] || m[1]);
            for (let n = Math.min(from, to); n <= Math.max(from, to) && n <= order.length; n++) {
                const id = order[n - 1];
                if (id !== undefined && !ids.includes(id)) ids.push(id);
            }
        });
        return ids;
    }

    function requestScope() {
        const session = bridge.session();
        const kind = chat.scope.kind;
        if (!session) return null;
        if (kind === 'page') return { kind, pages: [session.current], block_ids: [] };
        if (kind === 'document') return { kind, pages: session.order.slice(), block_ids: [] };
        if (kind === 'pages') {
            const pages = parsePages(chat.scope.pages, session.order);
            return pages.length ? { kind, pages, block_ids: [] } : null;
        }
        const sel = currentSelection();
        return sel ? { kind, pages: [sel.page], block_ids: [] } : null;
    }

    async function ensureSession(signal) {
        if (chat.sessionId) return chat.sessionId;
        const target = chat;
        const res = await fetch(`${API}/sessions`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file_id: chat.fileId }), signal });
        const body = await res.json().catch(() => ({}));
        const id = body?.data?.session_id ?? body?.session_id;
        if (!res.ok || !id) throw Object.assign(new Error('session'), { code: body?.error?.code, detail: body?.error?.message });
        target.sessionId = id;
        save();
        return id;
    }

    function postMessage(sessionId, payload, signal) {
        return fetch(`${API}/sessions/${encodeURIComponent(sessionId)}/messages`, {
            method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify(payload), signal
        });
    }

    function dispatch(chunk, onEvent) {
        let type = 'message';
        const data = [];
        chunk.split('\n').forEach(line => {
            if (!line || line.startsWith(':')) return;
            const colon = line.indexOf(':');
            const field = colon < 0 ? line : line.slice(0, colon);
            const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '');
            if (field === 'event') type = value;
            else if (field === 'data') data.push(value);
        });
        if (!data.length) return;
        try {
            onEvent(type, JSON.parse(data.join('\n')));
        } catch (err) {
            console.error(err);
        }
    }

    async function readStream(body, onEvent) {
        const reader = body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        for (;;) {
            const { value, done } = await reader.read();
            buffer = (buffer + decoder.decode(value || new Uint8Array(), { stream: !done })).replace(/\r\n?/g, '\n');
            let index = buffer.indexOf('\n\n');
            while (index >= 0) {
                dispatch(buffer.slice(0, index), onEvent);
                buffer = buffer.slice(index + 2);
                index = buffer.indexOf('\n\n');
            }
            if (done) {
                if (buffer.trim()) dispatch(buffer, onEvent);
                return;
            }
        }
    }

    function termsOf(list) {
        if (!Array.isArray(list)) return [];
        return list.filter(pair => Array.isArray(pair) && pair.length === 2).slice(0, 60).map(([term, target]) => [String(term), String(target)]);
    }

    function layoutOf(data) {
        const size = Array.isArray(data?.size) && data.size.length === 2 ? data.size.map(Number) : null;
        const hits = Array.isArray(data?.hits) ? data.hits.slice(0, 5).map(hit => ({ kind: String(hit?.kind || ''), text: String(hit?.text || '').slice(0, 80) })) : [];
        return size || hits.length ? { size, hits } : null;
    }

    function addProposal(data, turn) {
        if (!data?.id || chat.proposals[data.id]) return null;
        const p = {
            id: String(data.id), kind: data.kind || 'text', page: Number(data.page), title: data.title || tr('pa_untitled'), reason: data.reason || '',
            before: data.before || '', after: data.after || '', rects: Array.isArray(data.rects) ? data.rects : [], ops: Array.isArray(data.ops) ? data.ops : [],
            base: data.base || null, depends_on: Array.isArray(data.depends_on) ? data.depends_on.map(String) : [], terms: termsOf(data.terms), layout: layoutOf(data.layout), turn, seq: ++chat.seq, rejected: false, by: null
        };
        chat.proposals[p.id] = p;
        chainCache = new Map();
        return p;
    }

    function handle(run, type, data) {
        if (stream !== run || chat !== run.chat) return;
        if (type === 'task') {
            run.taskId = data.task_id;
            if (typeof PdfProgress !== 'undefined' && data.task_id) PdfProgress.track(data.task_id);
        } else if (type === 'queue') {
            run.queued = Boolean(data.waiting);
            const typing = el?.log.querySelector('[data-key="typing"]');
            if (typing) typing.outerHTML = typingHtml();
        } else if (type === 'delta') {
            if (!data.text) return;
            let item = run.textKey && chat.items.find(i => i.key === run.textKey);
            if (!item) {
                run.textKey = 'pending';
                item = push({ type: 'assistant', text: '', streaming: true, turn: run.turn });
                run.textKey = item.key;
                run.texts.push(item);
            }
            item.text += data.text;
            updateText(item);
            save();
        } else if (type === 'tool') {
            const item = chat.items.find(i => i.type === 'tool' && i.turn === run.turn && i.call_id === data.call_id);
            if (item) {
                Object.assign(item, { status: data.status || item.status, summary: data.summary || item.summary, proposed: Number(data.proposed) || 0, done: Number(data.done) || 0, total: Number(data.total) || 0 });
                place(item);
                save();
            } else {
                closeText(run);
                push({ type: 'tool', call_id: data.call_id, name: data.name || '', args: data.args || {}, status: data.status || 'start', summary: data.summary || '', done: Number(data.done) || 0, total: Number(data.total) || 0, turn: run.turn });
            }
        } else if (type === 'proposal') {
            closeText(run);
            const p = addProposal(data, run.turn);
            if (p) {
                push({ type: 'proposal', id: p.id, key: `p:${p.id}`, turn: run.turn });
                renderBulk();
            }
        } else if (type === 'message') {
            finalText(run, String(data.text || ''));
        } else if (type === 'done') {
            run.done = true;
            if (data.stopped) run.stopped = true;
        } else if (type === 'error') {
            closeText(run);
            run.failed = true;
            if (data.code === 'err_ai_llm_offline' || data.code === 'err_ai_llm_model_missing') {
                status = { ...(status && status !== 'loading' ? status : {}), status: data.code.slice(7) };
                renderHeader();
            }
            push({ type: 'error', code: data.code || '', message: data.message || '', turn: run.turn });
        }
    }

    function closeText(run) {
        const item = run.textKey && chat.items.find(i => i.key === run.textKey);
        if (item) {
            item.streaming = false;
            place(item);
        }
        run.textKey = null;
        syncTyping();
    }

    function finalText(run, text) {
        if (!text.trim()) return;
        const streamed = run.texts.map(item => item.text).join('').replace(/\s+/g, ' ').trim();
        const final = text.replace(/\s+/g, ' ').trim();
        if (streamed.includes(final)) return;
        const last = run.texts[run.texts.length - 1];
        if (last && last === chat.items[chat.items.length - 1] && final.startsWith(last.text.replace(/\s+/g, ' ').trim())) {
            last.text = text;
            last.streaming = false;
            place(last);
        } else {
            closeText(run);
            run.texts.push(push({ type: 'assistant', text, turn: run.turn }));
        }
        save();
    }

    async function send(raw) {
        const text = String(raw || '').trim();
        if (!chat || !text || stream || !ready()) return;
        const scope = requestScope();
        if (!scope) {
            if (el) {
                el.note.innerHTML = chat.scope.kind === 'pages' ? `<span class="pa-warn">${esc(tr('pa_pages_invalid'))}</span>` : scopeNote();
                (chat.scope.kind === 'pages' ? el.pages : el.input).focus();
            }
            return;
        }
        const selection = bridge.selection() || (scope.kind === 'selection' ? chat.selection : null);
        chat.turn++;
        const run = { chat, turn: chat.turn, controller: new AbortController(), textKey: null, texts: [], taskId: null, done: false, stopped: false, failed: false };
        stream = run;
        stick = true;
        push({ type: 'user', text, scope: scope.kind, turn: run.turn });
        if (el) {
            el.input.value = '';
            chat.draft = '';
            autosize();
        }
        renderCompose();
        syncTyping();
        scrollEnd(true);
        const payload = { text, ops: bridge.ops(), scope, selection };
        const onEvent = (type, data) => handle(run, type, data);
        try {
            let sessionId = await ensureSession(run.controller.signal);
            let res = await postMessage(sessionId, payload, run.controller.signal);
            if (res.status === 404 || res.status === 410) {
                chat.sessionId = null;
                sessionId = await ensureSession(run.controller.signal);
                res = await postMessage(sessionId, payload, run.controller.signal);
            }
            if (res.status === 409) onEvent('error', { code: 'pa_err_busy', message: '' });
            else if (res.ok && (res.headers.get('content-type') || '').includes('text/event-stream') && res.body) await readStream(res.body, onEvent);
            else {
                const body = await res.json().catch(() => ({}));
                onEvent('error', { code: body?.error?.code || '', message: body?.error?.message || '' });
            }
        } catch (err) {
            if (err.name !== 'AbortError') onEvent('error', { code: err.code || '', message: err.detail || '' });
        } finally {
            finish(run);
        }
    }

    function finish(run) {
        if (stream !== run) return;
        if (run.chat === chat) {
            closeText(run);
            chat.items.forEach(item => {
                if (item.streaming) item.streaming = false;
                if (item.type === 'tool' && item.turn === run.turn && ['start', 'progress'].includes(item.status)) {
                    item.status = run.stopped ? 'stopped' : 'error';
                    place(item);
                }
            });
            stream = null;
            if (run.stopped) push({ type: 'note', textKey: 'pa_stopped', turn: run.turn });
            else if (!run.done && !run.failed) push({ type: 'error', code: 'pa_err_interrupted', message: '', turn: run.turn });
            syncTyping();
            refreshProposals();
            persist();
        } else {
            stream = null;
        }
        renderCompose();
        const active = document.activeElement;
        if (el && !bridge.compact() && el.slot.offsetParent && (!active || active === document.body || el.root.contains(active))) el.input.focus({ preventScroll: true });
    }

    function stop() {
        const run = stream;
        if (!run) return;
        run.stopped = true;
        if (run.chat.sessionId) bridge.postJson(`${API}/sessions/${encodeURIComponent(run.chat.sessionId)}/stop`, {}).catch(() => null);
        run.controller.abort();
    }

    function suggest(key) {
        const entry = SUGGESTIONS.find(s => s.key === key);
        if (!entry || !el) return;
        setScope(entry.scope);
        const prompt = tr(`pa_s_${key}_prompt`);
        if (entry.send) return send(prompt);
        el.input.value = prompt;
        autosize();
        el.input.focus();
        el.input.setSelectionRange(prompt.length, prompt.length);
    }

    async function refreshStatus(force) {
        if (status === 'loading' || (!force && status?.status === 'ok')) return;
        status = 'loading';
        renderHeader();
        let next;
        try {
            const res = await fetch(`${API}/status`);
            const body = await res.json().catch(() => ({}));
            const data = body?.data || body;
            next = res.ok && data?.status ? data : { status: 'unavailable' };
        } catch (err) {
            next = { status: 'unavailable' };
        }
        status = next;
        renderHeader();
    }

    function newChat() {
        if (!chat) return;
        const session = bridge.session();
        if (!session) return;
        if (stream) stop();
        stream = null;
        forget(chat.digest);
        const scope = { ...chat.scope };
        chat = freshChat(session);
        chat.scope = scope;
        chainCache = new Map();
        unhover();
        if (el) el.input.value = '';
        render();
        persist();
        if (ready()) ensureSession().catch(() => null);
        focusInput();
    }

    function focusInput() {
        if (!el) return;
        if (bridge.compact()) el.root.querySelector('#paTitle').focus({ preventScroll: true });
        else el.input.focus({ preventScroll: true });
    }

    function toggle(open) {
        if (!bridge.session()) return;
        opening = true;
        bridge.side(open);
        opening = false;
    }

    function closePanel() {
        bridge.side(false);
    }

    function onClick(e) {
        const target = e.target.closest('[data-pa]');
        if (!target || target.disabled) return;
        const action = target.dataset.pa;
        const p = target.dataset.id ? chat.proposals[target.dataset.id] : null;
        if (action === 'close') closePanel();
        else if (action === 'new') newChat();
        else if (action === 'retry') refreshStatus(true);
        else if (action === 'jump') {
            stick = true;
            scrollEnd(true);
        } else if (action === 'suggest') suggest(target.dataset.key);
        else if (action === 'apply-all') {
            const list = proposals().filter(q => stateOf(q) === 'pending');
            apply(list, tr('pa_apply_all_label', { count: list.length }));
        } else if (p && action === 'apply') apply([p], tr('pa_apply_label', { title: titleOf(p) }));
        else if (p && action === 'reject') reject(p);
        else if (p && action === 'show') show(p);
    }

    function onKeyDown(e) {
        if (e.key === 'Enter' && e.target === el.input && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            if (!stream) send(el.input.value);
            return;
        }
        if (e.key === 'Enter' && e.target === el.pages) {
            e.preventDefault();
            el.input.focus();
            return;
        }
        if (e.key === 'Escape' && !e.defaultPrevented && bridge.compact()) {
            e.preventDefault();
            e.stopPropagation();
            closePanel();
        }
    }

    function markDoomed(id) {
        el.log.querySelectorAll('.pa-card.doomed').forEach(node => node.classList.remove('doomed'));
        const p = id && chat.proposals[id];
        if (!p) return;
        openDependents(p).forEach(q => el.log.querySelector(`[data-key="p:${CSS.escape(q.id)}"]`)?.classList.add('doomed'));
    }

    function onPointerOver(e) {
        const reject = e.target.closest('[data-pa="reject"]');
        markDoomed(reject?.dataset.id);
        if (e.pointerType !== 'mouse') return;
        const card = e.target.closest('.pa-card');
        const p = card && chat.proposals[card.dataset.id];
        if (p) hover(p);
    }

    function onPointerOut(e) {
        if (e.relatedTarget instanceof Element && e.relatedTarget.closest('[data-pa="reject"]')) return;
        markDoomed(null);
        if (e.pointerType !== 'mouse') return;
        const card = e.target.closest('.pa-card');
        if (card && !(e.relatedTarget instanceof Element && card.contains(e.relatedTarget))) unhover();
    }

    function onCardFocus(e) {
        const reject = e.target.closest('[data-pa="reject"]');
        markDoomed(reject?.dataset.id);
    }

    function onGrab(e) {
        if (!bridge.compact() || !e.target.closest('[data-pa-grab]') || e.target.closest('button, input, select, textarea')) return;
        const sheet = el.slot;
        const startY = e.clientY;
        let dy = 0;
        sheet.setPointerCapture?.(e.pointerId);
        sheet.style.transition = 'none';
        const move = ev => {
            dy = Math.max(0, ev.clientY - startY);
            sheet.style.transform = dy ? `translateY(${dy}px)` : '';
        };
        const end = () => {
            sheet.removeEventListener('pointermove', move);
            sheet.removeEventListener('pointerup', end);
            sheet.removeEventListener('pointercancel', end);
            sheet.style.transition = '';
            sheet.style.transform = '';
            if (dy > 90) closePanel();
        };
        sheet.addEventListener('pointermove', move);
        sheet.addEventListener('pointerup', end);
        sheet.addEventListener('pointercancel', end);
    }

    function onOpen(session) {
        if (!session?.digest) return;
        chat = load(session);
        applied = new Set(bridge.ops().map(op => op.proposal).filter(Boolean));
        pageCache = new Map();
        chainCache = new Map();
        stream = null;
        el = null;
    }

    function onClose() {
        if (stream) stop();
        stream = null;
        persist();
        unhover();
        chat = null;
        el = null;
        const slot = bridge.sheetSlot();
        if (slot) slot.innerHTML = '';
    }

    function onOps({ ops }) {
        applied = new Set((ops || []).map(op => op.proposal).filter(Boolean));
        refreshProposals();
    }

    function onSide({ open }) {
        const button = bridge.button('agent');
        button?.setAttribute('aria-pressed', open ? 'true' : 'false');
        if (!open) {
            unhover();
            const target = button && button.offsetParent ? button : document.getElementById('peMoreBtn');
            if (el?.root.contains(document.activeElement)) target?.focus({ preventScroll: true });
            return;
        }
        if (!chat) {
            const session = bridge.session();
            if (!session?.digest) return;
            onOpen(session);
        }
        if (!el || el.digest !== chat.digest || !el.slot.contains(el.root)) render();
        else refreshProposals();
        refreshStatus(false);
        if (opening) requestAnimationFrame(focusInput);
    }

    function onPage() {
        if (el && chat?.scope.kind === 'page') el.note.innerHTML = scopeNote();
    }

    function setup() {
        const button = bridge.button('agent');
        if (button) {
            button.hidden = false;
            button.addEventListener('click', () => toggle());
        }
        bridge.addMenuItem({ id: 'agent', icon: bridge.icon('sparkles'), labelKey: 'pe_agent', run: () => toggle(true) });
        document.addEventListener('languagechange', () => el && render());
        window.addEventListener('pagehide', persist);
    }

    bridge.on('open', onOpen);
    bridge.on('close', onClose);
    bridge.on('ops', onOps);
    bridge.on('side', onSide);
    bridge.on('page', onPage);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup, { once: true });
    else setup();

    return { open: () => toggle(true), close: closePanel, send, stop, newChat };
})();
