const PdfEditorPointer = host => {
    const {
        MARKS, clearSelection, closeNote, itemMovable, itemRect, moveOp, normRect, openNote,
        pageOf, pct, placeItem, pushOp, pushOps, ready, round, select,
        setTool, shiftRect, showGuides, snapMove, snapTargets, toPt, toggleSheet
    } = host;

    function onClick(e) {
        if (host.s?.suppressClick) {
            host.s.suppressClick = false;
            return;
        }
        if (!host.s || host.s.tool !== 'edit' || host.s.gesture || e.shiftKey) return;
        const blockEl = e.target.closest?.('.pe-block');
        if (!blockEl) return;
        const page = pageOf(blockEl);
        host.beginText(page, page.data.blocks[Number(blockEl.dataset.b)], e);
    }

    function onPointerDown(e) {
        if (host.s) host.s.suppressClick = false;
        if (!host.s || host.s.gesture || !(e.target instanceof Element)) return;
        if (e.pointerType === 'mouse' && e.button !== 0) return;
        if (!e.isPrimary || host.s.drag) return cancelDrag();
        if (e.target.closest('.pe-page-reocr')) return;
        const inEditor = e.target.closest('.pe-text-wrap, .pe-note-pop');
        if (host.s.editor && !inEditor) host.finishText(true);
        if (inEditor) {
            if (e.target.closest('.pe-grip')) host.startTextMove(e);
            return;
        }
        if (host.s.note && !e.target.closest('.pe-note-pop')) closeNote();
        const page = pageOf(e.target);
        if (!page || !page.data) return;
        const p = toPt(page, e);
        if (host.s.tool === 'edit') {
            const obj = e.target.closest('.pe-obj');
            if (e.target.closest('.pe-widget')) return clearSelection();
            if (!obj) {
                const ns = 'http://www.w3.org/2000/svg';
                const el = document.createElementNS(ns, 'rect');
                el.setAttribute('class', 'pe-marquee');
                page.svg.appendChild(el);
                host.s.drag = { type: 'marquee', page, start: p, end: p, el, additive: e.shiftKey, moved: false };
                return;
            }
            const kind = obj.classList.contains('pe-image') ? 'image' : 'annot';
            const item = { kind, index: Number(kind === 'image' ? obj.dataset.img : obj.dataset.an) };
            const selected = host.s.selection?.page === page && host.s.selection.items.some(x => x.el === obj);
            if (e.shiftKey) {
                select(page, [item], 'toggle');
                e.preventDefault();
                return;
            }
            if (!selected) select(page, [item]);
            if (!ready(page)) return;
            const items = host.s.selection.items.filter(x => itemMovable(page, x)).map(x => ({ ...x, origin: itemRect(page, x).slice() }));
            if (!items.length) return;
            const resize = !!e.target.closest('.pe-handle');
            const skip = new Set(items.map(x => `${x.kind}:${x.index}`));
            host.s.drag = { type: resize ? 'resize' : 'move', page, items: resize ? items.filter(x => x.el === obj) : items, start: p, moved: false, targets: snapTargets(page, skip) };
            e.preventDefault();
            return;
        }
        e.preventDefault();
        if (host.s.tool === 'text') return host.beginText(page, null, e);
        if (host.s.tool === 'sign') {
            if (!host.s.place) return toggleSheet('sign');
            if (host.s.place.key !== 'digital') return placeItem(page, p, e);
        }
        if (host.s.tool === 'image') {
            host.s.imageTarget = { page, at: p };
            host.els.imageInput.click();
            return;
        }
        if (host.s.tool === 'note') return openNote(page, p);
        const ns = 'http://www.w3.org/2000/svg';
        const shape = document.createElementNS(ns, host.s.tool === 'draw' ? 'polyline' : 'g');
        page.svg.appendChild(shape);
        host.s.drag = { type: host.s.tool === 'sign' ? 'digital' : host.s.tool, page, start: p, end: p, points: [p], el: shape, word: host.s.tool === 'markup' ? nearestWord(page, p) : -1 };
        drawLive();
    }

    function onPointerMove(e) {
        if (!host.s?.drag || host.s.gesture) return;
        const d = host.s.drag;
        const p = toPt(d.page, e);
        if (d.type === 'move' || d.type === 'resize') {
            const dx = p[0] - d.start[0];
            const dy = p[1] - d.start[1];
            if (!d.moved && Math.hypot(dx, dy) < 2) return;
            d.moved = true;
            if (d.type === 'move') {
                const [sx, sy] = snapMove(d, dx, dy, e.altKey);
                d.items.forEach(item => {
                    item.rect = shiftRect(item.origin, sx, sy);
                    item.el.setAttribute('style', pct(d.page, item.rect));
                });
            } else {
                const item = d.items[0];
                const [x0, y0, x1, y1] = item.origin;
                const w = Math.max(8, x1 - x0 + dx);
                item.rect = [x0, y0, x0 + w, y0 + w * (y1 - y0) / (x1 - x0)];
                item.el.setAttribute('style', pct(d.page, item.rect));
            }
            return;
        }
        if (d.type === 'marquee') {
            d.end = p;
            d.moved ||= Math.hypot(p[0] - d.start[0], p[1] - d.start[1]) > 3;
            const [x0, y0, x1, y1] = normRect(d.start, d.end);
            Object.entries({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 }).forEach(([k, v]) => d.el.setAttribute(k, v));
            return;
        }
        if (d.type === 'textmove') {
            host.s.editor.dx = d.dx + p[0] - d.start[0];
            host.s.editor.dy = d.dy + p[1] - d.start[1];
            host.placeEditor(host.s.editor);
            return;
        }
        d.end = p;
        if (d.type === 'draw') {
            const last = d.points[d.points.length - 1];
            if (Math.hypot(p[0] - last[0], p[1] - last[1]) < 0.8) return;
            d.points.push(p);
        }
        drawLive();
    }

    function onPointerUp() {
        if (!host.s?.drag) return;
        const d = host.s.drag;
        host.s.drag = null;
        const page = d.page;
        if (d.type === 'move' || d.type === 'resize') {
            showGuides(page, []);
            if (!d.moved) return;
            const ops = d.items.map(item => moveOp(page, item, item.origin, item.rect.map(round)));
            host.s.reselect = { page: page.i, items: d.items.map((item, i) => ({ kind: item.kind, rect: ops[i].rect })) };
            pushOps(ops);
            return;
        }
        if (d.type === 'marquee') {
            d.el.remove();
            if (!d.moved) {
                if (!d.additive) clearSelection();
                return;
            }
            host.s.suppressClick = true;
            const area = normRect(d.start, d.end);
            const inside = r => r[0] < area[2] && r[2] > area[0] && r[1] < area[3] && r[3] > area[1];
            const items = [
                ...page.data.images.map((image, index) => ({ kind: 'image', index, rect: image.bbox })),
                ...page.data.annots.map((annot, index) => ({ kind: 'annot', index, rect: annot.rect }))
            ].filter(item => inside(item.rect));
            if (items.length || !d.additive) select(page, items, d.additive ? 'add' : 'replace');
            return;
        }
        if (d.type === 'textmove') return;
        const rect = normRect(d.start, d.end).map(round);
        const big = rect[2] - rect[0] > 3 || rect[3] - rect[1] > 3;
        if (d.type === 'draw') {
            if (d.points.length > 1) pushOp({ type: 'annot', page: page.i, kind: 'ink', points: [d.points], color: host.s.opts.ink, width: host.s.opts.width, ...opacityOption() });
            else d.el.remove();
        } else if (d.type === 'markup') {
            const rects = markupRects(page, d);
            if (rects.length) pushOp({ type: 'annot', page: page.i, kind: host.s.opts.markup, rects, color: markColor() });
            else d.el.remove();
        } else if (d.type === 'shape' && big) {
            const kind = host.s.opts.shape;
            const r = kind === 'line' || kind === 'arrow' ? [...d.start, ...d.end] : rect;
            pushOp({ type: 'annot', page: page.i, kind, rect: r, color: host.s.opts.ink, width: host.s.opts.width, ...fillOption(kind), ...opacityOption() });
        } else if ((d.type === 'whiteout' || d.type === 'redact') && big) {
            pushOp({ type: d.type, page: page.i, rect });
        } else if (d.type === 'digital' && rect[2] - rect[0] > 20 && rect[3] - rect[1] > 12) {
            d.el.remove();
            pushOp({ type: 'digital_sign', page: page.i, rect });
            setTool('edit');
        } else {
            d.el.remove();
        }
    }

    function opacityOption() {
        return host.s.opts.opacity < 1 ? { opacity: host.s.opts.opacity } : {};
    }

    function fillOption(kind) {
        return host.s.opts.fill && ['rect', 'ellipse'].includes(kind) ? { fill: host.s.opts.fill } : {};
    }

    function cancelDrag() {
        if (!host.s?.drag) return;
        const d = host.s.drag;
        if (d.el?.ownerSVGElement) d.el.remove();
        if (d.type === 'move' || d.type === 'resize') {
            d.items.forEach(item => item.el.setAttribute('style', pct(d.page, item.origin)));
            showGuides(d.page, []);
        }
        host.s.drag = null;
    }

    function drawLive() {
        const d = host.s.drag;
        const o = host.s.opts;
        const [x0, y0, x1, y1] = normRect(d.start, d.end);
        if (d.type === 'draw') {
            d.el.setAttribute('points', d.points.map(p => p.join(',')).join(' '));
            d.el.setAttribute('style', `fill:none;stroke:${o.ink};stroke-width:${o.width};opacity:${o.opacity};stroke-linecap:round;stroke-linejoin:round`);
        } else if (d.type === 'markup') {
            const rects = markupRects(d.page, d);
            d.el.innerHTML = rects.map(([a, b, c, e]) => {
                if (o.markup === 'highlight') return `<rect x="${a}" y="${b}" width="${c - a}" height="${e - b}" fill="${o.mark}" opacity="0.45"/>`;
                const y = o.markup === 'underline' ? e - 0.5 : (b + e) / 2;
                return `<line x1="${a}" y1="${y}" x2="${c}" y2="${y}" stroke="${markColor()}" stroke-width="1.2"/>`;
            }).join('');
        } else if (d.type === 'shape') {
            const style = `fill:${fillOption(o.shape).fill || 'none'};stroke:${o.ink};stroke-width:${o.width};opacity:${o.opacity}`;
            if (o.shape === 'rect') d.el.innerHTML = `<rect x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" style="${style}"/>`;
            else if (o.shape === 'ellipse') d.el.innerHTML = `<ellipse cx="${(x0 + x1) / 2}" cy="${(y0 + y1) / 2}" rx="${(x1 - x0) / 2}" ry="${(y1 - y0) / 2}" style="${style}"/>`;
            else d.el.innerHTML = `<line x1="${d.start[0]}" y1="${d.start[1]}" x2="${d.end[0]}" y2="${d.end[1]}" style="${style};stroke-linecap:round"/>`;
        } else {
            const fill = d.type === 'redact' ? '#000' : d.type === 'digital' ? 'rgba(37,99,235,0.08)' : '#fff';
            d.el.innerHTML = `<rect x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" fill="${fill}" stroke="#2563eb" stroke-width="0.6" stroke-dasharray="3 2"/>`;
        }
    }

    function markColor() {
        return host.s.opts.markup !== 'highlight' && host.s.opts.mark === MARKS[0] ? '#e11d48' : host.s.opts.mark;
    }

    function nearestWord(page, [x, y]) {
        const words = page.data.words;
        let best = -1;
        let score = Infinity;
        words.forEach((w, i) => {
            const dx = Math.max(w[0] - x, 0, x - w[2]);
            const dy = Math.max(w[1] - y, 0, y - w[3]);
            const d = dx * dx + dy * dy * 4;
            if (d < score) { score = d; best = i; }
        });
        return score < 400 ? best : -1;
    }

    function markupRects(page, d) {
        const words = page.data.words;
        const end = nearestWord(page, d.end);
        if (d.word < 0 || end < 0) {
            const r = normRect(d.start, d.end);
            return r[2] - r[0] > 3 && r[3] - r[1] > 3 ? [r] : [];
        }
        const rects = [];
        let key = null;
        for (let i = Math.min(d.word, end); i <= Math.max(d.word, end); i++) {
            const w = words[i];
            const k = `${w[4]}-${w[5]}`;
            const last = rects[rects.length - 1];
            if (k === key && last) {
                last[0] = Math.min(last[0], w[0]); last[1] = Math.min(last[1], w[1]);
                last[2] = Math.max(last[2], w[2]); last[3] = Math.max(last[3], w[3]);
            } else {
                rects.push(w.slice(0, 4));
                key = k;
            }
        }
        return rects;
    }

    return { cancelDrag, onClick, onPointerDown, onPointerMove, onPointerUp };
};
