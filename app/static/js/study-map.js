const StudyMap = (() => {
    const WIDTH = 960;
    const HEIGHT = 640;
    const STEPS = 600;
    const FREE = 0.6;
    const REACH = 85;
    const MARGIN = 16;
    const LEAST_WIDTH = 820;
    const LEAST_HEIGHT = 560;
    const NAMESPACE = 'http://www.w3.org/2000/svg';

    const make = (tag, attributes) => {
        const element = document.createElementNS(NAMESPACE, tag);
        Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
        return element;
    };

    function linesOf(name) {
        const lines = [''];
        name.split(' ').forEach(word => {
            if (lines.at(-1) && lines.at(-1).length + word.length > 17 && lines.length < 3) lines.push('');
            lines[lines.length - 1] = `${lines.at(-1)} ${word}`.trim();
        });
        return lines;
    }

    function nodesOf(concepts) {
        const biggest = Math.max(...concepts.map(concept => concept.size));
        return concepts.map((concept, index) => {
            const lines = linesOf(concept.name);
            const font = 12 + Math.round(5 * concept.size / biggest);
            const angle = index * 2.4;
            const radius = 26 * Math.sqrt(index);
            return {
                index, lines, font, width: Math.max(...lines.map(line => line.length)) * font * 0.56 + 22, height: lines.length * font * 1.2 + 12,
                x: WIDTH / 2 + radius * Math.cos(angle) * 1.4, y: HEIGHT / 2 + radius * Math.sin(angle)
            };
        });
    }

    function settle(nodes, links) {
        for (let step = 0; step < STEPS; step++) {
            const heat = 1 - step / STEPS;
            const moves = nodes.map(node => ({ x: (WIDTH / 2 - node.x) * 0.06, y: (HEIGHT / 2 - node.y) * 0.09 }));
            nodes.forEach((one, i) => nodes.slice(i + 1).forEach(other => {
                const dx = other.x - one.x || 0.1;
                const dy = other.y - one.y || 0.1;
                const size = Math.hypot(dx, dy);
                const push = 300 / (size + 8);
                moves[i].x -= push * dx / size;
                moves[i].y -= push * dy / size;
                moves[other.index].x += push * dx / size;
                moves[other.index].y += push * dy / size;
            }));
            links.forEach(link => {
                const from = nodes[link.from];
                const to = nodes[link.to];
                const dx = to.x - from.x;
                const dy = to.y - from.y;
                const pull = (Math.hypot(dx, dy) - REACH) * 0.09 / (Math.hypot(dx, dy) || 1);
                moves[link.from].x += pull * dx;
                moves[link.from].y += pull * dy;
                moves[link.to].x -= pull * dx;
                moves[link.to].y -= pull * dy;
            });
            nodes.forEach((node, index) => {
                node.x += Math.max(-24, Math.min(24, moves[index].x)) * heat;
                node.y += Math.max(-24, Math.min(24, moves[index].y)) * heat;
            });
            if (step > STEPS * FREE) separate(nodes);
        }
        for (let round = 0; round < 120; round++) separate(nodes);
    }

    function separate(nodes) {
        nodes.forEach((one, i) => nodes.slice(i + 1).forEach(other => {
            const overlapX = (one.width + other.width) / 2 + MARGIN - Math.abs(other.x - one.x);
            const overlapY = (one.height + other.height) / 2 + MARGIN - Math.abs(other.y - one.y);
            if (overlapX <= 0 || overlapY <= 0) return;
            if (overlapX < overlapY) {
                const shift = overlapX / 2 * (other.x < one.x ? -1 : 1);
                one.x -= shift;
                other.x += shift;
            } else {
                const shift = overlapY / 2 * (other.y < one.y ? -1 : 1);
                one.y -= shift;
                other.y += shift;
            }
        }));
    }

    function draw(host, map, onPick) {
        const nodes = nodesOf(map.concepts);
        settle(nodes, map.links);
        const edges = side => nodes.map(node => (side < 2 ? node.x + (side ? 1 : -1) * node.width / 2 : node.y + (side === 3 ? 1 : -1) * node.height / 2));
        const [left, right, top, bottom] = [Math.min(...edges(0)), Math.max(...edges(1)), Math.min(...edges(2)), Math.max(...edges(3))].map((edge, side) => edge + (side % 2 ? 12 : -12));
        const [width, height] = [Math.max(LEAST_WIDTH, right - left), Math.max(LEAST_HEIGHT, bottom - top)];
        const svg = make('svg', { viewBox: `${(left + right - width) / 2} ${(top + bottom - height) / 2} ${width} ${height}`, class: 'study-map', role: 'group' });
        const lines = map.links.map(link => {
            const [from, to] = [nodes[link.from], nodes[link.to]];
            return make('line', { class: 'map-link', x1: from.x, y1: from.y, x2: to.x, y2: to.y });
        });
        const boxes = nodes.map(node => {
            const box = make('g', { class: 'map-node', tabindex: 0, role: 'button', 'aria-label': map.concepts[node.index].name, transform: `translate(${node.x} ${node.y})` });
            box.append(make('rect', { x: -node.width / 2, y: -node.height / 2, width: node.width, height: node.height, rx: Math.min(16, node.height / 2) }));
            node.lines.forEach((line, row) => {
                const text = make('text', { y: (row - (node.lines.length - 1) / 2) * node.font * 1.2 + node.font * 0.35, 'font-size': node.font });
                text.textContent = line;
                box.append(text);
            });
            return box;
        });
        svg.append(...lines, ...boxes);

        function pick(index) {
            const near = new Set([index]);
            map.links.forEach((link, number) => {
                const own = link.from === index || link.to === index;
                lines[number].classList.toggle('is-near', own);
                if (own) near.add(link.from).add(link.to);
            });
            boxes.forEach((box, number) => {
                box.classList.toggle('is-picked', number === index);
                box.classList.toggle('is-far', index !== null && !near.has(number));
                box.setAttribute('aria-pressed', number === index);
            });
            onPick(index);
        }

        const chosen = event => boxes.indexOf(event.target.closest('.map-node'));
        svg.addEventListener('click', event => {
            const index = chosen(event);
            pick(index < 0 || boxes[index].classList.contains('is-picked') ? null : index);
        });
        svg.addEventListener('keydown', event => {
            if (event.key !== 'Enter' && event.key !== ' ') return;
            event.preventDefault();
            pick(chosen(event));
        });
        host.replaceChildren(svg);
        return pick;
    }

    return { draw };
})();
