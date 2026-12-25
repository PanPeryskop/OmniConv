const AnkiSources = host => {
    const {
        $, FILE_ICON, GRAPHIC_SECONDS, IMAGE_ICON, LONG_SHARE, LONG_SIZE, RATES, RATES_KEY,
        REMOVE_ICON, START_SECONDS, api, app, els, renderDecks, state
    } = host;

    const TEXT_ROWS = 5;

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
        $('ankiOptions').classList.toggle('hidden', !state.sources.length && !state.text.trim() && !state.cards.length);
        const seconds = estimatedSeconds();
        els.estimate.classList.toggle('hidden', !seconds);
        if (seconds < 55) i18n.set(els.estimate, 'anki_estimate_seconds', { seconds: Math.max(10, Math.round(seconds / 10) * 10) });
        else i18n.set(els.estimate, 'anki_estimate_minutes', { minutes: Math.round(seconds / 60) });
        $('ankiVisualsRow').classList.toggle('hidden', !graphicPages());
        $('ankiOcclusionsRow').classList.toggle('hidden', !graphicPages());
        els.text.rows = state.sources.length && !state.text ? 1 : TEXT_ROWS;
        renderChosen();
    }

    function renderChosen() {
        const picked = group => group.querySelector('.choice.active .choice-title').textContent;
        $('ankiChosen').textContent = [
            picked(els.type), els.language.selectedOptions[0]?.textContent, state.amount === 'auto' ? picked(els.amount) : t('anki_deck_cards', { count: Number(state.count) }),
            state.instructions.trim() && t('anki_chosen_instructions'), graphicPages() && !state.visuals && !state.occlusions && t('anki_chosen_pictures')
        ].filter(Boolean).join(' · ');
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
                ${host.pictured(source) ? `<button type="button" class="btn btn-ghost btn-small" data-cover="${escapeHtml(source.file_id)}">${escapeHtml(t('anki_cover_start'))}</button>` : ''}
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
        renderChosen();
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
        if (!host.rapidOptions) host.rapidOptions = OcrRapidOptions.init(els.ocr.querySelector('[data-ocr-rapid]'));
        let engines;
        try { engines = await api('/api/ocr/engines'); } catch (e) { engines = { rapid: { available: true } }; }
        const previous = els.ocrEngine.value || 'rapid';
        els.ocrEngine.innerHTML = ['rapid', 'qwen'].map(id => {
            const available = engines[id]?.available;
            return `<option value="${id}" ${available ? '' : 'disabled'}>${escapeHtml(t(`ocr_engine_${id}`) + (available ? '' : ` (${t('ocr_unavailable')})`))}</option>`;
        }).join('');
        els.ocrEngine.value = engines[previous]?.available ? previous : 'rapid';
        host.rapidOptions.setVisible(els.ocrEngine.value === 'rapid');
    }

    return { learnRate, loadEngines, materialChars, ocrSources, paintChapters, renderChosen, renderEstimate, renderLanguages, renderSetup, renderSources };
};
