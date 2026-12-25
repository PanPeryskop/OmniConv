const PdfEditorSelection = host => {
    const { NUDGE_MERGE_MS, SNAP_PX, pct, pushOps, renderContext, round, touch, updateHistory } = host;

    function sameRect(a, b, tolerance = 3) {
        return a.every((v, k) => Math.abs(v - b[k]) < tolerance);
    }

    function shiftRect([x0, y0, x1, y1], dx, dy) {
        return [x0 + dx, y0 + dy, x1 + dx, y1 + dy].map(round);
    }

    function bounds(rects) {
        return rects.reduce((a, r) => [Math.min(a[0], r[0]), Math.min(a[1], r[1]), Math.max(a[2], r[2]), Math.max(a[3], r[3])]);
    }

    function itemData(page, item) {
        return item.kind === 'image' ? page.data.images[item.index] : page.data.annots[item.index];
    }

    function itemRect(page, item) {
        const data = itemData(page, item);
        return item.kind === 'image' ? data.bbox : data.rect;
    }

    function itemMovable(page, item) {
        const data = itemData(page, item);
        return item.kind === 'image' ? data.movable !== false : !!data.movable;
    }

    function objectEl(page, { kind, index }) {
        return page.layer.querySelector(kind === 'image' ? `[data-img="${index}"]` : `[data-an="${index}"]`);
    }

    function ready(page) {
        return page.data && page.loadedRev === page.rev;
    }

    function select(page, items, mode = 'replace') {
        const keep = mode !== 'replace' && host.s.selection?.page === page ? host.s.selection.items.map(({ kind, index }) => ({ kind, index })) : [];
        let next = keep;
        items.forEach(item => {
            const at = next.findIndex(x => x.kind === item.kind && x.index === item.index);
            if (at >= 0 && mode === 'toggle') next = next.filter((_, i) => i !== at);
            else if (at < 0) next = [...next, { kind: item.kind, index: item.index }];
        });
        clearSelection(true);
        const resolved = next.map(item => ({ ...item, el: objectEl(page, item) })).filter(item => item.el);
        resolved.forEach(item => item.el.classList.add('selected'));
        if (resolved.length === 1 && resolved[0].kind === 'image' && itemMovable(page, resolved[0])) {
            resolved[0].el.insertAdjacentHTML('beforeend', '<span class="pe-handle"></span>');
        }
        host.s.selection = resolved.length ? { page, items: resolved } : null;
        renderContext();
    }

    function clearSelection(silent) {
        if (!host.s?.selection) return;
        host.s.selection.items.forEach(({ el }) => {
            el.classList.remove('selected');
            el.querySelector('.pe-handle')?.remove();
        });
        host.s.selection = null;
        if (!silent) renderContext();
    }

    function selectAll() {
        const page = host.s.pages[host.s.current];
        if (!page?.data) return;
        select(page, [
            ...page.data.images.map((_, index) => ({ kind: 'image', index })),
            ...page.data.annots.map((_, index) => ({ kind: 'annot', index }))
        ]);
    }

    function deleteOp(page, item) {
        const data = itemData(page, item);
        if (item.kind === 'image') return { type: 'image', page: page.i, xref: data.xref, remove: data.bbox };
        return { type: 'annot_edit', page: page.i, target: data.rect, delete: true };
    }

    function moveOp(page, item, origin, rect) {
        if (item.kind === 'image') return { type: 'image', page: page.i, xref: itemData(page, item).xref, remove: origin, rect };
        return { type: 'annot_edit', page: page.i, target: origin, rect };
    }

    function styleTarget() {
        const sel = host.s.selection;
        if (!sel) return null;
        const list = sel.items.map(item => (item.kind === 'annot' ? itemData(sel.page, item) : null));
        return list.every(data => data?.color) ? list : null;
    }

    function restyle(style) {
        const sel = host.s.selection;
        const list = styleTarget();
        if (!list) return;
        const page = sel.page;
        const last = host.s.restyled;
        if (last?.selection === sel && host.s.ops[host.s.ops.length - 1] === last.ops[last.ops.length - 1]) {
            last.ops.forEach(op => Object.assign(op.style, style));
            host.s.redo = [];
            touch(page.i);
            updateHistory();
        } else {
            if (!ready(page)) return;
            const ops = list.map(data => ({ type: 'annot_edit', page: page.i, target: data.rect.slice(), style: { ...style } }));
            host.s.restyled = { selection: sel, ops };
            pushOps(ops);
        }
        host.s.reselect = { page: page.i, items: sel.items.map(({ kind, index }) => ({ kind, index })) };
        list.forEach(data => Object.keys(style).forEach(key => { if (key in data) data[key] = style[key]; }));
        renderContext();
    }

    function deleteSelection() {
        const sel = host.s.selection;
        if (!sel || !ready(sel.page)) return;
        clearSelection();
        pushOps(sel.items.map(item => deleteOp(sel.page, item)));
    }

    function nudge(dx, dy) {
        const sel = host.s.selection;
        if (!sel) return;
        const page = sel.page;
        const last = host.s.nudge;
        if (last && last.selection === sel && Date.now() - last.at < NUDGE_MERGE_MS && host.s.ops.includes(last.ops[0])) {
            last.ops.forEach((op, i) => {
                op.rect = shiftRect(op.rect, dx, dy);
                if (sel.items[i]) sel.items[i].el.setAttribute('style', pct(page, op.rect));
            });
            last.at = Date.now();
            host.s.redo = [];
            host.s.reselect = { page: page.i, items: last.ops.map((op, i) => ({ kind: last.kinds[i], rect: op.rect })), nudge: last };
            touch(page.i);
            updateHistory();
            return;
        }
        if (!ready(page)) return;
        const items = sel.items.filter(item => itemMovable(page, item));
        if (!items.length) return;
        const ops = items.map(item => {
            const origin = itemRect(page, item).slice();
            return moveOp(page, item, origin, shiftRect(origin, dx, dy));
        });
        items.forEach((item, i) => item.el.setAttribute('style', pct(page, ops[i].rect)));
        host.s.nudge = { selection: sel, at: Date.now(), ops, kinds: items.map(item => item.kind) };
        host.s.reselect = { page: page.i, items: ops.map((op, i) => ({ kind: items[i].kind, rect: op.rect })), nudge: host.s.nudge };
        pushOps(ops);
    }

    function insertedImage(page, rect) {
        let current = rect;
        for (let i = host.s.ops.length - 1; i >= 0; i--) {
            const op = host.s.ops[i];
            if (op.type !== 'image' || op.page !== page.i || !op.rect || !sameRect(op.rect, current, 1.5)) continue;
            if (op.file_id) return op.file_id;
            if (op.source || !op.remove) return null;
            current = op.remove;
        }
        return null;
    }

    function copySelection() {
        const sel = host.s.selection;
        if (!sel || !ready(sel.page)) return false;
        host.s.clipboard = sel.items.map(item => {
            const data = itemData(sel.page, item);
            const rect = itemRect(sel.page, item).slice();
            if (item.kind === 'annot') return { kind: 'annot', rect, page: sel.page.i };
            const fileId = insertedImage(sel.page, rect);
            if (fileId) return { kind: 'image', rect, file_id: fileId, page: sel.page.i };
            return { kind: 'image', rect, xref: data.stable ? data.xref : 0, page: sel.page.i };
        });
        host.s.pasteCount = 0;
        return true;
    }

    function paste() {
        const page = host.s.pages[host.s.current];
        if (!host.s.clipboard?.length || !page || !ready(page)) return;
        const offset = host.s.clipboard.every(c => c.page === page.i) ? 12 * ++host.s.pasteCount : 0;
        const ops = host.s.clipboard.map(c => {
            const rect = shiftRect(c.rect, offset, offset);
            if (c.kind === 'image') {
                if (c.file_id) return { type: 'image', page: page.i, rect, file_id: c.file_id };
                if (c.xref) return { type: 'image', page: page.i, rect, source: { xref: c.xref } };
                if (c.page === page.i) return { type: 'image', page: page.i, rect, source: { bbox: c.rect } };
                return null;
            }
            if (c.page === page.i && page.data.annots.some(a => sameRect(a.rect, c.rect))) return { type: 'annot_edit', page: page.i, target: c.rect, copy: [offset, offset] };
            return null;
        });
        const usable = ops.filter(Boolean);
        if (usable.length < ops.length) Toast.info(t('pe_paste_partial'));
        if (!usable.length) return;
        host.s.reselect = { page: page.i, items: usable.map(op => ({ kind: op.type === 'image' ? 'image' : 'annot', rect: op.rect || shiftRect(op.target, offset, offset) })) };
        clearSelection();
        pushOps(usable);
    }

    function duplicateSelection() {
        const sel = host.s.selection;
        if (!sel) return;
        const previous = host.s.clipboard;
        const count = host.s.pasteCount;
        host.s.current = sel.page.i;
        if (copySelection()) paste();
        if (previous) {
            host.s.clipboard = previous;
            host.s.pasteCount = count;
        }
    }

    function snapTargets(page, skip) {
        const xs = [0, page.w / 2, page.w];
        const ys = [0, page.h / 2, page.h];
        const add = ([x0, y0, x1, y1]) => {
            xs.push(x0, (x0 + x1) / 2, x1);
            ys.push(y0, (y0 + y1) / 2, y1);
        };
        page.data.images.forEach((image, i) => skip.has(`image:${i}`) || add(image.bbox));
        page.data.annots.forEach((annot, i) => skip.has(`annot:${i}`) || add(annot.rect));
        page.data.blocks.forEach(block => add(block.bbox));
        return { xs, ys };
    }

    function snapAxis(values, targets, tolerance) {
        let best = null;
        values.forEach(v => targets.forEach(target => {
            const delta = target - v;
            if (Math.abs(delta) <= tolerance && (!best || Math.abs(delta) < Math.abs(best.delta))) best = { delta, at: target };
        }));
        return best;
    }

    function showGuides(page, guides) {
        page.svg.querySelectorAll('.pe-guide').forEach(el => el.remove());
        const ns = 'http://www.w3.org/2000/svg';
        guides.forEach(([x1, y1, x2, y2]) => {
            const line = document.createElementNS(ns, 'line');
            line.setAttribute('class', 'pe-guide');
            Object.entries({ x1, y1, x2, y2 }).forEach(([k, v]) => line.setAttribute(k, v));
            page.svg.appendChild(line);
        });
    }

    function snapMove(d, dx, dy, free) {
        const box = shiftRect(bounds(d.items.map(item => item.origin)), dx, dy);
        if (free) {
            showGuides(d.page, []);
            return [dx, dy];
        }
        const tolerance = SNAP_PX / (d.page.el.clientWidth / d.page.w);
        const sx = snapAxis([box[0], (box[0] + box[2]) / 2, box[2]], d.targets.xs, tolerance);
        const sy = snapAxis([box[1], (box[1] + box[3]) / 2, box[3]], d.targets.ys, tolerance);
        const guides = [];
        if (sx) guides.push([sx.at, 0, sx.at, d.page.h]);
        if (sy) guides.push([0, sy.at, d.page.w, sy.at]);
        showGuides(d.page, guides);
        return [dx + (sx?.delta || 0), dy + (sy?.delta || 0)];
    }

    return {
        clearSelection, copySelection, deleteSelection, duplicateSelection, itemData, itemMovable, itemRect, moveOp,
        nudge, paste, ready, restyle, sameRect, select, selectAll, shiftRect, showGuides,
        snapMove, snapTargets, styleTarget
    };
};
