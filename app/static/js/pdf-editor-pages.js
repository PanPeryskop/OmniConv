const PdfEditorPages = host => {
    const {
        clamp, compact, emit, errorText, icon, offerFit, offerOcr, pageOf, pct, postJson, pushOp, renderDigital,
        renderFocus
    } = host;

    const RETRY_MS = 5000;
    const OCR_RETRY_MS = 2500;
    const MIN_ZOOM = 0.4;
    const MAX_ZOOM = 5;
    const MAX_REQUESTS = 3;
    const NEAR_PX = 800;
    const KEEP_PX = 3000;
    const SETTLE_MS = 120;
    const FAR_VIEWS = 2.5;
    const NOT_ON_PAGE = ['page', 'sanitize', 'digital_sign'];
    const wanted = new Set();
    const active = new Map();
    let lastTop = 0;
    let settleTimer = 0;

    function makePage(i, w, h) {
        const el = document.createElement('div');
        el.className = 'pe-page';
        el.dataset.page = i;
        el.innerHTML = `<img class="pe-img" alt=""><div class="pe-layer"></div><svg class="pe-live" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"></svg><span class="pe-spinner"></span>`;
        host.els.pages.appendChild(el);
        return { i, w, h, failed: null, el, img: el.querySelector('.pe-img'), layer: el.querySelector('.pe-layer'), svg: el.querySelector('.pe-live'), data: null, rev: 0, loadedRev: -1, loadedWidth: 0, token: 0, visible: false, gap: 0, waiting: 0 };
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

    function forgetRequests() {
        clearTimeout(settleTimer);
        settleTimer = 0;
        lastTop = 0;
        wanted.clear();
        [...active.values()].forEach(entry => entry.controller.abort());
        active.clear();
    }

    function buildPages(sizes) {
        forgetRequests();
        host.s.base = sizes.length;
        host.s.pages = sizes.map(([w, h], i) => makePage(i, w, h));
        host.s.pages.forEach(syncReOcr);
        applyStructure();
        requestAnimationFrame(onScroll);
    }

    function structure() {
        const order = host.s.pages.slice(0, host.s.base).map(page => page.i);
        const rotation = {};
        const blanks = {};
        host.s.ops.forEach(op => {
            if (op.type !== 'page') return;
            const at = order.indexOf(op.page);
            if (op.action === 'insert' && at < 0 && op.page === host.s.base + Object.keys(blanks).length) {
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
            const page = host.s.pages[id];
            if (page && page.w === w && page.h === h) return;
            if (page) page.el.remove();
            host.s.pages[id] = makePage(Number(id), w, h);
        });
        host.s.order = order;
        const shown = new Set(order);
        host.s.pages.forEach(page => {
            page.el.hidden = !shown.has(page.i);
            if (rotation[page.i]) page.el.dataset.rotate = rotation[page.i];
            else delete page.el.dataset.rotate;
        });
        order.forEach(id => host.els.pages.appendChild(host.s.pages[id].el));
        if (host.s.selection && !shown.has(host.s.selection.page.i)) host.clearSelection();
        layoutPages();
        renderThumbs();
    }

    function togglePanel(open = host.els.panel.classList.contains('hidden')) {
        host.els.panel.classList.toggle('hidden', !open);
        host.els.pagesBtn.setAttribute('aria-pressed', open ? 'true' : 'false');
        host.els.root.classList.toggle('panel-open', open);
        if (open) renderThumbs();
    }

    function thumbSrc(page) {
        if (page.img.getAttribute('src')) return page.img.src;
        return page.i < host.s.base ? `/api/pdf/page/${encodeURIComponent(host.s.fileId)}/${page.i}?w=200` : '';
    }

    function renderThumbs() {
        if (!host.s?.order || host.els.panel.classList.contains('hidden')) return;
        const { rotation } = structure();
        const single = host.s.order.length < 2;
        host.els.thumbs.innerHTML = host.s.order.map((id, position) => {
            const page = host.s.pages[id];
            const angle = rotation[id] || 0;
            const turned = angle % 180 !== 0;
            const ratio = turned ? page.h / page.w : page.w / page.h;
            const size = ratio >= 1 ? 'width:100%' : `height:100%;width:${ratio * 100}%`;
            const src = thumbSrc(page);
            return `<div class="pe-thumb ${id === host.s.current ? 'current' : ''}" data-id="${id}">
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
        return host.s.scans.has(page.i);
    }

    async function reOcr(id) {
        const page = host.s.pages[id];
        if (!page) return;
        const session = host.s;
        const fresh = page.data && page.loadedRev === page.rev && 'ocr_able' in page.data;
        const layout = fresh ? page.data : await pageLayout(id);
        if (host.s !== session) return;
        if (!layout) return Toast.error(t('err_connection'));
        if (layout.ocr_pending) return Toast.info(t('pe_scan_wait'));
        if (!layout.ocr_able) {
            Toast.info(t('pe_reocr_unavailable'));
            renderThumbs();
            return;
        }
        const edits = new Set(host.s.ops.filter(op => op.page === id && op.type === 'text').map(op => op.g)).size;
        if (edits && !await OmniDialog.confirm(t('pe_reocr_confirm', { count: edits }))) return;
        if (host.s !== session) return;
        pushOp({ type: 'ocr', page: id, force: true, retry: Date.now() });
        Toast.info(t('pe_scan_wait'));
    }

    function onThumbClick(e) {
        const action = e.target.closest('[data-thumb]')?.dataset.thumb;
        const thumb = e.target.closest('.pe-thumb');
        if (!host.s || !action || !thumb) return;
        const id = Number(thumb.dataset.id);
        const position = host.s.order.indexOf(id);
        if (action === 'go') {
            if (compact()) togglePanel(false);
            goTo(host.s.pages[id]);
        } else if (action === 'rotate') {
            pushOp({ type: 'page', action: 'rotate', page: id, angle: 90 });
        } else if (action === 'reocr') {
            reOcr(id);
        } else if (action === 'delete' && host.s.order.length > 1) {
            pushOp({ type: 'page', action: 'delete', page: id });
        } else if (action === 'insert') {
            const page = host.s.pages[id];
            const blank = host.s.base + host.s.ops.filter(op => op.type === 'page' && op.action === 'insert').length;
            pushOp({ type: 'page', action: 'insert', page: blank, to: position + 1, size: [page.w, page.h] });
        }
    }

    const UPPER_COMPACT_PX = 24;
    const UPPER_PART = 0.12;

    function goTo(page, { block = 'start', rect } = {}) {
        const scroll = host.els.scroll;
        const view = scroll.getBoundingClientRect();
        const box = page.el.getBoundingClientRect();
        const top = box.top + (rect ? rect[1] / page.h * box.height : 0);
        const height = rect ? (rect[3] - rect[1]) / page.h * box.height : box.height;
        const lead = parseFloat(getComputedStyle(page.el).scrollMarginTop) || 0;
        const above = { center: (view.height - height) / 2, upper: compact() ? UPPER_COMPACT_PX : view.height * UPPER_PART }[block] || 0;
        const target = scroll.scrollTop + top - view.top - Math.max(lead, above);
        const far = Math.abs(target - scroll.scrollTop) > view.height * FAR_VIEWS;
        scroll.scrollTo({ top: target, behavior: far || compact() ? 'instant' : 'smooth' });
        if (far) onScroll({ settled: true });
    }

    function onScroll({ settled = false } = {}) {
        if (!host.s || !host.s.pages.length) return;
        const view = host.els.scroll.getBoundingClientRect();
        const top = host.els.scroll.scrollTop;
        const rushing = !settled && Math.abs(top - lastTop) > view.height * 0.6;
        lastTop = top;
        const order = host.s.order || [];
        let current = order[0] ?? 0;
        order.forEach(id => {
            const page = host.s.pages[id];
            const r = page.el.getBoundingClientRect();
            if (r.top <= view.top + view.height / 2) current = page.i;
            page.gap = Math.max(0, r.top - view.bottom, view.top - r.bottom);
            page.visible = page.gap < NEAR_PX;
            if (page.visible) ensure(page, false);
            else {
                drop(page);
                if (page.gap > KEEP_PX && page.img.hasAttribute('src') && host.s.editor?.page !== page) unload(page);
            }
        });
        clearTimeout(settleTimer);
        if (rushing) settleTimer = setTimeout(pump, SETTLE_MS);
        else pump();
        if (current !== host.s.current) {
            host.s.current = current;
            emit('page', { pageId: current });
            const scope = host.s.sheet === 'translate' && host.els.sheet.querySelector('[data-act="translate-scope"][data-value="page"]');
            if (scope) scope.textContent = t('pe_translate_page', { page: host.pageNumber(current) });
            host.els.thumbs.querySelectorAll('.pe-thumb').forEach(el => el.classList.toggle('current', Number(el.dataset.id) === current));
        }
        showPageNumber();
    }

    function showPageNumber() {
        const order = host.s.order || [];
        const button = host.els.pill.querySelector('button');
        if (button) button.textContent = `${order.indexOf(host.s.current) + 1} / ${order.length}`;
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
        return Math.max(200, Math.min(host.els.scroll.clientWidth - pad, 1000));
    }

    function layoutPages() {
        const width = baseWidth() * host.s.zoom;
        host.s.pages.forEach(page => {
            page.el.style.width = `${width}px`;
            page.el.style.aspectRatio = `${page.w} / ${page.h}`;
            page.el.style.setProperty('--pp', width / page.w);
        });
        host.els.zoomValue.textContent = `${Math.round(host.s.zoom * 100)}%`;
        clearTimeout(host.s.zoomTimer);
        host.s.zoomTimer = setTimeout(onScroll, 250);
    }

    function setZoom(zoom, focus) {
        if (!host.s) return;
        zoom = clamp(zoom, MIN_ZOOM, MAX_ZOOM);
        if (Math.abs(zoom - host.s.zoom) < 0.001) return;
        const rect = host.els.scroll.getBoundingClientRect();
        const fx = (focus?.x ?? rect.left + rect.width / 2) - rect.left;
        const fy = (focus?.y ?? rect.top + rect.height / 2) - rect.top;
        const ratio = zoom / host.s.zoom;
        const left = host.els.scroll.scrollLeft + fx;
        const top = host.els.scroll.scrollTop + fy;
        host.s.zoom = zoom;
        layoutPages();
        host.els.scroll.scrollLeft = left * ratio - fx;
        host.els.scroll.scrollTop = top * ratio - fy;
    }

    function neededWidth(page) {
        return Math.min(3000, Math.round(page.el.clientWidth * Math.min(window.devicePixelRatio || 1, 2.5)));
    }

    function missing(page) {
        if (page.failed === page.rev || page.waiting) return false;
        const need = neededWidth(page) * 0.85;
        if (page.inflight && page.inflight.rev === page.rev && page.inflight.width >= need) return false;
        return page.loadedRev !== page.rev || page.loadedWidth < need;
    }

    function ensure(page, now = true) {
        if (!missing(page)) return;
        wanted.add(page);
        page.el.classList.add('loading');
        if (now) pump();
    }

    function cancel(page) {
        const entry = active.get(page);
        if (!entry) return;
        active.delete(page);
        page.token++;
        page.inflight = null;
        entry.controller.abort();
    }

    function drop(page) {
        if (!wanted.has(page) && !active.has(page)) return;
        wanted.delete(page);
        cancel(page);
        page.el.classList.remove('loading');
    }

    function pump() {
        if (!host.s) return;
        const queue = [...wanted].filter(page => {
            if (page.visible && host.s.pages[page.i] === page && missing(page)) return true;
            wanted.delete(page);
            return false;
        }).sort((a, b) => a.gap - b.gap || a.i - b.i);
        for (const page of queue) {
            if (active.size >= MAX_REQUESTS && !active.has(page)) {
                const farthest = [...active.keys()].reduce((a, b) => (b.gap > a.gap ? b : a));
                if (page.gap || !farthest.gap) return;
                cancel(farthest);
                wanted.add(farthest);
            }
            wanted.delete(page);
            request(page);
        }
    }

    async function request(page) {
        cancel(page);
        const token = ++page.token;
        const rev = page.rev;
        const width = neededWidth(page);
        const sent = opsFor(page.i);
        const entry = { controller: new AbortController() };
        page.inflight = { rev, width };
        active.set(page, entry);
        page.el.classList.add('loading');
        const { status, body } = await postJson('/api/pdf/edit/page', { file_id: host.s.fileId, page: page.i, ops: sent, width }, entry.controller.signal);
        if (active.get(page) === entry) {
            active.delete(page);
            setTimeout(pump, 0);
        }
        if (!host.s || token !== page.token) return;
        page.inflight = null;
        if (!body.success) return onPageError(page, status, body);
        host.s.loadError = null;
        const data = body.data;
        if (data.ocr_pending) {
            page.waiting = setTimeout(() => {
                page.waiting = 0;
                if (host.s && token === page.token && page.visible) ensure(page);
            }, OCR_RETRY_MS);
            return;
        }
        const probe = new Image();
        probe.src = data.image;
        await Promise.race([probe.decode().catch(() => {}), new Promise(r => setTimeout(r, 1500))]);
        if (!host.s || token !== page.token) return;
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
        const thumb = host.els.thumbs.querySelector(`.pe-thumb[data-id="${page.i}"] .pe-thumb-page`);
        if (thumb) thumb.innerHTML = `<img src="${escapeHtml(data.image)}" alt="">`;
        if (thumb && scanCandidate(page) !== !!thumb.closest('.pe-thumb').querySelector('[data-thumb="reocr"]')) renderThumbs();
        syncReOcr(page);
        if (data.scanned && !host.s.banner && !host.s.scansDismissed.has(page.i) && !host.s.ops.some(op => op.type === 'ocr' && op.page === page.i)) offerOcr(page);
        const drawn = sent.filter(op => !NOT_ON_PAGE.includes(op.type));
        Object.keys(data.overflow || {}).forEach(i => {
            const op = drawn[Number(i)];
            if (op && !op.fit && !host.s.dismissed.has(op) && host.s.ops.includes(op)) offerFit(op, data.collisions?.[i]?.[0]?.kind);
        });
    }

    function onPageError(page, status, body) {
        const session = host.s;
        const rev = page.rev;
        const message = status === 404 ? t('pdf_expired') : errorText(body, 'err_connection');
        page.el.classList.remove('loading');
        page.failed = rev;
        if (host.s.loadError !== message) Toast.error(message);
        host.s.loadError = message;
        if (status && status < 500) return;
        setTimeout(() => {
            if (host.s !== session || page.failed !== rev) return;
            page.failed = null;
            if (page.visible) ensure(page);
        }, RETRY_MS);
    }

    function opsFor(index) {
        const blank = index >= host.s.base;
        return host.s.ops.filter(op => op.page === index || (blank && op.type === 'page' && op.action === 'insert'));
    }

    function contentPages(ops) {
        return new Set(ops.filter(op => op.type !== 'page' || op.action === 'insert').map(op => op.page));
    }

    function touch(index) {
        const page = host.s.pages[index];
        if (!page) return;
        page.rev++;
        clearTimeout(page.waiting);
        page.waiting = 0;
        page.el.classList.add('stale');
        if (page.visible) ensure(page);
    }

    function renderLayer(page) {
        const data = page.data;
        if (!data) return;
        const keep = [...page.layer.children].filter(el => el === host.s.editor?.wrap || el.classList.contains('pe-note-pop'));
        const parts = [];
        (data.fixed_text || []).forEach((item, i) => parts.push(`<div class="pe-fixed" data-fixed="${i}" style="${pct(page, item.bbox)}"></div>`));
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
        host.renderHits(page);
        renderDigital(page);
        renderFocus(page);
        if (host.s.reselect?.page === page.i) {
            const target = host.s.reselect;
            host.s.reselect = null;
            const items = target.items.map(({ kind, rect, index }) => {
                if (index !== undefined) return { kind, index };
                const list = kind === 'image' ? data.images.map(x => x.bbox) : data.annots.map(x => x.rect);
                return { kind, index: list.findIndex(r => host.sameRect(r, rect)) };
            }).filter(item => item.index >= 0);
            host.select(page, items);
            if (target.nudge && host.s.nudge === target.nudge) host.s.nudge.selection = host.s.selection;
        } else if (host.s.selection?.page === page) {
            host.clearSelection();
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
        if (!input || !host.s) return;
        const page = pageOf(input);
        const widget = page.data.widgets[Number(input.dataset.w)];
        const value = input.type === 'checkbox' || input.type === 'radio' ? input.checked : input.value;
        if (widget.kind === 'radio') page.data.widgets.forEach(w => { if (w.kind === 'radio' && w.name === widget.name) w.value = false; });
        widget.value = value;
        pushOp({ type: 'form', page: page.i, name: widget.name, rect: widget.rect, value });
    }

    async function pageLayout(pageId) {
        const page = host.s?.pages[pageId];
        if (!page) return null;
        if (page.data && page.loadedRev === page.rev) return page.data;
        const { body } = await postJson('/api/pdf/edit/page', { file_id: host.s.fileId, page: pageId, ops: opsFor(pageId), width: 200 });
        return body.success ? body.data : null;
    }

    return {
        applyStructure, buildPages, contentPages, forgetRequests, goTo, layoutPages, onScroll, onThumbClick, onWidgetChange, pageLayout,
        renderThumbs, reOcr, scanCandidate, setZoom, showPageNumber, togglePanel, touch
    };
};
