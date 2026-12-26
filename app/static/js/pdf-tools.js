document.addEventListener('DOMContentLoaded', () => {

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

    const state = {
        lastResult: null,
        versions: [],
        current: -1,
        merge: [],
        tool: null,
        wanted: null,
        first: null,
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
        resultNote: $('pdfResultNote'), resultReviews: $('pdfResultReviews'), resultOcr: $('pdfResultOcr'), resultThumbs: $('pdfResultThumbs'), resultDownload: $('pdfResultDownload'), resultBack: $('pdfResultBack'),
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

    const { readRanges } = PdfToolRanges({ file, pageUrl, ToolError });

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
            err.fileId = fileId;
            throw err;
        }
        return body.data;
    }

    function tell(err, again = () => location.reload()) {
        if (err.fileId && ['err_pdf_damaged', 'err_pdf_not_pdf'].includes(err.key)) OmniApi.askRepair(err.message, err.fileId);
        else intake.failed(err, again);
    }

    const isPdf = f => /\.pdf$/i.test(f.name) || f.type === 'application/pdf';
    const isImage = f => /^image\/(png|jpeg|webp)$/.test(f.type);

    const intake = PdfToolIntake({ $, fetchInfo, isPdf });

    async function openFiles(fileList) {
        const files = intake.sort(fileList);
        if (!files.length) return;
        els.drop.classList.add('uploading');
        state.upload = new AbortController();
        const total = files.reduce((sum, f) => sum + f.size, 0) || 1;
        let done = 0;
        try {
            const infos = await intake.open(files, {
                signal: state.upload.signal,
                onUpload: (f, ratio) => {
                    updateUpload((done + f.size * ratio) / total);
                    if (ratio === 1) done += f.size;
                },
                onTurn: ratio => updateUpload(ratio, 'pdf_turning')
            });
            if (!infos.length) return;
            startSession(infos);
            openWanted(infos.length > 1 ? 'merge' : state.wanted);
        } catch (err) {
            if (err instanceof JobCancelled) Toast.info(err.message);
            else tell(err, () => openFiles(files));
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
        i18n.set(document.querySelector('.hero-description'), 'pdf_hero_desc');
        els.expired.classList.add('hidden');
        els.drop.classList.add('hidden');
        els.restoring.classList.add('hidden');
        els.workspace.classList.remove('hidden');
        renderFile();
        showTools();
        saveSession();
    }

    function openWanted(tool) {
        state.wanted = null;
        if (tool && document.querySelector(`[data-tool="${CSS.escape(tool)}"]`)) openTool(tool);
    }

    function mergeEntry(info) {
        return { file_id: info.file_id, filename: info.filename, pages: info.pages, size: info.size };
    }

    function updateUpload(ratio, key = 'uploading') {
        i18n.set($('pdfUploadText'), key);
        els.uploadFill.style.width = `${Math.round(ratio * 100)}%`;
        els.uploadPercent.textContent = `${Math.round(ratio * 100)}%`;
    }

    const {
        offerCards, openViewer, renderCardsShortcut, renderFile, renderNotes, renderToolGroups, renderVersions
    } = PdfToolView({
        $, els, fetchInfo, file, formatSize, markExpired, mergeEntry, pageUrl, saveSession, showTools, state
    });

    document.addEventListener('click', e => {
        const opener = e.target instanceof Element && e.target.closest('[data-open-tool]');
        if (opener && state.versions.length) openTool(opener.dataset.openTool);
    });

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
        if (tool === 'repair') return void (location.href = OmniApi.repairLink(file().file_id));
        if (tool === 'check') return void (location.href = `/check?${new URLSearchParams({ file: file().file_id, start: 1 })}`);
        state.tool = tool;
        clearFieldErrors();
        i18n.set(els.title, `pdf_tool_${tool}`);
        i18n.set(els.run, `pdf_action_${tool}`);
        document.querySelectorAll('.tool-options').forEach(el => el.classList.toggle('active', el.dataset.tool === tool));
        const init = {
            compress: initCompress, organize: initOrganize, split: initSplit, merge: renderMerge, convert: initConvert,
            ocr: initOcr, protect: initProtect, unlock: initUnlock, watermark: initWatermark, page_numbers: initNumbers, metadata: initMetadata, hide: () => privacy.init()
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
        const { first } = state;
        state.first = null;
        PdfEditor.open(file(), {
            ops,
            first,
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
    els.resultOcr.addEventListener('click', () => {
        openTool('ocr');
        document.querySelector(`[data-group="ocrOutput"] [data-value="${CSS.escape(els.resultOcr.dataset.format)}"]`)?.click();
    });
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

    const compressSlider = SizeSlider.create($('compressTargetField'));

    function initCompress() {
        compressSlider.configure(file().size, { id: file().file_id });
    }

    document.querySelector('[data-group="compressMode"]').addEventListener('choice', e => {
        $('compressTargetField').classList.toggle('hidden', e.detail !== 'target');
    });

    const { addToMerge, chapterParts, initOrganize, initSplit, renderMerge, renderOrganize } = PdfPageTools({
        $, clearFieldErrors, els, file, groupValue, mergeEntry,
        intake, openFlashcards, openViewer, pageUrl, postJson, saveSession, showFieldError, state
    });

    const {
        initConvert, initMetadata, initNumbers, initOcr, initProtect, initUnlock, initWatermark, setWatermarkImage,
        updateNumbers, wm
    } = PdfToolOptions({
        $, clearFieldErrors, file, groupValue, isImage, pageUrl, state, uploadOne
    });

    const privacy = PdfToolPrivate({ $, els, file, pageUrl, state });

    function collect(tool) {
        switch (tool) {
            case 'hide':
                return privacy.spec();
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
        if (tool === 'hide' && !privacy.found()) return privacy.search();
        try {
            spec = collect(tool);
        } catch (err) {
            if (err.field) showFieldError(err.field, err.key, err.vars);
            else Toast.error(err.message);
            return;
        }
        startJob(tool, spec);
    });

    const { dropRun, startJob } = PdfToolRun({
        apiError, els, fetchInfo, file, formatSize, markExpired, mergeEntry, offerCards, openEditor, openTool,
        pageUrl, postJson, renderFile, saveSession, show, showTools, state, ToolError
    });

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

    function handleIncoming(incoming) {
        const list = Array.from(incoming);
        const images = list.filter(isImage);
        if (state.versions.length && state.tool === 'watermark' && images.length && !list.some(isPdf)) {
            setGroupValue('watermarkKind', 'image');
            setWatermarkImage(images[0]);
            return;
        }
        if (!state.versions.length || state.expired) return openFiles(list);
        const files = intake.sort(list);
        if (!files.length) return;
        if (state.tool !== 'merge') openTool('merge');
        addToMerge(files);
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
            const ids = await findIds;
            const infos = [];
            for (const id of ids) infos.push(await intake.take(id));
            startSession(tool === 'merge' ? infos : infos.slice(0, 1));
            openWanted(tool);
        } catch (err) {
            tell(err);
        } finally {
            els.drop.classList.remove('uploading');
        }
    }

    async function restoreSession() {
        let saved = null;
        try { saved = JSON.parse(sessionStorage.getItem(SESSION_KEY)); } catch (e) {}
        if (!saved?.versions?.length) return OmniActions.announce();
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
            openWanted(state.wanted);
        } catch (err) {
            try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {}
            els.restoring.classList.add('hidden');
            els.drop.classList.remove('hidden');
            Toast.info(t('pdf_session_expired'));
        }
    }

    const handoff = new URLSearchParams(location.search);
    const wanted = handoff.get('tool');
    state.first = handoff.get('first');
    if (handoff.get('job')) openHandoff(OmniJobs.takeHandoff().then(data => [data.file_id]), wanted);
    else if (handoff.get('file')) openHandoff(handoff.get('file').split(','), wanted);
    else {
        state.wanted = wanted;
        restoreSession();
    }
    history.replaceState(null, '', location.pathname);
});
