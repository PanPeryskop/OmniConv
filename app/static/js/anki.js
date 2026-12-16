document.addEventListener('DOMContentLoaded', () => {
    const SESSION_KEY = 'omniconv_anki_session';
    const KEEPALIVE_MS = 8 * 60 * 1000;
    const POLL_MS = 700;
    const CLOZE = /\{\{c(\d+)::([\s\S]+?)(?:::([^{}]*?))?\}\}/g;
    const FILE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/></svg>';
    const IMAGE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>';
    const REMOVE_ICON = '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>';
    const DELETE_ICON = '<svg viewBox="0 0 24 24"><path d="M3 6h18M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2"/></svg>';

    const $ = id => document.getElementById(id);
    const app = $('ankiApp');
    const formats = app.dataset.formats.split(',');
    const maxCount = Number(app.dataset.maxCount);
    const els = {
        alert: $('ankiAlert'), alertText: $('ankiAlertText'), setup: $('ankiSetup'), drop: $('ankiDrop'), input: $('ankiInput'),
        uploadFill: $('ankiUploadFill'), sources: $('ankiSources'), ocr: $('ankiOcr'), ocrText: $('ankiOcrText'), ocrEngine: $('ankiOcrEngine'),
        text: $('ankiText'), type: $('ankiType'), language: $('ankiLanguage'), count: $('ankiCount'), generate: $('ankiGenerate'), toReview: $('ankiToReview'),
        progress: $('ankiProgress'), progressTitle: $('ankiProgressTitle'), progressPercent: $('ankiProgressPercent'), progressFill: $('ankiProgressFill'),
        progressDetail: $('ankiProgressDetail'), cancel: $('ankiCancel'),
        review: $('ankiReview'), cardCount: $('ankiCardCount'), mode: $('ankiMode'), notes: $('ankiNotes'), undo: $('ankiUndo'), cards: $('ankiCards'),
        preview: $('ankiPreview'), flip: $('ankiFlip'), flipSide: $('ankiFlipSide'), flipFront: $('ankiFlipFront'), flipBack: $('ankiFlipBack'), flipSource: $('ankiFlipSource'),
        position: $('ankiPosition'), moreCount: $('ankiMoreCount'), deck: $('ankiDeck')
    };

    const state = {
        sources: [], text: '', type: 'basic', language: 'auto', count: 20,
        cards: [], cardType: 'basic', notes: [], deck: '', view: 'setup', mode: 'edit', job: null
    };
    let removed = [];
    let previewIndex = 0;
    let flipped = false;
    let poll = null;
    let saveTimer = null;
    let rapidOptions = null;
    let alertShown = null;

    class ApiError extends Error {
        constructor(code, details) {
            super(code);
            this.code = code;
            this.details = details || {};
        }
    }

    function known(key) {
        return key in translations.en || `${key}_other` in translations.en;
    }

    function errorText(code, details) {
        return t(code && known(code) ? code : 'err_anki_failed', details || {});
    }

    async function api(url, options = {}) {
        let body;
        try {
            const init = options.json === undefined ? options : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.json) };
            const response = await fetch(url, { cache: 'no-store', ...init });
            body = await response.json();
        } catch (e) {
            throw new ApiError('err_connection');
        }
        if (!body.success) throw new ApiError(body.error?.code, body.error?.details);
        return body.data;
    }

    function showAlert(code, details) {
        alertShown = { code, details };
        els.alertText.textContent = errorText(code, details);
        els.alert.classList.remove('hidden');
        els.alert.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function hideAlert() {
        alertShown = null;
        els.alert.classList.add('hidden');
    }

    function notify(kind, key, vars) {
        Toast[kind](escapeHtml(t(key, vars)));
    }

    function save() {
        clearTimeout(saveTimer);
        try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(state)); } catch (e) {}
    }

    function saveSoon() {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 300);
    }

    function show(view) {
        if (view !== 'progress') state.view = view;
        els.setup.classList.toggle('hidden', view !== 'setup');
        els.progress.classList.toggle('hidden', view !== 'progress');
        els.review.classList.toggle('hidden', view !== 'review');
        if (view === 'setup') renderSetup();
        if (view === 'review') renderReview();
        save();
    }

    function sourceMeta(source) {
        if (source.status === 'needs_ocr' || source.status === 'empty') return t(`anki_meta_${source.status}`);
        const parts = [];
        if (source.pages) parts.push(t('anki_meta_pages', { count: source.pages }));
        parts.push(t('anki_meta_chars', { chars: source.chars.toLocaleString(i18n.currentLang) }));
        if (source.status === 'partial') parts.push(t('anki_meta_missing', { count: source.missing_pages }));
        return parts.join(' · ');
    }

    function ocrSources() {
        return state.sources.filter(source => source.status === 'needs_ocr' || source.status === 'partial');
    }

    function renderSources() {
        els.sources.innerHTML = state.sources.map(source => `
            <div class="anki-source ${source.status.replace('_', '-')}" role="listitem">
                ${source.kind === 'image' ? IMAGE_ICON : FILE_ICON}
                <div class="anki-source-main">
                    <p class="anki-source-name" title="${escapeHtml(source.filename)}">${escapeHtml(source.filename)}</p>
                    <p class="anki-source-meta">${escapeHtml(sourceMeta(source))}</p>
                </div>
                <button type="button" class="icon-btn danger" data-remove="${escapeHtml(source.file_id)}" aria-label="${escapeHtml(t('anki_remove_source', { name: source.filename }))}">${REMOVE_ICON}</button>
            </div>
        `).join('');
        const waiting = ocrSources();
        const wasHidden = els.ocr.classList.contains('hidden');
        els.ocr.classList.toggle('hidden', !waiting.length);
        if (waiting.length) {
            i18n.set(els.ocrText, 'anki_ocr_text', { count: waiting.length, name: waiting[0].filename });
            if (wasHidden) loadEngines();
        }
    }

    function renderLanguages() {
        const names = new Intl.DisplayNames([i18n.currentLang], { type: 'language' });
        els.language.innerHTML = app.dataset.languages.split(',').map(code => {
            const name = code === 'auto' ? t('anki_language_auto') : names.of(code);
            return `<option value="${code}">${escapeHtml(name.charAt(0).toUpperCase() + name.slice(1))}</option>`;
        }).join('');
        els.language.value = state.language;
    }

    function renderSetup() {
        renderSources();
        els.text.value = state.text;
        els.count.value = state.count;
        els.type.querySelectorAll('.choice').forEach(choice => {
            const active = choice.dataset.value === state.type;
            choice.classList.toggle('active', active);
            choice.setAttribute('aria-pressed', active);
        });
        els.toReview.classList.toggle('hidden', !state.cards.length);
        if (state.cards.length) i18n.set(els.toReview, 'anki_to_review', { count: state.cards.length });
    }

    async function loadEngines() {
        if (!rapidOptions) rapidOptions = OcrRapidOptions.init(els.ocr.querySelector('[data-ocr-rapid]'));
        let engines;
        try { engines = await api('/api/ocr/engines'); } catch (e) { engines = { rapid: { available: true } }; }
        const previous = els.ocrEngine.value || 'rapid';
        els.ocrEngine.innerHTML = ['rapid', 'qwen'].map(id => {
            const available = engines[id]?.available;
            return `<option value="${id}" ${available ? '' : 'disabled'}>${escapeHtml(t(`ocr_engine_${id}`) + (available ? '' : ` (${t('ocr_unavailable')})`))}</option>`;
        }).join('');
        els.ocrEngine.value = engines[previous]?.available ? previous : 'rapid';
        rapidOptions.setVisible(els.ocrEngine.value === 'rapid');
    }

    async function addFiles(fileList) {
        const files = Array.from(fileList);
        const extension = file => (/\.([^.]+)$/.exec(file.name)?.[1] || '').toLowerCase();
        const accepted = files.filter(file => formats.includes(extension(file)));
        const rejected = files.find(file => !accepted.includes(file));
        els.input.value = '';
        hideAlert();
        if (rejected) showAlert('err_anki_format', { name: rejected.name, format: extension(rejected).toUpperCase() || '?' });
        if (!accepted.length) return;
        if (state.view !== 'setup') show('setup');
        els.drop.classList.add('uploading');
        try {
            for (const [index, file] of accepted.entries()) {
                els.uploadFill.style.width = `${Math.round((index + 0.5) / accepted.length * 100)}%`;
                const body = new FormData();
                body.append('file', file);
                try {
                    addSource(await api('/api/anki/sources', { method: 'POST', body }));
                } catch (e) {
                    showAlert(e.code, e.details);
                }
            }
        } finally {
            els.drop.classList.remove('uploading');
        }
    }

    function addSource(source) {
        state.sources.push(source);
        if (!state.deck) state.deck = source.filename.replace(/\.[^.]+$/, '');
        renderSources();
        save();
    }

    function setProgress(value, detailKey, vars) {
        els.progressPercent.textContent = `${Math.round(value)}%`;
        els.progressFill.style.width = `${value}%`;
        if (detailKey) i18n.set(els.progressDetail, detailKey, vars);
        else {
            delete els.progressDetail.dataset.i18n;
            delete els.progressDetail.dataset.i18nVars;
            els.progressDetail.textContent = vars?.name || '';
        }
    }

    function trackJob(job) {
        state.job = job;
        hideAlert();
        i18n.set(els.progressTitle, job.kind === 'ocr' ? 'anki_progress_ocr' : 'anki_progress_generate');
        setProgress(0, job.kind === 'ocr' ? null : 'anki_progress_loading', { name: job.name });
        $('ankiCancel').disabled = false;
        show('progress');
        return new Promise((resolve, reject) => {
            const tick = async () => {
                try {
                    const data = await api(`/api/anki/jobs/${encodeURIComponent(job.id)}`);
                    if (data.status === 'processing') {
                        if (job.kind === 'ocr') setProgress(data.progress, null, { name: job.name });
                        else if (data.cards_ready) setProgress(data.progress, 'anki_progress_cards', { count: data.cards_ready });
                        poll = setTimeout(tick, POLL_MS);
                        return;
                    }
                    if (data.status === 'completed') resolve(data.result);
                    else reject(new ApiError(data.status === 'cancelled' ? 'err_cancelled' : data.error?.code, data.error?.details));
                } catch (e) {
                    reject(e);
                }
            };
            tick();
        }).finally(() => { state.job = null; });
    }

    function jobFailed(error, view) {
        show(view);
        if (error.code === 'err_cancelled') notify('info', 'err_cancelled');
        else showAlert(error.code, error.details);
    }

    async function finishOcr(job) {
        const result = await trackJob(job);
        if (result.source) state.sources = state.sources.map(source => source.file_id === result.source.file_id ? result.source : source);
    }

    async function runOcr() {
        const options = { ocr_engine: els.ocrEngine.value || 'rapid', ...(rapidOptions?.values() || {}) };
        try {
            for (const source of ocrSources()) {
                const data = await api(`/api/anki/sources/${encodeURIComponent(source.file_id)}/ocr`, { json: { options } });
                await finishOcr({ id: data.job_id, kind: 'ocr', name: source.filename });
            }
            show('setup');
            notify('success', 'anki_ocr_done');
        } catch (e) {
            jobFailed(e, 'setup');
        }
    }

    function readCount(input) {
        const count = Number(input.value);
        if (Number.isInteger(count) && count >= 1 && count <= maxCount) return count;
        showAlert('err_anki_count', { max: maxCount });
        input.focus();
        return null;
    }

    async function finishGeneration(job) {
        const result = await trackJob(job);
        const fresh = result.cards.map(card => ({ ...card, id: crypto.getRandomValues(new Uint32Array(1))[0].toString(36), fresh: job.append }));
        state.cards = job.append ? state.cards.map(card => ({ ...card, fresh: false })).concat(fresh) : fresh;
        state.cardType = job.cardType;
        state.notes = [];
        if (result.warning) state.notes.push({ key: 'anki_note_partial', reason: result.warning });
        else if (fresh.length < result.requested) state.notes.push({ key: 'anki_note_fewer', vars: { got: fresh.length, requested: result.requested } });
        if (!job.append && result.parts_used < result.parts_total) state.notes.push({ key: 'anki_note_sample', vars: { used: result.parts_used, total: result.parts_total } });
        if (!job.append) {
            removed = [];
            previewIndex = 0;
            state.mode = 'edit';
        }
        show('review');
        if (job.append) {
            notify('success', 'anki_more_done', { count: fresh.length });
            if (state.mode === 'edit') els.cards.querySelector('.is-new')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    }

    async function generate(count, append) {
        const cardType = append ? state.cardType : state.type;
        const payload = {
            file_ids: state.sources.map(source => source.file_id), text: state.text, text_name: t('anki_text_name'),
            card_type: cardType, language: state.language, count,
            existing: append ? state.cards.concat(removed.map(item => item.card)).map(({ front, text, quote }) => ({ front, text, quote })) : []
        };
        hideAlert();
        const buttons = [els.generate, $('ankiMore')];
        buttons.forEach(button => { button.disabled = true; });
        try {
            const data = await api('/api/anki/generate', { json: payload });
            await finishGeneration({ id: data.job_id, kind: 'generate', append, cardType });
        } catch (e) {
            jobFailed(e, append ? 'review' : 'setup');
        } finally {
            buttons.forEach(button => { button.disabled = false; });
        }
    }

    function sourceText(card) {
        if (!card.source?.file) return t('anki_source_own');
        return t('anki_source', { source: card.source.page ? t('anki_source_page', card.source) : card.source.file });
    }

    function fieldsOf(card) {
        return card.type === 'cloze' ? [['text', 'anki_cloze_text']] : [['front', 'anki_front'], ['back', 'anki_back_side']];
    }

    function renderCard(card, index) {
        const source = escapeHtml(sourceText(card));
        return `
            <article class="anki-card ${card.fresh ? 'is-new' : ''}" data-id="${card.id}">
                <span class="anki-card-number">${index + 1}</span>
                <div class="anki-card-fields">
                    ${fieldsOf(card).map(([name, key]) => `
                        <label class="field">
                            <span class="field-label">${escapeHtml(t(key))}</span>
                            <textarea class="text-input" rows="1" data-field="${name}">${escapeHtml(card[name])}</textarea>
                        </label>
                    `).join('')}
                    <p class="anki-card-error" role="alert">${escapeHtml(t(`anki_invalid_${card.type}`))}</p>
                    ${card.quote ? `<details class="anki-card-source"><summary>${source}</summary><blockquote>${escapeHtml(card.quote)}</blockquote></details>` : `<p class="anki-card-source">${source}</p>`}
                </div>
                <button type="button" class="icon-btn danger" data-delete aria-label="${escapeHtml(`${t('anki_delete_card')} ${index + 1}`)}" title="${escapeHtml(t('anki_delete_card'))}">${DELETE_ICON}</button>
            </article>
        `;
    }

    function fit(area) {
        area.style.height = 'auto';
        area.style.height = `${area.scrollHeight + 2}px`;
    }

    function renderReview() {
        i18n.set(els.cardCount, 'anki_cards', { count: state.cards.length });
        els.deck.value = state.deck;
        els.undo.classList.toggle('hidden', !removed.length);
        els.notes.innerHTML = state.notes.map(note => `<div class="anki-note"><span>${escapeHtml(t(note.key, note.reason ? { reason: errorText(note.reason, { model: '' }) } : note.vars))}</span></div>`).join('');
        els.mode.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', button.dataset.mode === state.mode));
        const previewing = state.mode === 'preview' && state.cards.length > 0;
        els.cards.classList.toggle('hidden', previewing);
        els.preview.classList.toggle('hidden', !previewing);
        if (previewing) return renderPreview();
        els.cards.innerHTML = state.cards.length ? state.cards.map(renderCard).join('') : `<div class="anki-note"><span>${escapeHtml(t('anki_no_cards'))}</span></div>`;
        els.cards.querySelectorAll('textarea').forEach(fit);
    }

    function previewCards() {
        return state.cards.flatMap(card => {
            if (card.type !== 'cloze') return [{ card }];
            const numbers = [...new Set([...card.text.matchAll(CLOZE)].map(match => Number(match[1])))].sort((a, b) => a - b);
            return (numbers.length ? numbers : [null]).map(number => ({ card, number }));
        });
    }

    function clozeHtml(text, number, answer) {
        let html = '';
        let position = 0;
        for (const match of text.matchAll(CLOZE)) {
            html += escapeHtml(text.slice(position, match.index));
            const hidden = answer ? match[2] : `[${match[3] || '...'}]`;
            html += Number(match[1]) === number ? `<mark>${escapeHtml(hidden)}</mark>` : escapeHtml(match[2]);
            position = match.index + match[0].length;
        }
        return html + escapeHtml(text.slice(position));
    }

    function renderPreview() {
        const items = previewCards();
        previewIndex = Math.max(0, Math.min(items.length - 1, previewIndex));
        const { card, number } = items[previewIndex];
        const cloze = card.type === 'cloze';
        els.flipSide.textContent = t(flipped ? 'anki_answer' : 'anki_flip');
        els.flipFront.innerHTML = cloze ? clozeHtml(card.text, number, flipped) : escapeHtml(card.front);
        els.flipBack.textContent = cloze ? '' : card.back;
        els.flipBack.classList.toggle('hidden', cloze || !flipped);
        els.flipSource.textContent = sourceText(card);
        els.flipSource.classList.toggle('hidden', !flipped);
        els.position.textContent = `${previewIndex + 1} / ${items.length}`;
        $('ankiPrev').disabled = previewIndex === 0;
        $('ankiNext').disabled = previewIndex === items.length - 1;
    }

    function movePreview(step) {
        const next = previewIndex + step;
        if (next < 0 || next >= previewCards().length) return;
        previewIndex = next;
        flipped = false;
        renderPreview();
    }

    function setMode(mode) {
        state.mode = mode;
        flipped = false;
        renderReview();
        save();
    }

    function focusCard(id) {
        const row = els.cards.querySelector(`[data-id="${id}"]`);
        row?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        row?.querySelector('textarea')?.focus({ preventScroll: true });
    }

    function deleteCard(id) {
        const index = state.cards.findIndex(card => card.id === id);
        if (index < 0) return;
        removed.push({ index, card: state.cards[index] });
        state.cards.splice(index, 1);
        flipped = false;
        renderReview();
        save();
    }

    async function exportCards(format) {
        hideAlert();
        const buttons = [$('ankiExport'), $('ankiExportCsv')];
        buttons.forEach(button => { button.disabled = true; });
        try {
            const data = await api('/api/anki/export', {
                json: {
                    format, deck_name: state.deck, ui_language: i18n.currentLang,
                    cards: state.cards.map(({ type, front, back, text, source }) => ({ type, front, back, text, source }))
                }
            });
            const link = document.createElement('a');
            link.href = data.download_url;
            link.download = data.filename;
            document.body.appendChild(link);
            link.click();
            link.remove();
            notify('success', 'anki_exported', { count: data.count });
            OmniJobs.refresh();
        } catch (e) {
            if (e.details?.indexes) {
                setMode('edit');
                e.details.indexes.forEach(index => els.cards.children[index]?.classList.add('is-invalid'));
                focusCard(state.cards[e.details.indexes[0]]?.id);
                Toast.error(escapeHtml(errorText(e.code, e.details)));
            } else showAlert(e.code, e.details);
        } finally {
            buttons.forEach(button => { button.disabled = false; });
        }
    }

    els.input.addEventListener('change', () => { if (els.input.files.length) addFiles(els.input.files); });
    els.sources.addEventListener('click', e => {
        const button = e.target.closest('[data-remove]');
        if (!button) return;
        state.sources = state.sources.filter(source => source.file_id !== button.dataset.remove);
        hideAlert();
        renderSources();
        save();
    });
    $('ankiAlertClose').addEventListener('click', hideAlert);
    els.ocrEngine.addEventListener('change', () => rapidOptions?.setVisible(els.ocrEngine.value === 'rapid'));
    $('ankiOcrRun').addEventListener('click', runOcr);
    els.text.addEventListener('input', () => { state.text = els.text.value; saveSoon(); });
    els.type.addEventListener('click', e => {
        const choice = e.target.closest('.choice');
        if (!choice) return;
        state.type = choice.dataset.value;
        renderSetup();
        save();
    });
    els.language.addEventListener('change', () => { state.language = els.language.value; save(); });
    els.count.addEventListener('input', () => { state.count = els.count.value; saveSoon(); });
    els.generate.addEventListener('click', () => {
        const count = readCount(els.count);
        if (!count) return;
        if (state.cards.length && !confirm(t('anki_replace_confirm', { count: state.cards.length }))) return;
        generate(count, false);
    });
    els.toReview.addEventListener('click', () => { hideAlert(); show('review'); });
    els.cancel.addEventListener('click', () => {
        if (!state.job) return;
        els.cancel.disabled = true;
        api(`/api/cancel/${encodeURIComponent(state.job.id)}`, { method: 'POST' }).catch(() => {});
    });

    $('ankiBack').addEventListener('click', () => { hideAlert(); show('setup'); });
    els.mode.addEventListener('click', e => { if (e.target.dataset.mode) setMode(e.target.dataset.mode); });
    els.cards.addEventListener('input', e => {
        const row = e.target.closest('[data-id]');
        const card = state.cards.find(item => item.id === row?.dataset.id);
        if (!card || !e.target.dataset.field) return;
        card[e.target.dataset.field] = e.target.value;
        row.classList.remove('is-invalid');
        fit(e.target);
        saveSoon();
    });
    els.cards.addEventListener('click', e => {
        const row = e.target.closest('[data-delete]')?.closest('[data-id]');
        if (row) deleteCard(row.dataset.id);
    });
    $('ankiUndoBtn').addEventListener('click', () => {
        const item = removed.pop();
        if (!item) return;
        state.cards.splice(item.index, 0, item.card);
        renderReview();
        save();
    });
    els.flip.addEventListener('click', () => { flipped = !flipped; renderPreview(); });
    $('ankiPrev').addEventListener('click', () => movePreview(-1));
    $('ankiNext').addEventListener('click', () => movePreview(1));
    $('ankiPreviewEdit').addEventListener('click', () => {
        const { card } = previewCards()[previewIndex];
        setMode('edit');
        focusCard(card.id);
    });
    $('ankiPreviewDelete').addEventListener('click', () => deleteCard(previewCards()[previewIndex].card.id));
    document.addEventListener('keydown', e => {
        if (els.preview.classList.contains('hidden') || els.review.classList.contains('hidden')) return;
        if (e.target.closest?.('input, textarea, select, [role="listbox"]')) return;
        if (e.key === 'ArrowLeft') movePreview(-1);
        else if (e.key === 'ArrowRight') movePreview(1);
    });
    $('ankiMore').addEventListener('click', () => {
        const count = readCount(els.moreCount);
        if (count) generate(count, true);
    });
    $('ankiAdd').addEventListener('click', () => {
        const id = crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
        const fields = state.cardType === 'cloze' ? { text: '' } : { front: '', back: '' };
        state.cards.push({ id, type: state.cardType, ...fields, source: { file: '', page: null } });
        setMode('edit');
        focusCard(id);
    });
    els.deck.addEventListener('input', () => { state.deck = els.deck.value; saveSoon(); });
    $('ankiExport').addEventListener('click', () => exportCards('apkg'));
    $('ankiExportCsv').addEventListener('click', () => exportCards('csv'));

    let dragDepth = 0;
    const hasFiles = e => Array.from(e.dataTransfer?.types || []).includes('Files');
    const canAdd = () => !state.job && !els.drop.classList.contains('uploading');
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
        renderLanguages();
        renderSources();
        if (rapidOptions) loadEngines();
        if (alertShown) els.alertText.textContent = errorText(alertShown.code, alertShown.details);
        if (state.view === 'review' && !state.job) renderReview();
    });

    function keepAlive() {
        state.sources.forEach(source => fetch(`/api/files/${encodeURIComponent(source.file_id)}/touch`, { method: 'POST' }).catch(() => {}));
    }
    setInterval(keepAlive, KEEPALIVE_MS);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') keepAlive(); });

    async function refreshSources() {
        const checked = await Promise.all(state.sources.map(source => api(`/api/anki/sources/${encodeURIComponent(source.file_id)}`).catch(e => (e.code === 'err_file_missing' ? null : source))));
        const expired = checked.some(source => !source);
        state.sources = checked.filter(Boolean);
        if (expired) showAlert('err_file_missing');
    }

    async function resumeJob(job) {
        try {
            if (job.kind === 'ocr') {
                await finishOcr(job);
                show('setup');
            } else await finishGeneration(job);
        } catch (e) {
            jobFailed(e, job.append ? 'review' : 'setup');
        }
    }

    async function start() {
        try { Object.assign(state, JSON.parse(sessionStorage.getItem(SESSION_KEY)) || {}); } catch (e) {}
        renderLanguages();
        const job = state.job;
        const handoff = new URLSearchParams(location.search).get('job');
        if (handoff) {
            history.replaceState(null, '', location.pathname);
            if (job) api(`/api/cancel/${encodeURIComponent(job.id)}`, { method: 'POST' }).catch(() => {});
            Object.assign(state, { job: null, sources: [], text: '' });
            if (!state.cards.length) state.deck = '';
            show('setup');
            els.drop.classList.add('uploading');
            try {
                addSource(await api('/api/anki/sources', { json: { job_id: handoff } }));
            } catch (e) {
                showAlert(e.code, e.details);
            } finally {
                els.drop.classList.remove('uploading');
            }
            return;
        }
        await refreshSources();
        if (job) return resumeJob(job);
        show(state.view === 'review' && state.cards.length ? 'review' : 'setup');
    }

    start();
});
