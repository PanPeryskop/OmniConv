document.addEventListener('DOMContentLoaded', () => {
    const SESSION_KEY = 'omniconv_anki_session';
    const CHAPTERS_KEY = 'omniconv_anki_chapters';
    const RATES_KEY = 'omniconv_anki_rates';
    const RATES = { fast: 2.2, thorough: 3, manual: 1.1 };
    const LONG_SIZE = 25;
    const LONG_SHARE = 0.3;
    const START_SECONDS = 5;
    const GRAPHIC_SECONDS = 3;
    const LIVE_CARDS = 4;
    const ACTIONS = ['improve', 'simplify', 'split', 'similar'];
    const LATE_PHASES = ['gaps', 'choosing', 'checking', 'graphics'];
    const KEEPALIVE_MS = 8 * 60 * 1000;
    const POLL_MS = 700;
    const MAX_FAILED_POLLS = 20;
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
        byChapter: $('ankiByChapter'), amount: $('ankiAmount'), countField: $('ankiCountField'), pace: $('ankiPace'), paceField: $('ankiPaceField'),
        estimate: $('ankiEstimate'), reverse: $('ankiReverse'), visuals: $('ankiVisuals'), occlusions: $('ankiOcclusions'), live: $('ankiLive'), coverage: $('ankiCoverage'), decks: $('ankiDecks'), deckList: $('ankiDeckList')
    };

    const instructionFields = document.querySelectorAll('[data-instructions]');

    const blank = () => ({
        sources: [], text: '', instructions: '', type: 'basic', language: 'auto', count: 20,
        amount: 'auto', pace: 'thorough', reverse: false, visuals: false, occlusions: false, coverage: [], resume: null, live: null,
        cards: [], similar: [], cardType: 'basic', notes: [], deck: '', deckId: null, byChapter: true, view: 'setup', mode: 'edit', job: null
    });
    const state = blank();
    const DECK_SAVE_MS = 1500;
    const KEEPALIVE_BYTES = 60000;
    const PAGE_SIZE = 20;
    const view = { query: '', filter: 'all', page: 0, openId: null };
    const invalid = new Set();
    const busy = new Map();
    let changes = [];
    let previewIndex = 0;
    let flipped = false;
    let poll = null;
    let saveTimer = null;
    let deckTimer = null;
    let savedDeck = null;
    let deckFailed = false;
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
            const { json, ...rest } = options;
            const init = json === undefined ? options : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(json), ...rest };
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
        Toast[kind](t(key, vars));
    }

    function save() {
        clearTimeout(saveTimer);
        try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(state)); } catch (e) {}
        clearTimeout(deckTimer);
        if (state.cards.length) deckTimer = setTimeout(saveDeck, DECK_SAVE_MS);
    }

    const newDeckId = () => `deck-${[...crypto.getRandomValues(new Uint32Array(3))].map(number => number.toString(36)).join('')}`;
    const deckUrl = id => `/api/anki/decks/${encodeURIComponent(id)}`;

    function putDeck(id, content, options = {}) {
        const title = content.deck.trim() || content.sources[0]?.filename || '';
        return api(deckUrl(id), { method: 'PUT', json: { title, state: { ...content, deckId: id, live: null } }, ...options });
    }

    async function saveDeck(options) {
        clearTimeout(deckTimer);
        if (!state.cards.length) return;
        state.deckId ||= newDeckId();
        const content = { ...state, job: state.job?.append ? state.job : null };
        const text = JSON.stringify(content);
        if (text === savedDeck) return;
        try {
            await putDeck(state.deckId, content, options);
            savedDeck = text;
            deckFailed = false;
        } catch (e) {
            if (!deckFailed) Toast.error(errorText('err_anki_deck_save'));
            deckFailed = true;
        }
    }

    async function renderDecks() {
        let decks;
        try { ({ decks } = await api('/api/anki/decks')); } catch (e) { return; }
        decks = decks.filter(deck => deck.id !== state.deckId);
        els.decks.classList.toggle('hidden', !decks.length);
        const format = new Intl.DateTimeFormat(i18n.currentLang, { dateStyle: 'medium', timeStyle: 'short' });
        els.deckList.innerHTML = decks.map(deck => `
            <li class="anki-deck-row">
                <button type="button" class="anki-deck-open" data-deck="${escapeHtml(deck.id)}">
                    <span class="anki-source-name">${escapeHtml(deck.title || t('anki_deck_untitled'))}</span>
                    <span class="anki-source-meta">${escapeHtml([deck.cards ? t('anki_deck_cards', { count: deck.cards }) : t('anki_deck_unfinished'), format.format(deck.updated_at * 1000)].join(' · '))}</span>
                </button>
                <button type="button" class="icon-btn danger" data-deck-remove="${escapeHtml(deck.id)}" aria-label="${escapeHtml(t('anki_deck_remove'))}" title="${escapeHtml(t('anki_deck_remove'))}">${DELETE_ICON}</button>
            </li>`).join('');
    }

    async function openDeck(id) {
        hideAlert();
        await saveDeck();
        let deck;
        try { deck = await api(deckUrl(id)); } catch (e) { return showAlert(e.code, e.details); }
        Object.assign(state, blank(), deck.state);
        changes = [];
        previewIndex = 0;
        savedDeck = null;
        invalid.clear();
        resetView();
        renderLanguages();
        await refreshSources();
        if (state.job) return resumeJob(state.job);
        show(state.cards.length ? 'review' : 'setup');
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
        if (source.status === 'needs_speech') return t('anki_meta_needs_speech', { length: OmniSpeech.clock(source.seconds || 0) });
        if (source.status === 'needs_ocr' || source.status === 'empty') return t(`anki_meta_${source.status}`);
        const parts = source.seconds ? [OmniSpeech.clock(source.seconds)] : [];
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
                    <label class="anki-check"><input type="checkbox" data-all><span>${escapeHtml(t(source.topics ? 'anki_topics_all' : 'anki_chapters_all'))}</span></label>
                    ${items}
                </div>
            </details>
        `;
    }

    function topicsHtml(source) {
        return `
            <div class="anki-topics">
                <p class="option-hint">${escapeHtml(t(source.chapters.length ? 'anki_topics_hint_many' : 'anki_topics_hint'))}</p>
                <button type="button" class="btn btn-secondary btn-small" data-topics="${escapeHtml(source.file_id)}" aria-label="${escapeHtml(`${t('anki_topics_find')}: ${source.filename}`)}">${escapeHtml(t('anki_topics_find'))}</button>
            </div>
        `;
    }

    function paintChapters(box) {
        const source = state.sources.find(item => item.file_id === box.dataset.source);
        const total = source.chapters.length;
        const selected = source.selected ? source.selected.length : total;
        box.querySelector('summary').textContent = t(source.topics ? 'anki_topics' : 'anki_chapters', { selected, total });
        box.querySelectorAll('[data-chapter]').forEach(input => { input.checked = isSelected(source, Number(input.dataset.chapter)); });
        const all = box.querySelector('[data-all]');
        all.checked = selected === total;
        all.indeterminate = selected > 0 && selected < total;
    }

    function materialChars() {
        return state.sources.reduce((sum, source) => {
            const chosen = source.chapters.filter((chapter, index) => isSelected(source, index) && chapter.chars);
            return sum + (source.chapters.length ? chosen.reduce((total, chapter) => total + chapter.chars, 0) : source.chars);
        }, state.text.trim().length);
    }

    const LABEL_SECONDS = 4;
    const graphicPages = () => state.sources.reduce((sum, source) => sum + (source.kind === 'image' ? 1 : (source.visual_pages || []).length), 0);

    function learnedRates() {
        try { return { ...RATES, ...JSON.parse(localStorage.getItem(RATES_KEY)) }; } catch (e) { return RATES; }
    }

    function workSize(size) {
        return Math.min(size, LONG_SIZE) + Math.max(0, size - LONG_SIZE) * LONG_SHARE;
    }

    function estimatedSeconds() {
        const size = materialChars() / 1000;
        if (!size) return 0;
        const rate = learnedRates()[state.amount === 'auto' ? state.pace : 'manual'];
        const base = state.amount === 'auto' ? workSize(size) * rate : Math.max(size * 0.3, Number(state.count) * rate);
        return START_SECONDS + base + ((state.visuals ? GRAPHIC_SECONDS : 0) + (state.occlusions ? LABEL_SECONDS : 0)) * graphicPages();
    }

    function learnRate(job, result) {
        if (!job.startedAt || job.append || job.visuals || result.guided || result.finished_early || result.warning || job.amount !== 'auto' || job.size < 2) return;
        const rate = ((Date.now() - job.startedAt) / 1000) / workSize(job.size);
        const rates = learnedRates();
        rates[job.pace] = Math.round((rates[job.pace] + rate) / 2 * 100) / 100;
        try { localStorage.setItem(RATES_KEY, JSON.stringify(rates)); } catch (e) {}
    }

    function renderEstimate() {
        const seconds = estimatedSeconds();
        els.estimate.classList.toggle('hidden', !seconds);
        if (seconds < 55) i18n.set(els.estimate, 'anki_estimate_seconds', { seconds: Math.max(10, Math.round(seconds / 10) * 10) });
        else i18n.set(els.estimate, 'anki_estimate_minutes', { minutes: Math.round(seconds / 60) });
        $('ankiVisualsRow').classList.toggle('hidden', !graphicPages());
        $('ankiOcclusionsRow').classList.toggle('hidden', !graphicPages());
    }

    function pageList(pages) {
        const ranges = [];
        pages.forEach(page => {
            const last = ranges[ranges.length - 1];
            if (last && last[1] === page - 1) last[1] = page;
            else ranges.push([page, page]);
        });
        const text = ranges.slice(0, 8).map(([from, to]) => (from === to ? from : `${from}-${to}`)).join(', ');
        return ranges.length > 8 ? `${text}...` : text;
    }

    function visualNote(source) {
        if (!source.visual_pages?.length) return '';
        return `<p class="anki-source-note">${escapeHtml(t('anki_visual_pages', { pages: pageList(source.visual_pages) }))}</p>`;
    }

    function renderSources() {
        els.sources.innerHTML = state.sources.map(source => `
            <div class="anki-source ${source.status.replace('_', '-')}" role="listitem">
                ${source.kind === 'image' ? IMAGE_ICON : FILE_ICON}
                <div class="anki-source-main">
                    <p class="anki-source-name" title="${escapeHtml(source.filename)}">${escapeHtml(source.filename)}</p>
                    <p class="anki-source-meta">${escapeHtml(sourceMeta(source))}</p>
                </div>
                ${pictured(source) ? `<button type="button" class="btn btn-ghost btn-small" data-cover="${escapeHtml(source.file_id)}">${escapeHtml(t('anki_cover_start'))}</button>` : ''}
                ${source.status === 'needs_speech' ? `<button type="button" class="btn btn-secondary btn-small" data-speech="${escapeHtml(source.file_id)}">${escapeHtml(t('anki_speech_run'))}</button>` : ''}
                <button type="button" class="icon-btn danger" data-remove="${escapeHtml(source.file_id)}" aria-label="${escapeHtml(t('anki_remove_source', { name: source.filename }))}">${REMOVE_ICON}</button>
            </div>
            ${visualNote(source)}
            ${source.chapters.length ? chaptersHtml(source) : ''}
            ${source.can_split ? topicsHtml(source) : ''}
        `).join('');
        els.sources.querySelectorAll('.anki-chapters').forEach(paintChapters);
        renderEstimate();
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
        for (const [group, value] of [[els.type, state.type], [els.amount, state.amount], [els.pace, state.pace]]) {
            group.querySelectorAll('.choice').forEach(choice => {
                const active = choice.dataset.value === value;
                choice.classList.toggle('active', active);
                choice.setAttribute('aria-pressed', active);
            });
        }
        els.countField.classList.toggle('hidden', state.amount === 'auto');
        els.paceField.classList.toggle('hidden', state.amount !== 'auto');
        $('ankiReverseRow').classList.toggle('hidden', state.type !== 'basic');
        els.reverse.checked = state.reverse;
        els.visuals.checked = state.visuals;
        els.occlusions.checked = state.occlusions;
        renderDecks();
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
        if (data.queued) return t('ai_queued');
        if (job.kind === 'ocr' || job.kind === 'speech_model') return job.name || '';
        if (job.kind === 'speech') return ['loading', 'waiting'].includes(data.phase) ? t('anki_progress_loading') : job.name;
        if (job.kind === 'similar') return data.phase === 'loading' ? t('anki_progress_loading') : '';
        if (job.kind === 'topics') return data.phase === 'loading' ? t('anki_progress_loading') : job.name;
        if (!data.cards_ready && !LATE_PHASES.includes(data.phase)) return t(`anki_progress_${data.phase || 'waiting'}`);
        const parts = [data.cards_wanted ? t('anki_progress_cards', { ready: data.cards_ready, wanted: data.cards_wanted }) : t('anki_progress_ready', { ready: data.cards_ready })];
        if (LATE_PHASES.includes(data.phase)) parts.push(t(`anki_progress_${data.phase}`));
        else if (data.parts_total > 1) parts.push(t('anki_progress_parts', { seen: data.parts_seen, total: data.parts_total }));
        return parts.join(' · ');
    }

    function collect(data) {
        if (!state.live) return;
        state.live.parts = data.parts_done || state.live.parts;
        state.live.total = data.parts_total || state.live.total;
        if (!data.cards?.length) return;
        state.live.cards.push(...data.cards);
        renderLive();
        saveSoon();
    }

    function renderLive() {
        const cards = state.live?.cards || [];
        els.live.classList.toggle('hidden', !cards.length);
        els.live.innerHTML = cards.slice(-LIVE_CARDS).reverse().map(card => {
            const [question, answer] = summaryHtml(card);
            return `<li><span class="anki-card-question">${question}</span><span class="anki-card-answer">${answer}</span></li>`;
        }).join('');
        AnkiMath.paint(els.live);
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
        els.finish.classList.toggle('hidden', job.kind !== 'generate' || !data.cards_ready);
        const detail = progressDetail(job, data);
        if (els.progressDetail.textContent !== detail) els.progressDetail.textContent = detail;
    }

    function jobPoller(id) {
        let failures = 0;
        return async (query = '') => {
            for (;;) {
                try {
                    const data = await api(`/api/anki/jobs/${encodeURIComponent(id)}${query}`);
                    failures = 0;
                    return data;
                } catch (e) {
                    failures += 1;
                    if (e.code !== 'err_connection' || failures >= MAX_FAILED_POLLS) throw e;
                }
                await new Promise(resolve => setTimeout(resolve, POLL_MS * Math.min(4, 1 + failures)));
            }
        };
    }

    function trackJob(job) {
        state.job = job;
        state.live = job.kind === 'generate' ? { cards: [], parts: [], total: 0 } : null;
        renderLive();
        hideAlert();
        i18n.set(els.progressTitle, `anki_progress_${job.kind}`);
        renderProgress(job, {});
        els.cancel.disabled = false;
        els.finish.disabled = false;
        show('progress');
        const poller = jobPoller(job.id);
        return new Promise((resolve, reject) => {
            const tick = async () => {
                try {
                    const data = await poller(`?since=${state.live?.cards.length || 0}`);
                    if (data.status === 'processing') {
                        if (data.phase === 'writing') job.startedAt ||= Date.now();
                        collect(data);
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

    async function finishSource(job) {
        const result = await trackJob(job);
        const kept = source => (job.kind === 'topics' ? { selected: null, chaptersOpen: true } : { selected: source.selected });
        if (result.source) state.sources = state.sources.map(source => source.file_id === result.source.file_id ? { ...result.source, ...kept(source) } : source);
    }

    async function findTopics(fileId) {
        const source = state.sources.find(item => item.file_id === fileId);
        try {
            const data = await api(`/api/anki/sources/${encodeURIComponent(fileId)}/topics`, { method: 'POST' });
            await finishSource({ id: data.job_id, kind: 'topics', name: source.filename });
            show('setup');
            els.sources.querySelector(`.anki-chapters[data-source="${CSS.escape(fileId)}"] summary`)?.focus();
        } catch (e) {
            jobFailed(e, 'setup');
        }
    }

    async function transcribe(fileId) {
        const source = state.sources.find(item => item.file_id === fileId);
        try {
            const { ready, size } = await OmniSpeech.status();
            if (!ready) {
                if (!confirm(t('speech_model_ask', { size: `${(size / 1e9).toLocaleString(i18n.currentLang, { maximumFractionDigits: 1 })} GB` }))) return;
                const download = await api('/api/speech/model', { method: 'POST' });
                await trackJob({ id: download.job_id, kind: 'speech_model' });
            }
            const data = await api(`/api/anki/sources/${encodeURIComponent(fileId)}/speech`, { json: { file_ids: state.sources.map(item => item.file_id) } });
            await finishSource({ id: data.job_id, kind: 'speech', name: source.filename });
            show('setup');
            notify('success', 'anki_speech_done');
        } catch (e) {
            jobFailed(e, 'setup');
        }
    }

    async function finishSimilar(job) {
        const { groups } = await trackJob(job);
        state.similar = groups.map(group => group.map(index => job.ids[index]));
        resetView();
        if (similarGroups().length) Object.assign(view, { filter: 'similar' });
        else notify('success', 'anki_similar_none');
        state.mode = 'edit';
        show('review');
    }

    async function findSimilar() {
        try {
            const compared = state.cards.filter(card => card.type !== 'occlusion');
            const cards = compared.map(({ front, back, text }) => ({ front, back, text }));
            const data = await api('/api/anki/similar', { json: { cards } });
            await finishSimilar({ id: data.job_id, kind: 'similar', ids: compared.map(card => card.id) });
        } catch (e) {
            jobFailed(e, 'review');
        }
    }

    async function runOcr() {
        const options = { ocr_engine: els.ocrEngine.value || 'rapid', ...(rapidOptions?.values() || {}) };
        try {
            for (const source of ocrSources()) {
                const data = await api(`/api/anki/sources/${encodeURIComponent(source.file_id)}/ocr`, { json: { options } });
                await finishSource({ id: data.job_id, kind: 'ocr', name: source.filename });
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

    const newId = () => crypto.getRandomValues(new Uint32Array(1))[0].toString(36);

    function partialResult(error) {
        const live = state.live;
        return {
            cards: live.cards, requested: null, scope: [], warning: error.code, guided: false, finished_early: error.code === 'err_cancelled',
            parts_done: live.parts, parts_total: live.total, parts_used: live.parts.length, coverage: null
        };
    }

    async function finishGeneration(job) {
        let result;
        try {
            result = await trackJob(job);
            learnRate(job, result);
        } catch (e) {
            const unwanted = e.code === 'err_cancelled' && (job.append || state.cards.length);
            if (!state.live?.cards.length || unwanted) {
                if (!job.append && job.deckId && job.deckId !== state.deckId && e.code !== 'err_connection') api(deckUrl(job.deckId), { method: 'DELETE' }).catch(() => {});
                throw e;
            }
            result = partialResult(e);
        }
        state.live = null;
        state.deckId = job.deckId || state.deckId;
        const fresh = result.cards.map(card => ({ ...card, id: newId(), fresh: job.append }));
        state.cards = job.append ? state.cards.map(card => ({ ...card, fresh: false })).concat(fresh) : fresh;
        state.cardType = job.cardType;
        state.notes = [];
        if (result.scope.length) state.notes.push({ key: 'anki_note_scope', scope: result.scope });
        state.resume = job.amount === 'auto' && !job.gaps && result.parts_total && result.parts_done.length < result.parts_total
            ? { done: result.parts_done, left: result.parts_total - result.parts_done.length, total: result.parts_total, instructions: state.instructions } : null;
        if (result.coverage && !result.guided) state.coverage = result.coverage;
        else if (!job.append) state.coverage = [];
        if (result.finished_early) state.notes.push(result.requested ? { key: 'anki_note_finished', vars: { got: fresh.length, requested: result.requested } } : { key: 'anki_note_finished_auto' });
        else if (result.warning) state.notes.push({ key: 'anki_note_partial', reason: result.warning });
        else if (job.gaps && !fresh.length) state.notes.push({ key: 'anki_note_no_gaps' });
        else if (result.requested && fresh.length < result.requested) state.notes.push({ key: result.guided ? 'anki_note_fewer_guided' : 'anki_note_fewer', vars: { got: fresh.length, requested: result.requested } });
        if (result.limit && !result.finished_early) state.notes.push({ key: 'anki_note_limit', vars: { limit: result.limit } });
        if (result.graphics_skipped) state.notes.push({ key: 'anki_note_graphics', vars: { count: result.graphics_skipped } });
        if (state.resume) state.notes.push({ key: 'anki_note_resume', vars: { left: state.resume.left, total: state.resume.total }, resume: true });
        if (result.requested && !job.append && !result.guided && !result.finished_early && result.parts_used < result.parts_total) state.notes.push({ key: 'anki_note_sample', vars: { used: result.parts_used, total: result.parts_total } });
        if (!job.append) {
            changes = [];
            previewIndex = 0;
            state.mode = 'edit';
            invalid.clear();
        }
        resetView();
        show('review');
        if (job.append && fresh.length) {
            notify('success', 'anki_more_done', { count: fresh.length });
            revealCard(fresh[0].id);
        }
    }

    async function generate(count, append, extra = {}) {
        const cardType = append ? state.cardType : state.type;
        if (state.sources.some(source => source.selected && !source.selected.length)) return showAlert('err_anki_no_chapters');
        const payload = {
            file_ids: state.sources.map(source => source.file_id), text: state.text, text_name: t('anki_text_name'),
            chapters: Object.fromEntries(state.sources.filter(source => source.selected).map(source => [source.file_id, source.selected])),
            card_type: cardType, language: state.language, count, instructions: state.instructions, mode: state.pace,
            reverse: state.reverse, visuals: state.visuals && !append, occlusions: state.occlusions && !append,
            existing: append ? state.cards.concat(changes.flatMap(change => (change.kind === 'delete' ? change.cards : []))).filter(card => card.type !== 'occlusion').map(({ front, back, text, quote, source }) => ({ front, back, text, quote, source })) : [],
            ...extra
        };
        hideAlert();
        const deckId = append && state.deckId ? state.deckId : newDeckId();
        const draft = { ...state, job: null, ...(append ? {} : { cards: [], coverage: [], notes: [], resume: null, view: 'setup' }) };
        const buttons = [els.generate, $('ankiMore'), ...document.querySelectorAll('[data-more-cards]')];
        buttons.forEach(button => { button.disabled = true; });
        try {
            await saveDeck();
            await putDeck(deckId, draft);
            const data = await api('/api/anki/generate', { json: { ...payload, deck_id: deckId } });
            const job = {
                id: data.job_id, kind: 'generate', append, cardType, gaps: payload.only_gaps === true, amount: count === 'auto' ? 'auto' : 'manual',
                pace: state.pace, visuals: payload.visuals || payload.occlusions, size: materialChars() / 1000, deckId
            };
            if (append) state.deckId = deckId;
            else putDeck(deckId, { ...draft, job }).catch(() => {});
            OmniJobs.refresh();
            await finishGeneration(job);
        } catch (e) {
            jobFailed(e, append ? 'review' : 'setup');
        } finally {
            buttons.forEach(button => { button.disabled = false; });
            OmniJobs.refresh();
        }
    }

    const placeText = ({ page, time }) => (page ? t('anki_page_short', { page }) : Number.isInteger(time) ? OmniSpeech.clock(time) : '');

    function sourceText(card) {
        if (!card.source?.file) return t('anki_source_own');
        const place = placeText(card.source) ? `${card.source.file}, ${placeText(card.source)}` : card.source.file;
        return t('anki_source', { source: card.source.chapter ? `${place} · ${card.source.chapter}` : place });
    }

    function fieldsOf(card) {
        if (card.type === 'occlusion') return [['front', 'anki_cover_name'], ['back', 'anki_cover_extra']];
        return card.type === 'cloze' ? [['text', 'anki_cloze_text']] : [['front', 'anki_front'], ['back', 'anki_back_side']];
    }

    const fold = text => String(text || '').toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ł/g, 'l');
    const isOwn = card => !card.source?.file;
    const chaptersOf = () => [...new Set(state.cards.map(card => card.source?.chapter).filter(Boolean))];

    function similarGroups() {
        const cards = new Map(state.cards.map(card => [card.id, card]));
        return state.similar.map(ids => ids.map(id => cards.get(id)).filter(Boolean)).filter(group => group.length > 1);
    }

    function filterCards(filter) {
        if (filter === 'new') return state.cards.filter(card => card.fresh);
        if (filter === 'key') return state.cards.filter(card => card.weight === 3);
        if (filter === 'check') return state.cards.filter(card => card.visual || card.weak);
        if (filter === 'own') return state.cards.filter(isOwn);
        if (filter === 'similar') return similarGroups().flat();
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
        for (const kind of ['new', 'similar', 'key', 'check', 'own']) {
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
        if (card.type === 'occlusion') return [escapeHtml(card.front || t('anki_cover_title')), escapeHtml(card.boxes.map(item => item.text).filter(Boolean).join(', '))];
        if (card.type !== 'cloze') return [escapeHtml(card.front), escapeHtml(card.back)];
        return [escapeHtml(card.text).replace(CLOZE, '<mark>$2</mark>'), ''];
    }

    const sourceOf = id => state.sources.find(source => source.file_id === id);
    const pictured = source => source && ['pdf', 'image'].includes(source.kind);

    function pictureSource(card) {
        const own = sourceOf(card.source?.file_id);
        return pictured(own) ? own : isOwn(card) ? state.sources.find(pictured) : null;
    }

    function quoteHtml(card) {
        const source = escapeHtml(sourceText(card));
        const open = sourceOf(card.source?.file_id) ? `<button type="button" class="anki-link" data-place>${escapeHtml(t('anki_show_place'))}</button>` : '';
        return `<div class="anki-card-source"><p>${source} ${open}</p>${card.quote ? `<blockquote ${open ? 'data-place' : ''}>${escapeHtml(card.quote)}</blockquote>` : ''}${card.visual ? `<p class="anki-warning">${escapeHtml(t('anki_visual_warning'))}</p>` : ''}</div>`;
    }

    const coveredHtml = (card, name) => `<span class="anki-covered"><img src="${escapeHtml(AnkiPages.cropUrl(card.image, 900))}" alt="${escapeHtml(t('anki_image_alt'))}">${AnkiPages.coversHtml(card.boxes, name)}</span>`;

    function imageHtml(card) {
        if (!card.image) return '';
        if (card.type === 'occlusion') {
            return `<figure class="anki-figure">${coveredHtml(card)}<figcaption><button type="button" class="btn btn-ghost btn-small" data-cover-edit>${escapeHtml(t('anki_cover_edit'))}</button></figcaption></figure>`;
        }
        const sides = ['front', 'back'].map(side => `<button type="button" data-side="${side}" aria-pressed="${card.image.side === side}">${escapeHtml(t(`anki_image_${side}`))}</button>`).join('');
        return `
            <figure class="anki-figure">
                <img src="${escapeHtml(AnkiPages.cropUrl(card.image))}" alt="${escapeHtml(t('anki_image_alt'))}">
                <figcaption>
                    ${card.type === 'basic' ? `<span class="segmented" role="group" aria-label="${escapeHtml(t('anki_image_side'))}">${sides}</span>` : ''}
                    <button type="button" class="btn btn-ghost btn-small" data-image-remove>${escapeHtml(t('anki_image_remove'))}</button>
                </figcaption>
            </figure>
        `;
    }

    function actionsHtml(card) {
        if (card.type === 'occlusion') return '';
        const working = busy.get(card.id);
        const actions = card.quote ? ACTIONS : ACTIONS.filter(action => action !== 'similar');
        const buttons = actions.map(action => `<button type="button" class="btn btn-ghost btn-small" data-action="${action}" ${working ? 'disabled' : ''}>${escapeHtml(t(`anki_action_${action}`))}</button>`).join('');
        const picture = pictureSource(card) ? `<button type="button" class="btn btn-ghost btn-small" data-image-add ${working ? 'disabled' : ''}>${escapeHtml(t(card.image ? 'anki_image_change' : 'anki_image_add'))}</button>` : '';
        return `<div class="anki-actions">${buttons}${picture}</div>${working ? `<p class="option-hint" role="status">${escapeHtml(t('anki_action_working'))}</p>` : ''}`;
    }

    function editorHtml(card) {
        return `
            <div class="anki-card-fields" id="ankiFields-${card.id}">
                ${fieldsOf(card).map(([name, key]) => `
                    <label class="field">
                        <span class="field-label">${escapeHtml(t(key))}</span>
                        <textarea class="text-input" rows="1" data-field="${name}">${escapeHtml(card[name])}</textarea>
                    </label>
                `).join('')}
                <p class="anki-card-error" role="alert">${escapeHtml(t(`anki_invalid_${card.type}`))}</p>
                ${imageHtml(card)}
                ${actionsHtml(card)}
                <div class="anki-card-footer">
                    ${quoteHtml(card)}
                    <button type="button" class="btn btn-ghost btn-small" data-next-card title="${escapeHtml(t('anki_next_card_hint'))}">${escapeHtml(t('anki_next_card'))}</button>
                </div>
            </div>
        `;
    }

    function badgesHtml(card) {
        const covers = card.type === 'occlusion' ? `<span class="anki-badge">${escapeHtml(t('anki_cover_badge', { count: card.boxes.length }))}</span>` : '';
        const badges = [card.visual && card.type !== 'occlusion' && 'anki_badge_visual', card.reversed && 'anki_badge_reversed'].filter(Boolean);
        return covers + badges.map(key => `<span class="anki-badge">${escapeHtml(t(key))}</span>`).join('');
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
                        ${badgesHtml(card)}
                        ${card.source && placeText(card.source) ? `<span class="anki-card-page">${escapeHtml(placeText(card.source))}</span>` : ''}
                        <svg class="anki-card-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>
                    </button>
                    <button type="button" class="icon-btn danger" data-delete aria-label="${escapeHtml(`${t('anki_delete_card')} ${number}`)}" title="${escapeHtml(t('anki_delete_card'))}">${DELETE_ICON}</button>
                </div>
                ${open ? editorHtml(card) : ''}
            </article>
        `;
    }

    function withGroup(card, index, shown) {
        if (view.filter !== 'similar') return renderCard(card);
        const groupOf = item => similarGroups().findIndex(group => group.includes(item));
        if (index && groupOf(shown[index - 1]) === groupOf(card)) return renderCard(card);
        return `<div class="anki-group"><span>${escapeHtml(t('anki_similar_group'))}</span><button type="button" class="btn btn-ghost btn-small" data-keep="${card.id}">${escapeHtml(t('anki_similar_keep'))}</button></div>${renderCard(card)}`;
    }

    function renderList() {
        const cards = visibleCards();
        view.page = Math.max(0, Math.min(Math.ceil(cards.length / PAGE_SIZE) - 1, view.page));
        const shown = cards.slice(view.page * PAGE_SIZE, (view.page + 1) * PAGE_SIZE);
        const empty = t(state.cards.length ? 'anki_no_match' : 'anki_no_cards');
        els.cards.innerHTML = shown.length ? shown.map(withGroup).join('') : `<div class="anki-note"><span>${escapeHtml(empty)}</span></div>`;
        els.cards.querySelectorAll('textarea').forEach(fit);
        renderPagers(cards.length);
        AnkiMath.paint(els.cards);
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

    function coverageGroup(group, index) {
        const share = Math.round(group.covered / group.total * 100);
        const gaps = group.gaps.map((gap, number) => {
            const place = placeText(gap) ? `<small>${escapeHtml(placeText(gap))}</small>` : '';
            const text = `${place}<span>${escapeHtml(gap.text)}</span>`;
            return `<li>${sourceOf(gap.file_id) ? `<button type="button" data-gap="${index}:${number}">${text}</button>` : text}</li>`;
        }).join('');
        const title = group.chapter || (state.coverage.length > 1 ? group.file : t('anki_coverage_all'));
        const head = `<span class="anki-coverage-name">${escapeHtml(title)}</span><span>${group.covered} / ${group.total}</span><span class="progress-track"><span class="progress-bar" style="width:${share}%"></span></span>`;
        return gaps ? `<details class="anki-coverage-group"><summary>${head}</summary><ul>${gaps}</ul></details>` : `<div class="anki-coverage-group"><div class="anki-coverage-full">${head}</div></div>`;
    }

    function renderCoverage() {
        const total = state.coverage.reduce((sum, group) => sum + group.total, 0);
        els.coverage.classList.toggle('hidden', !total);
        if (!total) return;
        const covered = state.coverage.reduce((sum, group) => sum + group.covered, 0);
        i18n.set($('ankiCoverageTitle'), 'anki_coverage', { covered, total });
        $('ankiCoverageList').innerHTML = state.coverage.map(coverageGroup).join('');
        $('ankiFillGaps').classList.toggle('hidden', covered === total || Boolean(state.resume));
    }

    function renderReview() {
        i18n.set(els.cardCount, 'anki_cards', { count: state.cards.length });
        els.deck.value = state.deck;
        els.byChapter.checked = state.byChapter;
        $('ankiByChapterRow').classList.toggle('hidden', chaptersOf().length < 2);
        els.undo.classList.toggle('hidden', !changes.length);
        if (changes.length) i18n.set(els.undo.querySelector('span'), changes[changes.length - 1].kind === 'delete' ? 'anki_deleted' : 'anki_changed');
        els.notes.innerHTML = state.notes.map(note => `<div class="anki-note"><span>${escapeHtml(noteText(note))}</span>${note.resume && state.resume ? `<button type="button" class="btn btn-secondary btn-small" data-resume data-more-cards>${escapeHtml(t('anki_resume'))}</button>` : ''}</div>`).join('');
        renderCoverage();
        els.mode.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', button.dataset.mode === state.mode));
        renderToolbar();
        $('ankiCover').classList.toggle('hidden', !state.sources.some(pictured));
        const previewing = state.mode === 'preview' && visibleCards().length > 0;
        els.cards.classList.toggle('hidden', previewing);
        els.preview.classList.toggle('hidden', !previewing);
        renderList();
        if (previewing) renderPreview();
    }

    function previewCards() {
        return visibleCards().flatMap(card => {
            if (card.type === 'occlusion') return card.boxes.map((_, number) => ({ card, number }));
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
        if (card.type === 'occlusion') {
            const name = index => (index === number ? (flipped ? 'is-answer' : 'is-asked') : card.hide_all ? 'is-covered' : 'is-free');
            els.flipFront.insertAdjacentHTML('beforeend', coveredHtml(card, name));
            els.flipBack.textContent = [card.boxes[number].text, card.back].filter(Boolean).join('\n');
        } else if (card.image) {
            const side = !cloze && card.image.side === 'front' ? els.flipFront : els.flipBack;
            side.insertAdjacentHTML('beforeend', `<img src="${escapeHtml(AnkiPages.cropUrl(card.image, 900))}" alt="${escapeHtml(t('anki_image_alt'))}">`);
        }
        els.flipBack.classList.toggle('hidden', !flipped || (cloze && !card.image));
        els.flipSource.textContent = sourceText(card);
        els.flipSource.classList.toggle('hidden', !flipped);
        els.position.textContent = `${previewIndex + 1} / ${items.length}`;
        $('ankiPrev').disabled = previewIndex === 0;
        $('ankiNext').disabled = previewIndex === items.length - 1;
        AnkiMath.paint(els.flip);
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
        changes.push({ kind: 'delete', index, added: [], cards: state.cards.splice(index, 1) });
        if (view.openId === id) view.openId = null;
        flipped = false;
        renderReview();
        if (state.mode === 'edit') rowOf(neighbour)?.querySelector('[data-toggle]').focus({ preventScroll: true });
        save();
    }

    async function waitForCards(id) {
        const poller = jobPoller(id);
        for (;;) {
            const data = await poller();
            if (data.status === 'completed') return data.result.cards;
            if (data.status !== 'processing') throw new ApiError(data.error?.code, data.error?.details);
            await new Promise(resolve => setTimeout(resolve, POLL_MS));
        }
    }

    function revised(card, made) {
        const kept = { id: card.id, uid: card.uid, image: card.image, visual: card.visual, weight: card.weight ?? made.weight };
        return { ...made, ...kept, ...(card.quote ? {} : { source: card.source, quote: card.quote }) };
    }

    async function revise(id, action) {
        const card = state.cards.find(item => item.id === id);
        if (!card || busy.has(id)) return;
        busy.set(id, action);
        hideAlert();
        renderList();
        try {
            const { type, front, back, text, source, quote } = card;
            const started = await api('/api/anki/card', { json: { action, language: state.language, card: { type, front, back, text, source, quote } } });
            const made = (await waitForCards(started.job_id)).map(item => ({ ...item, id: newId() }));
            const index = state.cards.indexOf(card);
            if (index < 0) return;
            const similar = action === 'similar';
            if (!similar) made[0] = revised(card, made[0]);
            changes.push({ kind: 'change', index: similar ? index + 1 : index, added: made.map(item => item.id), cards: similar ? [] : [card] });
            state.cards.splice(similar ? index + 1 : index, similar ? 0 : 1, ...made);
            if (similar && view.openId === id) view.openId = made[0].id;
            invalid.delete(id);
            notify('success', 'anki_action_done');
        } catch (e) {
            Toast.error(errorText(e.code, e.details));
        } finally {
            busy.delete(id);
            if (state.view === 'review' && !state.job) renderReview();
            save();
        }
    }

    function undoChange() {
        const change = changes.pop();
        if (!change) return;
        state.cards = state.cards.filter(card => !change.added.includes(card.id));
        state.cards.splice(change.index, 0, ...change.cards);
        renderReview();
        if (change.cards.length) revealCard(change.cards[0].id);
        save();
    }

    async function addImage(id) {
        const card = state.cards.find(item => item.id === id);
        const source = pictureSource(card);
        const picked = await AnkiPages.pickImage(source.file_id, card.image?.page || card.source?.page);
        if (!picked) return;
        card.image = { ...picked, side: card.image?.side || 'back' };
        renderList();
        save();
    }

    async function editCover(id) {
        const card = state.cards.find(item => item.id === id);
        const made = await AnkiPages.coverLabels(card.image, card);
        if (!made) return;
        Object.assign(card, { boxes: made.boxes, hide_all: made.hide_all });
        renderList();
        save();
    }

    async function coverPicture(source) {
        const picked = await AnkiPages.pickImage(source.file_id, source.visual_pages?.[0]);
        const made = picked && await AnkiPages.coverLabels(picked);
        if (!made) return;
        const id = newId();
        state.cards.push({
            id, uid: `own-${id}`, type: 'occlusion', front: made.title, back: '', boxes: made.boxes, hide_all: made.hide_all,
            image: { ...picked, side: 'front' }, source: { file: source.filename, file_id: source.file_id, page: source.kind === 'pdf' ? picked.page : null, unit: picked.page }
        });
        state.mode = 'edit';
        show('review');
        focusCard(id);
        save();
    }

    async function exportCards(format) {
        hideAlert();
        await saveDeck();
        const buttons = [$('ankiExport'), $('ankiExportCsv')];
        buttons.forEach(button => { button.disabled = true; });
        try {
            const data = await api('/api/anki/export', {
                json: {
                    format, deck_id: state.deckId, deck_name: state.deck, ui_language: i18n.currentLang, by_chapter: state.byChapter,
                    cards: state.cards.map(({ type, front, back, text, source, uid, weight, visual, boxes, hide_all, image }) => ({ type, front, back, text, source, uid, weight, visual, boxes, hide_all, image: format === 'apkg' ? image : null }))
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
                Toast.error(errorText(e.code, e.details));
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
    els.sources.addEventListener('click', e => {
        const recording = e.target.closest('[data-speech]');
        if (recording) return transcribe(recording.dataset.speech);
        const picture = e.target.closest('[data-cover]');
        if (picture) return coverPicture(sourceOf(picture.dataset.cover));
        const button = e.target.closest('[data-topics]');
        if (button) findTopics(button.dataset.topics);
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
        renderEstimate();
        save();
    });
    els.sources.addEventListener('toggle', e => {
        const source = state.sources.find(item => item.file_id === e.target.dataset.source);
        if (source) source.chaptersOpen = e.target.open;
    }, true);
    els.byChapter.addEventListener('change', () => { state.byChapter = els.byChapter.checked; save(); });
    $('ankiAlertClose').addEventListener('click', hideAlert);
    els.ocrEngine.addEventListener('change', () => rapidOptions?.setVisible(els.ocrEngine.value === 'rapid'));
    $('ankiOcrRun').addEventListener('click', runOcr);
    els.ocrSkip.addEventListener('click', () => {
        ocrSources().forEach(source => { source.skipOcr = true; });
        renderSources();
        save();
    });
    instructionFields.forEach(field => field.addEventListener('input', () => { state.instructions = field.value; saveSoon(); }));
    els.text.addEventListener('input', () => { state.text = els.text.value; renderEstimate(); saveSoon(); });
    for (const [group, name] of [[els.type, 'type'], [els.amount, 'amount'], [els.pace, 'pace']]) {
        group.addEventListener('click', e => {
            const choice = e.target.closest('.choice');
            if (!choice) return;
            state[name] = choice.dataset.value;
            renderSetup();
            if (choice.dataset.value === 'manual') els.count.focus();
            save();
        });
    }
    els.reverse.addEventListener('change', () => { state.reverse = els.reverse.checked; save(); });
    els.occlusions.addEventListener('change', () => { state.occlusions = els.occlusions.checked; renderEstimate(); save(); });
    els.visuals.addEventListener('change', () => { state.visuals = els.visuals.checked; renderEstimate(); save(); });
    els.language.addEventListener('change', () => { state.language = els.language.value; save(); });
    els.count.addEventListener('input', () => { state.count = els.count.value; renderEstimate(); saveSoon(); });
    els.generate.addEventListener('click', () => {
        const count = state.amount === 'auto' ? 'auto' : readCount(els.count);
        if (!count) return;
        generate(count, false);
    });
    els.deckList.addEventListener('click', async e => {
        const open = e.target.closest('[data-deck]');
        const remove = e.target.closest('[data-deck-remove]');
        if (open) return openDeck(open.dataset.deck);
        if (!remove || !confirm(t('anki_deck_remove_confirm'))) return;
        await api(deckUrl(remove.dataset.deckRemove), { method: 'DELETE' }).catch(error => showAlert(error.code, error.details));
        renderDecks();
        OmniJobs.refresh();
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
        const keep = e.target.closest('[data-keep]')?.dataset.keep;
        if (keep) {
            state.similar = state.similar.filter(ids => !ids.map(String).includes(keep));
            renderReview();
            return save();
        }
        const id = e.target.closest('[data-id]')?.dataset.id;
        if (!id) return;
        if (e.target.closest('[data-delete]')) deleteCard(id);
        else if (e.target.closest('[data-next-card]')) openNext(id);
        else if (e.target.closest('[data-action]')) revise(id, e.target.closest('[data-action]').dataset.action);
        else if (e.target.closest('[data-cover-edit]')) editCover(id);
        else if (e.target.closest('[data-image-add]')) addImage(id);
        else if (e.target.closest('[data-image-remove]')) changeImage(id, null);
        else if (e.target.closest('[data-side]')) changeImage(id, e.target.closest('[data-side]').dataset.side);
        else if (e.target.closest('[data-place]')) showPlace(id);
        else if (e.target.closest('[data-toggle]')) toggleCard(id);
    });
    function changeImage(id, side) {
        const card = state.cards.find(item => item.id === id);
        card.image = side ? { ...card.image, side } : null;
        renderList();
        save();
    }

    function showPlace(id) {
        const card = state.cards.find(item => item.id === id);
        AnkiPages.showSource(card.source, card.quote);
    }

    els.notes.addEventListener('click', e => {
        if (e.target.closest('[data-resume]')) generate('auto', true, { done: state.resume.done, instructions: state.resume.instructions });
    });
    els.coverage.addEventListener('click', e => {
        const place = e.target.closest('[data-gap]');
        if (!place) return;
        const [group, number] = place.dataset.gap.split(':').map(Number);
        const gap = state.coverage[group].gaps[number];
        AnkiPages.showSource(gap, gap.text);
    });
    $('ankiFindSimilar').addEventListener('click', findSimilar);
    $('ankiFillGaps').addEventListener('click', () => generate('auto', true, { only_gaps: true, instructions: '' }));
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
    $('ankiUndoBtn').addEventListener('click', undoChange);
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
    $('ankiCover').addEventListener('click', () => coverPicture(state.sources.find(pictured)));
    $('ankiAdd').addEventListener('click', () => {
        const id = newId();
        const fields = state.cardType === 'cloze' ? { text: '' } : { front: '', back: '' };
        state.cards.push({ id, uid: `own-${id}`, type: state.cardType, ...fields, source: { file: '', page: null } });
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
        renderDecks();
        if (rapidOptions) loadEngines();
        if (alertShown) els.alertText.textContent = errorText(alertShown.code, alertShown.details);
        if (state.view === 'review' && !state.job) renderReview();
    });

    function keepAlive() {
        state.sources.forEach(source => fetch(`/api/files/${encodeURIComponent(source.file_id)}/touch`, { method: 'POST' }).catch(() => {}));
    }
    setInterval(keepAlive, KEEPALIVE_MS);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') return keepAlive();
        save();
        saveDeck({ keepalive: JSON.stringify(state).length < KEEPALIVE_BYTES });
    });

    async function refreshSources() {
        const checked = await Promise.all(state.sources.map(source => api(`/api/anki/sources/${encodeURIComponent(source.file_id)}`).then(fresh => ({ ...source, ...fresh })).catch(e => (e.code === 'err_file_missing' ? null : source))));
        const expired = checked.some(source => !source);
        state.sources = checked.filter(Boolean);
        if (expired) showAlert('err_file_missing');
    }

    async function resumeJob(job) {
        try {
            if (job.kind === 'speech_model') {
                await trackJob(job);
                show('setup');
            } else if (['ocr', 'topics', 'speech'].includes(job.kind)) {
                await finishSource(job);
                show('setup');
            } else if (job.kind === 'similar') await finishSimilar(job);
            else await finishGeneration(job);
        } catch (e) {
            jobFailed(e, job.append || job.kind === 'similar' ? 'review' : 'setup');
        }
    }

    async function start() {
        try { Object.assign(state, JSON.parse(sessionStorage.getItem(SESSION_KEY)) || {}); } catch (e) {}
        renderLanguages();
        const job = state.job;
        const query = new URLSearchParams(location.search);
        if (query.get('deck')) {
            history.replaceState(null, '', location.pathname);
            return openDeck(query.get('deck'));
        }
        const handoffs = query.get('job') ? [{ job_id: query.get('job') }] : (query.get('file') || '').split(',').filter(Boolean).map(id => ({ file_id: id }));
        if (handoffs.length) {
            if (handoffs.length === 1 && handoffs[0].file_id) {
                try { handoffs[0].chapters = JSON.parse(sessionStorage.getItem(CHAPTERS_KEY)); } catch (e) {}
                sessionStorage.removeItem(CHAPTERS_KEY);
            }
            history.replaceState(null, '', location.pathname);
            if (job) api(`/api/cancel/${encodeURIComponent(job.id)}`, { method: 'POST' }).catch(() => {});
            await saveDeck();
            Object.assign(state, blank());
            show('setup');
            els.drop.classList.add('uploading');
            for (const json of handoffs) {
                try { addSource(await api('/api/anki/sources', { json })); } catch (e) { showAlert(e.code, e.details); }
            }
            els.drop.classList.remove('uploading');
            return;
        }
        await refreshSources();
        if (job) return resumeJob(job);
        show(state.view === 'review' && state.cards.length ? 'review' : 'setup');
    }

    start();
});
