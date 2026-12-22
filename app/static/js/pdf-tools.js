document.addEventListener('DOMContentLoaded', () => {
    const ICONS = {
        edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
        compress: '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
        organize: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="9" rx="1"/><path d="M6.5 16v5M17.5 16v5M4 18.5l2.5 2.5L9 18.5M15 18.5l2.5 2.5 2.5-2.5"/>',
        split: '<path d="M6 3v18M18 3v18"/><path d="M10 12h4M12 9l-2 3 2 3M12 9l2 3-2 3"/>',
        merge: '<path d="M8 3v5a4 4 0 004 4 4 4 0 014 4v5"/><path d="M16 3v5a4 4 0 01-4 4"/><path d="M13 18l3 3 3-3"/>',
        convert: '<path d="M4 7h13l-3-3M20 17H7l3 3"/>',
        ocr: '<path d="M4 7V5a1 1 0 011-1h2M17 4h2a1 1 0 011 1v2M20 17v2a1 1 0 01-1 1h-2M7 20H5a1 1 0 01-1-1v-2"/><path d="M8 9h8M8 12h8M8 15h5"/>',
        protect: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 018 0v4"/>',
        unlock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 017.5-2"/>',
        watermark: '<path d="M12 3s6 6.5 6 11a6 6 0 01-12 0c0-4.5 6-11 6-11z"/>',
        page_numbers: '<path d="M4 6h16M4 12h10M4 18h6"/><path d="M17 15h2v6M17 21h4"/>',
        metadata: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 01-2.8 0L3 13V3h10l7.6 7.6a2 2 0 010 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
        flashcards: '<rect x="3" y="7" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 012 2v12"/>',
        extract_images: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>'
    };
    const GROUPS = [
        { key: 'pdf_group_edit', tools: ['watermark', 'page_numbers', 'protect', 'unlock', 'metadata'] },
        { key: 'pdf_group_save', tools: ['ocr', 'extract_images', 'flashcards'] }
    ];
    const COMMON_TOOLS = ['edit', 'organize', 'split', 'merge', 'compress', 'convert'];
    const STRIP_PAGES = 200;
    const NOTE_ICONS = {
        warn: '<path d="M12 3l9.5 16.5H2.5z"/><path d="M12 10v4M12 17h.01"/>',
        info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'
    };
    const ERROR_KEYS = {
        UnsupportedFormatError: 'pdf_err_not_pdf',
        UnsupportedError: 'pdf_err_not_pdf',
        NotFoundError: 'err_file_missing',
        FileTooLargeError: 'err_too_large',
        NoFileError: 'err_no_file',
        UploadError: 'err_upload_failed'
    };
    const SESSION_KEY = 'omniconv_pdf_session';
    const KEEPALIVE_MS = 8 * 60 * 1000;
    const CARD_FORMATS = /\.(pdf|docx|txt)$/i;

    const state = {
        lastResult: null,
        versions: [],
        current: -1,
        merge: [],
        tool: null,
        jobId: null,
        run: null,
        pages: [],
        sources: [],
        organizeHistory: [],
        pageKey: 0,
        engines: null,
        watermarkImage: null,
        viewerIndex: 0,
        expired: false
    };

    const $ = id => document.getElementById(id);
    const els = {
        drop: $('pdfDrop'), input: $('pdfInput'), uploadFill: $('pdfUploadFill'), uploadPercent: $('pdfUploadPercent'),
        restoring: $('pdfRestoring'), workspace: $('pdfWorkspace'), expired: $('pdfExpired'),
        thumb: $('pdfFileThumb'), icon: $('pdfFileIcon'), name: $('pdfFileName'), meta: $('pdfFileMeta'),
        downloadCurrent: $('pdfDownloadCurrent'), change: $('pdfChange'),
        versionBar: $('versionBar'), versionChips: $('versionChips'), versionUndo: $('versionUndo'),
        notes: $('pdfNotes'), strip: $('previewStrip'), groups: $('toolGroups'),
        panel: $('toolPanel'), back: $('toolBack'), title: $('toolTitle'), run: $('toolRun'),
        organizeGrid: $('organizeGrid'), organizeSummary: $('organizeSummary'), organizeUndo: $('organizeUndo'),
        mergeList: $('mergeList'), mergeAdd: $('mergeAdd'), mergeInput: $('mergeInput'),
        progress: $('pdfProgress'), progressTitle: $('pdfProgressTitle'), progressPercent: $('pdfProgressPercent'), progressFill: $('pdfProgressFill'), cancel: $('pdfCancel'),
        result: $('pdfResult'), resultName: $('pdfResultName'), resultSize: $('pdfResultSize'), resultSaving: $('pdfResultSaving'),
        resultNote: $('pdfResultNote'), resultThumbs: $('pdfResultThumbs'), resultDownload: $('pdfResultDownload'), resultBack: $('pdfResultBack'),
        resultCards: $('pdfResultCards'), cardsCurrent: $('pdfCardsCurrent'), resultAsk: $('pdfResultAsk'), askCurrent: $('pdfAskCurrent'),
        error: $('pdfError'), errorText: $('pdfErrorText'), errorBack: $('pdfErrorBack'),
        viewer: $('viewer'), viewerImg: $('viewerImg'), viewerCounter: $('viewerCounter')
    };

    const file = () => state.versions[state.current] || null;

    class ToolError extends Error {
        constructor(key, message, field, vars) {
            super(message || t(key, vars));
            this.key = key;
            this.field = field;
            this.vars = vars;
        }
    }

    function apiError(error, code, fallbackKey) {
        const key = code || error?.code || ERROR_KEYS[error?.type];
        if (key && (key in translations.en || `${key}_other` in translations.en)) return new ToolError(key);
        if (error?.message) return new ToolError(null, error.message);
        return new ToolError(fallbackKey);
    }

    const formatSize = SizeSlider.formatSize;

    function pageUrl(fileId, index, width) {
        return `/api/pdf/page/${encodeURIComponent(fileId)}/${index}?w=${width}`;
    }

    function postJson(url, body) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
            .then(async res => ({ status: res.status, body: await res.json().catch(() => ({})) }), () => { throw new ToolError('err_connection'); });
    }

    function parseRanges(spec, count) {
        const result = [];
        const parts = String(spec || '').split(/[,;]/).map(p => p.trim()).filter(Boolean);
        if (!parts.length) return null;
        for (const part of parts) {
            let match = /^(\d*)\s*-\s*(\d*)$/.exec(part);
            let start, end;
            if (match) {
                start = match[1] ? Number(match[1]) : 1;
                end = match[2] ? Number(match[2]) : count;
            } else if (/^\d+$/.test(part)) {
                start = end = Number(part);
            } else {
                return null;
            }
            if (start < 1 || end > count || start > end) return null;
            for (let i = start; i <= end; i++) result.push(i - 1);
        }
        return result;
    }

    function toRanges(indices) {
        const sorted = [...new Set(indices)].sort((a, b) => a - b);
        const parts = [];
        for (let i = 0; i < sorted.length; i++) {
            let j = i;
            while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
            parts.push(i === j ? `${sorted[i] + 1}` : `${sorted[i] + 1}-${sorted[j] + 1}`);
            i = j;
        }
        return parts.join(', ');
    }

    function show(...panels) {
        [els.groups, els.panel, els.progress, els.result, els.error].forEach(p => p.classList.add('hidden'));
        panels.forEach(p => p.classList.remove('hidden'));
        els.notes.classList.toggle('hidden', panels.includes(els.progress));
    }

    function clearFieldErrors(scope) {
        (scope || els.panel).querySelectorAll('.field.is-invalid').forEach(field => field.classList.remove('is-invalid'));
        (scope || els.panel).querySelectorAll('.field-error').forEach(el => el.remove());
    }

    function showFieldError(input, key, vars) {
        const field = input.closest('.field') || input.parentElement;
        field.classList.add('is-invalid');
        field.querySelectorAll('.field-error').forEach(el => el.remove());
        const message = document.createElement('p');
        message.className = 'field-error';
        message.setAttribute('role', 'alert');
        i18n.set(message, key, vars);
        const anchor = field.querySelector('.pages-input-row') || input;
        anchor.insertAdjacentElement('afterend', message);
        input.focus();
    }

    els.panel.addEventListener('input', e => {
        const field = e.target.closest('.field.is-invalid');
        if (field) clearFieldErrors(field);
    });

    function saveSession() {
        try {
            if (!state.versions.length) {
                sessionStorage.removeItem(SESSION_KEY);
                return;
            }
            sessionStorage.setItem(SESSION_KEY, JSON.stringify({
                versions: state.versions.map(v => ({ file_id: v.file_id, filename: v.filename, label: v.label })),
                current: state.current,
                merge: state.merge,
                lastResult: state.lastResult
            }));
        } catch (e) {}
    }

    function trackedIds() {
        const ids = new Set();
        state.versions.forEach(v => ids.add(v.file_id));
        state.merge.forEach(m => ids.add(m.file_id));
        state.sources.forEach(id => ids.add(id));
        if (state.watermarkImage) ids.add(state.watermarkImage.file_id);
        return [...ids];
    }

    async function keepAlive() {
        if (!state.versions.length || state.expired) return;
        const currentId = file()?.file_id;
        const ids = trackedIds();
        const results = await Promise.all(ids.map(id => postJson(`/api/files/${encodeURIComponent(id)}/touch`).catch(() => ({ status: 0 }))));
        if (currentId === file()?.file_id && results.some((r, i) => r.status === 404 && ids[i] === currentId)) markExpired();
    }

    function markExpired() {
        state.expired = true;
        els.expired.classList.remove('hidden');
        try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {}
    }

    setInterval(keepAlive, KEEPALIVE_MS);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') keepAlive(); });

    const uploadOne = (f, onProgress, signal) => OmniApi.upload(f, { signal, onProgress: percent => onProgress?.(percent / 100) });

    document.getElementById('pdfUploadCancel').addEventListener('click', () => state.upload?.abort());

    async function fetchInfo(fileId) {
        const { status, body } = await postJson('/api/pdf/info', { file_id: fileId });
        if (!body.success) {
            const err = apiError(body.error, null, 'pdf_err_failed');
            err.status = status;
            throw err;
        }
        return body.data;
    }

    const isPdf = f => /\.pdf$/i.test(f.name) || f.type === 'application/pdf';
    const isImage = f => /^image\/(png|jpeg|webp)$/.test(f.type);

    async function openFiles(fileList) {
        const files = Array.from(fileList).filter(isPdf);
        if (!files.length) {
            Toast.error(t('pdf_err_not_pdf'));
            return;
        }
        els.drop.classList.add('uploading');
        state.upload = new AbortController();
        const total = files.reduce((sum, f) => sum + f.size, 0) || 1;
        let done = 0;
        try {
            const uploaded = [];
            for (const f of files) {
                const data = await uploadOne(f, ratio => updateUpload((done + f.size * ratio) / total), state.upload.signal);
                done += f.size;
                uploaded.push(data);
            }
            updateUpload(1);
            const infos = await Promise.all(uploaded.map(u => fetchInfo(u.file_id)));
            startSession(infos);
            if (infos.length > 1) openTool('merge');
        } catch (err) {
            if (err instanceof JobCancelled) Toast.info(err.message);
            else Toast.error(err.message);
        } finally {
            state.upload = null;
            els.drop.classList.remove('uploading');
            els.input.value = '';
        }
    }

    function startSession(infos) {
        dropRun();
        state.versions = [{ ...infos[0], label: 'original' }];
        state.current = 0;
        state.merge = infos.map(info => mergeEntry(info));
        state.lastResult = null;
        state.expired = false;
        els.expired.classList.add('hidden');
        els.drop.classList.add('hidden');
        els.restoring.classList.add('hidden');
        els.workspace.classList.remove('hidden');
        renderFile();
        showTools();
        saveSession();
    }

    function mergeEntry(info) {
        return { file_id: info.file_id, filename: info.filename, pages: info.pages, size: info.size };
    }

    function updateUpload(ratio) {
        els.uploadFill.style.width = `${Math.round(ratio * 100)}%`;
        els.uploadPercent.textContent = `${Math.round(ratio * 100)}%`;
    }

    function renderFile() {
        const info = file();
        if (!info) return;
        els.name.textContent = info.filename;
        i18n.set(els.meta, 'pdf_file_meta', { count: info.pages, size: formatSize(info.size) });
        els.downloadCurrent.href = `/api/files/${encodeURIComponent(info.file_id)}/download`;
        els.downloadCurrent.classList.toggle('hidden', state.current === 0);
        if (info.encrypted) {
            els.thumb.hidden = true;
            els.icon.hidden = false;
        } else {
            els.thumb.src = pageUrl(info.file_id, 0, 120);
            els.thumb.hidden = false;
            els.icon.hidden = true;
        }
        renderVersions();
        renderCardsShortcut();
        renderNotes();
        renderStrip();
        renderToolGroups();
        document.querySelectorAll('.page-picker').forEach(p => { p.classList.add('hidden'); p.innerHTML = ''; });
    }

    function renderCardsShortcut() {
        const result = state.lastResult;
        els.askCurrent.classList.toggle('hidden', !file());
        if (file()) {
            els.askCurrent.href = `/chat?file=${encodeURIComponent(file().file_id)}`;
            els.askCurrent.title = t('chat_ask_about', { name: file().filename });
        }
        els.cardsCurrent.classList.toggle('hidden', !result);
        if (!result) return;
        els.cardsCurrent.href = `/anki?job=${encodeURIComponent(result.job_id)}`;
        els.cardsCurrent.title = t('pdf_make_cards_from', { name: result.filename });
    }

    function offerCards(jobId, filename, locked) {
        const usable = !locked && CARD_FORMATS.test(filename);
        els.resultCards.classList.toggle('hidden', !usable);
        els.resultAsk.classList.toggle('hidden', !usable);
        if (!usable) return;
        state.lastResult = { job_id: jobId, filename };
        els.resultCards.href = `/anki?job=${encodeURIComponent(jobId)}`;
        els.resultAsk.href = `/chat?job=${encodeURIComponent(jobId)}`;
        renderCardsShortcut();
        saveSession();
    }

    function versionLabel(v) {
        return v.label === 'original' ? t('pdf_version_original') : t(`pdf_tool_${v.label}`);
    }

    function renderVersions() {
        const many = state.versions.length > 1;
        els.versionBar.classList.toggle('hidden', !many);
        if (!many) return;
        els.versionChips.innerHTML = state.versions.map((v, i) => `
            ${i ? '<span class="version-sep" aria-hidden="true">›</span>' : ''}
            <button type="button" class="version-chip ${i === state.current ? 'active' : ''} ${i > state.current ? 'ahead' : ''}" data-version="${i}" aria-current="${i === state.current}" title="${escapeHtml(v.filename)}">${escapeHtml(versionLabel(v))}</button>
        `).join('');
        els.versionUndo.disabled = state.current === 0;
    }

    async function switchVersion(index) {
        if (index === state.current || index < 0 || index >= state.versions.length) return;
        try {
            const info = await fetchInfo(state.versions[index].file_id);
            state.versions[index] = { ...info, label: state.versions[index].label };
            state.current = index;
            state.merge = [mergeEntry(info), ...state.merge.slice(1)];
            renderFile();
            showTools();
            saveSession();
        } catch (err) {
            if (err.status === 404) markExpired();
            Toast.error(err.message);
        }
    }

    els.versionChips.addEventListener('click', e => {
        const chip = e.target.closest('[data-version]');
        if (chip) switchVersion(Number(chip.dataset.version));
    });
    els.versionUndo.addEventListener('click', () => switchVersion(state.current - 1));

    function note(kind, key, action) {
        return `
            <div class="pdf-note ${kind}">
                <svg viewBox="0 0 24 24">${NOTE_ICONS[kind]}</svg>
                <span data-i18n="${key}">${escapeHtml(t(key))}</span>
                ${action ? `<button type="button" class="btn btn-ghost btn-small" data-open-tool="${action.tool}" data-i18n="${action.key}">${escapeHtml(t(action.key))}</button>` : ''}
            </div>
        `;
    }

    function renderNotes() {
        const info = file();
        const notes = [];
        if (info.encrypted) notes.push(note('warn', 'pdf_locked_note'));
        else {
            if (info.signed) notes.push(note('warn', 'pdf_note_signed'));
            if (info.restricted) notes.push(note('info', 'pdf_note_restricted', { tool: 'unlock', key: 'pdf_tool_unlock' }));
            if (info.has_forms) notes.push(note('info', 'pdf_note_forms'));
            if (info.text_ratio !== undefined && info.text_ratio < 0.5) notes.push(note('info', 'pdf_note_scanned', { tool: 'ocr', key: 'pdf_open_ocr' }));
        }
        els.notes.innerHTML = notes.join('');
    }

    document.addEventListener('click', e => {
        const opener = e.target instanceof Element && e.target.closest('[data-open-tool]');
        if (opener && state.versions.length) openTool(opener.dataset.openTool);
    });

    function renderStrip() {
        const info = file();
        if (info.encrypted || !info.pages) {
            els.strip.classList.add('hidden');
            return;
        }
        els.strip.replaceChildren();
        extendStrip(info, 0);
        els.strip.classList.remove('hidden');
    }

    function extendStrip(info, from) {
        els.strip.querySelector('[data-more]')?.remove();
        const until = Math.min(info.pages, from + STRIP_PAGES);
        const thumbs = Array.from({ length: until - from }, (_, offset) => from + offset).map(i => `
            <button type="button" class="preview-thumb" data-page="${i}" aria-label="${escapeHtml(t('pdf_page_n', { n: i + 1 }))}">
                <img loading="lazy" src="${pageUrl(info.file_id, i, 140)}" alt="">
                <span>${i + 1}</span>
            </button>
        `).join('');
        const more = until < info.pages ? `<button type="button" class="btn btn-ghost btn-small preview-more" data-more="${until}">${i18n.html('pdf_more_pages', { count: info.pages - until })}</button>` : '';
        els.strip.insertAdjacentHTML('beforeend', thumbs + more);
    }

    els.strip.addEventListener('click', e => {
        const more = e.target.closest('[data-more]');
        if (more) {
            const from = Number(more.dataset.more);
            extendStrip(file(), from);
            els.strip.querySelector(`[data-page="${from}"]`)?.focus({ preventScroll: true });
            return;
        }
        const thumb = e.target.closest('[data-page]');
        if (thumb) openViewer(Number(thumb.dataset.page));
    });

    function openViewer(index) {
        const info = file();
        if (!info || info.encrypted) return;
        state.viewerIndex = Math.max(0, Math.min(info.pages - 1, index));
        els.viewerImg.src = pageUrl(info.file_id, state.viewerIndex, Math.min(1200, Math.round(window.innerWidth * 1.2)));
        els.viewerCounter.textContent = `${state.viewerIndex + 1} / ${info.pages}`;
        els.viewer.classList.remove('hidden');
        $('viewerClose').focus();
    }

    function closeViewer() {
        els.viewer.classList.add('hidden');
        els.viewerImg.removeAttribute('src');
    }

    $('viewerClose').addEventListener('click', closeViewer);
    $('viewerPrev').addEventListener('click', () => openViewer(state.viewerIndex - 1));
    $('viewerNext').addEventListener('click', () => openViewer(state.viewerIndex + 1));
    els.viewer.addEventListener('click', e => { if (e.target === els.viewer) closeViewer(); });
    document.addEventListener('keydown', e => {
        if (els.viewer.classList.contains('hidden')) return;
        if (e.key === 'Escape') closeViewer();
        if (e.key === 'ArrowLeft') openViewer(state.viewerIndex - 1);
        if (e.key === 'ArrowRight') openViewer(state.viewerIndex + 1);
    });

    function renderToolGroups() {
        const info = file();
        const locked = info.encrypted;
        const showUnlock = info.encrypted || info.restricted;
        const card = tool => `
            <button type="button" class="tool-card" data-tool="${tool}" ${locked && tool !== 'unlock' ? 'disabled' : ''}>
                <span class="tool-card-icon"><svg viewBox="0 0 24 24">${ICONS[tool]}</svg></span>
                <span class="tool-card-title" data-i18n="pdf_tool_${tool}">${escapeHtml(t(`pdf_tool_${tool}`))}</span>
                <span class="tool-card-desc" data-i18n="pdf_tool_${tool}_desc">${escapeHtml(t(`pdf_tool_${tool}_desc`))}</span>
            </button>`;
        const first = locked ? ['unlock', ...COMMON_TOOLS] : COMMON_TOOLS;
        const opened = els.groups.querySelector('.more-tools')?.open;
        els.groups.innerHTML = `
            <div class="tool-grid">${first.map(card).join('')}</div>
            <details class="more-tools" ${opened ? 'open' : ''}>
                <summary data-i18n="pdf_more_tools">${escapeHtml(t('pdf_more_tools'))}</summary>
                ${GROUPS.map(group => `
                    <div class="tool-group">
                        <h3 class="tool-group-title" data-i18n="${group.key}">${escapeHtml(t(group.key))}</h3>
                        <div class="tool-grid">${group.tools.filter(tool => tool !== 'unlock' || (showUnlock && !locked)).map(card).join('')}</div>
                    </div>
                `).join('')}
            </details>
        `;
    }

    function showTools() {
        state.tool = null;
        show(els.groups);
    }

    els.groups.addEventListener('click', e => {
        const card = e.target.closest('.tool-card');
        if (card && !card.disabled) openTool(card.dataset.tool);
    });

    function openTool(tool) {
        if (!file()) return;
        if (file().encrypted && tool !== 'unlock') return;
        if (tool === 'edit') return openEditor();
        if (tool === 'flashcards') return openFlashcards();
        state.tool = tool;
        clearFieldErrors();
        i18n.set(els.title, `pdf_tool_${tool}`);
        i18n.set(els.run, `pdf_action_${tool}`);
        document.querySelectorAll('.tool-options').forEach(el => el.classList.toggle('active', el.dataset.tool === tool));
        const init = {
            compress: initCompress, organize: initOrganize, split: initSplit, merge: renderMerge, convert: initConvert,
            ocr: initOcr, protect: initProtect, unlock: initUnlock, watermark: initWatermark, page_numbers: initNumbers, metadata: initMetadata
        }[tool];
        if (init) init();
        show(els.panel);
        els.panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function openFlashcards(chapters) {
        try {
            if (chapters) sessionStorage.setItem('omniconv_anki_chapters', JSON.stringify(chapters));
            else sessionStorage.removeItem('omniconv_anki_chapters');
        } catch (e) {}
        location.href = `/anki?file=${encodeURIComponent(file().file_id)}`;
    }

    function openEditor(ops) {
        state.tool = 'edit';
        PdfEditor.open(file(), {
            ops,
            onSave: (saved, extra = {}) => {
                state.editOps = saved;
                startJob('edit', { options: { ops: saved, ...extra } });
            }
        });
    }

    els.back.addEventListener('click', showTools);
    els.change.addEventListener('click', async () => {
        if (state.versions.length > 1 && !await OmniDialog.confirm(t('pdf_change_confirm'))) return;
        resetAll();
    });
    $('pdfExpiredReset').addEventListener('click', resetAll);
    els.resultBack.addEventListener('click', showTools);
    els.errorBack.addEventListener('click', () => {
        if (state.tool === 'edit') {
            showTools();
            openEditor(state.editOps);
        } else if (state.tool) openTool(state.tool);
        else showTools();
    });

    document.querySelectorAll('[data-group]').forEach(group => {
        group.addEventListener('click', e => {
            const choice = e.target.closest('.choice');
            if (!choice || choice.disabled) return;
            group.querySelectorAll('.choice').forEach(c => {
                c.classList.toggle('active', c === choice);
                c.setAttribute('aria-pressed', c === choice ? 'true' : 'false');
            });
            group.dispatchEvent(new CustomEvent('choice', { detail: choice.dataset.value }));
        });
    });

    function groupValue(name) {
        return document.querySelector(`[data-group="${name}"] .choice.active`)?.dataset.value;
    }

    function setGroupValue(name, value) {
        const group = document.querySelector(`[data-group="${name}"]`);
        group.querySelectorAll('.choice').forEach(c => c.classList.toggle('active', c.dataset.value === value));
        group.dispatchEvent(new CustomEvent('choice', { detail: value }));
    }

    document.querySelectorAll('.show-password').forEach(box => {
        box.addEventListener('change', () => {
            box.dataset.targets.split(',').forEach(id => { $(id).type = box.checked ? 'text' : 'password'; });
        });
    });

    function setupPicker(field) {
        const input = field.querySelector('.pages-input-row input');
        const toggle = field.querySelector('.picker-toggle');
        const picker = field.querySelector('.page-picker');
        let anchor = null;

        function selection() {
            return new Set(parseRanges(input.value, file().pages) || []);
        }

        function render() {
            const info = file();
            const selected = selection();
            const count = info.pages;
            picker.innerHTML = `
                <div class="page-picker-tools">
                    <button type="button" class="btn btn-ghost btn-small" data-pick="all">${escapeHtml(t('pdf_pick_all'))}</button>
                    <button type="button" class="btn btn-ghost btn-small" data-pick="none">${escapeHtml(t('pdf_pick_none'))}</button>
                    <span class="option-hint">${escapeHtml(t('pdf_pick_hint'))}</span>
                </div>
                <div class="page-picker-grid">
                    ${Array.from({ length: count }, (_, i) => `
                        <button type="button" class="picker-page ${selected.has(i) ? 'selected' : ''}" data-index="${i}" aria-pressed="${selected.has(i)}">
                            <img loading="lazy" src="${pageUrl(info.file_id, i, 110)}" alt="">
                            <span>${i + 1}</span>
                        </button>
                    `).join('')}
                </div>
            `;
        }

        function sync() {
            if (picker.classList.contains('hidden') || !picker.innerHTML) return;
            const selected = selection();
            picker.querySelectorAll('.picker-page').forEach(b => {
                const on = selected.has(Number(b.dataset.index));
                b.classList.toggle('selected', on);
                b.setAttribute('aria-pressed', on);
            });
        }

        toggle.addEventListener('click', () => {
            const opening = picker.classList.contains('hidden');
            picker.classList.toggle('hidden', !opening);
            if (opening) render();
        });

        picker.addEventListener('click', e => {
            const pick = e.target.closest('[data-pick]');
            if (pick) {
                input.value = pick.dataset.pick === 'all' ? toRanges([...Array(file().pages).keys()]) : '';
                input.dispatchEvent(new Event('input', { bubbles: true }));
                return;
            }
            const page = e.target.closest('.picker-page');
            if (!page) return;
            const index = Number(page.dataset.index);
            const selected = selection();
            if (e.shiftKey && anchor !== null) {
                const on = !selected.has(index);
                for (let i = Math.min(anchor, index); i <= Math.max(anchor, index); i++) on ? selected.add(i) : selected.delete(i);
            } else if (selected.has(index)) selected.delete(index);
            else selected.add(index);
            anchor = index;
            input.value = toRanges([...selected]);
            input.dispatchEvent(new Event('input', { bubbles: true }));
        });

        input.addEventListener('input', sync);
    }

    document.querySelectorAll('.pages-field').forEach(setupPicker);

    function readRanges(input, { required = true } = {}) {
        const value = input.value.trim();
        if (!value) {
            if (required) throw new ToolError('err_pdf_ranges', null, input);
            return '';
        }
        if (!parseRanges(value, file().pages)) throw new ToolError('pdf_err_ranges_count', null, input, { count: file().pages });
        return value;
    }

    const compressSlider = SizeSlider.create($('compressTargetField'));

    function initCompress() {
        compressSlider.configure(file().size, { id: file().file_id });
    }

    document.querySelector('[data-group="compressMode"]').addEventListener('choice', e => {
        $('compressTargetField').classList.toggle('hidden', e.detail !== 'target');
    });

    const { addToMerge, chapterParts, initOrganize, initSplit, renderMerge, renderOrganize } = PdfPageTools({
        $, clearFieldErrors, els, fetchInfo, file, groupValue, isPdf, mergeEntry,
        openFlashcards, openViewer, pageUrl, postJson, saveSession, showFieldError, state, uploadOne
    });

    const {
        initConvert, initMetadata, initNumbers, initOcr, initProtect, initUnlock, initWatermark, setWatermarkImage,
        updateNumbers, wm
    } = PdfToolOptions({
        $, clearFieldErrors, file, groupValue, isImage, pageUrl, state, uploadOne
    });

    function collect(tool) {
        switch (tool) {
            case 'compress': {
                const mode = groupValue('compressMode');
                const options = { mode, grayscale: $('compressGray').checked, strip_metadata: $('compressStrip').checked };
                if (mode === 'target') {
                    const value = compressSlider.target();
                    if (!(value > 0)) throw new ToolError('err_pdf_target_size');
                    options.target_mb = value;
                }
                return { options };
            }
            case 'organize': {
                const kept = state.pages.filter(p => !p.deleted);
                if (!kept.length) throw new ToolError('err_pdf_no_pages');
                return {
                    options: {
                        pages: kept.map(p => p.blank ? { blank: true } : { src: p.src, index: p.index, rotate: p.rotate }),
                        sources: state.sources.slice(1)
                    }
                };
            }
            case 'split': {
                const mode = groupValue('splitMode');
                const options = { mode };
                if (mode === 'every_n') {
                    const n = Number($('splitN').value);
                    if (!(n >= 1) || !Number.isInteger(n)) throw new ToolError('err_pdf_split_n', null, $('splitN'));
                    options.n = n;
                }
                if (mode === 'ranges' || mode === 'extract') options.ranges = readRanges($('splitRanges'));
                if (mode === 'chapters') {
                    const run = state.chapters;
                    if (!run || run.loading || run.fileId !== file().file_id) throw new ToolError('pdf_chapters_loading');
                    const parts = chapterParts();
                    if (parts.length < 2) throw new ToolError('err_pdf_chapters_one', null, $('chapterAddPage'));
                    options.chapters = parts.map(part => ({ start: part.start, title: part.title.trim() }));
                }
                return { options };
            }
            case 'merge':
                if (state.merge.length < 2) throw new ToolError('err_pdf_merge_count');
                return { file_ids: state.merge.map(m => m.file_id), options: {} };
            case 'convert': {
                const target = groupValue('convertFormat');
                if (target === 'images') {
                    return { tool: 'to_images', options: { format: $('imageFormat').value, dpi: Number($('imageDpi').value), pages: readRanges($('imagePages'), { required: false }) } };
                }
                return { convert: target };
            }
            case 'ocr': {
                const output = groupValue('ocrOutput');
                const options = { ocr_engine: $('ocrEngine').value, use_llm: $('ocrEngine').value === 'rapid' && $('ocrCorrect').checked };
                if (options.ocr_engine === 'rapid' && state.rapidOptions) Object.assign(options, state.rapidOptions.values());
                if (output === 'pdf') options.ocr_force = $('ocrForce').checked;
                if (output === 'html') options.ocr_theme = $('ocrTheme').value;
                return { convert: `ocr-${output}`, options };
            }
            case 'protect': {
                const password = $('protectPassword').value;
                if (password.length < 4) throw new ToolError('err_pdf_password_short', null, $('protectPassword'));
                if (password !== $('protectPassword2').value) throw new ToolError('pdf_err_password_mismatch', null, $('protectPassword2'));
                const options = {
                    password,
                    require_open: $('protectRequireOpen').checked,
                    allow_print: $('permPrint').checked,
                    allow_copy: $('permCopy').checked,
                    allow_edit: $('permEdit').checked
                };
                if (!options.require_open && options.allow_print && options.allow_copy && options.allow_edit) throw new ToolError('err_pdf_protect_nothing');
                return { options };
            }
            case 'unlock':
                return { options: { password: $('unlockPassword').value } };
            case 'watermark': {
                const kind = groupValue('watermarkKind');
                const options = {
                    kind,
                    opacity: Number(wm.opacity.value) / 100,
                    size: Number(wm.size.value) / 100,
                    position: groupValue('watermarkPosition'),
                    diagonal: wm.diagonal.checked,
                    behind: wm.behind.checked,
                    color: groupValue('watermarkColor'),
                    pages: wm.pagesMode.value === 'custom' ? readRanges($('watermarkPages')) : ''
                };
                if (kind === 'text') {
                    if (!wm.text.value.trim()) throw new ToolError('err_pdf_watermark_empty', null, wm.text);
                    options.text = wm.text.value.trim();
                } else {
                    if (!state.watermarkImage) throw new ToolError('pdf_err_wm_no_image', null, $('watermarkImageBtn'));
                    options.image_file_id = state.watermarkImage.file_id;
                }
                return { options };
            }
            case 'page_numbers': {
                const template = $('numberTemplate').value.trim();
                if (!template.includes('{n}')) throw new ToolError('err_pdf_numbers_template', null, $('numberTemplate'));
                const preset = $('numberPreset').value;
                const mode = $('numberPagesMode').value;
                return {
                    options: {
                        template,
                        digits: preset === 'bates' || preset === 'custom' ? Number($('numberDigits').value) || 0 : 0,
                        start: Number($('numberStart').value) || 0,
                        font_size: Number($('numberSize').value),
                        margin: $('numberMargin').value,
                        position: groupValue('numberPosition'),
                        pages: mode === 'custom' ? readRanges($('numberPages')) : mode === 'skip_first' && file().pages > 1 ? '2-' : ''
                    }
                };
            }
            case 'metadata': {
                if ($('metaStrip').checked) return { options: { strip: true } };
                const options = {};
                document.querySelectorAll('.meta-input').forEach(input => { options[input.dataset.key] = input.value; });
                return { options };
            }
            default:
                return { options: {} };
        }
    }

    document.querySelectorAll('form.tool-options').forEach(form => form.addEventListener('submit', event => {
        event.preventDefault();
        els.run.click();
    }));
    els.run.addEventListener('click', () => {
        const tool = state.tool;
        let spec;
        clearFieldErrors();
        try {
            spec = collect(tool);
        } catch (err) {
            if (err.field) showFieldError(err.field, err.key, err.vars);
            else Toast.error(err.message);
            return;
        }
        startJob(tool, spec);
    });

    function dropRun() {
        if (state.run && state.jobId) OmniApi.cancel(state.jobId);
        state.run = null;
        state.jobId = null;
    }

    async function startJob(tool, spec) {
        dropRun();
        const run = state.run = {};
        let url = '/api/pdf/process';
        let payload = { tool: spec.tool || tool, file_id: file().file_id, options: spec.options || {} };
        let stat = { kind: 'pdf', from: 'pdf', to: tool };
        if (spec.file_ids) payload.file_ids = spec.file_ids;
        if (spec.convert) {
            url = '/api/convert';
            payload = { file_id: file().file_id, output_format: spec.convert, options: spec.options || {} };
            stat = tool === 'ocr' ? { kind: 'pdf', from: 'pdf', to: 'ocr' } : { kind: 'conversion', from: 'pdf', to: spec.convert };
        } else if (spec.tool === 'to_images') {
            stat = { kind: 'conversion', from: 'pdf', to: spec.options.format };
        }

        i18n.set(els.progressTitle, `pdf_tool_${tool}`);
        setProgress(0);
        els.cancel.disabled = false;
        show(els.progress);

        try {
            const { status, body } = await postJson(url, payload);
            if (state.run !== run) {
                if (body.success) OmniApi.cancel(body.data.job_id);
                return;
            }
            if (!body.success) {
                if (status === 404) markExpired();
                throw apiError(body.error, null, 'pdf_err_failed');
            }
            state.jobId = body.data.job_id;
            OmniJobs.refresh();
            waitForResult(tool, stat, run);
        } catch (err) {
            if (state.run !== run) return;
            state.run = null;
            showError(err);
        }
    }

    els.cancel.addEventListener('click', async () => {
        if (!state.jobId) return;
        els.cancel.disabled = true;
        await postJson(`/api/cancel/${state.jobId}`).catch(() => {});
    });

    function setProgress(value) {
        els.progressPercent.textContent = `${Math.round(value)}%`;
        els.progressFill.style.width = `${value}%`;
    }

    async function waitForResult(tool, stat, run) {
        const jobId = state.jobId;
        let data;
        try {
            data = await OmniApi.waitForJob(jobId, percent => setProgress(percent));
        } catch (err) {
            if (state.run !== run) return;
            state.run = null;
            OmniJobs.refresh();
            if (err instanceof JobCancelled) {
                Toast.info(t('err_cancelled'));
                if (tool === 'edit') {
                    showTools();
                    openEditor(state.editOps);
                } else openTool(tool);
            } else showError(new ToolError(err.key, err.key ? null : err.message, null, err.vars));
            return;
        }
        if (state.run !== run) return;
        OmniJobs.refresh();
        if (tool === 'edit') PdfEditor.committed();
        OmniStats.record({ jobId, ...stat, inputSize: data.input_size, outputSize: data.output_size });
        await showResult(tool, data, run);
        if (state.run === run) state.run = null;
    }

    async function showResult(tool, data, run) {
        els.resultName.textContent = data.filename;
        els.resultDownload.href = `/api/jobs/${state.jobId}/download`;
        els.resultSaving.classList.add('hidden');
        if (data.input_size && data.output_size) {
            i18n.set(els.resultSize, 'pdf_result_size', { before: formatSize(data.input_size), after: formatSize(data.output_size) });
            if (['compress', 'ocr', 'organize', 'metadata'].includes(tool) || data.output_size < data.input_size) {
                const change = Math.max(-99, Math.round((data.output_size / data.input_size - 1) * 100));
                els.resultSaving.textContent = `${change > 0 ? '+' : ''}${change}%`;
                els.resultSaving.classList.toggle('worse', change >= 0);
                els.resultSaving.classList.remove('hidden');
            }
        } else {
            els.resultSize.textContent = '';
        }

        const lines = [];
        const ocr = data.ocr_info || {};
        if (data.compression_info?.kept_original) lines.push(['note_kept_original']);
        else if (data.compression_info?.target_reached === false) lines.push(['note_target_missed']);
        else if (ocr.pages_ocr !== undefined) {
            lines.push([ocr.pages_skipped ? 'pdf_ocr_result_skipped' : 'pdf_ocr_result', { count: ocr.pages_ocr, skipped: ocr.pages_skipped }]);
        }
        if (ocr.correction_failed) lines.push(['ocr_correction_failed']);
        (data.notes || []).forEach(({ code, count }) => lines.push([code, { count }]));
        els.resultNote.innerHTML = lines.map(([key, vars]) => i18n.html(key, vars)).join(' ');
        els.resultNote.classList.toggle('hidden', !lines.length);

        els.resultThumbs.classList.add('hidden');
        let locked = false;
        if (data.result_file_id) {
            try {
                const info = await fetchInfo(data.result_file_id);
                if (state.run !== run) return;
                locked = info.encrypted;
                state.versions = state.versions.slice(0, state.current + 1);
                state.versions.push({ ...info, label: tool });
                state.current = state.versions.length - 1;
                state.merge = [mergeEntry(info), ...(tool === 'merge' ? [] : state.merge.slice(1))];
                renderFile();
                saveSession();
                if (!info.encrypted) {
                    els.resultThumbs.innerHTML = Array.from({ length: Math.min(4, info.pages) }, (_, i) => `<img loading="lazy" src="${pageUrl(info.file_id, i, 160)}" alt="">`).join('');
                    els.resultThumbs.classList.remove('hidden');
                }
                if (!lines.length) {
                    els.resultNote.innerHTML = i18n.html('pdf_saved_as_version');
                    els.resultNote.classList.remove('hidden');
                }
            } catch (err) {}
        }
        if (state.run !== run) return;
        offerCards(state.jobId, data.filename, locked);
        show(els.result);
        Toast.success(t('all_done'));
    }

    function showError(err) {
        if (err.key) i18n.set(els.errorText, err.key, err.vars);
        else {
            delete els.errorText.dataset.i18n;
            delete els.errorText.dataset.i18nVars;
            els.errorText.textContent = err.message;
        }
        show(els.error);
        Toast.error(els.errorText.textContent);
    }

    function resetAll() {
        dropRun();
        state.versions = [];
        state.current = -1;
        state.merge = [];
        state.tool = null;
        state.lastResult = null;
        state.expired = false;
        try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {}
        els.expired.classList.add('hidden');
        els.workspace.classList.add('hidden');
        els.drop.classList.remove('hidden', 'uploading');
        updateUpload(0);
    }

    function handleIncoming(files) {
        const list = Array.from(files);
        const pdfs = list.filter(isPdf);
        const images = list.filter(isImage);
        if (state.versions.length && state.tool === 'watermark' && images.length && !pdfs.length) {
            setGroupValue('watermarkKind', 'image');
            setWatermarkImage(images[0]);
            return;
        }
        if (!pdfs.length) {
            Toast.error(t('pdf_err_not_pdf'));
            return;
        }
        if (state.versions.length && !state.expired) {
            if (state.tool !== 'merge') openTool('merge');
            addToMerge(pdfs);
            Toast.info(t('pdf_added_to_merge', { count: pdfs.length }));
            return;
        }
        openFiles(pdfs);
    }

    let dragDepth = 0;
    const hasFiles = e => Array.from(e.dataTransfer?.types || []).includes('Files');
    document.addEventListener('dragenter', e => { if (hasFiles(e)) { dragDepth++; document.body.classList.add('drag-over'); } });
    document.addEventListener('dragleave', e => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; document.body.classList.remove('drag-over'); } });
    document.addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
    document.addEventListener('drop', e => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth = 0;
        document.body.classList.remove('drag-over');
        if (e.dataTransfer.files.length) handleIncoming(e.dataTransfer.files);
    });
    document.addEventListener('paste', e => {
        const files = Array.from(e.clipboardData?.files || []);
        if (!files.length) return;
        if (e.target instanceof Element && e.target.closest('input[type="text"], input[type="password"], textarea') && !files.some(isPdf)) return;
        e.preventDefault();
        handleIncoming(files);
    });
    els.input.addEventListener('change', () => { if (els.input.files.length) openFiles(els.input.files); });

    document.addEventListener('languagechange', () => {
        if (!file()) return;
        renderVersions();
        renderCardsShortcut();
        renderNotes();
        renderToolGroups();
        if (state.tool === 'organize') renderOrganize();
        if (state.tool === 'merge') renderMerge();
        if (state.tool === 'ocr') initOcr();
        if (state.tool === 'page_numbers') updateNumbers();
        document.querySelectorAll('.page-picker:not(.hidden)').forEach(p => p.closest('.pages-field').querySelector('.picker-toggle').click());
    });

    async function openHandoff(findIds, tool) {
        els.drop.classList.add('uploading');
        try {
            const infos = await Promise.all((await findIds).map(fetchInfo));
            startSession(tool === 'merge' ? infos : infos.slice(0, 1));
            if (tool && document.querySelector(`[data-tool="${CSS.escape(tool)}"]`)) openTool(tool);
        } catch (err) {
            Toast.error(err.message);
        } finally {
            els.drop.classList.remove('uploading');
        }
    }

    async function restoreSession() {
        let saved = null;
        try { saved = JSON.parse(sessionStorage.getItem(SESSION_KEY)); } catch (e) {}
        if (!saved?.versions?.length) return;
        els.drop.classList.add('hidden');
        els.restoring.classList.remove('hidden');
        try {
            const current = Math.max(0, Math.min(saved.current, saved.versions.length - 1));
            const info = await fetchInfo(saved.versions[current].file_id);
            state.versions = saved.versions.map((v, i) => i === current ? { ...info, label: v.label } : { ...v, pages: 0, size: 0 });
            state.current = current;
            state.lastResult = saved.lastResult || null;
            state.merge = (saved.merge || []).length ? saved.merge : [mergeEntry(info)];
            els.restoring.classList.add('hidden');
            els.workspace.classList.remove('hidden');
            renderFile();
            showTools();
        } catch (err) {
            try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {}
            els.restoring.classList.add('hidden');
            els.drop.classList.remove('hidden');
            Toast.info(t('pdf_session_expired'));
        }
    }

    const handoff = new URLSearchParams(location.search);
    if (handoff.get('job')) openHandoff(OmniJobs.takeHandoff().then(data => [data.file_id]));
    else if (handoff.get('file')) {
        history.replaceState(null, '', location.pathname);
        openHandoff(handoff.get('file').split(','), handoff.get('tool'));
    } else restoreSession();
});
