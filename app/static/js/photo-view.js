const PhotoView = (() => {
    const MARK = '#ff2d55';
    const MOST_ZOOM = 12;
    const STEP = 1.4;
    const CHECKER = 10;
    const SMALLEST_BOX = 3;

    const layer = (width, height) => Object.assign(document.createElement('canvas'), { width, height });

    function create({ canvas, stage, onStroke, onEdit }) {
        const ctx = canvas.getContext('2d');
        const view = { scale: 1, x: 0, y: 0, fitted: true };
        const state = { before: null, after: null, mask: null, marks: null, tool: 'move', brush: 36, compare: 0, backdrop: null, stroke: null, pointer: null, locked: false };
        const pointers = new Map();
        const checker = layer(CHECKER * 2, CHECKER * 2);
        let pinch = null;
        let waiting = false;

        const paint = checker.getContext('2d');
        paint.fillStyle = '#fff';
        paint.fillRect(0, 0, checker.width, checker.height);
        paint.fillStyle = '#d4d4d4';
        paint.fillRect(0, 0, CHECKER, CHECKER);
        paint.fillRect(CHECKER, CHECKER, CHECKER, CHECKER);

        const ratio = () => window.devicePixelRatio || 1;
        const area = () => ({ width: stage.clientWidth, height: stage.clientHeight });

        function fit() {
            if (!state.before) return;
            const { width, height } = area();
            view.scale = Math.min(width / state.before.width, height / state.before.height);
            view.x = (width - state.before.width * view.scale) / 2;
            view.y = (height - state.before.height * view.scale) / 2;
            view.fitted = true;
            draw();
        }

        function hold() {
            const { width, height } = area();
            const wide = state.before.width * view.scale, high = state.before.height * view.scale;
            view.x = wide <= width ? (width - wide) / 2 : Math.min(0, Math.max(width - wide, view.x));
            view.y = high <= height ? (height - high) / 2 : Math.min(0, Math.max(height - high, view.y));
        }

        function zoom(times, x = area().width / 2, y = area().height / 2) {
            if (!state.before) return;
            const { width, height } = area();
            const whole = Math.min(width / state.before.width, height / state.before.height);
            const scale = Math.min(Math.max(whole, view.scale * times), Math.max(whole, 1) * MOST_ZOOM);
            view.x = x - (x - view.x) * scale / view.scale;
            view.y = y - (y - view.y) * scale / view.scale;
            view.scale = scale;
            view.fitted = scale === whole;
            hold();
            draw();
        }

        function resize() {
            const { width, height } = area();
            if (!width) return;
            canvas.width = Math.round(width * ratio());
            canvas.height = Math.round(height * ratio());
            if (view.fitted) fit();
            else {
                hold();
                draw();
            }
        }

        function draw() {
            if (waiting) return;
            waiting = true;
            requestAnimationFrame(() => {
                waiting = false;
                render();
            });
        }

        function render() {
            ctx.setTransform(1, 0, 0, 1, 0, 0);
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            if (!state.before) return;
            const { width, height } = state.before;
            const zoomed = view.scale * ratio();
            const left = view.x * ratio(), top = view.y * ratio();
            ctx.fillStyle = state.backdrop || ctx.createPattern(checker, 'repeat');
            ctx.fillRect(left, top, width * zoomed, height * zoomed);
            ctx.imageSmoothingEnabled = zoomed < 4;
            ctx.setTransform(zoomed, 0, 0, zoomed, left, top);
            ctx.drawImage(state.after || state.before, 0, 0);
            const edge = width * state.compare / 100;
            if (state.compare && state.after) {
                ctx.save();
                ctx.beginPath();
                ctx.rect(0, 0, edge, height);
                ctx.clip();
                ctx.clearRect(0, 0, edge, height);
                ctx.drawImage(state.before, 0, 0);
                ctx.restore();
            }
            if (state.marks) {
                ctx.globalAlpha = 0.5;
                ctx.drawImage(state.marks, 0, 0);
                ctx.globalAlpha = 1;
            }
            if (state.compare && state.after) line(edge, height, zoomed);
            if (state.stroke?.box) outline(state.stroke, zoomed);
            if (state.pointer && !['move', 'box'].includes(state.tool) && !state.locked) ring(state.pointer, zoomed);
        }

        function line(edge, height, zoomed) {
            for (const [color, thick] of [['rgba(0,0,0,0.6)', 4], ['#fff', 2]]) {
                ctx.strokeStyle = color;
                ctx.lineWidth = thick * ratio() / zoomed;
                ctx.beginPath();
                ctx.moveTo(edge, 0);
                ctx.lineTo(edge, height);
                ctx.stroke();
            }
        }

        function outline({ points: [[x0, y0], [x1, y1]] }, zoomed) {
            ctx.strokeStyle = MARK;
            ctx.lineWidth = 2 * ratio() / zoomed;
            ctx.strokeRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
        }

        function ring([x, y], zoomed) {
            for (const [color, extra] of [['rgba(0,0,0,0.7)', 1.5], ['#fff', 0]]) {
                ctx.strokeStyle = color;
                ctx.lineWidth = 1.5 * ratio() / zoomed;
                ctx.beginPath();
                ctx.arc(x, y, state.brush / 2 / view.scale + extra * ratio() / zoomed, 0, Math.PI * 2);
                ctx.stroke();
            }
        }

        function place(event) {
            const box = canvas.getBoundingClientRect();
            return [event.clientX - box.left, event.clientY - box.top];
        }

        const onPhoto = ([x, y]) => [(x - view.x) / view.scale, (y - view.y) / view.scale];

        function between() {
            const [one, two] = [...pointers.values()];
            return { x: (one[0] + two[0]) / 2, y: (one[1] + two[1]) / 2, far: Math.max(1, Math.hypot(one[0] - two[0], one[1] - two[1])) };
        }

        function drop() {
            if (!state.stroke) return;
            state.stroke = null;
            onEdit();
        }

        canvas.addEventListener('pointerdown', event => {
            if (!state.before || state.locked || event.button > 1) return;
            event.preventDefault();
            canvas.focus({ preventScroll: true });
            canvas.setPointerCapture(event.pointerId);
            pointers.set(event.pointerId, place(event));
            if (pointers.size === 2) {
                drop();
                pinch = between();
                return;
            }
            if (pointers.size > 2 || state.tool === 'move' || event.button === 1) return;
            const point = onPhoto(place(event));
            const box = state.tool === 'box';
            state.stroke = { tool: state.tool, box, size: state.brush / view.scale, points: box ? [point, point] : [point] };
            if (!box) onStroke(state.stroke, 0);
            draw();
        });

        canvas.addEventListener('pointermove', event => {
            const now = place(event);
            state.pointer = event.pointerType === 'touch' ? null : onPhoto(now);
            const last = pointers.get(event.pointerId);
            if (!last) return draw();
            pointers.set(event.pointerId, now);
            if (pinch && pointers.size === 2) {
                const next = between();
                view.x += next.x - pinch.x;
                view.y += next.y - pinch.y;
                zoom(next.far / pinch.far, next.x, next.y);
                pinch = next;
                return;
            }
            if (pinch) return;
            if (!state.stroke) {
                view.x += now[0] - last[0];
                view.y += now[1] - last[1];
                hold();
                return draw();
            }
            const { stroke } = state;
            if (stroke.box) stroke.points[1] = onPhoto(now);
            else {
                const steps = event.getCoalescedEvents?.() || [];
                const from = stroke.points.length;
                stroke.points.push(...(steps.length ? steps : [event]).map(step => onPhoto(place(step))));
                onStroke(stroke, from);
            }
            draw();
        });

        function lift(event) {
            pointers.delete(event.pointerId);
            if (!pointers.size) pinch = null;
            const { stroke } = state;
            if (!stroke) return;
            if (event.type === 'pointercancel') return drop();
            state.stroke = null;
            const [[x0, y0], [x1, y1] = []] = stroke.points;
            const drawn = !stroke.box || Math.min(Math.abs(x1 - x0), Math.abs(y1 - y0)) * view.scale > SMALLEST_BOX;
            onEdit(drawn ? stroke : null);
            draw();
        }

        canvas.addEventListener('pointerup', lift);
        canvas.addEventListener('pointercancel', lift);
        canvas.addEventListener('pointerleave', () => {
            state.pointer = null;
            draw();
        });
        canvas.addEventListener('wheel', event => {
            if (!event.ctrlKey && !event.metaKey) return;
            event.preventDefault();
            zoom(Math.exp(-event.deltaY / 300), ...place(event));
        }, { passive: false });
        new ResizeObserver(resize).observe(stage);

        function set(values) {
            const fresh = values.before && (values.before.width !== state.before?.width || values.before.height !== state.before?.height);
            Object.assign(state, values);
            stage.classList.toggle('is-moving', state.tool === 'move');
            if (fresh) {
                resize();
                fit();
            }
            draw();
        }

        return { set, fit, zoomIn: () => zoom(STEP), zoomOut: () => zoom(1 / STEP), scale: () => view.scale };
    }

    function trace(ctx, stroke, from = 0) {
        const { points, size, box } = stroke;
        if (box) {
            const [[x0, y0], [x1, y1]] = points;
            ctx.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
            return;
        }
        ctx.lineWidth = size;
        ctx.lineCap = ctx.lineJoin = 'round';
        ctx.beginPath();
        ctx.moveTo(...points[Math.max(0, from - 1)]);
        points.slice(from).forEach(point => ctx.lineTo(...point));
        ctx.stroke();
    }

    return { create, layer, trace, MARK };
})();
