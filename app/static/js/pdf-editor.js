const PdfEditor = (() => {
    const TOOLS = ['edit', 'text', 'sign', 'image', 'markup', 'draw', 'shape', 'note', 'whiteout', 'redact'];
    const INK = ['#111111', '#e11d48', '#f97316', '#16a34a', '#2563eb', '#7c3aed'];
    const MARKS = ['#ffd400', '#86efac', '#7dd3fc', '#f9a8d4', '#fca5a5'];
    const WIDTHS = [1, 2.5, 5];
    const OPACITIES = [1, 0.75, 0.5, 0.25];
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
    const MOVES_TEXT = ['text', 'ocr', 'page'];
    const PATTERN_KINDS = ['pesel', 'nip', 'regon', 'iban', 'card', 'id_card', 'address', 'email', 'phone', 'date'];
    const SANITIZE_KEYS = ['metadata', 'attachments', 'javascript', 'comments', 'links', 'hidden_text', 'fields'];
    const SANITIZE_DEFAULTS = ['metadata', 'attachments', 'javascript'];
    const RESULTS_SHOWN = 200;
    const AI_MODES = ['shorter', 'longer', 'formal', 'simple', 'fix'];
    const LANGUAGES = ['en', 'pl', 'de', 'fr', 'es', 'it', 'pt', 'nl', 'cs', 'sk', 'uk', 'sv', 'da', 'fi', 'nb', 'hu', 'ro', 'tr', 'el', 'ja', 'zh', 'ko'];
    const SNAP_PX = 6;
    const NUDGE_MERGE_MS = 1500;
    const $ = id => document.getElementById(id);
    const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
    const round = v => Math.round(v * 100) / 100;
    let els = null;
    let s = null;
    const listeners = {};
    const menuItems = [];
    const cancels = new Map();

    function icon(name) {
        return `<svg viewBox="0 0 24 24" aria-hidden="true">${PdfEditorIcons[name]}</svg>`;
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

    function postJson(url, body, signal) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })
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
        bindInput();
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

    async function open(file, { onSave, ops, first } = {}) {
        init();
        s = {
            fileId: file.file_id, ops: Array.isArray(ops) ? ops.slice() : [], redo: [], zoom: 1, tool: 'edit', pages: [], selection: null, editor: null,
            drag: null, gesture: null, reselect: null, imageTarget: null, note: null, fonts: {}, onSave,
            banner: null, dismissed: new WeakSet(), digest: null, draftTimer: 0, keepalive: 0, restoring: false,
            group: 0, nudge: null, clipboard: null, pasteCount: 0, current: 0, suppressClick: false, sheet: null,
            find: freshFind(), restyled: null, paint: 'stroke', loadError: null,
            scans: new Set(), scansDismissed: new Set(), translateScope: 'document', ai: { status: null, busy: false, result: null, language: defaultLanguage() },
            translation: null, place: null, sign: { tab: 'draw', color: INK[0], font: 0, name: '', image: null, keep: true, pad: null },
            opts: { ink: INK[1], mark: MARKS[0], width: WIDTHS[1], markup: 'highlight', shape: 'rect', textColor: INK[0], textSize: 12, fill: null, opacity: 1 }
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
            if (first === 'sign') setTool('sign');
            if (first === 'translate') toggleSheet('translate');
        } catch (err) {
            Toast.error(err.message);
            close(true);
        }
    }

    const {
        certificateSheet, committed, coverSheet, decideCovers, keepAlive, offerDraft, renderDigital, save,
        signAndSave, storeDraft
    } = PdfEditorSave({
        close, closeSheet, errorText, icon, pct, postJson, showBanner, toggleSheet, updateHistory, uploadImage,
        get applyStructure() { return applyStructure; },
        get contentPages() { return contentPages; },
        get els() { return els; },
        get finishText() { return finishText; },
        get s() { return s; },
        get sheetHead() { return sheetHead; },
        get touch() { return touch; }
    });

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
        forgetRequests();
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

    const {
        applyStructure, buildPages, contentPages, forgetRequests, goTo, layoutPages, onScroll, onThumbClick, onWidgetChange,
        pageLayout, renderThumbs, reOcr, scanCandidate, setZoom, showPageNumber, togglePanel, touch
    } = PdfEditorPages({
        clamp, compact, emit, errorText, icon, offerFit, offerOcr, pageOf, pct, postJson, pushOp, renderDigital,
        renderFocus,
        get clearSelection() { return clearSelection; },
        get els() { return els; },
        get pageNumber() { return pageNumber; },
        get renderHits() { return renderHits; },
        get s() { return s; },
        get sameRect() { return sameRect; },
        get select() { return select; }
    });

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

    function offerFit(op, hit) {
        showBanner({
            key: hit ? `pe_hits_${hit}` : 'pe_overflow', op,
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

    function textMoved(ops) {
        if (ops.some(op => MOVES_TEXT.includes(op.type))) forgetMatches();
    }

    function pushOps(ops) {
        if (!ops.length) return;
        const g = ++s.group;
        ops.forEach(op => {
            op.g = g;
            s.ops.push(op);
        });
        s.redo = [];
        textMoved(ops);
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
        textMoved(group);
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
        textMoved(group);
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

    const { bindInput, keysSheet, onKeyDown, onTouchEnd, onTouchMove, onTouchStart, onWheel, updateKeyboard } = PdfEditorInput({
        closeNote, closeSheet, compact, goTo, insertImage, pageOf, redo, save, setTool, setZoom, showPageNumber, toPt, toggleSheet, undo,
        get cancelDrag() { return cancelDrag; },
        get clearSelection() { return clearSelection; },
        get copySelection() { return copySelection; },
        get deleteSelection() { return deleteSelection; },
        get duplicateSelection() { return duplicateSelection; },
        get els() { return els; },
        get finishText() { return finishText; },
        get nudge() { return nudge; },
        get onFindKey() { return onFindKey; },
        get openFind() { return openFind; },
        get paste() { return paste; },
        get s() { return s; },
        get selectAll() { return selectAll; },
        get sheetHead() { return sheetHead; }
    });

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

    function widths(current, act = 'width') {
        return `<div class="pe-swatches">${WIDTHS.map(w => `<button type="button" class="pe-width ${w === current ? 'active' : ''}" data-act="${act}" data-value="${w}" aria-label="${escapeHtml(t('pe_line_width', { width: w }))}"><span style="height:${Math.max(1.5, w * 1.2)}px"></span></button>`).join('')}</div>`;
    }

    function styleBar({ color, fill, width, opacity }, palette, prefix = '') {
        const act = name => prefix + name;
        const filling = fill !== undefined && s.paint === 'fill';
        const targets = fill === undefined ? '' : ['stroke', 'fill'].map(value => chip('paint', label(`pe_paint_${value}`), { value, active: s.paint === value })).join('');
        const none = filling ? `<button type="button" class="pe-swatch none ${fill ? '' : 'active'}" data-act="${act('fill')}" data-value="" aria-label="${escapeHtml(t('pe_no_fill'))}" title="${escapeHtml(t('pe_no_fill'))}"></button>` : '';
        const colors = swatches(act(filling ? 'fill' : 'ink'), palette, filling ? fill : color).replace('<div class="pe-swatches">', `<div class="pe-swatches">${none}`);
        const steps = OPACITIES.includes(opacity) ? OPACITIES : [...OPACITIES, opacity].sort((a, b) => b - a);
        const select = `<select class="pe-select" data-act="${act('opacity')}" aria-label="${escapeHtml(t('pe_opacity'))}" title="${escapeHtml(t('pe_opacity'))}">
            ${steps.map(value => `<option value="${value}" ${value === opacity ? 'selected' : ''}>${Math.round(value * 100)}%</option>`).join('')}</select>`;
        return targets + colors + (width === undefined ? '' : widths(width, act('width'))) + select;
    }

    function selectionStyle(list) {
        const first = list[0];
        return styleBar({
            color: first.color, opacity: first.opacity,
            width: list.every(data => data.width !== undefined) ? first.width : undefined,
            fill: list.every(data => data.fill !== undefined) ? first.fill : undefined
        }, list.every(data => data.width === undefined) ? MARKS : INK, 'style-');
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
            const styled = styleTarget();
            const style = styled ? selectionStyle(styled) : '';
            const common = `${chip('duplicate', icon('duplicate'), { title: 'pe_duplicate' })}${chip('delete-object', icon('trash') + label('pe_delete'))}`;
            const actions = compact() ? common + style : style + common;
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
            html = styleBar({ color: o.ink, width: o.width, opacity: o.opacity }, INK);
        } else if (s.tool === 'shape') {
            html = SHAPES.map(k => chip('shape', label(`pe_shape_${k}`), { value: k, active: o.shape === k })).join('')
                + styleBar({ color: o.ink, width: o.width, opacity: o.opacity, fill: ['rect', 'ellipse'].includes(o.shape) ? o.fill : undefined }, INK);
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
            if (s.tool === 'edit') {
                html += chip('open-replace', icon('search'), { title: 'pe_find_replace', active: s.sheet === 'find' })
                    + (compact() ? '' : chip('open-keys', '<b aria-hidden="true">?</b>', { title: 'pe_keys', active: s.sheet === 'keys' }));
            }
        }
        els.context.innerHTML = html;
        els.context.classList.toggle('hidden', !html.trim());
        els.root.classList.toggle('editing', !!s.editor);
    }

    function onContextChange(e) {
        if (e.target.dataset.act === 'family' && s.editor) {
            s.editor.box.dataset.family = e.target.value;
            s.editor.box.focus();
        } else if (e.target.dataset.act === 'opacity') {
            s.opts.opacity = Number(e.target.value);
        } else if (e.target.dataset.act === 'style-opacity') {
            restyle({ opacity: Number(e.target.value) });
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
            case 'fill': o.fill = value || null; break;
            case 'paint': s.paint = value; break;
            case 'style-ink': restyle({ color: value }); return;
            case 'style-width': restyle({ width: Number(value) }); return;
            case 'style-fill': restyle({ fill: value || null }); return;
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
            case 'open-find':
                if (s.sheet !== 'find') s.find.mode = 'redact';
                toggleSheet('find');
                return;
            case 'open-replace': s.sheet === 'find' ? closeSheet() : openFind('replace'); return;
            case 'open-keys': toggleSheet('keys'); return;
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
            s.find.done = null;
            s.pages.forEach(renderHits);
        }
        renderContext();
    }

    function renderSheet() {
        if (!s?.sheet) return;
        els.sheet.classList.remove('hidden');
        els.backdrop.classList.remove('hidden');
        els.root.classList.add('sheet-open');
        const views = { find: findSheet, sanitize: sanitizeSheet, sign: signSheet, ai: aiSheet, translate: translateSheet, certificate: certificateSheet, cover: coverSheet, menu: menuSheet, keys: keysSheet };
        els.sheet.innerHTML = views[s.sheet]();
        if (s.sheet === 'sign' && s.sign.tab === 'draw') s.sign.pad = PdfSign.pad(els.sheet.querySelector('.pe-sigpad'), () => s.sign.color);
    }

    const find = PdfEditorFind({
        PATTERN_KINDS, RESULTS_SHOWN, chip, closeSheet, coreTask, errorText, goTo, icon, pct, postJson, pushOps, renderSheet, toggleSheet,
        get els() { return els; },
        get finishText() { return finishText; },
        get pageNumber() { return pageNumber; },
        get s() { return s; },
        get sheetHead() { return sheetHead; }
    });
    const { findSheet, forgetMatches, freshFind, onFindKey, openFind, renderHits } = find;

    const {
        aiSheet, checkAi, choosePlacement, defaultLanguage, menuSheet, onSheetChange, onSheetClick,
        onSheetGrab, pageNumber, placeItem, sanitizeSheet, sheetHead, signSheet, translateSheet
    } = PdfEditorSheets({
        AI_MODES, INK, LANGUAGES, SANITIZE_DEFAULTS, SANITIZE_KEYS, chip,
        clamp, closeSheet, compact, coreTask, decideCovers, errorText, find, icon, menuItems, postJson, pushOp, pushOps, reOcr, renderContext, renderSheet, round,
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
        nudge, paste, ready, restyle, sameRect, select, selectAll, shiftRect, showGuides,
        snapMove, snapTargets, styleTarget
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
                addImage(fileId, size, target);
            }
        } catch (err) {
            Toast.error(err.message || t('err_upload_failed'));
        }
    }

    function addImage(fileId, size, { page, at }) {
        const scale = Math.min(1, page.h * 0.8 / (Math.min(page.w * 0.4, size[0] * 0.75) * size[1] / size[0]));
        const width = Math.min(page.w * 0.4, size[0] * 0.75) * scale;
        const height = width * size[1] / size[0];
        const x0 = clamp(at[0] - width / 2, 0, page.w - width);
        const y0 = clamp(at[1] - height / 2, 0, page.h - height);
        const rect = [x0, y0, x0 + width, y0 + height].map(round);
        setTool('edit');
        s.reselect = { page: page.i, items: [{ kind: 'image', rect }] };
        pushOp({ type: 'image', page: page.i, rect, file_id: fileId });
    }

    async function insertImage(file, page, at) {
        const session = s;
        try {
            const [fileId, size] = await Promise.all([uploadImage(file), imageSize(file)]);
            if (s === session && s.pages[page.i] === page) addImage(fileId, size, { page, at });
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
        goTo(page, { block: 'center', rect: s.focus.rects[0] });
    }

    function clearFocus() {
        if (!s?.focus) return;
        const page = s.pages[s.focus.pageId];
        s.focus = null;
        renderFocus(page);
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
