const PdfEditorFind = host => {
    const {
        PATTERN_KINDS, RESULTS_SHOWN, chip, closeSheet, coreTask, errorText, icon, pct, postJson, pushOps, renderSheet
    } = host;

    const FLASH_WAIT_MS = 350;

    function freshFind() {
        return {
            mode: 'redact', query: '', replacement: '', whole: false, cased: false, kinds: new Set(), matches: null, off: new Set(),
            truncated: false, busy: false, version: 0, sent: null, at: -1, done: null
        };
    }

    function replacing() {
        return host.s.find.mode === 'replace';
    }

    function field(name) {
        return host.els.sheet.querySelector(`[data-find="${name}"]`);
    }

    function keepFields() {
        const f = host.s.find;
        f.query = field('query')?.value ?? f.query;
        f.replacement = field('replacement')?.value ?? f.replacement;
    }

    function chosenCount() {
        return host.s.find.matches.length - host.s.find.off.size;
    }

    function actionLabel() {
        return t(replacing() ? 'pe_replace_selected' : 'pe_redact_selected', { count: chosenCount() });
    }

    function aroundHtml(match) {
        const [before, after] = (match.around || ['', '']).map(text => text.replace(/\s+/g, ' '));
        return `${escapeHtml(before.slice(-24))}<mark>${escapeHtml(match.text)}</mark>${escapeHtml(after)}`;
    }

    function resultHtml(match, i) {
        const f = host.s.find;
        const kind = replacing() ? '' : `<span class="pe-result-kind">${escapeHtml(t(`pe_pat_${match.kind}`))}</span>`;
        const text = replacing() ? aroundHtml(match) : escapeHtml(match.text);
        return `<div class="pe-result ${replacing() ? 'plain' : ''} ${i === f.at ? 'current' : ''}" data-row="${i}">
            <input type="checkbox" data-find="pick" data-index="${i}" ${f.off.has(i) ? '' : 'checked'} aria-label="${escapeHtml(match.text)}">
            ${kind}
            <span class="pe-result-text" title="${escapeHtml(match.text)}">${text}</span>
            <button type="button" data-find="go" data-index="${i}">${escapeHtml(t('pe_page_short', { page: host.pageNumber(match.page) }))}</button>
        </div>`;
    }

    function resultsHtml() {
        const f = host.s.find;
        if (f.busy) return `<p class="pe-muted" role="status">${escapeHtml(t(f.busy === 'replace' ? 'pe_replacing' : 'pe_searching'))}</p>`;
        if (f.done) return doneHtml(f.done);
        if (!f.matches) return '';
        if (!f.matches.length) return `<p class="pe-muted" role="status">${escapeHtml(t('pe_no_matches'))}</p>`;
        const chosen = chosenCount();
        const pages = new Set(f.matches.map(m => m.page)).size;
        const all = replacing() ? `<label class="pe-pick-all"><input type="checkbox" data-find="all" ${chosen ? 'checked' : ''}>${escapeHtml(t('pe_pick_all'))}</label>` : '';
        return `<div class="pe-sheet-row"><strong>${escapeHtml(t('pe_matches', { count: f.matches.length }))}</strong><span class="pe-muted">${escapeHtml(t('pe_page_count', { count: pages }))}</span>${all}</div>
            <div class="pe-results">${f.matches.slice(0, RESULTS_SHOWN).map(resultHtml).join('')}</div>
            ${f.truncated || f.matches.length > RESULTS_SHOWN ? `<p class="pe-muted">${escapeHtml(t('pe_truncated'))}</p>` : ''}
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-find="${f.mode}" ${chosen ? '' : 'disabled'}>${escapeHtml(actionLabel())}</button></div>`;
    }

    function noteText(note) {
        const parts = [];
        if (note.hits) parts.push(...note.hits.map(kind => t(`pe_hits_${kind}`)));
        if (note.size) parts.push(t('pe_letters_changed', { before: sizeText(note.size[0]), after: sizeText(note.size[1]) }));
        return parts.join(' ');
    }

    function sizeText(size) {
        return Number(size).toLocaleString(i18n.currentLang, { maximumFractionDigits: 1 });
    }

    function doneHtml(done) {
        const missed = done.missed ? `<p class="pe-muted">${escapeHtml(t('pe_replace_missed', { count: done.missed }))}</p>` : '';
        const notes = done.notes.length ? `<p>${escapeHtml(t('pe_replace_look'))}</p>
            <div class="pe-results">${done.notes.map((note, i) => `<div class="pe-result plain noted">
                ${icon('warning')}
                <span class="pe-result-text">${escapeHtml(noteText(note))}</span>
                <button type="button" data-find="note" data-index="${i}">${escapeHtml(t('pe_page_short', { page: host.pageNumber(note.page) }))}</button>
            </div>`).join('')}</div>` : '';
        return `<p role="status"><strong>${escapeHtml(t('pe_replaced', { count: done.count }))}</strong></p>${missed}${notes}`;
    }

    function findSheet() {
        const f = host.s.find;
        const search = `<div class="pe-sheet-row">
                <input type="search" data-find="query" value="${escapeHtml(f.query)}" placeholder="${escapeHtml(t('pe_find_placeholder'))}" aria-label="${escapeHtml(t('pe_find_placeholder'))}">
                <button type="button" class="btn btn-ghost btn-small" data-find="run">${escapeHtml(t('pe_find'))}</button>
            </div>`;
        const whole = `<label><input type="checkbox" data-find="whole" ${f.whole ? 'checked' : ''}>${escapeHtml(t('pe_whole_word'))}</label>`;
        if (replacing()) {
            return `${host.sheetHead('pe_find_replace')}${search}
                <div class="pe-sheet-row"><input type="search" data-find="replacement" value="${escapeHtml(f.replacement)}" placeholder="${escapeHtml(t('pe_replace_with'))}" aria-label="${escapeHtml(t('pe_replace_with'))}"></div>
                <div class="pe-sheet-row">${whole}<label><input type="checkbox" data-find="cased" ${f.cased ? 'checked' : ''}>${escapeHtml(t('pe_match_case'))}</label></div>
                ${resultsHtml()}`;
        }
        const chips = PATTERN_KINDS.map(kind => chip('find-kind', escapeHtml(t(`pe_pat_${kind}`)), { value: kind, active: f.kinds.has(kind) })).join('');
        return `${host.sheetHead('pe_find_redact')}${search}
            <div class="pe-sheet-row">${whole}</div>
            <div class="pe-muted">${escapeHtml(t('pe_patterns'))}</div>
            <div class="pe-sheet-row">${chips}</div>
            ${resultsHtml()}`;
    }

    function openFind(mode, focus = 'query') {
        const picked = host.s.editor ? String(window.getSelection() || '').trim() : '';
        host.finishText(true);
        const f = host.s.find;
        if (host.s.sheet !== 'find' || f.mode !== mode) {
            if (host.s.sheet) closeSheet();
            f.mode = mode;
            host.toggleSheet('find');
        }
        if (picked && !picked.includes('\n')) field('query').value = picked;
        const target = field(focus === 'replacement' && field('query').value ? 'replacement' : 'query');
        target.focus();
        target.select();
    }

    async function runSearch() {
        const f = host.s.find;
        keepFields();
        const kinds = replacing() ? [] : [...f.kinds];
        if (!f.query.trim() && !kinds.length) return;
        const session = host.s;
        const version = f.version;
        const mode = f.mode;
        const sent = replacing() ? { query: f.query, whole_word: f.whole, match_case: f.cased, broken: true } : { query: f.query, patterns: kinds, whole_word: f.whole };
        f.busy = 'search';
        f.done = null;
        renderSheet();
        const task = coreTask('search', null);
        const { body } = await postJson('/api/pdf/edit/search', { file_id: host.s.fileId, ops: host.s.ops, ...sent }).catch(() => ({ body: {} }));
        const cancelled = body.error?.code === 'err_cancelled';
        task.end(body.success ? 'done' : cancelled ? 'cancelled' : 'failed');
        if (host.s !== session) return;
        f.busy = false;
        if (host.s.sheet === 'find') keepFields();
        if (version !== f.version && mode === f.mode) return runSearch();
        if (!body.success || mode !== f.mode) {
            f.matches = null;
            if (!body.success && !cancelled) Toast.error(errorText(body, 'err_connection'));
        } else {
            f.matches = body.data.matches;
            f.truncated = body.data.truncated;
            f.off = new Set();
            f.sent = sent;
            f.at = -1;
        }
        renderSheet();
        host.s.pages.forEach(renderHits);
    }

    function changedSearch() {
        const f = host.s.find;
        return !f.sent || f.sent.query !== f.query || f.sent.whole_word !== f.whole || (replacing() && f.sent.match_case !== f.cased);
    }

    async function replaceMatches() {
        const f = host.s.find;
        keepFields();
        host.finishText(true);
        if (f.busy) return;
        if (!f.matches || changedSearch()) return runSearch();
        const session = host.s;
        const version = f.version;
        f.busy = 'replace';
        renderSheet();
        const task = coreTask('search', null);
        const { body } = await postJson('/api/pdf/edit/replace', { file_id: host.s.fileId, ops: host.s.ops, ...f.sent, replacement: f.replacement, skip: [...f.off] });
        const cancelled = body.error?.code === 'err_cancelled';
        task.end(body.success ? 'done' : cancelled ? 'cancelled' : 'failed');
        if (host.s !== session) return;
        f.busy = false;
        if (host.s.sheet === 'find') keepFields();
        if (version !== f.version) return host.s.sheet === 'find' ? runSearch() : undefined;
        if (!body.success) {
            if (!cancelled) Toast.error(errorText(body, 'err_connection'));
            return renderSheet();
        }
        pushOps(body.data.ops);
        f.matches = null;
        f.done = { count: body.data.count, missed: body.data.missed, notes: body.data.notes };
        host.s.pages.forEach(renderHits);
        renderSheet();
        if (host.s.sheet !== 'find') Toast.success(t('pe_replaced', { count: body.data.count }));
    }

    function renderHits(page) {
        if (!page?.layer) return;
        page.layer.querySelectorAll('.pe-hit').forEach(el => el.remove());
        const f = host.s.find;
        const html = (f.matches || []).flatMap((m, i) => m.page !== page.i ? [] : m.rects.map(rect =>
            `<div class="pe-hit ${f.off.has(i) ? 'off' : ''} ${i === f.at ? 'current' : ''}" data-hit="${i}" style="${pct(page, rect)}"></div>`)).join('');
        if (html) page.layer.insertAdjacentHTML('beforeend', html);
    }

    function redactMatches() {
        const f = host.s.find;
        const byPage = new Map();
        f.matches.forEach((m, i) => {
            if (f.off.has(i)) return;
            if (!byPage.has(m.page)) byPage.set(m.page, []);
            byPage.get(m.page).push(...m.rects);
        });
        if (!byPage.size) return;
        pushOps([...byPage].map(([page, rects]) => ({ type: 'redact', page, rects })));
        closeSheet();
    }

    function forgetMatches() {
        const f = host.s.find;
        f.version++;
        f.done = null;
        if (!f.matches) return;
        if (host.s.sheet === 'find') keepFields();
        f.matches = null;
        host.s.pages.forEach(renderHits);
        renderSheet();
    }

    function goMatch(index) {
        const f = host.s.find;
        const match = f.matches?.[index];
        if (!match) return;
        const page = host.s.pages[match.page];
        const previous = f.matches[f.at];
        f.at = index;
        if (previous) renderHits(host.s.pages[previous.page]);
        renderHits(page);
        host.els.sheet.querySelectorAll('.pe-result.current').forEach(el => el.classList.remove('current'));
        const row = host.els.sheet.querySelector(`[data-row="${index}"]`);
        row?.classList.add('current');
        row?.scrollIntoView({ block: 'nearest' });
        host.goTo(page, { block: 'center', rect: match.rects[0] });
        setTimeout(() => page.layer.querySelectorAll(`[data-hit="${index}"]`).forEach(el => {
            el.classList.remove('flash');
            void el.offsetWidth;
            el.classList.add('flash');
        }), FLASH_WAIT_MS);
    }

    function step(direction) {
        const f = host.s.find;
        if (!f.matches?.length) return;
        goMatch(f.at < 0 && direction < 0 ? f.matches.length - 1 : (f.at + direction + f.matches.length) % f.matches.length);
    }

    function onFindKey(e) {
        if (e.key !== 'Enter' || !e.target.matches('[data-find="query"], [data-find="replacement"]')) return;
        e.preventDefault();
        const f = host.s.find;
        keepFields();
        if (f.matches && !changedSearch()) step(e.shiftKey ? -1 : 1);
        else runSearch();
    }

    function onFindClick(e) {
        const kindChip = e.target.closest('[data-act="find-kind"]');
        if (kindChip) {
            const kinds = host.s.find.kinds;
            const kind = kindChip.dataset.value;
            kinds.has(kind) ? kinds.delete(kind) : kinds.add(kind);
            keepFields();
            kindChip.classList.toggle('active', kinds.has(kind));
            return;
        }
        const target = e.target.closest('button[data-find]');
        const action = target?.dataset.find;
        const index = Number(target?.dataset.index);
        if (action === 'run') runSearch();
        else if (action === 'redact') redactMatches();
        else if (action === 'replace') replaceMatches();
        else if (action === 'go') goMatch(index);
        else if (action === 'note') {
            const note = host.s.find.done?.notes[index];
            if (note) host.goTo(host.s.pages[note.page], { block: 'center', rect: note.rect });
        }
    }

    function syncPicks() {
        host.s.pages.forEach(renderHits);
        const chosen = chosenCount();
        const button = field(host.s.find.mode);
        button.textContent = actionLabel();
        button.disabled = !chosen;
        const all = field('all');
        if (all) {
            all.checked = chosen > 0;
            all.indeterminate = chosen > 0 && host.s.find.off.size > 0;
        }
    }

    function onFindChange(target) {
        const f = host.s.find;
        const action = target.dataset.find;
        if (action === 'whole') f.whole = target.checked;
        else if (action === 'cased') f.cased = target.checked;
        else if (action === 'pick') {
            const index = Number(target.dataset.index);
            target.checked ? f.off.delete(index) : f.off.add(index);
            syncPicks();
        } else if (action === 'all') {
            f.off = target.checked ? new Set() : new Set(f.matches.keys());
            host.els.sheet.querySelectorAll('[data-find="pick"]').forEach(box => { box.checked = target.checked; });
            syncPicks();
        }
    }

    return { findSheet, forgetMatches, freshFind, onFindChange, onFindClick, onFindKey, openFind, renderHits, runSearch };
};
