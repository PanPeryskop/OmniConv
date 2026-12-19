document.addEventListener('DOMContentLoaded', () => {
    const SESSION_KEY = 'omniconv_chat_session';
    const KEEPALIVE_MS = 8 * 60 * 1000;
    const POLL_MS = 400;
    const HISTORY = 4;
    const MAX_TURNS = 60;
    const NEAR_BOTTOM = 160;
    const MAX_MISSES = 5;
    const MISS_MS = 1500;
    const EXAMPLES = ['chat_example_summary', 'chat_example_terms', 'chat_example_numbers'];
    const FILE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/></svg>';
    const REMOVE_ICON = '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>';

    const $ = id => document.getElementById(id);
    const formats = $('chatApp').dataset.formats.split(',');
    const els = {
        hero: $('chatHero'), alert: $('chatAlert'), alertText: $('chatAlertText'), drop: $('chatDrop'), input: $('chatInput'), uploadFill: $('chatUploadFill'),
        sources: $('chatSources'), bar: $('chatBar'), cards: $('chatCards'), clear: $('chatClear'), thread: $('chatThread'), suggestions: $('chatSuggestions'),
        form: $('chatForm'), question: $('chatQuestion'), send: $('chatSend'), stop: $('chatStop')
    };
    const state = { sources: [], turns: [], draft: '', job: null };
    const reading = new Map();
    let uploading = false;
    let stopping = false;
    let alertShown = null;
    let saveTimer = null;

    class ApiError extends Error {
        constructor(code, details) {
            super(code);
            this.code = code;
            this.details = details || {};
        }
    }

    async function api(url, options = {}) {
        let body;
        try {
            const { json, ...rest } = options;
            const init = json === undefined ? rest : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(json), ...rest };
            const response = await fetch(url, { cache: 'no-store', ...init });
            body = await response.json();
        } catch (e) {
            throw new ApiError('err_connection');
        }
        if (!body.success) throw new ApiError(body.error?.code, body.error?.details);
        return body.data;
    }

    const sourceUrl = id => `/api/anki/sources/${encodeURIComponent(id)}`;
    const errorText = ({ code, details }) => t(code in translations.en ? code : 'err_chat_failed', details || {});
    const hasText = source => source.status !== 'needs_ocr' && source.status !== 'empty';
    const canAsk = () => !state.job && !uploading && !reading.size && state.sources.length > 0 && state.sources.every(hasText);
    const button = (attributes, key, style = 'btn-ghost') => `<button type="button" class="btn ${style} btn-small" ${attributes}>${escapeHtml(t(key))}</button>`;
    const cancelJob = id => api(`/api/cancel/${encodeURIComponent(id)}`, { method: 'POST' }).catch(() => {});

    function save() {
        clearTimeout(saveTimer);
        try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(state)); } catch (e) {}
    }

    function saveSoon() {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 300);
    }

    function showAlert(error) {
        alertShown = error;
        els.alertText.textContent = errorText(error);
        els.alert.classList.remove('hidden');
        els.alert.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function hideAlert() {
        alertShown = null;
        els.alert.classList.add('hidden');
    }

    function inline(text) {
        return escapeHtml(text).replace(/\*\*(?=\S)(.+?)\*\*/g, '<strong>$1</strong>').replace(/\*\*/g, '');
    }

    function richText(text) {
        const parts = [];
        const listItems = kind => {
            if (parts.at(-1)?.kind !== kind) parts.push({ kind, items: [] });
            return parts.at(-1).items;
        };
        text.split('\n').forEach(line => {
            const nested = /^(\s{2,}|\t)/.test(line);
            const bullet = /^\s*[-*•]\s+(.+)$/.exec(line);
            const numbered = /^\s*(\d+)[.)]\s+(.+)$/.exec(line);
            const heading = /^\s*#{1,6}\s+(.+)$/.exec(line);
            if (bullet && !(nested && parts.at(-1)?.kind === 'ol')) listItems('ul').push({ text: bullet[1], nested });
            else if (bullet) parts.at(-1).items.push({ text: bullet[1], nested });
            else if (numbered) listItems('ol').push({ text: numbered[2], nested, number: Number(numbered[1]) });
            else if (line.trim()) parts.push({ kind: heading ? 'h3' : 'p', items: [{ text: heading ? heading[1] : line.trim() }] });
        });
        const itemHtml = (item, index, items) => {
            if (item.nested) return `<li class="is-nested">${inline(item.text)}</li>`;
            const counted = items.slice(0, index).filter(other => !other.nested).length;
            return `<li${items[0].number ? ` value="${items[0].number + counted}"` : ''}>${inline(item.text)}</li>`;
        };
        return parts.map(({ kind, items }) => {
            const body = kind === 'ul' || kind === 'ol' ? items.map(itemHtml).join('') : inline(items[0].text);
            return `<${kind}>${body}</${kind}>`;
        }).join('');
    }

    function metaOf(source) {
        if (!hasText(source)) return t(source.status === 'needs_ocr' ? 'chat_ocr_hint' : 'anki_meta_empty');
        return [
            source.pages && t('anki_meta_pages', { count: source.pages }),
            t('anki_meta_chars', { chars: source.chars.toLocaleString(i18n.currentLang) }),
            source.status === 'partial' && t('anki_meta_missing', { count: source.missing_pages })
        ].filter(Boolean).join(' · ');
    }

    function renderSources() {
        els.sources.innerHTML = state.sources.map(source => {
            const id = escapeHtml(source.file_id);
            const busy = reading.has(source.file_id);
            const offer = ['needs_ocr', 'partial'].includes(source.status) && !busy;
            return `
                <div class="anki-source ${source.status.replace('_', '-')}" role="listitem">
                    ${FILE_ICON}
                    <div class="anki-source-main">
                        <p class="anki-source-name" title="${escapeHtml(source.filename)}">${escapeHtml(source.filename)}</p>
                        <p class="anki-source-meta" data-meta="${id}">${escapeHtml(busy ? t('chat_ocr_running', { progress: reading.get(source.file_id) }) : metaOf(source))}</p>
                    </div>
                    ${offer ? button(`data-ocr="${id}"`, 'chat_ocr', 'btn-secondary') : ''}
                    <button type="button" class="icon-btn danger" data-remove="${id}" aria-label="${escapeHtml(t('anki_remove_source', { name: source.filename }))}">${REMOVE_ICON}</button>
                </div>`;
        }).join('');
        renderControls();
    }

    function renderControls() {
        const loaded = state.sources.length > 0;
        els.hero.classList.toggle('is-small', loaded);
        els.drop.classList.toggle('hidden', loaded && !uploading);
        els.bar.classList.toggle('hidden', !loaded && !state.turns.length);
        els.cards.classList.toggle('hidden', !loaded);
        els.cards.href = `/anki?file=${state.sources.map(source => encodeURIComponent(source.file_id)).join(',')}`;
        els.clear.classList.toggle('hidden', !state.turns.length || Boolean(state.job));
        if (loaded === els.form.classList.contains('hidden')) {
            els.form.classList.toggle('hidden', !loaded);
            fitQuestion();
        }
        els.suggestions.classList.toggle('hidden', Boolean(state.turns.length) || !canAsk());
        els.suggestions.innerHTML = EXAMPLES.map(key => `<button type="button" class="chat-chip" data-example="${key}">${escapeHtml(t(key))}</button>`).join('');
        els.send.classList.toggle('hidden', Boolean(state.job));
        els.stop.classList.toggle('hidden', !state.job);
        els.stop.disabled = stopping;
        els.send.disabled = !canAsk() || !els.question.value.trim();
    }

    function placeOf(quote) {
        const details = [quote.page && t('chat_page', { page: quote.page }), quote.chapter].filter(Boolean);
        if (state.sources.length > 1 || !details.length) details.unshift(quote.file);
        return details.join(' · ');
    }

    function noteOf({ found, overview, whole, verified, read, total }) {
        if (!found) return whole ? null : { text: t('chat_note_missing', { read, total }) };
        if (overview) return whole ? null : { text: read < total ? t('chat_note_sampled', { read, total }) : t('chat_note_overview') };
        return verified ? null : { text: t('chat_note_unverified'), warning: true };
    }

    function stateText(turn) {
        const { phase, queued, parts_seen: seen = 0, parts_total: total = 0 } = turn.progress || {};
        if (queued) return t('ai_queued');
        const key = `chat_state_${phase}`;
        return t(key in translations.en ? key : 'chat_state_waiting', { seen: Math.min(seen + 1, total), total });
    }

    function pendingHtml(turn) {
        return `<div class="chat-answer" data-answer>${richText(turn.answer)}</div><p class="chat-state" data-state>${escapeHtml(stateText(turn))}</p>`;
    }

    function doneHtml(turn) {
        const quotes = turn.quotes.map((quote, number) => `<li><button type="button" class="chat-quote" data-quote="${number}" title="${escapeHtml(t('chat_open_quote'))}"><q>${escapeHtml(quote.quote)}</q><span>${escapeHtml(placeOf(quote))}</span></button></li>`).join('');
        const note = noteOf(turn);
        return `
            <div class="chat-answer">${richText(turn.answer)}</div>
            ${quotes && `<ul class="chat-quotes">${quotes}</ul>`}
            ${note ? `<p class="chat-note ${note.warning ? 'is-warning' : ''}">${escapeHtml(note.text)}</p>` : ''}
            <div class="chat-actions">${button('data-copy', 'chat_copy')}</div>`;
    }

    function endedHtml(turn, last) {
        const retry = last ? `<div class="chat-actions">${button('data-retry', 'chat_retry')}</div>` : '';
        if (turn.status === 'failed') return `<p class="chat-note is-error">${escapeHtml(errorText(turn.error))}</p>${retry}`;
        return `<div class="chat-answer">${richText(turn.answer)}</div><p class="chat-note">${escapeHtml(t('chat_stopped'))}</p>${retry}`;
    }

    function turnHtml(turn, index) {
        const views = { pending: pendingHtml, done: doneHtml };
        const body = (views[turn.status] || endedHtml)(turn, index === state.turns.length - 1);
        return `<article class="chat-turn" data-turn="${index}" aria-busy="${turn.status === 'pending'}"><p class="chat-question">${escapeHtml(turn.question)}</p>${body}</article>`;
    }

    const turnElement = turn => els.thread.querySelector(`[data-turn="${state.turns.indexOf(turn)}"]`);

    function renderThread() {
        els.thread.innerHTML = state.turns.map(turnHtml).join('');
        AnkiMath.paint(els.thread);
        renderControls();
    }

    function followBottom(change) {
        const page = document.documentElement;
        const follow = page.scrollHeight - innerHeight - scrollY < NEAR_BOTTOM;
        change();
        if (follow) scrollTo({ top: page.scrollHeight });
    }

    function renderPending(turn) {
        const box = turnElement(turn);
        followBottom(() => {
            box.querySelector('[data-answer]').innerHTML = richText(turn.answer);
            box.querySelector('[data-state]').textContent = stateText(turn);
        });
    }

    function fitQuestion() {
        els.question.style.height = 'auto';
        if (els.question.scrollHeight) els.question.style.height = `${els.question.scrollHeight}px`;
    }

    function setDraft(text) {
        state.draft = text;
        els.question.value = text;
        fitQuestion();
    }

    function addSource(source) {
        state.sources.push(source);
        renderSources();
        save();
    }

    async function whileUploading(work) {
        uploading = true;
        hideAlert();
        els.drop.classList.add('uploading');
        renderControls();
        try {
            await work();
        } finally {
            uploading = false;
            els.drop.classList.remove('uploading');
            renderSources();
        }
    }

    async function addFiles(fileList) {
        const files = Array.from(fileList);
        const extension = file => (/\.([^.]+)$/.exec(file.name)?.[1] || '').toLowerCase();
        const accepted = files.filter(file => formats.includes(extension(file)));
        const rejected = files.find(file => !accepted.includes(file));
        const failures = rejected ? [{ code: 'err_anki_format', details: { name: rejected.name, format: extension(rejected).toUpperCase() || '?' } }] : [];
        await whileUploading(async () => {
            for (const [index, file] of accepted.entries()) {
                els.uploadFill.style.width = `${Math.round((index + 0.5) / accepted.length * 100)}%`;
                const body = new FormData();
                body.append('file', file);
                try { addSource(await api('/api/anki/sources', { method: 'POST', body })); } catch (e) { failures.push(e); }
            }
        });
        els.input.value = '';
        if (failures.length) showAlert(failures[0]);
        else if (canAsk() && matchMedia('(hover: hover)').matches) els.question.focus();
    }

    async function follow(jobId, onProgress) {
        let misses = 0;
        for (;;) {
            let data;
            try {
                data = await api(`/api/anki/jobs/${encodeURIComponent(jobId)}`);
            } catch (e) {
                if (e.code !== 'err_connection' || ++misses > MAX_MISSES) throw e;
                await new Promise(resolve => setTimeout(resolve, MISS_MS));
                continue;
            }
            misses = 0;
            if (data.status === 'completed') return data.result;
            if (data.status !== 'processing') throw new ApiError(data.status === 'cancelled' ? 'err_cancelled' : data.error?.code, data.error?.details);
            onProgress(data);
            await new Promise(resolve => setTimeout(resolve, POLL_MS));
        }
    }

    async function recognize(fileId) {
        hideAlert();
        reading.set(fileId, 0);
        renderSources();
        let failure = null;
        try {
            const job = await api(`${sourceUrl(fileId)}/ocr`, { json: { options: { ocr_engine: 'rapid' } } });
            const result = await follow(job.job_id, data => {
                reading.set(fileId, Math.round(data.progress));
                const meta = els.sources.querySelector(`[data-meta="${CSS.escape(fileId)}"]`);
                if (meta) meta.textContent = t('chat_ocr_running', { progress: Math.round(data.progress) });
            });
            if (result.source) state.sources = state.sources.map(source => (source.file_id === fileId ? result.source : source));
        } catch (e) {
            failure = e;
        }
        reading.delete(fileId);
        renderSources();
        save();
        if (failure && state.sources.some(source => source.file_id === fileId)) showAlert(failure);
    }

    function endTurn(turn, changes) {
        delete turn.progress;
        Object.assign(turn, changes);
        state.job = null;
        stopping = false;
        followBottom(renderThread);
        save();
    }

    function failTurn(turn, { code, details }) {
        endTurn(turn, { status: code === 'err_cancelled' ? 'stopped' : 'failed', error: { code, details } });
        if (code === 'err_file_missing') refreshSources();
    }

    async function track(turn) {
        try {
            const result = await follow(state.job, data => {
                turn.progress = { phase: data.phase, queued: data.queued, parts_seen: data.parts_seen, parts_total: data.parts_total };
                turn.answer = data.answer || '';
                renderPending(turn);
                saveSoon();
            });
            endTurn(turn, { ...result, status: 'done' });
        } catch (e) {
            failTurn(turn, e);
        }
    }

    async function ask(question) {
        if (!canAsk() || !question) return;
        hideAlert();
        const past = state.turns.filter(turn => turn.status === 'done').slice(-HISTORY).map(({ question: asked, answer }) => ({ question: asked, answer }));
        const turn = { question, answer: '', status: 'pending' };
        state.turns = [...state.turns, turn].slice(-MAX_TURNS);
        state.job = 'starting';
        renderThread();
        turnElement(turn).scrollIntoView({ behavior: 'smooth', block: 'start' });
        try {
            const job = await api('/api/chat/ask', { json: { file_ids: state.sources.map(source => source.file_id), question, history: past } });
            state.job = job.job_id;
        } catch (e) {
            return failTurn(turn, e);
        }
        if (stopping) cancelJob(state.job);
        save();
        await track(turn);
    }

    function submit() {
        const question = els.question.value.trim();
        if (!canAsk() || !question) return;
        setDraft('');
        ask(question);
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
        } catch (e) {
            const area = Object.assign(document.createElement('textarea'), { value: text });
            area.style.cssText = 'position:fixed;opacity:0';
            document.body.appendChild(area);
            area.select();
            document.execCommand('copy');
            area.remove();
        }
        Toast.success(t('chat_copied'));
    }

    function copyTurn(turn) {
        const quotes = turn.quotes.map(quote => `"${quote.quote}" (${[quote.file, quote.page && t('chat_page', { page: quote.page })].filter(Boolean).join(', ')})`);
        return copyText([turn.answer.replace(/\*\*/g, ''), ...quotes].join('\n\n'));
    }

    async function refreshSources() {
        const checked = await Promise.all(state.sources.map(source => api(sourceUrl(source.file_id)).catch(e => (e.code === 'err_file_missing' ? null : source))));
        const fresh = new Map(state.sources.map((source, index) => [source.file_id, checked[index]]));
        const expired = checked.some(source => !source);
        state.sources = state.sources.map(source => fresh.get(source.file_id)).filter(Boolean);
        renderSources();
        save();
        if (expired) showAlert({ code: 'err_anki_source_gone' });
    }

    els.input.addEventListener('change', () => { if (els.input.files.length) addFiles(els.input.files); });
    $('chatAdd').addEventListener('click', () => { if (canAdd()) els.input.click(); });
    $('chatAlertClose').addEventListener('click', hideAlert);
    els.sources.addEventListener('click', e => {
        const remove = e.target.closest('[data-remove]');
        const ocr = e.target.closest('[data-ocr]');
        if (ocr) return recognize(ocr.dataset.ocr);
        if (!remove || state.job) return;
        state.sources = state.sources.filter(source => source.file_id !== remove.dataset.remove);
        hideAlert();
        renderSources();
        save();
    });
    els.clear.addEventListener('click', () => {
        if (!confirm(t('chat_clear_confirm'))) return;
        state.turns = [];
        renderThread();
        save();
    });
    els.suggestions.addEventListener('click', e => {
        const chip = e.target.closest('[data-example]');
        if (chip) ask(t(chip.dataset.example));
    });
    els.thread.addEventListener('click', e => {
        const turn = state.turns[Number(e.target.closest('[data-turn]')?.dataset.turn)];
        const quote = turn?.quotes?.[Number(e.target.closest('[data-quote]')?.dataset.quote)];
        if (quote) AnkiPages.showSource(quote, quote.quote);
        else if (e.target.closest('[data-copy]')) copyTurn(turn);
        else if (e.target.closest('[data-retry]') && canAsk()) {
            state.turns = state.turns.filter(other => other !== turn);
            ask(turn.question);
        }
    });
    els.form.addEventListener('submit', e => { e.preventDefault(); submit(); });
    els.stop.addEventListener('click', () => {
        stopping = true;
        els.stop.disabled = true;
        if (state.job !== 'starting') cancelJob(state.job);
    });
    els.question.addEventListener('input', () => {
        state.draft = els.question.value;
        fitQuestion();
        els.send.disabled = !canAsk() || !state.draft.trim();
        saveSoon();
    });
    els.question.addEventListener('keydown', e => {
        if (e.key !== 'Enter' || e.shiftKey || e.isComposing || matchMedia('(pointer: coarse)').matches) return;
        e.preventDefault();
        submit();
    });

    let dragDepth = 0;
    const hasFiles = e => Array.from(e.dataTransfer?.types || []).includes('Files');
    const canAdd = () => !state.job && !uploading;
    document.addEventListener('dragenter', e => { if (hasFiles(e)) { dragDepth++; document.body.classList.add('drag-over'); } });
    document.addEventListener('dragleave', e => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; document.body.classList.remove('drag-over'); } });
    document.addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
    document.addEventListener('drop', e => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth = 0;
        document.body.classList.remove('drag-over');
        if (e.dataTransfer.files.length && canAdd()) addFiles(e.dataTransfer.files);
    });
    document.addEventListener('paste', e => {
        const files = Array.from(e.clipboardData?.files || []);
        if (!files.length || !canAdd()) return;
        e.preventDefault();
        addFiles(files);
    });
    document.addEventListener('languagechange', () => {
        renderSources();
        renderThread();
        if (alertShown) els.alertText.textContent = errorText(alertShown);
    });
    const keepAlive = () => state.sources.forEach(source => api(sourceUrl(source.file_id)).catch(() => {}));
    setInterval(keepAlive, KEEPALIVE_MS);
    document.addEventListener('visibilitychange', () => (document.visibilityState === 'visible' ? keepAlive() : save()));

    async function openHandoff(handoffs) {
        if (state.job && state.job !== 'starting') cancelJob(state.job);
        Object.assign(state, { sources: [], turns: [], draft: '', job: null });
        renderThread();
        let failure = null;
        await whileUploading(async () => {
            for (const json of handoffs) {
                try { addSource(await api('/api/anki/sources', { json })); } catch (e) { failure = e; }
            }
        });
        if (failure) showAlert(failure);
    }

    async function start() {
        try { Object.assign(state, JSON.parse(sessionStorage.getItem(SESSION_KEY)) || {}); } catch (e) {}
        const query = new URLSearchParams(location.search);
        const handoffs = query.get('job') ? [{ job_id: query.get('job') }] : (query.get('file') || '').split(',').filter(Boolean).map(id => ({ file_id: id }));
        if (handoffs.length) {
            history.replaceState(null, '', location.pathname);
            return openHandoff(handoffs);
        }
        if (state.job === 'starting') state.job = null;
        setDraft(state.draft);
        renderSources();
        renderThread();
        const pending = state.turns.find(turn => turn.status === 'pending');
        if (pending && state.job) track(pending);
        else if (pending) failTurn(pending, { code: 'err_cancelled' });
        await refreshSources();
    }

    start();
});
