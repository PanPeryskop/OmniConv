const PdfEditorInput = host => {
    const { closeNote, closeSheet, redo, setTool, setZoom, undo } = host;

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
        if (e.key === 'Escape') {
            if (host.s.sheet) closeSheet();
            else if (host.s.editor) host.finishText(true);
            else if (host.s.note) closeNote();
            else if (host.s.selection) host.clearSelection();
            else if (host.s.tool !== 'edit') setTool('edit');
            return;
        }
        if (typing) return;
        const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        if (arrows[e.key] && host.s.selection) {
            e.preventDefault();
            const step = e.shiftKey ? 10 : 1;
            host.nudge(arrows[e.key][0] * step, arrows[e.key][1] * step);
            return;
        }
        const key = e.key.toLowerCase();
        if (mod && key === 'c' && host.s.selection) {
            e.preventDefault();
            host.copySelection();
            return;
        }
        if (mod && key === 'v' && host.s.clipboard) {
            e.preventDefault();
            host.paste();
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

    return { onKeyDown, onTouchEnd, onTouchMove, onTouchStart, onWheel, updateKeyboard };
};
