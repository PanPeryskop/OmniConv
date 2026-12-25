const OmniPileState = (() => {
    const MOST_UNDO = 200;

    function create(data) {
        const pages = data.pages;
        const named = new Map(data.state.groups.map(group => [group.pages[0], group.name]));
        const past = [];
        let state = structuredClone(data.state);

        const nameFor = page => named.get(page) || pages[page].name;
        const groupOf = page => state.groups.findIndex(group => group.pages.includes(page));
        const count = () => state.groups.reduce((sum, group) => sum + group.pages.length, 0);

        function tidy() {
            state.groups = state.groups.filter(group => group.pages.length);
            state.groups.forEach(group => { if (!group.named) group.name = nameFor(group.pages[0]); });
        }

        function change(work) {
            const before = structuredClone(state);
            if (work() === false) return false;
            tidy();
            if (JSON.stringify(before) === JSON.stringify(state)) return false;
            past.push(before);
            if (past.length > MOST_UNDO) past.shift();
            return true;
        }

        const split = page => change(() => {
            const at = groupOf(page);
            const place = state.groups[at]?.pages.indexOf(page);
            if (!(place > 0)) return false;
            const rest = state.groups[at].pages.splice(place);
            state.groups.splice(at + 1, 0, { name: '', pages: rest, named: false });
        });

        const join = at => change(() => {
            if (!(at > 0)) return false;
            state.groups[at - 1].pages.push(...state.groups[at].pages);
            state.groups.splice(at, 1);
        });

        const takeBack = at => change(() => {
            if (!(at > 0) || state.groups[at - 1].pages.length < 2) return false;
            state.groups[at].pages.unshift(state.groups[at - 1].pages.pop());
        });

        const giveBack = at => change(() => {
            if (!(at > 0) || state.groups[at].pages.length < 2) return false;
            state.groups[at - 1].pages.push(state.groups[at].pages.shift());
        });

        const move = (page, step) => change(() => {
            const at = groupOf(page);
            const group = state.groups[at]?.pages;
            if (!group) return false;
            const place = group.indexOf(page);
            const next = state.groups[at + step];
            if (group[place + step] !== undefined) [group[place], group[place + step]] = [group[place + step], group[place]];
            else if (next) {
                group.splice(place, 1);
                if (step > 0) next.pages.unshift(page);
                else next.pages.push(page);
            } else return false;
        });

        const trash = page => change(() => {
            const at = groupOf(page);
            if (at < 0) return false;
            state.groups[at].pages = state.groups[at].pages.filter(other => other !== page);
            state.trash = [...state.trash, page].sort((one, two) => one - two);
        });

        function putBack(page) {
            state.trash = state.trash.filter(other => other !== page);
            const near = state.groups.flatMap(group => group.pages).filter(other => other < page);
            if (near.length) {
                const before = Math.max(...near);
                const group = state.groups[groupOf(before)].pages;
                group.splice(group.indexOf(before) + 1, 0, page);
            } else if (state.groups.length) state.groups[0].pages.unshift(page);
            else state.groups.push({ name: '', pages: [page], named: false });
        }

        const restore = page => change(() => state.trash.includes(page) && putBack(page));
        const restoreAll = () => change(() => { [...state.trash].forEach(putBack); });
        const turn = page => change(() => { state.turns[page] = ((state.turns[page] || 0) + 90) % 360; });

        const rename = (at, name) => change(() => {
            const wanted = name.trim();
            state.groups[at].named = Boolean(wanted);
            state.groups[at].name = wanted;
        });

        const reorder = offer => change(() => {
            const firsts = new Set(offer.groups.map(group => group[0]));
            const groups = [];
            let cut = true;
            offer.order.forEach(page => {
                cut ||= firsts.has(page);
                if (state.trash.includes(page)) return;
                if (cut) groups.push({ name: '', pages: [], named: false });
                groups.at(-1).pages.push(page);
                cut = false;
            });
            state.groups = groups;
        });

        function undo() {
            if (!past.length) return false;
            state = past.pop();
            return true;
        }

        return {
            split, join, takeBack, giveBack, move, trash, restore, restoreAll, turn, rename, reorder, undo, count, groupOf,
            get: () => state, canUndo: () => past.length > 0
        };
    }

    return { create };
})();
