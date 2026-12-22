const PdfAgentProposals = host => {
    const { bridge } = host;

    function pageOps(page) {
        if (!host.pageCache.has(page)) host.pageCache.set(page, bridge.opsForPage(page));
        return host.pageCache.get(page);
    }

    function proposals() {
        return Object.values(host.chat?.proposals || {}).sort((a, b) => a.seq - b.seq);
    }

    function chainOf(p) {
        if (host.chainCache.has(p.id)) return host.chainCache.get(p.id);
        const all = proposals();
        const chain = new Set([p.id]);
        const queue = [p];
        while (queue.length) {
            const current = queue.shift();
            all.forEach(q => {
                if (chain.has(q.id)) return;
                if (current.depends_on.includes(q.id) || q.depends_on.includes(current.id)) {
                    chain.add(q.id);
                    queue.push(q);
                }
            });
        }
        chain.forEach(id => host.chainCache.set(id, chain));
        return chain;
    }

    function addsPage(p) {
        return p.ops.some(op => op.type === 'page' && op.action === 'insert');
    }

    function addedPages() {
        if (!host.pageCache.has('added')) host.pageCache.set('added', bridge.ops().filter(op => op.type === 'page' && op.action === 'insert').length);
        return host.pageCache.get('added');
    }

    function hasPage(p, session, before) {
        if (addsPage(p)) {
            const earlier = new Set([...openDependencies(p), ...before].filter(q => q !== p && addsPage(q)));
            return p.page === session.base + addedPages() + earlier.size;
        }
        const source = openDependencies(p).find(q => addsPage(q) && q.page === p.page);
        return source ? hasPage(source, session, before.filter(q => q.seq < source.seq)) : session.order.includes(p.page);
    }

    function fresh(p, before = []) {
        const session = bridge.session();
        if (!session || !p.ops.length || !hasPage(p, session, before)) return false;
        const chain = chainOf(p);
        if (before.some(q => q.page === p.page && !chain.has(q.id))) return false;
        if (!p.base || typeof p.base.count !== 'number') return true;
        const ops = pageOps(p.page).filter(op => !chain.has(op.proposal));
        const last = ops.length ? ops[ops.length - 1].g ?? null : null;
        return ops.length === p.base.count && last === (p.base.last_g ?? null);
    }

    function stateOf(p) {
        if (host.applied.has(p.id)) return 'applied';
        if (p.rejected) return 'rejected';
        return fresh(p) ? 'pending' : 'stale';
    }

    function dependencies(p, seen = new Set()) {
        p.depends_on.forEach(id => {
            const q = host.chat.proposals[id];
            if (!q || seen.has(q)) return;
            seen.add(q);
            dependencies(q, seen);
        });
        return seen;
    }

    function dependents(p) {
        const found = new Set();
        let grew = true;
        while (grew) {
            grew = false;
            proposals().forEach(q => {
                if (found.has(q) || q === p) return;
                if (q.depends_on.some(id => id === p.id || [...found].some(f => f.id === id))) {
                    found.add(q);
                    grew = true;
                }
            });
        }
        return [...found].sort((a, b) => a.seq - b.seq);
    }

    function openDependencies(p) {
        return [...dependencies(p)].filter(q => !host.applied.has(q.id) && !q.rejected).sort((a, b) => a.seq - b.seq);
    }

    function openDependents(p) {
        return dependents(p).filter(q => !host.applied.has(q.id) && !q.rejected);
    }

    return { fresh, openDependencies, openDependents, proposals, stateOf };
};
