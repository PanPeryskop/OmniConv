const PdfEditorInput = host => {
    const { closeNote, closeSheet, compact, pageOf, redo, setTool, setZoom, toPt, toggleSheet, undo } = host;

    const PASTE_WAIT_MS = 120;
    const IMAGES = ['image/png', 'image/jpeg', 'image/webp'];
    const TYPING = 'input, textarea, select, [contenteditable="true"]';
    let pasteTimer = 0;
    let dropPage = null;

    function updateKeyboard() {
        const vv = window.visualViewport;
        if (!vv || !host.s) return;
        const keyboard = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
        host.els.root.style.setProperty('--kb', `${keyboard}px`);
        host.els.root.classList.toggle('keyboard', keyboard > 80);
    }

    function touchInfo(e) {
        const [a, b] = e.touches;
        return { dist: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
    }

    function onTouchStart(e) {
        if (!host.s || e.touches.length !== 2) return;
        host.cancelDrag();
        const info = touchInfo(e);
        host.s.gesture = { dist: info.dist, zoom: host.s.zoom, x: info.x, y: info.y };
    }

    function onTouchMove(e) {
        if (!host.s?.gesture || e.touches.length !== 2) return;
        e.preventDefault();
        const info = touchInfo(e);
        setZoom(host.s.gesture.zoom * info.dist / host.s.gesture.dist, info);
        host.els.scroll.scrollLeft -= info.x - host.s.gesture.x;
        host.els.scroll.scrollTop -= info.y - host.s.gesture.y;
        host.s.gesture.x = info.x;
        host.s.gesture.y = info.y;
    }

    function onTouchEnd(e) {
        if (host.s?.gesture && e.touches.length < 2) setTimeout(() => host.s && (host.s.gesture = null), 50);
    }

    function onWheel(e) {
        if (!host.s || !(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        setZoom(host.s.zoom * Math.exp(-e.deltaY * 0.002), { x: e.clientX, y: e.clientY });
    }

    function onKeyDown(e) {
        if (!host.s || host.els.root.classList.contains('hidden')) return;
        const typing = e.target instanceof Element && e.target.closest('input, textarea, select, [contenteditable="true"]');
        const mod = e.ctrlKey || e.metaKey;
        const asking = !!document.querySelector('dialog[open]');
        if (mod && !e.altKey && ['s', 'f', 'h'].includes(e.key.toLowerCase())) {
            e.preventDefault();
            if (asking) return;
            if (e.key.toLowerCase() === 's') saveNow();
            else host.openFind('replace', e.key.toLowerCase() === 'h' ? 'replacement' : 'query');
            return;
        }
        if (e.key === 'Escape') {
            if (host.s.sheet) closeSheet();
            else if (host.s.editor) host.finishText(true);
            else if (host.s.note) closeNote();
            else if (host.s.selection) host.clearSelection();
            else if (host.s.tool !== 'edit') setTool('edit');
            return;
        }
        if (typing || asking) return;
        if (e.key === '?' && !mod) {
            e.preventDefault();
            toggleSheet('keys');
            return;
        }
        if (!mod && !e.altKey && scrollKey(e)) return;
        const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        if (arrows[e.key] && host.s.selection) {
            e.preventDefault();
            const step = e.shiftKey ? 10 : 1;
            host.nudge(arrows[e.key][0] * step, arrows[e.key][1] * step);
            return;
        }
        const key = e.key.toLowerCase();
        if (mod && key === 'c' && host.s.selection) {
            host.copySelection();
            return;
        }
        if (mod && key === 'v' && host.s.clipboard) {
            clearTimeout(pasteTimer);
            pasteTimer = setTimeout(() => host.s && host.paste(), PASTE_WAIT_MS);
            return;
        }
        if (mod && key === 'd' && host.s.selection) {
            e.preventDefault();
            host.duplicateSelection();
            return;
        }
        if (mod && key === 'a' && host.s.tool === 'edit') {
            e.preventDefault();
            host.selectAll();
            return;
        }
        if (mod && e.key.toLowerCase() === 'z') {
            e.preventDefault();
            e.shiftKey ? redo() : undo();
        } else if (mod && e.key.toLowerCase() === 'y') {
            e.preventDefault();
            redo();
        } else if ((e.key === 'Delete' || e.key === 'Backspace') && host.s.selection) {
            e.preventDefault();
            host.deleteSelection();
        } else if (mod && (e.key === '=' || e.key === '+')) {
            e.preventDefault();
            setZoom(host.s.zoom * 1.25);
        } else if (mod && e.key === '-') {
            e.preventDefault();
            setZoom(host.s.zoom / 1.25);
        } else if (mod && e.key === '0') {
            e.preventDefault();
            setZoom(1);
        }
    }

    function saveNow() {
        host.finishText(true);
        if (host.s.ops.length) host.save();
        else Toast.info(t('pe_no_changes'));
    }

    function scrollKey(e) {
        const { scroll } = host.els;
        const step = scroll.clientHeight * 0.9;
        const places = {
            PageDown: () => scroll.scrollBy({ top: step, behavior: 'instant' }),
            PageUp: () => scroll.scrollBy({ top: -step, behavior: 'instant' }),
            Home: () => host.goTo(host.s.pages[host.s.order[0]]),
            End: () => host.goTo(host.s.pages[host.s.order[host.s.order.length - 1]])
        };
        if (!places[e.key] || !host.s.order?.length || e.target.closest?.('.pe-side')) return false;
        e.preventDefault();
        places[e.key]();
        return true;
    }

    function onCopy(e) {
        if (!host.s?.selection || !host.s.clipboard || e.target.closest?.(TYPING) || String(window.getSelection() || '')) return;
        e.preventDefault();
        e.clipboardData.setData('text/plain', '');
    }

    function onPaste(e) {
        if (!host.s) return;
        const files = [...(e.clipboardData?.files || [])];
        if (files.length) e.stopPropagation();
        const typing = e.target instanceof Element && e.target.closest(TYPING);
        const waiting = pasteTimer;
        clearTimeout(pasteTimer);
        pasteTimer = 0;
        if (typing || document.querySelector('dialog[open]')) return;
        const image = files.find(file => IMAGES.includes(file.type));
        if (image) {
            e.preventDefault();
            const page = host.s.pages[host.s.current];
            if (page) host.insertImage(image, page, visibleCentre(page));
        } else if (waiting && host.s.clipboard) {
            e.preventDefault();
            host.paste();
        }
    }

    function visibleCentre(page) {
        const view = host.els.scroll.getBoundingClientRect();
        const box = page.el.getBoundingClientRect();
        const top = Math.max(view.top, box.top);
        const bottom = Math.min(view.bottom, box.bottom);
        const left = Math.max(view.left, box.left);
        const right = Math.min(view.right, box.right);
        return toPt(page, { clientX: (left + right) / 2, clientY: (top + bottom) / 2 });
    }

    function markDrop(page) {
        if (dropPage === page) return;
        dropPage?.el.classList.remove('drop');
        dropPage = page;
        page?.el.classList.add('drop');
    }

    function onDrag(e) {
        if (!host.s || !(e.dataTransfer?.types && [...e.dataTransfer.types].includes('Files'))) return;
        e.preventDefault();
        e.stopPropagation();
        const page = e.target instanceof Element ? pageOf(e.target) : null;
        if (e.type === 'dragover') {
            e.dataTransfer.dropEffect = page ? 'copy' : 'none';
            markDrop(page);
        }
        if (e.type === 'dragleave' && !e.relatedTarget) markDrop(null);
        if (e.type !== 'drop') return;
        markDrop(null);
        const image = [...e.dataTransfer.files].find(file => IMAGES.includes(file.type));
        if (!image) Toast.info(t('pe_drop_images'));
        else if (page) host.insertImage(image, page, toPt(page, e));
    }

    function editPageNumber() {
        const { pill } = host.els;
        if (!host.s?.order?.length || pill.querySelector('input')) return;
        const total = host.s.order.length;
        const button = pill.querySelector('button');
        const now = host.s.order.indexOf(host.s.current) + 1;
        pill.innerHTML = `<input type="text" inputmode="numeric" maxlength="6" value="${now}" aria-label="${escapeHtml(t('pe_go_to_page'))}"><span>/ ${total}</span>`;
        const input = pill.querySelector('input');
        let open = true;
        const finish = go => {
            if (!open) return;
            open = false;
            const number = Math.round(Number(input.value));
            pill.replaceChildren(button);
            if (!host.s) return;
            if (go && number >= 1) host.goTo(host.s.pages[host.s.order[Math.min(number, total) - 1]]);
            host.showPageNumber();
        };
        input.addEventListener('keydown', e => {
            if (e.key !== 'Enter' && e.key !== 'Escape') return;
            e.preventDefault();
            e.stopPropagation();
            finish(e.key === 'Enter');
        });
        input.addEventListener('blur', () => finish(true));
        input.focus();
        input.select();
    }

    function keysSheet() {
        const mod = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';
        const rows = [
            [`${mod}+S`, 'pe_save'], [`${mod}+F`, 'pe_find'], [`${mod}+H`, 'pe_find_replace'], [`${mod}+Z`, 'pe_undo'], [`${mod}+Y`, 'pe_redo'],
            [`${mod}+C, ${mod}+V`, 'pe_key_copy'], [`${mod}+D`, 'pe_duplicate'], [`${mod}+A`, 'pe_key_all'], ['Delete', 'pe_delete'], ['← ↑ → ↓', 'pe_key_nudge'],
            ['PageUp, PageDown', 'pe_key_scroll'], ['Home, End', 'pe_key_ends'], [`${mod}++, ${mod}+-, ${mod}+0`, 'pe_key_zoom'], ['Esc', 'pe_key_escape'], ['?', 'pe_keys']
        ];
        const keys = text => text.split(', ').map(part => `<kbd>${escapeHtml(part)}</kbd>`).join(' ');
        return `${host.sheetHead('pe_keys')}<dl class="pe-keys">${rows.map(([key, label]) => `<div><dt>${keys(key)}</dt><dd>${escapeHtml(t(label))}</dd></div>`).join('')}</dl>
            <p class="pe-muted">${escapeHtml(t('pe_keys_images'))}</p>`;
    }

    function hideTip() {
        host.els.pages.querySelectorAll('.pe-tip').forEach(el => el.remove());
    }

    function onFixedText(e) {
        const fixed = e.target instanceof Element && host.s?.tool === 'edit' && !host.s.drag ? e.target.closest('.pe-fixed') : null;
        const shown = host.els.pages.querySelector('.pe-tip');
        if (!fixed) return shown && hideTip();
        if (shown?.dataset.for === `${pageOf(fixed).i}:${fixed.dataset.fixed}`) return;
        hideTip();
        const page = pageOf(fixed);
        const box = page.el.getBoundingClientRect();
        const tip = document.createElement('div');
        tip.className = 'pe-tip';
        tip.setAttribute('role', 'status');
        tip.dataset.for = `${page.i}:${fixed.dataset.fixed}`;
        tip.dataset.i18n = 'pe_fixed_text';
        tip.textContent = t('pe_fixed_text');
        page.layer.appendChild(tip);
        const left = Math.min(Math.max(8, e.clientX - box.left + 14), box.width - tip.offsetWidth - 8);
        const below = e.clientY - box.top + 18;
        const bottom = Math.min(box.bottom, host.els.dock.getBoundingClientRect().top) - box.top;
        tip.style.left = `${Math.max(8, left)}px`;
        tip.style.top = `${below + tip.offsetHeight > bottom ? Math.min(below - 30, bottom - 8) - tip.offsetHeight : below}px`;
    }

    function bindInput() {
        window.addEventListener('copy', onCopy, true);
        window.addEventListener('paste', onPaste, true);
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(type => window.addEventListener(type, onDrag, true));
        host.els.pill.addEventListener('click', editPageNumber);
        host.els.pages.addEventListener('pointerover', e => (e.pointerType === 'mouse' ? onFixedText(e) : undefined));
        host.els.pages.addEventListener('click', onFixedText);
        host.els.sheet.addEventListener('keydown', e => host.s?.sheet === 'find' && host.onFindKey(e));
    }

    return { bindInput, keysSheet, onKeyDown, onTouchEnd, onTouchMove, onTouchStart, onWheel, updateKeyboard };
};
