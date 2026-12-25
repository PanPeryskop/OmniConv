(() => {
    const $ = id => document.getElementById(id);
    const pileId = $('pile').dataset.pile;
    const SAVE_MS = 400;
    const THUMB = 240;
    const LARGE = 1400;
    const ICONS = {
        cut: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
        join: '<path d="M12 5v14M7 14l5 5 5-5M7 10l5-5 5 5"/>',
        less: '<path d="M15 6l-6 6 6 6"/>',
        more: '<path d="M9 6l6 6-6 6"/>'
    };
    const tiles = new Map();
    let data = null;
    let pile = null;
    let viewed = null;
    let timer = null;
    let job = null;
    let last = null;
    let seen = -1;

    const shown = (id, visible) => $(id).classList.toggle('hidden', !visible);
    const address = (page, width) => `/api/reviews/${encodeURIComponent(pileId)}/files/stack/page/${page + 1}?w=${width}`;
    const make = (tag, className = '', text = '') => {
        const element = document.createElement(tag);
        element.className = className;
        element.textContent = text;
        return element;
    };

    function button(icon, label, action, className) {
        const made = make('button', className);
        made.type = 'button';
        made.title = label;
        made.setAttribute('aria-label', label);
        made.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[icon]}</svg>`;
        made.addEventListener('click', action);
        return made;
    }

    function reason(before, page) {
        const border = data.borders[page];
        if (!border || border.before !== before) return { cut: null, unsure: false, why: '' };
        const why = border.reasons.map(({ code, ...vars }) => t(`pile_why_${code}`, vars)).join(', ');
        return { cut: border.cut, unsure: border.unsure, why, doubt: border.doubt };
    }

    function explain(before, page, cut) {
        const known = reason(before, page);
        const why = known.cut === null || known.cut !== cut ? t('pile_why_yours') : known.why || t('pile_why_none');
        const unsure = known.unsure && known.cut === cut;
        const text = t(cut ? 'pile_cut_because' : 'pile_joined_because', { why });
        return { text: unsure && known.doubt ? `${text}. ${t('pile_doubt', { text: known.doubt })}` : text, unsure };
    }

    function tile(page) {
        if (tiles.has(page)) return tiles.get(page);
        const made = make('button', 'pile-page');
        made.type = 'button';
        made.dataset.page = page;
        const sheet = make('span', 'pile-sheet');
        const image = make('img');
        image.loading = 'lazy';
        image.decoding = 'async';
        image.alt = '';
        image.src = address(page, THUMB);
        sheet.append(image);
        made.append(sheet, make('span', 'pile-number', String(page + 1)));
        made.addEventListener('click', () => open(page));
        tiles.set(page, made);
        return made;
    }

    function dress(page) {
        const made = tile(page);
        const { unread } = data.pages[page];
        const turn = pile.get().turns[page] || 0;
        made.dataset.turn = turn;
        const image = made.querySelector('img');
        image.style.transform = turn ? `rotate(${turn}deg)` : '';
        made.classList.toggle('is-unread', unread);
        made.setAttribute('aria-label', [t('pile_page', { page: page + 1 }), unread ? t('pile_unread') : data.pages[page].text].filter(Boolean).join(': '));
        return made;
    }

    function gap(before, page) {
        const { text, unsure } = explain(before, page, false);
        const made = button('cut', t('pile_split', { page: page + 1 }), () => act(() => pile.split(page), 'pile_done_split', () => head(pile.groupOf(page))), 'pile-gap');
        made.title = text;
        made.classList.toggle('is-unsure', unsure);
        made.dataset.gap = page;
        return made;
    }

    const head = at => $('pileGroups').children[at]?.querySelector('.pile-name');

    function card(group, at) {
        const section = make('section', 'panel pile-group');
        section.dataset.group = at;
        const top = make('div', 'pile-head');
        const name = make('input', 'text-input pile-name');
        name.value = group.name;
        name.maxLength = 90;
        name.placeholder = t('pile_untitled', { number: at + 1 });
        name.setAttribute('aria-label', t('pile_name_label', { number: at + 1 }));
        name.addEventListener('change', () => act(() => pile.rename(at, name.value), 'pile_done_renamed'));
        name.addEventListener('keydown', event => { if (event.key === 'Enter') name.blur(); });
        top.append(make('span', 'pile-count', String(at + 1)), name);
        section.append(top);
        const about = make('div', 'pile-about');
        if (at) {
            const before = pile.get().groups[at - 1].pages;
            const { text, unsure } = explain(before.at(-1), group.pages[0], true);
            const why = make('p', 'pile-why', text);
            section.classList.toggle('is-unsure', unsure);
            if (unsure) why.prepend(make('strong', '', `${t('pile_unsure')}. `));
            const first = group.pages[0];
            const buttons = make('div', 'pile-borders');
            const back = button('less', t('pile_back_one'), () => act(() => pile.takeBack(at), 'pile_done_moved', () => focusOn(at, 0)), 'pile-icon');
            const forward = button('more', t('pile_forward_one'), () => act(() => pile.giveBack(at), 'pile_done_moved', () => focusOn(at, 1)), 'pile-icon');
            const join = button('join', t('pile_join'), () => act(() => pile.join(at), 'pile_done_joined', () => document.querySelector(`[data-gap="${first}"]`)), 'pile-icon is-wide');
            join.append(make('span', '', t('pile_join')));
            back.disabled = before.length < 2;
            forward.disabled = group.pages.length < 2;
            buttons.append(back, forward, join);
            about.append(why, buttons);
        } else about.append(make('p', 'pile-why', t('pile_first_document')));
        section.append(about);
        const list = make('ol', 'pile-pages');
        group.pages.forEach((page, number) => {
            const item = make('li');
            if (number) item.append(gap(group.pages[number - 1], page));
            item.append(dress(page));
            list.append(item);
        });
        section.append(list);
        section.style.setProperty('--rows', Math.ceil(group.pages.length / 4));
        return section;
    }

    const focusOn = (at, which) => {
        const buttons = $('pileGroups').children[at]?.querySelectorAll('.pile-icon') || [];
        return buttons[which]?.disabled ? buttons[1 - which] : buttons[which];
    };

    function sums() {
        const { groups, trash } = pile.get();
        $('pileSums').textContent = [t('pile_count_docs', { count: groups.length }), t('pile_count_pages', { count: pile.count() }), trash.length && t('pile_count_trash', { count: trash.length })].filter(Boolean).join(' · ');
    }

    function draw() {
        const { groups, trash } = pile.get();
        $('pileGroups').replaceChildren(...groups.map(card));
        shown('pileTrash', trash.length);
        $('pileTrashPages').replaceChildren(...trash.map(page => {
            const item = make('li', 'pile-thrown');
            const back = make('button', 'btn btn-ghost btn-small', t('pile_restore'));
            back.type = 'button';
            back.setAttribute('aria-label', `${t('pile_restore')}: ${t('pile_page', { page: page + 1 })}`);
            back.addEventListener('click', () => act(() => pile.restore(page), 'pile_done_restored', () => tiles.get(page)));
            item.append(dress(page), back);
            return item;
        }));
        $('pileUndo').disabled = !pile.canUndo();
        $('pileNext').disabled = !doubts().length;
        $('pileSave').disabled = !groups.length || Boolean(job);
        sums();
    }

    const doubts = () => [...document.querySelectorAll('.pile-group.is-unsure, .pile-gap.is-unsure')];

    function act(work, said, focus) {
        if (job || !work()) return;
        seen = -1;
        shown('pileReady', false);
        shown('pileFailed', false);
        draw();
        focus?.()?.focus();
        i18n.set($('pileStatus'), said);
        clearTimeout(timer);
        timer = setTimeout(keep, SAVE_MS);
    }

    async function keep() {
        timer = null;
        try {
            await OmniApi.request(`/api/pile/${encodeURIComponent(pileId)}`, { method: 'PUT', body: { state: pile.get() } });
            shown('pileProblem', false);
        } catch (error) {
            i18n.set($('pileProblem'), error.code && error.code !== 'err_connection' ? error.code : 'pile_unsaved');
            shown('pileProblem', true);
        }
    }

    function undo() {
        act(() => pile.undo(), 'pile_undone', () => ($('pileUndo').disabled ? $('pileNext') : $('pileUndo')));
        if (viewed !== null) look(viewed);
    }

    const order = () => [...pile.get().groups.flatMap(group => group.pages), ...pile.get().trash];

    function look(page) {
        viewed = page;
        const { turns, trash, groups } = pile.get();
        const thrown = trash.includes(page);
        const image = $('pileViewImage');
        const source = address(page, LARGE);
        if (image.getAttribute('src') !== source) image.src = source;
        image.style.transform = turns[page] ? `rotate(${turns[page]}deg)` : '';
        image.classList.toggle('is-side', (turns[page] || 0) % 180 !== 0);
        $('pileViewName').textContent = t('pile_page', { page: page + 1 });
        i18n.set($('pileViewTrash'), thrown ? 'pile_restore' : 'pile_to_trash');
        const all = groups.flatMap(group => group.pages);
        const place = all.indexOf(page);
        $('pileViewWhy').textContent = thrown ? t('pile_trash') : place > 0 ? explain(all[place - 1], page, groups[pile.groupOf(page)].pages[0] === page).text : t('pile_first_document');
        const list = order();
        const set = (name, off) => { document.querySelector(`[data-view="${name}"]`).disabled = off; };
        set('previous', list[0] === page);
        set('next', list.at(-1) === page);
        set('earlier', thrown || place <= 0);
        set('later', thrown || place === all.length - 1);
    }

    function open(page) {
        look(page);
        if (!$('pileView').open) $('pileView').showModal();
    }

    function step(by) {
        const list = order();
        const next = list[list.indexOf(viewed) + by];
        if (next !== undefined) look(next);
    }

    const VIEW = {
        close: () => $('pileView').close(),
        previous: () => step(-1),
        next: () => step(1),
        turn: () => act(() => pile.turn(viewed), 'pile_done_turned'),
        earlier: () => act(() => pile.move(viewed, -1), 'pile_done_moved'),
        later: () => act(() => pile.move(viewed, 1), 'pile_done_moved'),
        trash: () => {
            const thrown = pile.get().trash.includes(viewed);
            act(() => (thrown ? pile.restore(viewed) : pile.trash(viewed)), thrown ? 'pile_done_restored' : 'pile_done_trashed');
        }
    };

    function nextDoubt() {
        const found = doubts();
        if (!found.length) return Toast.info(t('pile_no_unsure'));
        seen = (seen + 1) % found.length;
        const target = found[seen];
        target.scrollIntoView({ block: 'center' });
        (target.matches('.pile-gap') ? target : target.querySelector('.pile-icon.is-wide')).focus();
    }

    function offer() {
        const [found] = data.suggestions;
        shown('pileOffer', Boolean(found));
        if (found) i18n.set($('pileOfferText'), `pile_offer_${found.kind}`);
    }

    function done(result) {
        last = result;
        $('pileReadyTitle').textContent = t('pile_saved_title', { count: result.documents });
        $('pileReadySum').textContent = t('pile_saved_sum', { pages: result.pages, trash: result.removed, total: result.pages + result.removed });
        $('pileNames').replaceChildren(...result.names.map(name => make('li', '', name)));
        $('pileDownload').href = result.download_url;
        shown('pileReady', true);
    }

    async function save() {
        if (job) return;
        clearTimeout(timer);
        job = 'starting';
        $('pileSave').disabled = true;
        shown('pileReady', false);
        shown('pileFailed', false);
        shown('pileWorking', true);
        $('pileBar').style.width = '0%';
        i18n.set($('pileStatus'), 'pile_saving');
        try {
            const result = await OmniApi.task(`/api/pile/${encodeURIComponent(pileId)}/save`, { state: pile.get(), layer: $('pileLayer').checked }, {
                onStart: id => { job = id; }, onProgress: value => { $('pileBar').style.width = `${value.progress || 0}%`; }
            });
            shown('pileProblem', false);
            done(result);
            $('pileReadyTitle').focus();
            OmniJobs.showNextSteps($('pileNextSteps'), result.job_id);
        } catch (error) {
            if (!(error instanceof JobCancelled)) {
                error.show($('pileFailed'));
                shown('pileFailed', true);
            }
        } finally {
            job = null;
            $('pileSave').disabled = !pile.get().groups.length;
            shown('pileWorking', false);
            OmniJobs.refresh();
        }
    }

    function notes() {
        $('pileNotes').textContent = OmniJobs.notes(data.notes);
        shown('pileNotes', data.notes.length);
    }

    async function load() {
        try {
            data = await OmniApi.request(`/api/pile/${encodeURIComponent(pileId)}`);
        } catch (error) {
            error.show($('pileProblem'));
            shown('pileProblem', true);
            document.querySelectorAll('.pile-tools, .pile-finish').forEach(part => part.classList.add('hidden'));
            return;
        }
        $('pileTitle').removeAttribute('data-i18n');
        $('pileTitle').textContent = data.title;
        pile = OmniPileState.create(data);
        offer();
        notes();
        draw();
    }

    $('pileUndo').addEventListener('click', undo);
    $('pileNext').addEventListener('click', nextDoubt);
    $('pileSave').addEventListener('click', save);
    $('pileCancel').addEventListener('click', () => { if (job && job !== 'starting') OmniApi.cancel(job); });
    $('pileTrashAll').addEventListener('click', () => act(() => pile.restoreAll(), 'pile_done_restored', () => $('pileUndo')));
    $('pileOfferSkip').addEventListener('click', () => { shown('pileOffer', false); $('pileNext').focus(); });
    $('pileOfferUse').addEventListener('click', () => {
        act(() => pile.reorder(data.suggestions[0]), 'pile_done_order', () => $('pileUndo'));
        shown('pileOffer', false);
    });
    $('pileView').addEventListener('click', event => {
        const name = event.target.closest('[data-view]')?.dataset.view;
        if (name) VIEW[name]();
        else if (event.target === $('pileView')) $('pileView').close();
        if (name && name !== 'close') look(viewed);
    });
    $('pileView').addEventListener('keydown', event => {
        const name = { ArrowLeft: 'previous', ArrowRight: 'next', Delete: 'trash', r: 'turn' }[event.key];
        if (!name || event.ctrlKey || event.metaKey) return;
        event.preventDefault();
        VIEW[name]();
        look(viewed);
    });
    $('pileView').addEventListener('close', () => {
        const page = viewed;
        viewed = null;
        tiles.get(page)?.focus();
    });
    document.addEventListener('keydown', event => {
        if (event.key.toLowerCase() !== 'z' || event.shiftKey || !(event.ctrlKey || event.metaKey) || event.target.matches('input, textarea') || !pile) return;
        event.preventDefault();
        undo();
    });
    window.addEventListener('pagehide', () => {
        if (!timer) return;
        fetch(`/api/pile/${encodeURIComponent(pileId)}`, { method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ state: pile.get() }) });
    });
    document.addEventListener('languagechange', () => {
        if (!pile) return;
        draw();
        notes();
        if (viewed !== null) look(viewed);
        if (last && !$('pileReady').classList.contains('hidden')) done(last);
    });
    load();
})();
