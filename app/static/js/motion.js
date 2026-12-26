const OmniMotion = (() => {
    const QUICK = 220;
    const SPREAD = 240;
    const MOST = 40;
    const root = document.documentElement;
    const still = matchMedia('(prefers-reduced-motion: reduce)');
    let running = null;

    function follow(transition) {
        running = transition;
        transition.finished.catch(() => null).then(() => {
            if (running !== transition) return;
            running = null;
            root.classList.remove('is-spreading');
        });
    }

    function passOn(event) {
        if (!running || !event.isTrusted || event.target !== root) return;
        const { clientX, clientY } = event;
        running.skipTransition();
        requestAnimationFrame(() => {
            const target = document.elementFromPoint(clientX, clientY);
            if (!target) return;
            target.closest('input, select, textarea, button, a, summary, [tabindex]')?.focus({ preventScroll: true });
            target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, composed: true, view: window, clientX, clientY }));
        });
    }

    function spread(source, change) {
        const area = source?.getBoundingClientRect();
        if (still.matches || !document.startViewTransition || !area?.width) return change();
        const [x, y] = [area.left + area.width / 2, area.top + area.height / 2];
        const reach = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
        root.classList.add('is-spreading');
        const transition = document.startViewTransition(change);
        follow(transition);
        transition.ready.then(() => root.animate(
            { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] }, { duration: SPREAD, easing: 'ease-out', pseudoElement: '::view-transition-new(root)' }
        )).catch(() => null);
    }

    function leaving(area) {
        return [...area.querySelectorAll('[data-leaves]')].map(node => {
            const list = node.closest('[data-leave-list]');
            return { node, list: list?.dataset.leaveList, key: node.dataset.leaves, at: [...node.parentNode.children].indexOf(node), box: node.getBoundingClientRect() };
        }).filter(({ list, box }) => list && box.height && box.bottom > 0 && box.top < innerHeight);
    }

    function fade(node, box) {
        node.classList.add('is-leaving');
        node.inert = true;
        node.setAttribute('aria-hidden', 'true');
        [node, ...node.querySelectorAll('[id], [data-id], [data-leaves]')].forEach(item => ['id', 'data-id', 'data-leaves'].forEach(name => item.removeAttribute(name)));
        const inline = getComputedStyle(node).display.startsWith('inline');
        const from = inline ? { opacity: 1 } : { opacity: 1, height: `${box.height}px` };
        const to = inline ? { opacity: 0 } : { opacity: 0, height: 0, paddingBlock: 0, marginBlock: 0, borderBlockWidth: 0 };
        node.animate([from, to], { duration: QUICK, easing: 'ease-out' }).finished.catch(() => null).then(() => node.remove());
    }

    function redraw(area, draw) {
        if (still.matches || !area.getClientRects().length) return draw();
        const before = leaving(area);
        draw();
        const lists = new Map([...area.querySelectorAll('[data-leave-list]')].map(list => [list.dataset.leaveList, list]));
        const here = new Set([...area.querySelectorAll('[data-leaves]')].map(node => `${node.closest('[data-leave-list]')?.dataset.leaveList} ${node.dataset.leaves}`));
        before.filter(({ list, key }) => lists.has(list) && !here.has(`${list} ${key}`)).slice(0, MOST).forEach(({ node, list, at, box }) => {
            lists.get(list).insertBefore(node, lists.get(list).children[at] || null);
            fade(node, box);
        });
    }

    addEventListener('pagereveal', event => { if (event.viewTransition) follow(event.viewTransition); });
    addEventListener('unhandledrejection', event => {
        if (event.reason instanceof DOMException && /^Transition was (aborted|skipped)/.test(event.reason.message)) event.preventDefault();
    });
    document.addEventListener('click', passOn, true);
    return { spread, redraw };
})();

const OmniDone = (() => {
    const MARK = '<svg class="done-mark" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M7.5 12.4l3 3 6-6.4"/></svg>';
    const node = () => document.createRange().createContextualFragment(MARK).firstChild;
    return { mark: MARK, node };
})();
