const PdfEditorText = host => {
    const { FAMILY_CSS, clamp, clearSelection, closeSheet, editorChanged, hex, pushOp, renderContext, round, toPt } = host;

    function ensureFont(span) {
        if (!span.f || host.s.fonts[span.f] !== undefined || !window.FontFace) return;
        host.s.fonts[span.f] = null;
        const face = new FontFace(`pef-${span.f}`, `url(/api/pdf/edit/font/${encodeURIComponent(host.s.fileId)}/${span.f})`, {
            weight: span.b ? '700' : '400', style: span.i ? 'italic' : 'normal'
        });
        face.load().then(f => { document.fonts.add(f); host.s && (host.s.fonts[span.f] = true); }).catch(() => { host.s && (host.s.fonts[span.f] = false); });
    }

    function familyCss(span) {
        const names = (span.n || []).map(n => `"${String(n).replace(/["\\]/g, '')}"`);
        return [span.f ? `"pef-${span.f}"` : '', ...names, FAMILY_CSS[span.k] || FAMILY_CSS.sans].filter(Boolean).join(', ');
    }

    function spanHtml(span, text) {
        ensureFont(span);
        const family = familyCss(span);
        const cs = Number(span.cs) || 0;
        const rise = Number(span.rise) || 0;
        const extra = `${cs ? `letter-spacing:calc(var(--pp) * ${cs}px);` : ''}${rise ? `vertical-align:calc(var(--pp) * ${rise}px);` : ''}`;
        return `<span data-f="${span.f || 0}" data-k="${span.k || 'sans'}" data-lib="${escapeHtml(span.lib || '')}" data-s="${span.s}" data-cs="${cs}" data-rise="${rise}" style="font-size:calc(var(--pp) * ${span.s}px);font-weight:${span.b ? 700 : 400};font-style:${span.i ? 'italic' : 'normal'};color:${span.c};font-family:${escapeHtml(family)};${extra}">${escapeHtml(text)}</span>`;
    }

    function blockHtml(block) {
        let html = '';
        block.lines.forEach((line, i) => {
            const next = block.lines[i + 1];
            line.spans.forEach((span, j) => {
                let text = span.t;
                if (j === line.spans.length - 1 && next && !line.brk) {
                    const trimmed = text.replace(/\s+$/, '');
                    const nextChar = next.spans[0]?.t.trimStart()[0] || '';
                    if (/[­]$/.test(trimmed) || (/-$/.test(trimmed) && /\p{Ll}/u.test(nextChar))) text = trimmed.slice(0, -1);
                    else if (!/\s$/.test(text)) text += ' ';
                }
                html += spanHtml(span, text);
            });
            if (line.brk && next) html += '<br>';
        });
        return html;
    }

    function sampleBackground(page, [x0, y0, x1, y1]) {
        try {
            if (!page.canvas) {
                const canvas = document.createElement('canvas');
                canvas.width = page.img.naturalWidth;
                canvas.height = page.img.naturalHeight;
                canvas.getContext('2d', { willReadFrequently: true }).drawImage(page.img, 0, 0);
                page.canvas = canvas;
            }
            const ctx = page.canvas.getContext('2d', { willReadFrequently: true });
            const sx = page.canvas.width / page.w;
            const sy = page.canvas.height / page.h;
            const points = [[x0 - 2, y0 - 2], [x1 + 2, y0 - 2], [x0 - 2, y1 + 2], [x1 + 2, y1 + 2], [(x0 + x1) / 2, y0 - 2], [(x0 + x1) / 2, y1 + 2], [x0 - 2, (y0 + y1) / 2], [x1 + 2, (y0 + y1) / 2]];
            const samples = points.map(([x, y]) => [...ctx.getImageData(clamp(Math.round(x * sx), 0, page.canvas.width - 1), clamp(Math.round(y * sy), 0, page.canvas.height - 1), 1, 1).data]);
            const median = k => samples.map(p => p[k]).sort((a, b) => a - b)[samples.length >> 1];
            return hex(`rgb(${median(0)},${median(1)},${median(2)})`);
        } catch (err) {
            return '#ffffff';
        }
    }

    function nearestSpan(page, [x, y]) {
        let best = null;
        let score = Infinity;
        (page.data?.blocks || []).forEach(block => {
            const [x0, y0, x1, y1] = block.bbox;
            const d = Math.hypot(Math.max(x0 - x, 0, x - x1), Math.max(y0 - y, 0, y - y1) * 1.5);
            if (d < score) { score = d; best = block; }
        });
        return score < 160 ? best?.lines[0]?.spans[0] || null : null;
    }

    function beginText(page, block, e) {
        finishText(true);
        clearSelection();
        const at = toPt(page, e);
        const inherited = block ? null : nearestSpan(page, at);
        const first = block?.lines[0]?.spans[0] || inherited;
        const size = first?.s || host.s.opts.textSize;
        const lh = block?.lh || 1.2;
        const bbox = block ? block.bbox.slice() : [at[0], at[1] - size * 0.9, at[0] + size * 6, at[1] + size * 0.3];
        const baseline = block ? block.baseline : at[1];
        const grow = !block || block.lines.every(line => line.brk);
        const wrap = document.createElement('div');
        wrap.className = `pe-text-wrap ${grow ? 'grow' : ''}`;
        const box = document.createElement('div');
        box.className = 'pe-text-box';
        box.contentEditable = 'true';
        box.dataset.family = first ? 'original' : 'sans';
        box.dataset.s = size;
        box.style.fontSize = `calc(var(--pp) * ${size}px)`;
        box.style.lineHeight = lh;
        box.style.textAlign = block?.align || 'left';
        box.style.color = block || (inherited && !host.s.opts.textColorPicked) ? first.c : host.s.opts.textColor;
        box.innerHTML = block ? blockHtml(block) : '';
        if (inherited) {
            ensureFont(inherited);
            Object.assign(box.dataset, { f: inherited.f || 0, k: inherited.k || 'sans', lib: inherited.lib || '', cs: inherited.cs || 0, rise: 0 });
            Object.assign(box.style, {
                fontFamily: familyCss(inherited), fontWeight: inherited.b ? 700 : 400, fontStyle: inherited.i ? 'italic' : 'normal',
                letterSpacing: inherited.cs ? `calc(var(--pp) * ${inherited.cs}px)` : ''
            });
        }
        const bg = sampleBackground(page, bbox);
        box.style.background = bg;
        wrap.innerHTML = '<span class="pe-grip" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3"/></svg></span>';
        wrap.appendChild(box);
        page.layer.appendChild(wrap);
        host.s.editor = { page, block, wrap, box, bbox, baseline, lh, size, grow, bg, dx: 0, dy: 0, family: box.dataset.family, align: box.style.textAlign };
        placeEditor(host.s.editor);
        host.s.editor.initial = JSON.stringify(serialize(host.s.editor));
        renderContext();
        box.focus({ preventScroll: true });
        placeCaret(box, e);
        box.addEventListener('paste', ev => {
            ev.preventDefault();
            document.execCommand('insertText', false, ev.clipboardData.getData('text/plain'));
        });
        box.addEventListener('beforeinput', ev => {
            if (ev.inputType === 'insertParagraph') {
                ev.preventDefault();
                document.execCommand('insertLineBreak');
            }
        });
        setTimeout(() => host.s?.editor?.box === box && wrap.scrollIntoView({ block: 'nearest', inline: 'nearest' }), 300);
    }

    function placeCaret(box, e) {
        const sel = window.getSelection();
        let range = null;
        if (document.caretRangeFromPoint) range = document.caretRangeFromPoint(e.clientX, e.clientY);
        else if (document.caretPositionFromPoint) {
            const pos = document.caretPositionFromPoint(e.clientX, e.clientY);
            if (pos) {
                range = document.createRange();
                range.setStart(pos.offsetNode, pos.offset);
            }
        }
        if (!range || !box.contains(range.startContainer)) {
            range = document.createRange();
            range.selectNodeContents(box);
            range.collapse(false);
        }
        sel.removeAllRanges();
        sel.addRange(range);
    }

    function placeEditor(ed) {
        const page = ed.page;
        const [x0, , x1] = ed.bbox;
        const top = ed.baseline - ed.size * (0.9 + (ed.lh - 1.15) / 2) + ed.dy;
        ed.wrap.style.left = `${(x0 + ed.dx) / page.w * 100}%`;
        ed.wrap.style.top = `${top / page.h * 100}%`;
        ed.wrap.style.minWidth = `${(x1 - x0) / page.w * 100}%`;
        if (!ed.grow) ed.wrap.style.width = `${(x1 - x0) / page.w * 100}%`;
    }

    function startTextMove(e) {
        e.preventDefault();
        const ed = host.s.editor;
        host.s.drag = { type: 'textmove', page: ed.page, start: toPt(ed.page, e), dx: ed.dx, dy: ed.dy };
    }

    function serialize(ed) {
        const box = ed.box;
        const pp = ed.page.el.clientWidth / ed.page.w;
        const runs = [];
        const add = (text, el) => {
            const cs = getComputedStyle(el);
            const host = el.closest('[data-f]');
            const run = {
                t: text, s: round(parseFloat(cs.fontSize) / pp), c: hex(cs.color),
                b: parseInt(cs.fontWeight, 10) >= 600, i: cs.fontStyle !== 'normal',
                f: host ? Number(host.dataset.f) : 0, k: host?.dataset.k || 'sans',
                cs: Number(host?.dataset.cs) || 0, rise: Number(host?.dataset.rise) || 0, lib: host?.dataset.lib || ''
            };
            const prev = runs[runs.length - 1];
            if (prev && ['s', 'c', 'b', 'i', 'f', 'k', 'cs', 'rise', 'lib'].every(key => prev[key] === run[key])) prev.t += text;
            else runs.push(run);
        };
        const walk = node => node.childNodes.forEach(child => {
            if (child.nodeType === 3) {
                if (child.data) add(child.data.replace(/ /g, ' '), child.parentElement);
            } else if (child.nodeName === 'BR') {
                add('\n', child.parentElement);
            } else if (child.nodeType === 1) {
                if (/^(DIV|P|LI)$/.test(child.nodeName) && runs.length && !runs[runs.length - 1].t.endsWith('\n')) add('\n', box);
                walk(child);
            }
        });
        walk(box);
        const last = runs[runs.length - 1];
        if (last) last.t = last.t.replace(/\n+$/, '');
        return runs.filter(r => r.t);
    }

    function formatBox(command) {
        const ed = host.s.editor;
        if (!ed) return;
        ed.box.focus({ preventScroll: true });
        document.execCommand('styleWithCSS', false, true);
        const sel = window.getSelection();
        if (sel.isCollapsed || !ed.box.contains(sel.anchorNode)) {
            const range = document.createRange();
            range.selectNodeContents(ed.box);
            sel.removeAllRanges();
            sel.addRange(range);
            command();
            sel.collapseToEnd();
        } else {
            command();
        }
    }

    function pickColor() {
        const ed = host.s.editor;
        const sel = window.getSelection();
        const range = sel.rangeCount && ed?.box.contains(sel.anchorNode) ? sel.getRangeAt(0).cloneRange() : null;
        new window.EyeDropper().open().then(({ sRGBHex }) => {
            if (host.s?.editor !== ed) return;
            if (range) {
                sel.removeAllRanges();
                sel.addRange(range);
            }
            formatBox(() => document.execCommand('foreColor', false, sRGBHex));
        }).catch(() => {});
    }

    function resizeBox(delta) {
        const ed = host.s.editor;
        if (!ed) return;
        [ed.box, ...ed.box.querySelectorAll('[data-s]')].forEach(el => {
            const size = clamp(Number(el.dataset.s) + delta, 4, 200);
            el.dataset.s = size;
            el.style.fontSize = `calc(var(--pp) * ${size}px)`;
        });
        ed.size = clamp(ed.size + delta, 4, 200);
        placeEditor(ed);
    }

    function finishText(save) {
        const ed = host.s?.editor;
        if (!ed) return;
        if (host.s.sheet === 'ai') closeSheet();
        const runs = serialize(ed);
        host.s.editor = null;
        const family = ed.box.dataset.family;
        const align = ed.box.style.textAlign || 'left';
        const changed = editorChanged(ed);
        const empty = !runs.some(r => r.t.trim());
        if (save && changed && !(empty && !ed.block)) {
            const [x0, y0, x1, y1] = ed.bbox;
            const op = {
                type: 'text', page: ed.page.i,
                remove: ed.block ? [...ed.block.lines.flatMap(l => l.rects), ...(ed.block.extra || [])] : [],
                rect: [x0 + ed.dx, y0 + ed.dy, x1 + ed.dx, y1 + ed.dy].map(round),
                baseline: round(ed.baseline + ed.dy), lh: ed.lh, align, family, grow: ed.grow,
                runs: empty ? [] : runs
            };
            ed.box.contentEditable = 'false';
            ed.wrap.classList.add('pending');
            if (empty) ed.wrap.classList.add('empty');
            pushOp(op);
        } else {
            ed.wrap.remove();
        }
        window.getSelection()?.removeAllRanges();
        renderContext();
    }

    return { beginText, finishText, formatBox, pickColor, placeEditor, resizeBox, serialize, spanHtml, startTextMove };
};
