document.addEventListener('DOMContentLoaded', () => {
    const SESSION_KEY = 'omniconv_anki_session';
    const CHAPTERS_KEY = 'omniconv_anki_chapters';
    const CHARS_PER_CARD = 600;
    const LONG_MATERIAL = 18000;
    const LONG_CHARS_PER_CARD = 2000;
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
        uploadFill: $('ankiUploadFill'), sources: $('ankiSources'), ocr: $('ankiOcr'), ocrTitle: $('ankiOcrTitle'), ocrText: $('ankiOcrText'), ocrSkip: $('ankiOcrSkip'), ocrEngine: $('ankiOcrEngine'),
        text: $('ankiText'), type: $('ankiType'), language: $('ankiLanguage'), count: $('ankiCount'), generate: $('ankiGenerate'), toReview: $('ankiToReview'),
        progress: $('ankiProgress'), progressTitle: $('ankiProgressTitle'), progressPercent: $('ankiProgressPercent'), progressFill: $('ankiProgressFill'),
        progressDetail: $('ankiProgressDetail'), cancel: $('ankiCancel'), finish: $('ankiFinish'),
        review: $('ankiReview'), cardCount: $('ankiCardCount'), mode: $('ankiMode'), notes: $('ankiNotes'), undo: $('ankiUndo'), cards: $('ankiCards'),
        preview: $('ankiPreview'), flip: $('ankiFlip'), flipSide: $('ankiFlipSide'), flipFront: $('ankiFlipFront'), flipBack: $('ankiFlipBack'), flipSource: $('ankiFlipSource'),
        position: $('ankiPosition'), moreCount: $('ankiMoreCount'), deck: $('ankiDeck'),
        toolbar: $('ankiToolbar'), search: $('ankiSearch'), filter: $('ankiFilter'), pagers: document.querySelectorAll('[data-pager]'),
        suggestion: $('ankiSuggestion'), byChapter: $('ankiByChapter')
    };

    const instructionFields = document.querySelectorAll('[data-instructions]');

    const state = {
        sources: [], text: '', instructions: '', type: 'basic', language: 'auto', count: 20,
        cards: [], cardType: 'basic', notes: [], deck: '', byChapter: true, view: 'setup', mode: 'edit', job: null
    };
    const PAGE_SIZE = 20;
    const view = { query: '', filter: 'all', page: 0, openId: null };
    const invalid = new Set();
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
        instructionFields.forEach(field => { field.value = state.instructions; });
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
        return state.sources.filter(source => source.status === 'needs_ocr' || (source.status === 'partial' && !source.skipOcr));
    }

    const isSelected = (source, index) => !source.selected || source.selected.includes(index);

    function chaptersHtml(source) {
        const items = source.chapters.map((chapter, index) => {
            const range = chapter.start === chapter.end ? t('pdf_chapters_page', { page: chapter.start }) : t('pdf_chapters_range', { from: chapter.start, to: chapter.end });
            return `<label class="anki-check"><input type="checkbox" data-chapter="${index}"><span>${escapeHtml(chapter.title || t('anki_chapter_untitled'))}</span>${chapter.paged ? `<small>${escapeHtml(range)}</small>` : ''}</label>`;
        }).join('');
        return `
            <details class="anki-chapters" data-source="${escapeHtml(source.file_id)}" ${source.chaptersOpen ? 'open' : ''}>
                <summary></summary>
                <div class="anki-chapter-list">
                    <label class="anki-check"><input type="checkbox" data-all><span>${escapeHtml(t('anki_chapters_all'))}</span></label>
                    ${items}
                </div>
            </details>
        `;
    }

    function paintChapters(box) {
        const source = state.sources.find(item => item.file_id === box.dataset.source);
        const total = source.chapters.length;
        const selected = source.selected ? source.selected.length : total;
        box.querySelector('summary').textContent = t('anki_chapters', { selected, total });
        box.querySelectorAll('[data-chapter]').forEach(input => { input.checked = isSelected(source, Number(input.dataset.chapter)); });
        const all = box.querySelector('[data-all]');
        all.checked = selected === total;
        all.indeterminate = selected > 0 && selected < total;
    }

    function suggestedCount() {
        let chars = state.text.trim().length;
        let least = 0;
        state.sources.forEach(source => {
            const chosen = source.chapters.filter((chapter, index) => isSelected(source, index) && chapter.chars);
            chars += source.chapters.length ? chosen.reduce((sum, chapter) => sum + chapter.chars, 0) : source.chars;
            least += chosen.length;
        });
        if (!chars) return 0;
        const count = Math.max(3, least, Math.round(Math.min(chars, LONG_MATERIAL) / CHARS_PER_CARD + Math.max(0, chars - LONG_MATERIAL) / LONG_CHARS_PER_CARD));
        return Math.min(maxCount, count > 10 ? Math.round(count / 5) * 5 : count);
    }

    function renderSuggestion() {
        const count = suggestedCount();
        els.suggestion.classList.toggle('hidden', !count || count === Number(els.count.value));
        i18n.set($('ankiSuggestionText'), 'anki_suggestion', { count });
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
            ${source.chapters.length ? chaptersHtml(source) : ''}
        `).join('');
        els.sources.querySelectorAll('.anki-chapters').forEach(paintChapters);
        renderSuggestion();
        const waiting = ocrSources();
        const wasHidden = els.ocr.classList.contains('hidden');
        els.ocr.classList.toggle('hidden', !waiting.length);
        if (waiting.length) {
            const kind = waiting.every(source => source.status === 'partial') ? 'partial' : 'none';
            const { filename: name, missing_pages: missing, pages } = waiting[0];
            i18n.set(els.ocrTitle, `anki_ocr_title_${kind}`);
            i18n.set(els.ocrText, `anki_ocr_${kind}`, { count: waiting.length, name, missing, pages });
            els.ocrSkip.classList.toggle('hidden', kind !== 'partial');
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
        els.text.value = state.text;
        els.count.value = state.count;
        renderSources();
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

    function progressDetail(job, data) {
        if (job.kind === 'ocr') return job.name;
        if (!data.cards_ready) return t(`anki_progress_${data.phase || 'waiting'}`);
        const parts = [t('anki_progress_cards', { ready: data.cards_ready, wanted: data.cards_wanted })];
        if (data.parts_total > 1) parts.push(t('anki_progress_parts', { seen: data.parts_seen, total: data.parts_total }));
        return parts.join(' · ');
    }

    function renderProgress(job, data) {
        const waiting = !data.progress;
        els.progressPercent.textContent = waiting ? '' : `${Math.round(data.progress)}%`;
        const fill = els.progressFill;
        const switching = fill.classList.contains('is-waiting') !== waiting;
        if (switching) fill.style.transition = 'none';
        fill.classList.toggle('is-waiting', waiting);
        fill.style.width = waiting ? '' : `${data.progress}%`;
        if (switching) {
            fill.getBoundingClientRect();
            fill.style.transition = '';
        }
        els.finish.classList.toggle('hidden', job.kind === 'ocr' || !data.cards_ready);
        const detail = progressDetail(job, data);
        if (els.progressDetail.textContent !== detail) els.progressDetail.textContent = detail;
    }

    function trackJob(job) {
        state.job = job;
        hideAlert();
        i18n.set(els.progressTitle, job.kind === 'ocr' ? 'anki_progress_ocr' : 'anki_progress_generate');
        renderProgress(job, {});
        els.cancel.disabled = false;
        els.finish.disabled = false;
        show('progress');
        return new Promise((resolve, reject) => {
            const tick = async () => {
                try {
                    const data = await api(`/api/anki/jobs/${encodeURIComponent(job.id)}`);
                    if (data.status === 'processing') {
                        renderProgress(job, data);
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
        if (result.source) state.sources = state.sources.map(source => source.file_id === result.source.file_id ? { ...result.source, selected: source.selected } : source);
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
        if (result.scope.length) state.notes.push({ key: 'anki_note_scope', scope: result.scope });
        if (result.warning) state.notes.push({ key: 'anki_note_partial', reason: result.warning });
        else if (result.finished_early) state.notes.push({ key: 'anki_note_finished', vars: { got: fresh.length, requested: result.requested } });
        else if (fresh.length < result.requested) state.notes.push({ key: result.guided ? 'anki_note_fewer_guided' : 'anki_note_fewer', vars: { got: fresh.length, requested: result.requested } });
        if (!job.append && !result.guided && !result.finished_early && result.parts_used < result.parts_total) state.notes.push({ key: 'anki_note_sample', vars: { used: result.parts_used, total: result.parts_total } });
        if (!job.append) {
            removed = [];
            previewIndex = 0;
            state.mode = 'edit';
            invalid.clear();
        }
        resetView();
        show('review');
        if (job.append) {
            notify('success', 'anki_more_done', { count: fresh.length });
            if (fresh.length) revealCard(fresh[0].id);
        }
    }

    async function generate(count, append) {
        const cardType = append ? state.cardType : state.type;
        if (state.sources.some(source => source.selected && !source.selected.length)) return showAlert('err_anki_no_chapters');
        const payload = {
            file_ids: state.sources.map(source => source.file_id), text: state.text, text_name: t('anki_text_name'),
            chapters: Object.fromEntries(state.sources.filter(source => source.selected).map(source => [source.file_id, source.selected])),
            card_type: cardType, language: state.language, count, instructions: state.instructions,
            existing: append ? state.cards.concat(removed.map(item => item.card)).map(({ front, back, text, quote }) => ({ front, back, text, quote })) : []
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
        const place = card.source.page ? t('anki_source_page', card.source) : card.source.file;
        return t('anki_source', { source: card.source.chapter ? `${place} · ${card.source.chapter}` : place });
    }

    function fieldsOf(card) {
        return card.type === 'cloze' ? [['text', 'anki_cloze_text']] : [['front', 'anki_front'], ['back', 'anki_back_side']];
    }

    const fold = text => String(text || '').toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ł/g, 'l');
    const isOwn = card => !card.source?.file;
    const chaptersOf = () => [...new Set(state.cards.map(card => card.source?.chapter).filter(Boolean))];

    function filterCards(filter) {
        if (filter === 'new') return state.cards.filter(card => card.fresh);
        if (filter === 'own') return state.cards.filter(isOwn);
        if (filter.startsWith('chapter:')) return state.cards.filter(card => card.source?.chapter === filter.slice(8));
        return state.cards;
    }

    function visibleCards() {
        const query = fold(view.query.trim());
        const cards = filterCards(view.filter);
        if (!query) return cards;
        return cards.filter(card => fold([card.front, card.back, (card.text || '').replace(CLOZE, '$2')].join('\n')).includes(query));
    }

    function resetView() {
        Object.assign(view, { query: '', filter: 'all', page: 0, openId: null });
        els.search.value = '';
    }

    function renderToolbar() {
        const options = [['all', t('anki_filter_all', { count: state.cards.length })]];
        for (const kind of ['new', 'own']) {
            const count = filterCards(kind).length;
            if (count) options.push([kind, t(`anki_filter_${kind}`, { count })]);
        }
        const chapters = chaptersOf();
        if (chapters.length > 1) chapters.forEach(title => options.push([`chapter:${title}`, `${title} (${filterCards(`chapter:${title}`).length})`]));
        if (!options.some(([value]) => value === view.filter)) view.filter = 'all';
        els.filter.innerHTML = options.map(([value, label]) => `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`).join('');
        els.filter.value = view.filter;
        els.toolbar.classList.toggle('hidden', state.cards.length < 6 && !view.query);
    }

    function renderPagers(total) {
        const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
        const from = view.page * PAGE_SIZE + 1;
        const range = t('anki_page_range', { from, to: Math.min(total, from + PAGE_SIZE - 1), total });
        const button = (step, key, path, disabled) => `<button type="button" class="icon-btn" data-page-step="${step}" aria-label="${escapeHtml(t(key))}" title="${escapeHtml(t(key))}" ${disabled ? 'disabled' : ''}><svg viewBox="0 0 24 24"><path d="${path}"/></svg></button>`;
        const html = pages < 2 || state.mode === 'preview' ? '' : button(-1, 'anki_page_prev', 'M15 18l-6-6 6-6', !view.page) + `<span>${escapeHtml(range)}</span>` + button(1, 'anki_page_next', 'M9 18l6-6-6-6', view.page === pages - 1);
        els.pagers.forEach(pager => { pager.innerHTML = html; });
    }

    function summaryHtml(card) {
        if (card.type !== 'cloze') return [escapeHtml(card.front), escapeHtml(card.back)];
        return [escapeHtml(card.text).replace(CLOZE, '<mark>$2</mark>'), ''];
    }

    function editorHtml(card) {
        const source = escapeHtml(sourceText(card));
        return `
            <div class="anki-card-fields" id="ankiFields-${card.id}">
                ${fieldsOf(card).map(([name, key]) => `
                    <label class="field">
                        <span class="field-label">${escapeHtml(t(key))}</span>
                        <textarea class="text-input" rows="1" data-field="${name}">${escapeHtml(card[name])}</textarea>
                    </label>
                `).join('')}
                <p class="anki-card-error" role="alert">${escapeHtml(t(`anki_invalid_${card.type}`))}</p>
                <div class="anki-card-footer">
                    ${card.quote ? `<details class="anki-card-source"><summary>${source}</summary><blockquote>${escapeHtml(card.quote)}</blockquote></details>` : `<p class="anki-card-source">${source}</p>`}
                    <button type="button" class="btn btn-ghost btn-small" data-next-card title="${escapeHtml(t('anki_next_card_hint'))}">${escapeHtml(t('anki_next_card'))}</button>
                </div>
            </div>
        `;
    }

    function renderCard(card) {
        const open = card.id === view.openId;
        const number = state.cards.indexOf(card) + 1;
        const [question, answer] = summaryHtml(card);
        const classes = ['anki-card', card.fresh && 'is-new', open && 'is-open', invalid.has(card.id) && 'is-invalid'].filter(Boolean).join(' ');
        return `
            <article class="${classes}" data-id="${card.id}">
                <div class="anki-card-head">
                    <button type="button" class="anki-card-toggle" data-toggle aria-expanded="${open}" ${open ? `aria-controls="ankiFields-${card.id}"` : ''}>
                        <span class="anki-card-number">${number}</span>
                        <span class="anki-card-text">
                            <span class="anki-card-question">${question || escapeHtml(t('anki_empty_card'))}</span>
                            ${answer ? `<span class="anki-card-answer">${answer}</span>` : ''}
                        </span>
                        ${card.source?.page ? `<span class="anki-card-page">${escapeHtml(t('anki_page_short', { page: card.source.page }))}</span>` : ''}
                        <svg class="anki-card-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>
                    </button>
                    <button type="button" class="icon-btn danger" data-delete aria-label="${escapeHtml(`${t('anki_delete_card')} ${number}`)}" title="${escapeHtml(t('anki_delete_card'))}">${DELETE_ICON}</button>
                </div>
                ${open ? editorHtml(card) : ''}
            </article>
        `;
    }

    function renderList() {
        const cards = visibleCards();
        view.page = Math.max(0, Math.min(Math.ceil(cards.length / PAGE_SIZE) - 1, view.page));
        const shown = cards.slice(view.page * PAGE_SIZE, (view.page + 1) * PAGE_SIZE);
        const empty = t(state.cards.length ? 'anki_no_match' : 'anki_no_cards');
        els.cards.innerHTML = shown.length ? shown.map(renderCard).join('') : `<div class="anki-note"><span>${escapeHtml(empty)}</span></div>`;
        els.cards.querySelectorAll('textarea').forEach(fit);
        renderPagers(cards.length);
    }

    function rowOf(id) {
        return els.cards.querySelector(`[data-id="${id}"]`);
    }

    function pageTo(id) {
        if (!visibleCards().some(card => card.id === id)) resetView();
        view.page = Math.floor(visibleCards().findIndex(card => card.id === id) / PAGE_SIZE);
    }

    function revealCard(id) {
        if (state.mode !== 'edit') return;
        pageTo(id);
        renderReview();
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function toggleCard(id) {
        view.openId = view.openId === id ? null : id;
        renderList();
        rowOf(id)?.querySelector(view.openId ? 'textarea' : '[data-toggle]')?.focus({ preventScroll: true });
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function openNext(id) {
        const cards = visibleCards();
        const next = cards[cards.findIndex(card => card.id === id) + 1];
        if (next) focusCard(next.id);
        else toggleCard(id);
    }

    function scrollToListStart() {
        const margin = parseFloat(getComputedStyle(els.cards).scrollMarginTop);
        if (els.cards.getBoundingClientRect().top < margin) els.cards.scrollIntoView({ behavior: 'instant', block: 'start' });
    }

    function changePage(step) {
        view.page += step;
        view.openId = null;
        renderList();
        scrollToListStart();
    }

    function fit(area) {
        area.style.height = 'auto';
        area.style.height = `${area.scrollHeight + 2}px`;
    }

    function scopeText(scope) {
        return scope.map(({ file: name, from, to, last, paged }) => {
            if (from === 1 && to === last) return t('anki_scope_file', { name });
            if (!paged) return t('anki_scope_parts', { name });
            return t(from === to ? 'anki_scope_page' : 'anki_scope_pages', { name, from, to });
        }).filter((text, index, all) => all.indexOf(text) === index).join('; ');
    }

    function noteText(note) {
        if (note.scope) return t(note.key, { scope: scopeText(note.scope) });
        return t(note.key, note.reason ? { reason: errorText(note.reason, { model: '' }) } : note.vars);
    }

    function renderReview() {
        i18n.set(els.cardCount, 'anki_cards', { count: state.cards.length });
        els.deck.value = state.deck;
        els.byChapter.checked = state.byChapter;
        $('ankiByChapterRow').classList.toggle('hidden', chaptersOf().length < 2);
        els.undo.classList.toggle('hidden', !removed.length);
        els.notes.innerHTML = state.notes.map(note => `<div class="anki-note"><span>${escapeHtml(noteText(note))}</span></div>`).join('');
        els.mode.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', button.dataset.mode === state.mode));
        renderToolbar();
        const previewing = state.mode === 'preview' && visibleCards().length > 0;
        els.cards.classList.toggle('hidden', previewing);
        els.preview.classList.toggle('hidden', !previewing);
        renderList();
        if (previewing) renderPreview();
    }

    function previewCards() {
        return visibleCards().flatMap(card => {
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
        if (mode === 'preview' && state.mode === 'edit') {
            const first = view.openId || visibleCards()[view.page * PAGE_SIZE]?.id;
            previewIndex = Math.max(0, previewCards().findIndex(item => item.card.id === first));
        }
        state.mode = mode;
        flipped = false;
        renderReview();
        save();
    }

    function focusCard(id) {
        pageTo(id);
        view.openId = id;
        renderReview();
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        rowOf(id)?.querySelector('textarea')?.focus({ preventScroll: true });
    }

    function deleteCard(id) {
        const index = state.cards.findIndex(card => card.id === id);
        if (index < 0) return;
        const row = rowOf(id);
        const neighbour = (row?.nextElementSibling || row?.previousElementSibling)?.dataset.id;
        removed.push({ index, card: state.cards[index] });
        state.cards.splice(index, 1);
        if (view.openId === id) view.openId = null;
        flipped = false;
        renderReview();
        if (state.mode === 'edit') rowOf(neighbour)?.querySelector('[data-toggle]').focus({ preventScroll: true });
        save();
    }

    async function exportCards(format) {
        hideAlert();
        const buttons = [$('ankiExport'), $('ankiExportCsv')];
        buttons.forEach(button => { button.disabled = true; });
        try {
            const data = await api('/api/anki/export', {
                json: {
                    format, deck_name: state.deck, ui_language: i18n.currentLang, by_chapter: state.byChapter,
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
                invalid.clear();
                e.details.indexes.forEach(index => invalid.add(state.cards[index].id));
                setMode('edit');
                focusCard(state.cards[e.details.indexes[0]].id);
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
    els.sources.addEventListener('change', e => {
        const box = e.target.closest('.anki-chapters');
        const source = state.sources.find(item => item.file_id === box?.dataset.source);
        if (!source) return;
        if ('all' in e.target.dataset) source.selected = e.target.checked ? null : [];
        else {
            const chosen = [...box.querySelectorAll('[data-chapter]:checked')].map(input => Number(input.dataset.chapter));
            source.selected = chosen.length === source.chapters.length ? null : chosen;
        }
        paintChapters(box);
        renderSuggestion();
        save();
    });
    els.sources.addEventListener('toggle', e => {
        const source = state.sources.find(item => item.file_id === e.target.dataset.source);
        if (source) source.chaptersOpen = e.target.open;
    }, true);
    els.byChapter.addEventListener('change', () => { state.byChapter = els.byChapter.checked; save(); });
    $('ankiSuggestionUse').addEventListener('click', () => {
        state.count = suggestedCount();
        els.count.value = state.count;
        renderSuggestion();
        save();
    });
    $('ankiAlertClose').addEventListener('click', hideAlert);
    els.ocrEngine.addEventListener('change', () => rapidOptions?.setVisible(els.ocrEngine.value === 'rapid'));
    $('ankiOcrRun').addEventListener('click', runOcr);
    els.ocrSkip.addEventListener('click', () => {
        ocrSources().forEach(source => { source.skipOcr = true; });
        renderSources();
        save();
    });
    instructionFields.forEach(field => field.addEventListener('input', () => { state.instructions = field.value; saveSoon(); }));
    els.text.addEventListener('input', () => { state.text = els.text.value; renderSuggestion(); saveSoon(); });
    els.type.addEventListener('click', e => {
        const choice = e.target.closest('.choice');
        if (!choice) return;
        state.type = choice.dataset.value;
        renderSetup();
        save();
    });
    els.language.addEventListener('change', () => { state.language = els.language.value; save(); });
    els.count.addEventListener('input', () => { state.count = els.count.value; renderSuggestion(); saveSoon(); });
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

    els.finish.addEventListener('click', () => {
        if (!state.job) return;
        els.finish.disabled = true;
        api(`/api/anki/jobs/${encodeURIComponent(state.job.id)}/finish`, { method: 'POST' }).catch(() => {});
    });

    $('ankiBack').addEventListener('click', () => { hideAlert(); show('setup'); });
    els.mode.addEventListener('click', e => { if (e.target.dataset.mode) setMode(e.target.dataset.mode); });
    els.cards.addEventListener('input', e => {
        const row = e.target.closest('[data-id]');
        const card = state.cards.find(item => item.id === row?.dataset.id);
        if (!card || !e.target.dataset.field) return;
        card[e.target.dataset.field] = e.target.value;
        row.classList.remove('is-invalid');
        invalid.delete(card.id);
        fit(e.target);
        saveSoon();
    });
    els.cards.addEventListener('click', e => {
        const id = e.target.closest('[data-id]')?.dataset.id;
        if (!id) return;
        if (e.target.closest('[data-delete]')) deleteCard(id);
        else if (e.target.closest('[data-next-card]')) openNext(id);
        else if (e.target.closest('[data-toggle]')) toggleCard(id);
    });
    els.cards.addEventListener('keydown', e => {
        const id = e.target.closest('[data-id]')?.dataset.id;
        if (!id || !e.target.dataset.field) return;
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            openNext(id);
        } else if (e.key === 'Escape') toggleCard(id);
    });
    els.pagers.forEach(pager => pager.addEventListener('click', e => {
        const button = e.target.closest('[data-page-step]');
        if (button) changePage(Number(button.dataset.pageStep));
    }));
    const applyFilter = () => {
        Object.assign(view, { page: 0, openId: null });
        previewIndex = 0;
        flipped = false;
        renderReview();
        if (state.mode === 'edit') scrollToListStart();
    };
    els.search.addEventListener('input', () => { view.query = els.search.value; applyFilter(); });
    els.filter.addEventListener('change', () => { view.filter = els.filter.value; applyFilter(); });
    $('ankiUndoBtn').addEventListener('click', () => {
        const item = removed.pop();
        if (!item) return;
        state.cards.splice(item.index, 0, item.card);
        renderReview();
        revealCard(item.card.id);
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
        const checked = await Promise.all(state.sources.map(source => api(`/api/anki/sources/${encodeURIComponent(source.file_id)}`).then(fresh => ({ ...source, ...fresh })).catch(e => (e.code === 'err_file_missing' ? null : source))));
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
        const query = new URLSearchParams(location.search);
        const handoff = query.get('job') ? { job_id: query.get('job') } : query.get('file') ? { file_id: query.get('file') } : null;
        if (handoff) {
            if (handoff.file_id) {
                try { handoff.chapters = JSON.parse(sessionStorage.getItem(CHAPTERS_KEY)); } catch (e) {}
                sessionStorage.removeItem(CHAPTERS_KEY);
            }
            history.replaceState(null, '', location.pathname);
            if (job) api(`/api/cancel/${encodeURIComponent(job.id)}`, { method: 'POST' }).catch(() => {});
            Object.assign(state, { job: null, sources: [], text: '', instructions: '' });
            if (!state.cards.length) state.deck = '';
            show('setup');
            els.drop.classList.add('uploading');
            try {
                addSource(await api('/api/anki/sources', { json: handoff }));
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
