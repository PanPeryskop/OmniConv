const PdfEditor = (() => {
    const TOOLS = ['edit', 'text', 'sign', 'image', 'markup', 'draw', 'shape', 'note', 'whiteout', 'redact'];
    const ICONS = {
        edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
        text: '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>',
        shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
        sparkles: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2.2 2.2.8-2.2.8L19 21l-.8-2.2-2.2-.8 2.2-.8z"/>',
        sign: '<path d="M3 17c2-1 3-6 5-6s1 5 3 5 2-3 4-3 2 2 3 2"/><path d="M3 21h18"/><path d="M15 4l5 5-6 6h-5v-5z"/>',
        date: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
        cross: '<path d="M6 6l12 12M18 6L6 18"/>',
        image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-9 9"/>',
        markup: '<path d="M9 11l-5 5v4h4l5-5"/><path d="M14 4l6 6-7 7-6-6z"/>',
        draw: '<path d="M3 17c3-6 5-6 7-2s4 4 7-3l2-4"/>',
        shape: '<rect x="3" y="11" width="9" height="9" rx="1"/><circle cx="16" cy="8" r="5"/>',
        note: '<path d="M4 4h16v12H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
        whiteout: '<path d="M7 21l-4-4L14 6l7 7-6 6z"/><path d="M10 21h11"/>',
        redact: '<rect x="3" y="8" width="18" height="8" rx="1.5" fill="currentColor"/>',
        bold: '<path d="M7 5h6a3.5 3.5 0 010 7H7zM7 12h7a3.5 3.5 0 010 7H7z"/>',
        italic: '<path d="M14 5h-4M14 19h-4M14 5l-4 14"/>',
        left: '<path d="M4 6h16M4 10h10M4 14h16M4 18h10"/>',
        center: '<path d="M4 6h16M7 10h10M4 14h16M7 18h10"/>',
        right: '<path d="M4 6h16M10 10h10M4 14h16M10 18h10"/>',
        justify: '<path d="M4 6h16M4 10h16M4 14h16M4 18h16"/>',
        smaller: '<path d="M4 18l4-10 4 10M5.5 14h5M15 13h5"/>',
        larger: '<path d="M4 18l4-10 4 10M5.5 14h5M15 13h5M17.5 10.5v5"/>',
        trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
        replace: '<path d="M4 7h11l-3-3M20 17H9l3 3"/>',
        rotate: '<path d="M20 11a8 8 0 10-2.3 5.7"/><path d="M20 4v7h-7"/>',
        rescan: '<path d="M4 8V5a1 1 0 011-1h3M16 4h3a1 1 0 011 1v3M20 16v3a1 1 0 01-1 1h-3M8 20H5a1 1 0 01-1-1v-3"/><path d="M8 10h8M8 14h5"/>',
        plus: '<path d="M12 5v14M5 12h14"/>',
        duplicate: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 00-1-1H5a1 1 0 00-1 1v10a1 1 0 001 1h3"/>',
        check: '<path d="M5 12l5 5 9-10"/>',
        warning: '<path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
        close: '<path d="M18 6L6 18M6 6l12 12"/>',
        eyedropper: '<path d="M14.5 4.5l5 5M12 7l5 5-8.5 8.5H4v-4.5z"/><path d="M15 3.5a2.1 2.1 0 013 0l2.5 2.5a2.1 2.1 0 010 3L18 11.5"/>'
    };
    const INK = ['#111111', '#e11d48', '#f97316', '#16a34a', '#2563eb', '#7c3aed'];
    const MARKS = ['#ffd400', '#86efac', '#7dd3fc', '#f9a8d4', '#fca5a5'];
    const WIDTHS = [1, 2.5, 5];
    const MARKUP_KINDS = ['highlight', 'underline', 'strikeout'];
    const SHAPES = ['rect', 'ellipse', 'line', 'arrow'];
    const ALIGNS = ['left', 'center', 'right', 'justify'];
    const FAMILIES = ['original', 'sans', 'serif', 'mono'];
    const FAMILY_CSS = {
        sans: 'Helvetica, Arial, sans-serif',
        serif: "'Times New Roman', Times, serif",
        mono: "Consolas, 'Courier New', monospace"
    };
    const KEEPALIVE_MS = 4 * 60 * 1000;
    const RETRY_MS = 5000;
    const MOVES_TEXT = ['text', 'ocr', 'page'];
    const PATTERN_KINDS = ['pesel', 'nip', 'regon', 'iban', 'card', 'id_card', 'email', 'phone', 'date'];
    const SANITIZE_KEYS = ['metadata', 'attachments', 'javascript', 'comments', 'links', 'hidden_text', 'fields'];
    const SANITIZE_DEFAULTS = ['metadata', 'attachments', 'javascript'];
    const RESULTS_SHOWN = 200;
    const AI_MODES = ['shorter', 'longer', 'formal', 'simple', 'fix'];
    const LANGUAGES = ['en', 'pl', 'de', 'fr', 'es', 'it', 'pt', 'nl', 'cs', 'sk', 'uk', 'sv', 'da', 'fi', 'nb', 'hu', 'ro', 'tr', 'el', 'ja', 'zh', 'ko'];
    const SNAP_PX = 6;
    const NUDGE_MERGE_MS = 1500;
    const MIN_ZOOM = 0.4;
    const MAX_ZOOM = 5;

    const $ = id => document.getElementById(id);
    const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
    const round = v => Math.round(v * 100) / 100;
    let els = null;
    let s = null;
    const listeners = {};
    const menuItems = [];
    const cancels = new Map();
    let committedDigest = null;

    function icon(name) {
        return `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
    }

    function label(key) {
        return `<span data-i18n="${key}">${escapeHtml(t(key))}</span>`;
    }

    function pct(page, [x0, y0, x1, y1]) {
        return `left:${x0 / page.w * 100}%;top:${y0 / page.h * 100}%;width:${(x1 - x0) / page.w * 100}%;height:${(y1 - y0) / page.h * 100}%`;
    }

    function toPt(page, e) {
        const r = page.el.getBoundingClientRect();
        return [round((e.clientX - r.left) / r.width * page.w), round((e.clientY - r.top) / r.height * page.h)];
    }

    function normRect([ax, ay], [bx, by]) {
        return [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)];
    }

    function hex(color) {
        const m = String(color).match(/\d+(\.\d+)?/g) || [0, 0, 0];
        return '#' + m.slice(0, 3).map(v => Math.round(Number(v)).toString(16).padStart(2, '0')).join('');
    }

    function errorText(body, fallback) {
        const code = body?.error?.code;
        if (code && code in translations.en) return t(code);
        return body?.error?.message || t(fallback);
    }

    function fullBleed(on) {
        const meta = document.querySelector('meta[name="viewport"]');
        if (!meta) return;
        meta.dataset.original ??= meta.content;
        meta.content = on ? `${meta.dataset.original}, viewport-fit=cover` : meta.dataset.original;
    }

    function compact() {
        return window.matchMedia('(max-width: 760px)').matches;
    }

    function postJson(url, body) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
            .then(async res => ({ status: res.status, body: await res.json().catch(() => ({})) }))
            .catch(() => ({ status: 0, body: { error: { code: 'err_connection' } } }));
    }

    function markHiddenTools() {
        const { scrollLeft, scrollWidth, clientWidth } = els.tools;
        els.tools.classList.toggle('more-before', scrollLeft > 4);
        els.tools.classList.toggle('more-after', scrollLeft + clientWidth < scrollWidth - 4);
    }

    function init() {
        if (els) return;
        els = {
            root: $('pdfEditor'), title: $('peTitle'), status: $('peStatus'), close: $('peClose'),
            undo: $('peUndo'), redo: $('peRedo'), zoomIn: $('peZoomIn'), zoomOut: $('peZoomOut'), zoomValue: $('peZoomValue'),
            save: $('peSave'), scroll: $('peScroll'), pages: $('pePages'), dock: $('peDock'), pill: $('pePagePill'),
            context: $('peContext'), tools: $('peTools'), imageInput: $('peImageInput'), notice: $('peNotice'),
            pagesBtn: $('pePagesBtn'), panel: $('pePanel'), thumbs: $('peThumbs'), sheet: $('peSheet'), translateBtn: $('peTranslateBtn'),
            backdrop: $('peBackdrop'), panelClose: $('pePanelClose'), moreBtn: $('peMoreBtn'),
            side: $('peSide'), agentBtn: $('peAgentBtn'), activityBtn: $('peActivityBtn')
        };
        els.tools.innerHTML = TOOLS.map(tool => `
            <button type="button" class="pe-tool" data-tool="${tool}">
                ${icon(tool)}${label(`pe_tool_${tool}`)}
            </button>
        `).join('');
        els.tools.addEventListener('scroll', markHiddenTools, { passive: true });
        new ResizeObserver(markHiddenTools).observe(els.tools);
        els.tools.addEventListener('click', e => {
            const btn = e.target.closest('[data-tool]');
            if (btn) setTool(btn.dataset.tool);
        });
        els.close.addEventListener('click', () => close());
        els.save.addEventListener('click', save);
        els.undo.addEventListener('click', undo);
        els.redo.addEventListener('click', redo);
        els.zoomIn.addEventListener('click', () => setZoom(s.zoom * 1.25));
        els.zoomOut.addEventListener('click', () => setZoom(s.zoom / 1.25));
        els.zoomValue.addEventListener('click', () => setZoom(1));
        els.context.addEventListener('pointerdown', e => {
            if (!(e.target instanceof Element) || !e.target.closest('select, input, textarea')) e.preventDefault();
        });
        els.context.addEventListener('click', onContextClick);
        els.notice.addEventListener('click', onNoticeClick);
        els.pagesBtn.addEventListener('click', () => togglePanel());
        els.panelClose.addEventListener('click', () => togglePanel(false));
        els.moreBtn.addEventListener('click', () => s && toggleSheet('menu'));
        els.backdrop.addEventListener('click', () => closeSheet());
        els.sheet.addEventListener('pointerdown', onSheetGrab);
        els.translateBtn.addEventListener('click', () => s && toggleSheet('translate'));
        els.sheet.addEventListener('click', onSheetClick);
        els.sheet.addEventListener('change', onSheetChange);
        els.sheet.addEventListener('input', e => {
            if (e.target.matches('[data-sign="name"]')) {
                s.sign.name = e.target.value;
                els.sheet.querySelectorAll('.pe-sig-font').forEach(el => { el.textContent = s.sign.name || t('pe_sig_name'); });
            }
        });
        els.sheet.addEventListener('keydown', e => {
            if (e.key === 'Enter' && e.target.matches('[data-find="query"]')) {
                e.preventDefault();
                runSearch();
            }
        });
        els.thumbs.addEventListener('click', onThumbClick);
        if (window.Sortable) {
            Sortable.create(els.thumbs, {
                animation: 150, ghostClass: 'pe-thumb-ghost', filter: 'button', preventOnFilter: false, forceFallback: true,
                onEnd: e => {
                    if (!s || e.oldIndex === e.newIndex) return;
                    pushOp({ type: 'page', action: 'move', page: Number(e.item.dataset.id), to: e.newIndex });
                }
            });
        }
        els.context.addEventListener('change', onContextChange);
        els.pages.addEventListener('pointerdown', onPointerDown);
        els.pages.addEventListener('click', e => {
            const button = e.target.closest('.pe-page-reocr');
            if (button && s) reOcr(Number(button.closest('.pe-page').dataset.page));
        });
        els.pages.addEventListener('click', onClick);
        els.pages.addEventListener('change', onWidgetChange);
        els.scroll.addEventListener('scroll', () => {
            if (s && !s.scrollFrame) s.scrollFrame = requestAnimationFrame(() => { s && (s.scrollFrame = 0); onScroll(); });
        }, { passive: true });
        els.scroll.addEventListener('touchstart', onTouchStart, { passive: true });
        els.scroll.addEventListener('touchmove', onTouchMove, { passive: false });
        els.scroll.addEventListener('touchend', onTouchEnd, { passive: true });
        els.scroll.addEventListener('touchcancel', onTouchEnd, { passive: true });
        els.scroll.addEventListener('wheel', onWheel, { passive: false });
        els.imageInput.addEventListener('change', onImagePicked);
        window.addEventListener('pointermove', onPointerMove);
        window.addEventListener('pointerup', onPointerUp);
        window.addEventListener('pointercancel', () => cancelDrag());
        window.addEventListener('resize', () => s && layoutPages());
        window.visualViewport?.addEventListener('resize', updateKeyboard);
        window.visualViewport?.addEventListener('scroll', updateKeyboard);
        document.addEventListener('keydown', onKeyDown);
        document.addEventListener('languagechange', () => s && (renderContext(), updateStatus(), renderBanner(), renderSheet(), renderThumbs()));
    }

    async function open(file, { onSave, ops } = {}) {
        init();
        s = {
            fileId: file.file_id, ops: Array.isArray(ops) ? ops.slice() : [], redo: [], zoom: 1, tool: 'edit', pages: [], selection: null, editor: null,
            drag: null, gesture: null, reselect: null, imageTarget: null, note: null, fonts: {}, onSave,
            banner: null, dismissed: new WeakSet(), digest: null, draftTimer: 0, keepalive: 0, restoring: false,
            group: 0, nudge: null, clipboard: null, pasteCount: 0, current: 0, suppressClick: false, sheet: null,
            find: { query: '', whole: false, kinds: new Set(), matches: null, off: new Set(), truncated: false, busy: false, version: 0 }, loadError: null,
            scans: new Set(), scansDismissed: new Set(), translateScope: 'document', ai: { status: null, busy: false, result: null, language: defaultLanguage() },
            translation: null, place: null, sign: { tab: 'draw', color: INK[0], font: 0, name: '', image: null, keep: true, pad: null },
            opts: { ink: INK[1], mark: MARKS[0], width: WIDTHS[1], markup: 'highlight', shape: 'rect', textColor: INK[0], textSize: 12 }
        };
        els.title.textContent = file.filename;
        togglePanel(false);
        els.pages.innerHTML = '';
        els.root.classList.remove('hidden');
        document.body.classList.add('pe-open');
        fullBleed(true);
        setTool('edit');
        updateHistory();
        const session = s;
        try {
            const { body } = await postJson('/api/pdf/edit/pages', { file_id: s.fileId });
            if (s !== session) return;
            if (!body.success) throw new Error(errorText(body, 'pdf_err_failed'));
            s.digest = body.data.digest;
            s.scans = new Set(body.data.scans || []);
            buildPages(body.data.pages);
            emit('open', { ...bridge.session(), unread: body.data.unread || [] });
            s.keepalive = setInterval(keepAlive, KEEPALIVE_MS);
            if (s.ops.length) storeDraft();
            else offerDraft();
        } catch (err) {
            Toast.error(err.message);
            close(true);
        }
    }

    function keepAlive() {
        if (!s) return;
        postJson('/api/pdf/edit/keepalive', { file_id: s.fileId, images: PdfDrafts.imageIds(s.ops) }).catch(() => null);
    }

    function storeDraft() {
        if (!s?.digest || s.restoring) return;
        clearTimeout(s.draftTimer);
        const { digest, ops } = s;
        s.draftTimer = setTimeout(() => PdfDrafts.write(digest, ops), 300);
    }

    function offerDraft() {
        PdfDrafts.prune();
        const draft = PdfDrafts.read(s.digest);
        if (!draft) return;
        const time = new Date(draft.savedAt).toLocaleString(i18n.currentLang, { dateStyle: 'short', timeStyle: 'short' });
        showBanner({
            key: 'pe_draft_found', params: { time },
            actions: [
                { key: 'pe_restore', primary: true, run: () => restoreDraft(draft) },
                { key: 'pe_discard', run: () => PdfDrafts.remove(s.digest) }
            ]
        });
    }

    async function restoreDraft(draft) {
        const session = s;
        s.restoring = true;
        const uploads = new Map();
        let missing = 0;
        const ops = [];
        for (const op of draft.ops) {
            if (op.type !== 'image' || !op.file_id) {
                ops.push(op);
                continue;
            }
            if (!uploads.has(op.file_id)) uploads.set(op.file_id, reupload(op.file_id));
            const fileId = await uploads.get(op.file_id);
            if (fileId) ops.push({ ...op, file_id: fileId });
            else missing++;
        }
        if (s !== session) return;
        const last = Math.max(0, ...ops.map(op => op.g || 0));
        s.ops.forEach(op => { op.g += last; });
        s.restoring = false;
        s.ops = [...ops, ...s.ops];
        s.redo = [];
        s.group += last;
        applyStructure();
        contentPages(ops).forEach(touch);
        updateHistory();
        if (missing) Toast.warning(t('pe_restore_partial'));
    }

    async function reupload(fileId) {
        const blob = await PdfDrafts.getImage(fileId);
        if (!blob) return null;
        try {
            const id = await uploadImage(new File([blob], blob.name || 'image.png', { type: blob.type || 'image/png' }));
            await PdfDrafts.putImage(id, blob);
            return id;
        } catch (err) {
            return null;
        }
    }

    function editorChanged(ed) {
        if (!ed) return false;
        const runs = serialize(ed);
        const align = ed.box.style.textAlign || 'left';
        return JSON.stringify(runs) !== ed.initial || !!ed.dx || !!ed.dy || ed.box.dataset.family !== ed.family || align !== ed.align;
    }

    async function close(force) {
        if (!s) return;
        if (!force && (s.ops.length || editorChanged(s.editor))) {
            if (!await OmniDialog.confirm(t('pe_discard_confirm'), { action: 'dialog_discard', danger: true }) || !s) return;
            if (s.digest) PdfDrafts.remove(s.digest);
            clearTimeout(s.draftTimer);
        }
        finishText(false);
        clearTimeout(s.zoomTimer);
        clearInterval(s.keepalive);
        hideBanner();
        closeSheet();
        side(false);
        s = null;
        emit('close');
        els.pages.innerHTML = '';
        els.root.classList.add('hidden');
        document.body.classList.remove('pe-open');
        fullBleed(false);
    }

    function digitalOp() {
        return [...s.ops].reverse().find(op => op.type === 'digital_sign') || null;
    }

    function renderDigital(page) {
        if (!page?.layer) return;
        page.layer.querySelectorAll('.pe-dsig').forEach(el => el.remove());
        const op = digitalOp();
        if (op?.page === page.i) page.layer.insertAdjacentHTML('beforeend', `<div class="pe-dsig" style="${pct(page, op.rect)}">${escapeHtml(t('pe_digital_sign'))}</div>`);
    }

    function save() {
        if (!s) return;
        finishText(true);
        if (undecidedCovers().length) return s.sheet === 'cover' || toggleSheet('cover');
        if (digitalOp() && s.order.includes(digitalOp().page)) return toggleSheet('certificate');
        commit();
    }

    function meets([ax0, ay0, ax1, ay1], [bx0, by0, bx1, by1]) {
        return ax0 < bx1 && bx0 < ax1 && ay0 < by1 && by0 < ay1;
    }

    function undecidedCovers() {
        return s.ops.filter(op => {
            if (op.type !== 'whiteout' || op.erase !== undefined || !s.order.includes(op.page)) return false;
            const data = s.pages[op.page]?.data;
            return !data || [...data.blocks.flatMap(block => block.lines), ...data.images].some(item => meets(op.rect, item.bbox));
        });
    }

    function coverSheet() {
        return `${sheetHead('pe_cover_title')}
            <p>${escapeHtml(t('pe_cover_text', { count: undecidedCovers().length }))}</p>
            <div class="pe-sheet-row">
                <button type="button" class="btn btn-primary btn-small" data-cover="erase">${escapeHtml(t('pe_cover_erase'))}</button>
                <button type="button" class="btn btn-ghost btn-small" data-cover="keep">${escapeHtml(t('pe_cover_keep'))}</button>
            </div>`;
    }

    function decideCovers(erase) {
        undecidedCovers().forEach(op => { op.erase = erase; });
        closeSheet();
        save();
    }

    function commit(extra) {
        const ops = s.ops.slice();
        const onSave = s.onSave;
        committedDigest = s.digest;
        if (!ops.length) return close(true);
        close(true);
        onSave?.(ops, extra);
    }

    function certificateSheet() {
        const op = digitalOp();
        return `${sheetHead('pe_cert_title')}
            <label>${escapeHtml(t('pe_cert_file'))}</label>
            <input type="file" data-cert="file" accept=".p12,.pfx,application/x-pkcs12">
            <input type="password" data-cert="password" autocomplete="off" placeholder="${escapeHtml(t('pe_cert_password'))}" aria-label="${escapeHtml(t('pe_cert_password'))}">
            <input type="text" data-cert="reason" value="${escapeHtml(op?.reason || '')}" placeholder="${escapeHtml(t('pe_cert_reason'))}" aria-label="${escapeHtml(t('pe_cert_reason'))}">
            <input type="text" data-cert="location" value="${escapeHtml(op?.location || '')}" placeholder="${escapeHtml(t('pe_cert_location'))}" aria-label="${escapeHtml(t('pe_cert_location'))}">
            <p class="pe-muted">${escapeHtml(t('pe_cert_note'))}</p>
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-cert="sign">${icon('shield')} ${escapeHtml(t('pe_cert_sign'))}</button></div>`;
    }

    async function signAndSave(button) {
        const file = els.sheet.querySelector('[data-cert="file"]').files[0];
        if (!file) return Toast.info(t('pe_cert_missing'));
        const form = new FormData();
        form.append('file', file);
        form.append('password', els.sheet.querySelector('[data-cert="password"]').value);
        button.disabled = true;
        const session = s;
        const body = await fetch('/api/pdf/edit/certificate', { method: 'POST', body: form }).then(r => r.json()).catch(() => ({}));
        if (s !== session) return;
        button.disabled = false;
        if (!body.success) return Toast.error(errorText(body, 'err_cert_invalid'));
        const op = digitalOp();
        if (!op) return closeSheet();
        op.reason = els.sheet.querySelector('[data-cert="reason"]').value.trim();
        op.location = els.sheet.querySelector('[data-cert="location"]').value.trim();
        closeSheet();
        commit({ cert_id: body.data.cert_id });
    }

    function makePage(i, w, h) {
        const el = document.createElement('div');
        el.className = 'pe-page';
        el.dataset.page = i;
        el.innerHTML = `<img class="pe-img" alt=""><div class="pe-layer"></div><svg class="pe-live" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"></svg><span class="pe-spinner"></span>`;
        els.pages.appendChild(el);
        return { i, w, h, failed: null, el, img: el.querySelector('.pe-img'), layer: el.querySelector('.pe-layer'), svg: el.querySelector('.pe-live'), data: null, rev: 0, loadedRev: -1, loadedWidth: 0, token: 0, visible: false };
    }

    function syncReOcr(page) {
        const button = page.el.querySelector('.pe-page-reocr');
        const show = scanCandidate(page);
        if (show && !button) {
            page.el.insertAdjacentHTML('beforeend', `<button type="button" class="pe-page-reocr" title="${escapeHtml(t('pe_reocr'))}" data-i18n-title="pe_reocr">${icon('rescan')}<span data-i18n="pe_reocr">${escapeHtml(t('pe_reocr'))}</span></button>`);
        } else if (!show && button) {
            button.remove();
        }
    }

    function buildPages(sizes) {
        s.base = sizes.length;
        s.pages = sizes.map(([w, h], i) => makePage(i, w, h));
        s.pages.forEach(syncReOcr);
        applyStructure();
        requestAnimationFrame(onScroll);
    }

    function structure() {
        const order = s.pages.slice(0, s.base).map(page => page.i);
        const rotation = {};
        const blanks = {};
        s.ops.forEach(op => {
            if (op.type !== 'page') return;
            const at = order.indexOf(op.page);
            if (op.action === 'insert' && at < 0 && op.page === s.base + Object.keys(blanks).length) {
                blanks[op.page] = op.size;
                order.splice(clamp(op.to, 0, order.length), 0, op.page);
            } else if (at < 0) {
                return;
            } else if (op.action === 'delete' && order.length > 1) {
                order.splice(at, 1);
            } else if (op.action === 'move') {
                order.splice(at, 1);
                order.splice(clamp(op.to, 0, order.length), 0, op.page);
            } else if (op.action === 'rotate') {
                rotation[op.page] = ((rotation[op.page] || 0) + (op.angle || 90)) % 360;
            }
        });
        return { order, rotation, blanks };
    }

    function applyStructure() {
        const { order, rotation, blanks } = structure();
        Object.entries(blanks).forEach(([id, [w, h]]) => {
            const page = s.pages[id];
            if (page && page.w === w && page.h === h) return;
            if (page) page.el.remove();
            s.pages[id] = makePage(Number(id), w, h);
        });
        s.order = order;
        const shown = new Set(order);
        s.pages.forEach(page => {
            page.el.hidden = !shown.has(page.i);
            if (rotation[page.i]) page.el.dataset.rotate = rotation[page.i];
            else delete page.el.dataset.rotate;
        });
        order.forEach(id => els.pages.appendChild(s.pages[id].el));
        if (s.selection && !shown.has(s.selection.page.i)) clearSelection();
        layoutPages();
        renderThumbs();
    }

    function togglePanel(open = els.panel.classList.contains('hidden')) {
        els.panel.classList.toggle('hidden', !open);
        els.pagesBtn.setAttribute('aria-pressed', open ? 'true' : 'false');
        els.root.classList.toggle('panel-open', open);
        if (open) renderThumbs();
    }

    function thumbSrc(page) {
        if (page.img.getAttribute('src')) return page.img.src;
        return page.i < s.base ? `/api/pdf/page/${encodeURIComponent(s.fileId)}/${page.i}?w=200` : '';
    }

    function renderThumbs() {
        if (!s?.order || els.panel.classList.contains('hidden')) return;
        const { rotation } = structure();
        const single = s.order.length < 2;
        els.thumbs.innerHTML = s.order.map((id, position) => {
            const page = s.pages[id];
            const angle = rotation[id] || 0;
            const turned = angle % 180 !== 0;
            const ratio = turned ? page.h / page.w : page.w / page.h;
            const size = ratio >= 1 ? 'width:100%' : `height:100%;width:${ratio * 100}%`;
            const src = thumbSrc(page);
            return `<div class="pe-thumb ${id === s.current ? 'current' : ''}" data-id="${id}">
                <div class="pe-thumb-frame" data-thumb="go">
                    <div class="pe-thumb-page" style="${size};aspect-ratio:${page.w} / ${page.h};transform:rotate(${angle}deg) ${turned ? `scale(${Math.min(ratio, 1 / ratio)})` : ''}">${src ? `<img src="${escapeHtml(src)}" alt="" loading="lazy">` : ''}</div>
                </div>
                <div class="pe-thumb-bar">
                    <span>${position + 1}</span>
                    <button type="button" class="pe-icon-btn" data-thumb="rotate" title="${escapeHtml(t('pe_rotate_page'))}" aria-label="${escapeHtml(t('pe_rotate_page'))}">${icon('rotate')}</button>
                    ${scanCandidate(page) ? `<button type="button" class="pe-icon-btn" data-thumb="reocr" title="${escapeHtml(t('pe_reocr'))}" aria-label="${escapeHtml(t('pe_reocr'))}">${icon('rescan')}</button>` : ''}
                    <button type="button" class="pe-icon-btn" data-thumb="insert" title="${escapeHtml(t('pe_insert_blank'))}" aria-label="${escapeHtml(t('pe_insert_blank'))}">${icon('plus')}</button>
                    <button type="button" class="pe-icon-btn" data-thumb="delete" title="${escapeHtml(t('pe_delete_page'))}" aria-label="${escapeHtml(t('pe_delete_page'))}" ${single ? 'disabled' : ''}>${icon('trash')}</button>
                </div>
            </div>`;
        }).join('');
    }

    function scanCandidate(page) {
        if (!page) return false;
        if (page.data && 'ocr_able' in page.data) return page.data.ocr_able;
        return s.scans.has(page.i);
    }

    async function reOcr(id) {
        const page = s.pages[id];
        if (!page) return;
        const session = s;
        const fresh = page.data && page.loadedRev === page.rev && 'ocr_able' in page.data;
        const layout = fresh ? page.data : await pageLayout(id);
        if (s !== session) return;
        if (!layout) return Toast.error(t('err_connection'));
        if (layout.ocr_pending) return Toast.info(t('pe_scan_wait'));
        if (!layout.ocr_able) {
            Toast.info(t('pe_reocr_unavailable'));
            renderThumbs();
            return;
        }
        const edits = new Set(s.ops.filter(op => op.page === id && op.type === 'text').map(op => op.g)).size;
        if (edits && !await OmniDialog.confirm(t('pe_reocr_confirm', { count: edits }))) return;
        if (s !== session) return;
        pushOp({ type: 'ocr', page: id, force: true, retry: Date.now() });
        Toast.info(t('pe_scan_wait'));
    }

    function onThumbClick(e) {
        const action = e.target.closest('[data-thumb]')?.dataset.thumb;
        const thumb = e.target.closest('.pe-thumb');
        if (!s || !action || !thumb) return;
        const id = Number(thumb.dataset.id);
        const position = s.order.indexOf(id);
        if (action === 'go') {
            if (compact()) togglePanel(false);
            s.pages[id].el.scrollIntoView({ behavior: compact() ? 'auto' : 'smooth', block: 'start' });
        } else if (action === 'rotate') {
            pushOp({ type: 'page', action: 'rotate', page: id, angle: 90 });
        } else if (action === 'reocr') {
            reOcr(id);
        } else if (action === 'delete' && s.order.length > 1) {
            pushOp({ type: 'page', action: 'delete', page: id });
        } else if (action === 'insert') {
            const page = s.pages[id];
            const blank = s.base + s.ops.filter(op => op.type === 'page' && op.action === 'insert').length;
            pushOp({ type: 'page', action: 'insert', page: blank, to: position + 1, size: [page.w, page.h] });
        }
    }

    function onScroll() {
        if (!s || !s.pages.length) return;
        const view = els.scroll.getBoundingClientRect();
        const order = s.order || [];
        let current = order[0] ?? 0;
        order.forEach(id => {
            const page = s.pages[id];
            const r = page.el.getBoundingClientRect();
            if (r.top <= view.top + view.height / 2) current = page.i;
            page.visible = r.bottom > view.top - 800 && r.top < view.bottom + 800;
            if (page.visible) ensure(page);
            else if ((r.bottom < view.top - 3000 || r.top > view.bottom + 3000) && page.img.hasAttribute('src') && s.editor?.page !== page) unload(page);
        });
        if (current !== s.current) {
            s.current = current;
            emit('page', { pageId: current });
            const scope = s.sheet === 'translate' && els.sheet.querySelector('[data-act="translate-scope"][data-value="page"]');
            if (scope) scope.textContent = t('pe_translate_page', { page: pageNumber(current) });
            els.thumbs.querySelectorAll('.pe-thumb').forEach(el => el.classList.toggle('current', Number(el.dataset.id) === current));
        }
        els.pill.textContent = `${order.indexOf(current) + 1} / ${order.length}`;
    }

    function unload(page) {
        page.img.removeAttribute('src');
        page.el.classList.remove('loading');
        page.inflight = null;
        page.failed = null;
        page.token++;
        page.loadedWidth = 0;
        page.loadedRev = -1;
        page.canvas = null;
    }

    function baseWidth() {
        const pad = window.innerWidth < 640 ? 16 : 64;
        return Math.max(200, Math.min(els.scroll.clientWidth - pad, 1000));
    }

    function layoutPages() {
        const width = baseWidth() * s.zoom;
        s.pages.forEach(page => {
            page.el.style.width = `${width}px`;
            page.el.style.aspectRatio = `${page.w} / ${page.h}`;
            page.el.style.setProperty('--pp', width / page.w);
        });
        els.zoomValue.textContent = `${Math.round(s.zoom * 100)}%`;
        clearTimeout(s.zoomTimer);
        s.zoomTimer = setTimeout(onScroll, 250);
    }

    function setZoom(zoom, focus) {
        if (!s) return;
        zoom = clamp(zoom, MIN_ZOOM, MAX_ZOOM);
        if (Math.abs(zoom - s.zoom) < 0.001) return;
        const rect = els.scroll.getBoundingClientRect();
        const fx = (focus?.x ?? rect.left + rect.width / 2) - rect.left;
        const fy = (focus?.y ?? rect.top + rect.height / 2) - rect.top;
        const ratio = zoom / s.zoom;
        const left = els.scroll.scrollLeft + fx;
        const top = els.scroll.scrollTop + fy;
        s.zoom = zoom;
        layoutPages();
        els.scroll.scrollLeft = left * ratio - fx;
        els.scroll.scrollTop = top * ratio - fy;
    }

    function neededWidth(page) {
        return Math.min(3000, Math.round(page.el.clientWidth * Math.min(window.devicePixelRatio || 1, 2.5)));
    }

    function ensure(page) {
        if (page.failed === page.rev) return;
        const need = neededWidth(page) * 0.85;
        if (page.inflight && page.inflight.rev === page.rev && page.inflight.width >= need) return;
        if (page.loadedRev !== page.rev || page.loadedWidth < need) request(page);
    }

    async function request(page) {
        const token = ++page.token;
        const rev = page.rev;
        const width = neededWidth(page);
        const sent = opsFor(page.i);
        page.inflight = { rev, width };
        page.el.classList.add('loading');
        const { status, body } = await postJson('/api/pdf/edit/page', { file_id: s.fileId, page: page.i, ops: sent, width });
        if (!s || token !== page.token) return;
        page.inflight = null;
        if (!body.success) return onPageError(page, status, body);
        s.loadError = null;
        const data = body.data;
        if (data.ocr_pending) {
            setTimeout(() => {
                if (s && token === page.token && page.visible) request(page);
            }, 2500);
            return;
        }
        const probe = new Image();
        probe.src = data.image;
        await Promise.race([probe.decode().catch(() => {}), new Promise(r => setTimeout(r, 1500))]);
        if (!s || token !== page.token) return;
        page.img.src = data.image;
        page.data = data;
        page.loadedRev = rev;
        page.loadedWidth = width;
        page.canvas = null;
        page.el.classList.remove('loading');
        page.el.classList.toggle('stale', page.loadedRev !== page.rev);
        page.svg.innerHTML = '';
        renderLayer(page);
        emit('preview', { pageId: page.i, layout: data });
        const thumb = els.thumbs.querySelector(`.pe-thumb[data-id="${page.i}"] .pe-thumb-page`);
        if (thumb) thumb.innerHTML = `<img src="${escapeHtml(data.image)}" alt="">`;
        if (thumb && scanCandidate(page) !== !!thumb.closest('.pe-thumb').querySelector('[data-thumb="reocr"]')) renderThumbs();
        syncReOcr(page);
        if (data.scanned && !s.banner && !s.scansDismissed.has(page.i) && !s.ops.some(op => op.type === 'ocr' && op.page === page.i)) offerOcr(page);
        Object.keys(data.overflow || {}).forEach(i => {
            const op = sent[Number(i)];
            if (op && !op.fit && !s.dismissed.has(op) && s.ops.includes(op)) offerFit(op);
        });
    }

    function onPageError(page, status, body) {
        const session = s;
        const rev = page.rev;
        const message = status === 404 ? t('pdf_expired') : errorText(body, 'err_connection');
        page.el.classList.remove('loading');
        page.failed = rev;
        if (s.loadError !== message) Toast.error(message);
        s.loadError = message;
        if (status && status < 500) return;
        setTimeout(() => {
            if (s !== session || page.failed !== rev) return;
            page.failed = null;
            if (page.visible) ensure(page);
        }, RETRY_MS);
    }

    function offerOcr(page) {
        showBanner({
            key: 'pe_scan_detected', scan: page.i,
            actions: [{ key: 'pe_scan_ocr', primary: true, run: () => {
                Toast.info(t('pe_scan_wait'));
                pushOp({ type: 'ocr', page: page.i });
            } }],
            dismiss: () => s.scansDismissed.add(page.i)
        });
    }

    function offerFit(op) {
        showBanner({
            key: 'pe_overflow', op,
            actions: [{ key: 'pe_fit', primary: true, run: () => { op.fit = true; touch(op.page); storeDraft(); } }],
            dismiss: () => s.dismissed.add(op)
        });
    }

    function showBanner(banner) {
        s.banner = banner;
        renderBanner();
    }

    function renderBanner() {
        const banner = s?.banner;
        els.notice.classList.toggle('hidden', !banner);
        if (!banner) return;
        els.notice.innerHTML = `${icon('warning')}<span>${escapeHtml(t(banner.key, banner.params))}</span>${banner.actions.map((action, i) => `
            <button type="button" class="pe-chip ${action.primary ? 'active' : ''}" data-notice="${i}">${escapeHtml(t(action.key))}</button>
        `).join('')}<button type="button" class="pe-icon-btn" data-notice="dismiss" aria-label="${escapeHtml(t('close'))}" title="${escapeHtml(t('close'))}">${icon('close')}</button>`;
    }

    function hideBanner() {
        if (s) s.banner = null;
        els.notice.classList.add('hidden');
        els.notice.innerHTML = '';
    }

    function onNoticeClick(e) {
        const action = e.target.closest('[data-notice]')?.dataset.notice;
        const banner = s?.banner;
        if (!action || !banner) return;
        hideBanner();
        if (action === 'dismiss') banner.dismiss?.();
        else banner.actions[Number(action)]?.run();
    }

    function opsFor(index) {
        const blank = index >= s.base;
        return s.ops.filter(op => op.page === index || (blank && op.type === 'page' && op.action === 'insert'));
    }

    function contentPages(ops) {
        return new Set(ops.filter(op => op.type !== 'page' || op.action === 'insert').map(op => op.page));
    }

    function touch(index) {
        const page = s.pages[index];
        if (!page) return;
        page.rev++;
        page.el.classList.add('stale');
        if (page.visible) ensure(page);
    }

    function forgetMatches(ops) {
        const f = s.find;
        if (!ops.some(op => MOVES_TEXT.includes(op.type))) return;
        f.version++;
        if (!f.matches) return;
        f.query = els.sheet.querySelector('[data-find="query"]')?.value ?? f.query;
        f.matches = null;
        s.pages.forEach(renderHits);
        renderSheet();
    }

    function pushOps(ops) {
        if (!ops.length) return;
        const g = ++s.group;
        ops.forEach(op => {
            op.g = g;
            s.ops.push(op);
        });
        s.redo = [];
        forgetMatches(ops);
        if (ops.some(op => op.type === 'page')) applyStructure();
        contentPages(ops).forEach(touch);
        updateHistory();
    }

    function pushOp(op) {
        pushOps([op]);
    }

    function takeGroup(list) {
        const last = list[list.length - 1];
        if (!last) return [];
        let start = list.length - 1;
        while (last.g !== undefined && start > 0 && list[start - 1].g === last.g) start--;
        return list.splice(start);
    }

    function undo() {
        if (!s) return;
        finishText(true);
        const group = takeGroup(s.ops);
        if (!group.length) return;
        s.redo.push(group);
        forgetMatches(group);
        clearSelection();
        if (group.some(op => op.type === 'page')) applyStructure();
        contentPages(group).forEach(touch);
        updateHistory();
    }

    function redo() {
        if (!s) return;
        finishText(true);
        const group = s.redo.pop();
        if (!group) return;
        s.ops.push(...group);
        forgetMatches(group);
        clearSelection();
        if (group.some(op => op.type === 'page')) applyStructure();
        contentPages(group).forEach(touch);
        updateHistory();
    }

    function changeCount() {
        return new Set(s.ops.map((op, i) => op.g ?? `op${i}`)).size;
    }

    function updateHistory() {
        if (s.banner?.op && !s.ops.includes(s.banner.op)) hideBanner();
        if (s.banner?.scan !== undefined && s.ops.some(op => op.type === 'ocr' && op.page === s.banner.scan)) hideBanner();
        storeDraft();
        emit('ops', { ops: bridge.ops() });
        els.undo.disabled = !s.ops.length;
        els.redo.disabled = !s.redo.length;
        updateStatus();
    }

    function updateStatus() {
        if (s.ops.length) i18n.set(els.status, 'pe_changes', { count: changeCount() });
        else i18n.set(els.status, 'pe_no_changes');
    }

    function updateKeyboard() {
        const vv = window.visualViewport;
        if (!vv || !s) return;
        const keyboard = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
        els.root.style.setProperty('--kb', `${keyboard}px`);
        els.root.classList.toggle('keyboard', keyboard > 80);
    }

    function renderLayer(page) {
        const data = page.data;
        if (!data) return;
        const keep = [...page.layer.children].filter(el => el === s.editor?.wrap || el.classList.contains('pe-note-pop'));
        const parts = [];
        data.images.forEach((image, i) => parts.push(`<div class="pe-obj pe-image ${image.movable === false ? '' : 'movable'}" data-img="${i}" style="${pct(page, image.bbox)}"></div>`));
        data.blocks.forEach((block, i) => parts.push(`<div class="pe-block" data-b="${i}" style="${pct(page, block.bbox)}"></div>`));
        data.annots.forEach((annot, i) => parts.push(`<div class="pe-obj pe-annot ${annot.movable ? 'movable' : ''}" data-an="${i}" style="${pct(page, annot.rect)}"></div>`));
        data.widgets.forEach((widget, i) => parts.push(widgetHtml(page, widget, i)));
        page.layer.innerHTML = parts.join('');
        keep.forEach(el => page.layer.appendChild(el));
        data.widgets.forEach((widget, i) => {
            const input = page.layer.querySelector(`[data-w="${i}"]`);
            if (!input) return;
            if (widget.kind === 'checkbox' || widget.kind === 'radio') input.checked = !!widget.value;
            else input.value = widget.value ?? '';
        });
        renderHits(page);
        renderDigital(page);
        renderFocus(page);
        if (s.reselect?.page === page.i) {
            const target = s.reselect;
            s.reselect = null;
            const items = target.items.map(({ kind, rect }) => {
                const list = kind === 'image' ? data.images.map(x => x.bbox) : data.annots.map(x => x.rect);
                return { kind, index: list.findIndex(r => sameRect(r, rect)) };
            }).filter(item => item.index >= 0);
            select(page, items);
            if (target.nudge && s.nudge === target.nudge) s.nudge.selection = s.selection;
        } else if (s.selection?.page === page) {
            clearSelection();
        }
    }

    function widgetHtml(page, widget, i) {
        const style = `${pct(page, widget.rect)};font-size:calc(var(--pp) * ${Math.min(14, Math.max(7, (widget.rect[3] - widget.rect[1]) * 0.62))}px)`;
        const attrs = `class="pe-widget" data-w="${i}" style="${style}" ${widget.readonly ? 'disabled' : ''} aria-label="${escapeHtml(widget.name)}"`;
        if (widget.kind === 'radio') return `<input type="radio" name="pe-radio-${page.i}-${escapeHtml(widget.name)}" ${attrs}>`;
        if (widget.kind === 'checkbox') return `<input type="checkbox" ${attrs}>`;
        if (widget.kind === 'combo' || widget.kind === 'list') {
            const options = widget.options.map(o => {
                const value = Array.isArray(o) ? o[0] : o;
                const text = Array.isArray(o) ? o[1] : o;
                return `<option value="${escapeHtml(value)}">${escapeHtml(text)}</option>`;
            }).join('');
            return `<select data-native ${attrs}><option value=""></option>${options}</select>`;
        }
        if (widget.multiline) return `<textarea ${attrs}></textarea>`;
        return `<input type="text" ${attrs}>`;
    }

    function onWidgetChange(e) {
        const input = e.target.closest?.('.pe-widget');
        if (!input || !s) return;
        const page = pageOf(input);
        const widget = page.data.widgets[Number(input.dataset.w)];
        const value = input.type === 'checkbox' || input.type === 'radio' ? input.checked : input.value;
        if (widget.kind === 'radio') page.data.widgets.forEach(w => { if (w.kind === 'radio' && w.name === widget.name) w.value = false; });
        widget.value = value;
        pushOp({ type: 'form', page: page.i, name: widget.name, rect: widget.rect, value });
    }

    function pageOf(el) {
        const pageEl = el.closest('.pe-page');
        return pageEl ? s.pages[Number(pageEl.dataset.page)] : null;
    }

    function setTool(tool) {
        if (!s) return;
        finishText(true);
        clearSelection();
        closeNote();
        if (tool !== 'redact' && tool !== 'sign') closeSheet();
        if (tool !== 'sign') s.place = null;
        s.tool = tool;
        els.tools.querySelectorAll('[data-tool]').forEach(btn => {
            const active = btn.dataset.tool === tool;
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
        els.root.dataset.tool = tool;
        renderContext();
    }

    function chip(act, content, { value = '', active = false, title = '' } = {}) {
        return `<button type="button" class="pe-chip ${active ? 'active' : ''}" data-act="${act}" data-value="${escapeHtml(value)}" ${title ? `data-i18n-title="${title}" title="${escapeHtml(t(title))}" aria-label="${escapeHtml(t(title))}"` : ''}>${content}</button>`;
    }

    function swatches(act, colors, current) {
        return `<div class="pe-swatches">${colors.map(c => `<button type="button" class="pe-swatch ${c === current ? 'active' : ''}" data-act="${act}" data-value="${c}" style="--c:${c}" aria-label="${c}"></button>`).join('')}</div>`;
    }

    function widths(current) {
        return `<div class="pe-swatches">${WIDTHS.map(w => `<button type="button" class="pe-width ${w === current ? 'active' : ''}" data-act="width" data-value="${w}" aria-label="${w}"><span style="height:${Math.max(1.5, w * 1.2)}px"></span></button>`).join('')}</div>`;
    }

    function hint(key) {
        return `<p class="pe-hint">${label(key)}</p>`;
    }

    function renderContext() {
        if (!s) return;
        let html = '';
        const o = s.opts;
        if (s.editor) {
            const box = s.editor.box;
            const align = box.style.textAlign || 'left';
            html = `
                ${chip('done', icon('check') + label('pe_done'), { active: true })}
                <select class="pe-select" data-act="family" aria-label="${escapeHtml(t('pe_font'))}">
                    ${FAMILIES.map(f => `<option value="${f}" ${box.dataset.family === f ? 'selected' : ''} data-i18n="pe_font_${f}">${escapeHtml(t(`pe_font_${f}`))}</option>`).join('')}
                </select>
                ${chip('bold', icon('bold'), { title: 'pe_bold' })}
                ${chip('italic', icon('italic'), { title: 'pe_italic' })}
                ${chip('smaller', icon('smaller'), { title: 'pe_smaller' })}
                ${chip('larger', icon('larger'), { title: 'pe_larger' })}
                ${chip('align', icon(align), { title: 'pe_align' })}
                ${swatches('fore', INK, null)}
                ${window.EyeDropper ? chip('eyedropper', icon('eyedropper'), { title: 'pe_eyedropper' }) : ''}
                ${chip('ai', icon('sparkles') + label('pe_ai'), { active: s.sheet === 'ai' })}
                ${chip('delete-text', icon('trash'), { title: 'pe_delete' })}
            `;
        } else if (s.selection) {
            const { page, items } = s.selection;
            const actions = `${chip('duplicate', icon('duplicate'), { title: 'pe_duplicate' })}${chip('delete-object', icon('trash') + label('pe_delete'))}`;
            if (items.length > 1) {
                html = `<span class="pe-count">${escapeHtml(t('pe_selected', { count: items.length }))}</span>${actions}`;
            } else if (items[0].kind === 'image') {
                html = `${chip('replace-image', icon('replace') + label('pe_replace'))}${actions}`;
            } else {
                const annot = itemData(page, items[0]);
                const text = annot.text ? `<p class="pe-note-text">${escapeHtml(annot.text)}</p>` : '';
                html = `${text}${actions}`;
            }
        } else if (s.tool === 'markup') {
            html = MARKUP_KINDS.map(k => chip('markup', label(`pe_markup_${k}`), { value: k, active: o.markup === k })).join('') + swatches('mark', MARKS, o.mark);
        } else if (s.tool === 'draw') {
            html = swatches('ink', INK, o.ink) + widths(o.width);
        } else if (s.tool === 'shape') {
            html = SHAPES.map(k => chip('shape', label(`pe_shape_${k}`), { value: k, active: o.shape === k })).join('') + swatches('ink', INK, o.ink) + widths(o.width);
        } else if (s.tool === 'sign') {
            const active = key => s.place?.key === key;
            const saved = PdfSign.list().map(item => chip('place', `<img src="${escapeHtml(item.url)}" alt="">`, { value: `sig:${item.id}`, active: active(`sig:${item.id}`) })).join('');
            html = hint(s.place?.key === 'digital' ? 'pe_hint_digital' : s.place ? 'pe_hint_place' : 'pe_hint_sign') + saved
                + chip('new-signature', icon('plus') + label('pe_new_signature'), { active: s.sheet === 'sign' })
                + chip('place', icon('date'), { value: 'date', active: active('date'), title: 'pe_date' })
                + chip('place', icon('check'), { value: 'check', active: active('check'), title: 'pe_check' })
                + chip('place', icon('cross'), { value: 'cross', active: active('cross'), title: 'pe_cross' })
                + chip('place', icon('shield') + label('pe_digital_sign'), { value: 'digital', active: active('digital') });
        } else if (s.tool === 'redact') {
            const cleanup = sanitizeOp();
            html = hint('pe_hint_redact') + chip('open-find', label('pe_find_redact'), { active: s.sheet === 'find' })
                + chip('open-sanitize', label('pe_sanitize'), { active: s.sheet === 'sanitize' || !!cleanup });
        } else if (s.tool === 'text') {
            html = hint('pe_hint_text') + swatches('text-color', INK, o.textColor);
        } else {
            html = hint(`pe_hint_${s.tool}`);
        }
        els.context.innerHTML = html;
        els.context.classList.toggle('hidden', !html.trim());
        els.root.classList.toggle('editing', !!s.editor);
    }

    function onContextChange(e) {
        if (e.target.dataset.act === 'family' && s.editor) {
            s.editor.box.dataset.family = e.target.value;
            s.editor.box.focus();
        }
    }

    function onContextClick(e) {
        const btn = e.target.closest('[data-act]');
        if (!btn || !s || btn.tagName === 'SELECT') return;
        const act = btn.dataset.act;
        const value = btn.dataset.value;
        const o = s.opts;
        switch (act) {
            case 'markup': o.markup = value; break;
            case 'shape': o.shape = value; break;
            case 'mark': o.mark = value; break;
            case 'ink': o.ink = value; break;
            case 'width': o.width = Number(value); break;
            case 'text-color': o.textColor = value; o.textColorPicked = true; break;
            case 'bold': formatBox(() => document.execCommand('bold')); return;
            case 'italic': formatBox(() => document.execCommand('italic')); return;
            case 'fore': formatBox(() => document.execCommand('foreColor', false, value)); return;
            case 'eyedropper': pickColor(); return;
            case 'ai': toggleSheet('ai'); return;
            case 'smaller': resizeBox(-1); return;
            case 'larger': resizeBox(1); return;
            case 'align': {
                const box = s.editor.box;
                box.style.textAlign = ALIGNS[(ALIGNS.indexOf(box.style.textAlign || 'left') + 1) % ALIGNS.length];
                break;
            }
            case 'delete-text':
                s.editor.box.innerHTML = '';
                finishText(true);
                return;
            case 'done': finishText(true); return;
            case 'replace-image': {
                const { page, items } = s.selection;
                s.imageTarget = { replace: { page, image: page.data.images[items[0].index] } };
                els.imageInput.click();
                return;
            }
            case 'duplicate': duplicateSelection(); return;
            case 'open-find': toggleSheet('find'); return;
            case 'new-signature': toggleSheet('sign'); return;
            case 'place': choosePlacement(value); break;
            case 'open-sanitize': toggleSheet('sanitize'); return;
            case 'delete-object': deleteSelection(); return;
        }
        renderContext();
    }

    function sanitizeOp() {
        const op = [...s.ops].reverse().find(o => o.type === 'sanitize');
        return op && SANITIZE_KEYS.some(key => op.options?.[key]) ? op : null;
    }

    function toggleSheet(kind) {
        if (s.sheet === kind) return closeSheet();
        if (s.sheet) closeSheet();
        s.sheet = kind;
        if ((kind === 'ai' || kind === 'translate') && s.ai.status !== 'ok') checkAi();
        renderSheet();
        renderContext();
        els.sheet.querySelector('input[type="search"]')?.focus();
    }

    function closeSheet() {
        if (!s) return;
        s.translation?.stop();
        s.ai.result = null;
        const wasFind = s.sheet === 'find';
        s.sheet = null;
        els.sheet.classList.add('hidden');
        els.sheet.style.transform = '';
        els.sheet.innerHTML = '';
        els.backdrop.classList.add('hidden');
        els.root.classList.remove('sheet-open');
        if (wasFind) {
            s.find.matches = null;
            s.pages.forEach(renderHits);
        }
        renderContext();
    }

    function renderSheet() {
        if (!s?.sheet) return;
        els.sheet.classList.remove('hidden');
        els.backdrop.classList.remove('hidden');
        els.root.classList.add('sheet-open');
        const views = { find: findSheet, sanitize: sanitizeSheet, sign: signSheet, ai: aiSheet, translate: translateSheet, certificate: certificateSheet, cover: coverSheet, menu: menuSheet };
        els.sheet.innerHTML = views[s.sheet]();
        if (s.sheet === 'sign' && s.sign.tab === 'draw') s.sign.pad = PdfSign.pad(els.sheet.querySelector('.pe-sigpad'), () => s.sign.color);
    }

    const {
        aiSheet, checkAi, choosePlacement, defaultLanguage, findSheet, menuSheet, onSheetChange, onSheetClick,
        onSheetGrab, pageNumber, placeItem, renderHits, runSearch, sanitizeSheet, sheetHead, signSheet,
        translateSheet
    } = PdfEditorSheets({
        AI_MODES, INK, LANGUAGES, PATTERN_KINDS, RESULTS_SHOWN, SANITIZE_DEFAULTS, SANITIZE_KEYS, chip,
        clamp, closeSheet, compact, coreTask, decideCovers, errorText, icon, menuItems,
        pct, postJson, pushOp, pushOps, reOcr, renderContext, renderSheet, round,
        sanitizeOp, scanCandidate, setTool, signAndSave, swatches, togglePanel, toggleSheet, uploadImage,
        get els() { return els; },
        get s() { return s; },
        get beginText() { return beginText; },
        get finishText() { return finishText; },
        get serialize() { return serialize; },
        get spanHtml() { return spanHtml; }
    });

    const {
        clearSelection, copySelection, deleteSelection, duplicateSelection, itemData, itemMovable, itemRect, moveOp,
        nudge, paste, ready, sameRect, select, selectAll, shiftRect, showGuides,
        snapMove, snapTargets
    } = PdfEditorSelection({
        NUDGE_MERGE_MS, SNAP_PX, pct, pushOps, renderContext, round, touch, updateHistory,
        get s() { return s; }
    });

    const { cancelDrag, onClick, onPointerDown, onPointerMove, onPointerUp } = PdfEditorPointer({
        MARKS, clearSelection, closeNote, itemMovable, itemRect, moveOp, normRect, openNote,
        pageOf, pct, placeItem, pushOp, pushOps, ready, round, select,
        setTool, shiftRect, showGuides, snapMove, snapTargets, toPt, toggleSheet,
        get els() { return els; },
        get s() { return s; },
        get beginText() { return beginText; },
        get finishText() { return finishText; },
        get placeEditor() { return placeEditor; },
        get startTextMove() { return startTextMove; }
    });

    const { beginText, finishText, formatBox, pickColor, placeEditor, resizeBox, serialize, spanHtml, startTextMove } = PdfEditorText({
        FAMILY_CSS, clamp, clearSelection, closeSheet, editorChanged, hex, pushOp, renderContext,
        round, toPt,
        get s() { return s; }
    });

    function openNote(page, at) {
        closeNote();
        const pop = document.createElement('div');
        pop.className = 'pe-note-pop';
        pop.style.left = `${clamp(at[0] / page.w * 100, 0, 70)}%`;
        pop.style.top = `${at[1] / page.h * 100}%`;
        pop.innerHTML = `
            <textarea rows="3" data-i18n="pe_note_placeholder" placeholder="${escapeHtml(t('pe_note_placeholder'))}"></textarea>
            <div class="pe-note-actions">
                <button type="button" class="btn btn-ghost btn-small" data-note="cancel">${label('pe_cancel')}</button>
                <button type="button" class="btn btn-primary btn-small" data-note="add">${label('pe_note_add')}</button>
            </div>
        `;
        page.layer.appendChild(pop);
        s.note = { page, at, pop };
        pop.addEventListener('click', e => {
            const action = e.target.closest('[data-note]')?.dataset.note;
            if (action === 'add') {
                const text = pop.querySelector('textarea').value.trim();
                if (text) pushOp({ type: 'annot', page: page.i, kind: 'note', rect: [at[0], at[1], at[0] + 20, at[1] + 20], text, color: '#f59e0b' });
                closeNote();
            } else if (action === 'cancel') {
                closeNote();
            }
        });
        pop.querySelector('textarea').focus();
    }

    function closeNote() {
        if (!s?.note) return;
        s.note.pop.remove();
        s.note = null;
    }

    async function onImagePicked() {
        const file = els.imageInput.files[0];
        els.imageInput.value = '';
        const session = s;
        const target = s?.imageTarget;
        s && (s.imageTarget = null);
        if (!file || !target) return;
        try {
            const [fileId, size] = await Promise.all([uploadImage(file), imageSize(file)]);
            if (s !== session) return;
            if (target.replace) {
                const { page, image } = target.replace;
                const rect = fitInto(image.bbox, size);
                s.reselect = { page: page.i, items: [{ kind: 'image', rect }] };
                clearSelection();
                pushOp({ type: 'image', page: page.i, xref: image.xref, remove: image.bbox, rect, file_id: fileId });
            } else {
                const { page, at } = target;
                const width = Math.min(page.w * 0.4, size[0] * 0.75);
                const height = width * size[1] / size[0];
                const x0 = clamp(at[0] - width / 2, 0, page.w - width);
                const y0 = clamp(at[1] - height / 2, 0, page.h - height);
                const rect = [x0, y0, x0 + width, y0 + height].map(round);
                s.reselect = { page: page.i, items: [{ kind: 'image', rect }] };
                pushOp({ type: 'image', page: page.i, rect, file_id: fileId });
                setTool('edit');
            }
        } catch (err) {
            Toast.error(err.message || t('err_upload_failed'));
        }
    }

    function fitInto([x0, y0, x1, y1], [w, h]) {
        const scale = Math.min((x1 - x0) / w, (y1 - y0) / h);
        const nw = w * scale;
        const nh = h * scale;
        const cx = (x0 + x1) / 2;
        const cy = (y0 + y1) / 2;
        return [cx - nw / 2, cy - nh / 2, cx + nw / 2, cy + nh / 2].map(round);
    }

    async function uploadImage(file) {
        const form = new FormData();
        form.append('file', file);
        const body = await fetch('/api/upload', { method: 'POST', body: form }).then(res => res.json()).catch(() => ({}));
        if (!body.success) throw new Error(errorText(body, 'err_upload_failed'));
        PdfDrafts.putImage(body.data.file_id, file);
        return body.data.file_id;
    }

    function imageSize(file) {
        return new Promise((resolve, reject) => {
            const url = URL.createObjectURL(file);
            const img = new Image();
            img.onload = () => { resolve([img.naturalWidth || 1, img.naturalHeight || 1]); URL.revokeObjectURL(url); };
            img.onerror = () => { reject(new Error(t('err_upload_failed'))); URL.revokeObjectURL(url); };
            img.src = url;
        });
    }

    function touchInfo(e) {
        const [a, b] = e.touches;
        return { dist: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
    }

    function onTouchStart(e) {
        if (!s || e.touches.length !== 2) return;
        cancelDrag();
        const info = touchInfo(e);
        s.gesture = { dist: info.dist, zoom: s.zoom, x: info.x, y: info.y };
    }

    function onTouchMove(e) {
        if (!s?.gesture || e.touches.length !== 2) return;
        e.preventDefault();
        const info = touchInfo(e);
        setZoom(s.gesture.zoom * info.dist / s.gesture.dist, info);
        els.scroll.scrollLeft -= info.x - s.gesture.x;
        els.scroll.scrollTop -= info.y - s.gesture.y;
        s.gesture.x = info.x;
        s.gesture.y = info.y;
    }

    function onTouchEnd(e) {
        if (s?.gesture && e.touches.length < 2) setTimeout(() => s && (s.gesture = null), 50);
    }

    function onWheel(e) {
        if (!s || !(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        setZoom(s.zoom * Math.exp(-e.deltaY * 0.002), { x: e.clientX, y: e.clientY });
    }

    function onKeyDown(e) {
        if (!s || els.root.classList.contains('hidden')) return;
        const typing = e.target instanceof Element && e.target.closest('input, textarea, select, [contenteditable="true"]');
        const mod = e.ctrlKey || e.metaKey;
        if (e.key === 'Escape') {
            if (s.sheet) closeSheet();
            else if (s.editor) finishText(true);
            else if (s.note) closeNote();
            else if (s.selection) clearSelection();
            else if (s.tool !== 'edit') setTool('edit');
            return;
        }
        if (typing) return;
        const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        if (arrows[e.key] && s.selection) {
            e.preventDefault();
            const step = e.shiftKey ? 10 : 1;
            nudge(arrows[e.key][0] * step, arrows[e.key][1] * step);
            return;
        }
        const key = e.key.toLowerCase();
        if (mod && key === 'c' && s.selection) {
            e.preventDefault();
            copySelection();
            return;
        }
        if (mod && key === 'v' && s.clipboard) {
            e.preventDefault();
            paste();
            return;
        }
        if (mod && key === 'd' && s.selection) {
            e.preventDefault();
            duplicateSelection();
            return;
        }
        if (mod && key === 'a' && s.tool === 'edit') {
            e.preventDefault();
            selectAll();
            return;
        }
        if (mod && e.key.toLowerCase() === 'z') {
            e.preventDefault();
            e.shiftKey ? redo() : undo();
        } else if (mod && e.key.toLowerCase() === 'y') {
            e.preventDefault();
            redo();
        } else if ((e.key === 'Delete' || e.key === 'Backspace') && s.selection) {
            e.preventDefault();
            deleteSelection();
        } else if (mod && (e.key === '=' || e.key === '+')) {
            e.preventDefault();
            setZoom(s.zoom * 1.25);
        } else if (mod && e.key === '-') {
            e.preventDefault();
            setZoom(s.zoom / 1.25);
        } else if (mod && e.key === '0') {
            e.preventDefault();
            setZoom(1);
        }
    }

    function committed() {
        if (committedDigest) PdfDrafts.remove(committedDigest);
        committedDigest = null;
    }

    function emit(event, payload) {
        (listeners[event] || []).slice().forEach(fn => {
            try {
                fn(payload);
            } catch (err) {
                console.error(err);
            }
        });
    }

    function coreTask(kind, total, cancel, extra = {}) {
        const task = { ...extra, id: `core_${kind}_${Date.now().toString(36)}`, kind, status: 'running', done: 0, total };
        if (cancel) cancels.set(task.id, cancel);
        emit('task', { ...task, cancellable: !!cancel });
        return {
            step(done) {
                task.done = done;
                emit('task', { ...task, cancellable: !!cancel });
            },
            stop() {
                if (task.status === 'running') emit('task', { ...task, cancellable: !!cancel, stopping: true });
            },
            end(status = 'done') {
                if (task.status !== 'running') return;
                task.status = status;
                cancels.delete(task.id);
                emit('task', { ...task, cancellable: false });
            }
        };
    }

    function side(open) {
        if (!els) return false;
        const show = open ?? els.side.classList.contains('hidden');
        els.side.classList.toggle('hidden', !show);
        els.root.classList.toggle('side-open', show);
        if (s) layoutPages();
        emit('side', { open: show });
        return show;
    }

    function renderFocus(page) {
        if (!page?.layer) return;
        page.layer.querySelectorAll('.pe-focus').forEach(el => el.remove());
        const focus = s?.focus;
        if (focus?.pageId !== page.i) return;
        page.layer.insertAdjacentHTML('beforeend', focus.rects.map(rect => `<div class="pe-focus ${escapeHtml(focus.tone || 'proposal')}" style="${pct(page, rect)}"></div>`).join(''));
    }

    function focusRects(pageId, rects, tone = 'proposal') {
        const page = s?.pages[pageId];
        if (!page) return;
        const previous = s.focus?.pageId;
        s.focus = { pageId, rects: rects || [], tone };
        if (previous !== undefined && previous !== pageId) renderFocus(s.pages[previous]);
        renderFocus(page);
        const first = page.layer.querySelector('.pe-focus');
        (first || page.el).scrollIntoView({ behavior: compact() ? 'auto' : 'smooth', block: 'center' });
    }

    function clearFocus() {
        if (!s?.focus) return;
        const page = s.pages[s.focus.pageId];
        s.focus = null;
        renderFocus(page);
    }

    async function pageLayout(pageId) {
        const page = s?.pages[pageId];
        if (!page) return null;
        if (page.data && page.loadedRev === page.rev) return page.data;
        const { body } = await postJson('/api/pdf/edit/page', { file_id: s.fileId, page: pageId, ops: opsFor(pageId), width: 200 });
        return body.success ? body.data : null;
    }

    function currentSelection() {
        const ed = s?.editor;
        if (!ed?.block) return null;
        return { page: ed.page.i, block_indexes: [ed.page.data.blocks.indexOf(ed.block)], text: serialize(ed).map(run => run.t).join('') };
    }

    const clone = value => JSON.parse(JSON.stringify(value));

    const bridge = {
        session: () => (s ? { fileId: s.fileId, digest: s.digest, order: (s.order || []).slice(), current: s.current, base: s.base } : null),
        ops: () => (s ? clone(s.ops) : []),
        opsForPage: pageId => (s ? clone(s.ops.filter(op => op.page === pageId)) : []),
        layout: pageLayout,
        apply(ops, { label } = {}) {
            if (!s || !ops?.length) return null;
            pushOps(clone(ops).map(op => (label ? { ...op, label } : op)));
            return s.group;
        },
        focus: focusRects,
        clearFocus,
        selection: currentSelection,
        on(event, fn) {
            (listeners[event] ||= []).push(fn);
        },
        off(event, fn) {
            listeners[event] = (listeners[event] || []).filter(item => item !== fn);
        },
        sheetSlot: () => (init(), els.side),
        side,
        button: name => (init(), { agent: els.agentBtn, activity: els.activityBtn }[name] || null),
        cancelTask(id) {
            cancels.get(id)?.();
            return cancels.has(id);
        },
        addMenuItem(entry) {
            if (!menuItems.some(item => item.id === entry.id)) menuItems.push(entry);
        },
        compact,
        translations(dicts) {
            const apply = () => Object.entries(dicts).forEach(([lang, dict]) => I18n.extend(lang, dict));
            if (typeof I18n !== 'undefined') apply();
            else document.addEventListener('DOMContentLoaded', apply, { once: true });
        },
        t: (key, vars) => t(key, vars),
        escapeHtml: value => escapeHtml(value),
        icon,
        postJson
    };

    return { open, committed, isOpen: () => !!s, bridge };
})();
