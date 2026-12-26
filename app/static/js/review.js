(() => {
    const $ = id => document.getElementById(id);
    const PORTION = 200;
    const LONG = 120;
    const ZOOMS = [1, 1.5, 2.2, 3];
    const PAGE_WIDTHS = [1200, 1600, 2400, 2400];
    const SNIPPET_WIDTH = 0.7;
    const SNIPPET_MARGIN = 0.025;
    const PHONE = matchMedia('(max-width: 760px)');
    const root = $('review');
    const base = `/api/reviews/${encodeURIComponent(root.dataset.review)}`;
    const state = { review: null, byId: new Map(), filter: 'unsure', current: null, limit: PORTION, editing: null, picked: null, zoom: 0, undo: [], spots: new Map(), view: null, page: 1, side: null };
    let saving = Promise.resolve();

    function make(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function button(className, key, action) {
        const node = make('button', className, t(key));
        node.type = 'button';
        node.dataset.action = action;
        return node;
    }

    function icon(path) {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('aria-hidden', 'true');
        const line = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        line.setAttribute('d', path);
        svg.append(line);
        return svg;
    }

    const TAG = /(<\/?\d+\/?>)/;
    const translated = () => state.review.kind === 'translation';
    const plain = text => (translated() ? text.replace(/<\/?\d+\/?>/g, '') : text);

    function words(className, text) {
        const node = make('p', className);
        if (!translated()) node.textContent = text;
        else node.append(...text.split(TAG).filter(Boolean).map(piece => {
            if (!TAG.test(piece)) return piece;
            const number = piece.replace(/\D/g, '');
            const tag = make('span', `review-tag${piece.includes('/>') ? ' is-single' : piece[1] === '/' ? ' is-end' : ''}`, number);
            tag.title = t('review_tag', { number });
            return tag;
        }));
        return node;
    }

    const reasonKey = name => (known(`review_reason_${name}`) ? `review_reason_${name}` : 'review_reason_other');
    const known = key => key in translations.en;
    const item = id => state.byId.get(id);
    const current = () => item(state.current);
    const FILTERS = { all: () => true, unsure: found => found.unsure && (found.state === 'open' || found.id === state.current), empty: found => !found.unsure && !found.value };
    const shown = () => state.review.items.filter(FILTERS[state.filter]);
    const nameOf = found => found.label || t('review_unnamed', { page: found.target?.page || 1 });
    const sideOf = found => (!found.target ? 'place' : !found.place ? 'target' : state.side || (found.reason === 'many_numbers' ? 'place' : 'target'));
    const spotKey = found => `${sideOf(found)} ${found.id}`;

    function rejectedBase(found, seen = new Set()) {
        for (const id of found.depends_on) {
            if (seen.has(id)) continue;
            seen.add(id);
            const other = item(id);
            if (other.state === 'rejected') return other;
            const deeper = rejectedBase(other, seen);
            if (deeper) return deeper;
        }
        return null;
    }

    const waiting = found => found.unsure && found.state === 'open' && !rejectedBase(found);
    const left = () => state.review.items.filter(waiting).length;

    function readable(found, value) {
        if (found.kind === 'check') return t(value ? 'review_checked' : 'review_not_checked');
        if (!value) return t('review_empty');
        const unit = found.unit ? ` ${found.unit}` : '';
        if (found.kind !== 'number' || !/^-?\d+(\.\d+)?$/.test(value) || value.replace(/\D/g, '').length > 15) return value + unit;
        const digits = (value.split('.')[1] || '').length;
        return Number(value).toLocaleString(i18n.currentLang, { minimumFractionDigits: digits, maximumFractionDigits: digits }) + unit;
    }

    const valueOf = found => readable(found, found.state === 'edited' ? found.answer : found.value);

    function classes(found) {
        return ['review-item', `is-${found.state}`, found.unsure && found.state === 'open' && 'is-unsure', rejectedBase(found) && 'is-blocked', found.id === state.current && 'is-current'].filter(Boolean).join(' ');
    }

    function mark(found) {
        const node = make('span', 'review-mark', found.state === 'open' && found.unsure ? '?' : undefined);
        node.setAttribute('role', 'img');
        node.setAttribute('aria-label', t(`review_state_${found.state}`));
        if (found.state === 'rejected') node.append(icon('M6 6l12 12M18 6L6 18'));
        else if (found.state !== 'open') node.append(OmniDone.node());
        return node;
    }

    function row(found) {
        const node = make('button', 'review-row');
        node.type = 'button';
        node.dataset.action = 'choose';
        node.append(mark(found), make('span', 'review-row-name', nameOf(found)), make('span', 'review-row-value', plain(valueOf(found))));
        return node;
    }

    function chosen(found) {
        const value = state.picked ?? (found.state === 'edited' ? found.answer : found.value);
        return found.choices.findIndex(choice => choice.text === value);
    }

    function choices(found) {
        const box = make('div', 'review-choices');
        box.setAttribute('role', 'radiogroup');
        box.setAttribute('aria-label', t('review_choices'));
        const selected = chosen(found);
        found.choices.forEach((choice, index) => {
            const node = make('button', 'review-choice');
            node.type = 'button';
            node.dataset.action = 'pick';
            node.dataset.index = index;
            node.setAttribute('role', 'radio');
            node.setAttribute('aria-checked', index === selected);
            const source = known(`review_source_${choice.source}`) ? t(`review_source_${choice.source}`) : choice.source;
            node.append(make('b', '', String(index + 1)), make('span', '', readable(found, choice.text)), make('small', '', source));
            box.append(node);
        });
        return box;
    }

    function steps(found) {
        const list = shown();
        const box = make('div', 'review-steps');
        [[-1, 'review_prev', 'M15 18l-6-6 6-6'], [1, 'review_next', 'M9 18l6-6-6-6']].forEach(([step, key, path]) => {
            const node = make('button', 'review-icon');
            node.type = 'button';
            node.dataset.action = 'step';
            node.dataset.step = step;
            node.disabled = !list[list.indexOf(found) + step];
            node.setAttribute('aria-label', t(key));
            node.append(icon(path));
            box.append(node);
        });
        box.firstChild.after(make('span', '', `${list.indexOf(found) + 1} / ${list.length}`));
        return box;
    }

    function snippet(found) {
        const place = state.spots.get(spotKey(found));
        const img = make('img', 'review-snippet');
        img.alt = t('review_snippet_alt');
        img.addEventListener('error', () => img.remove());
        if (found.crop) {
            img.classList.add('is-crop');
            img.src = pageUrl(found.crop, 1, { w: 900 });
            return img;
        }
        if (!PHONE.matches || !place?.visual || !place.boxes.length) return null;
        const [x0, y0, x1, y1] = place.boxes[0];
        const width = Math.min(1, Math.max(SNIPPET_WIDTH, x1 - x0 + 2 * SNIPPET_MARGIN));
        const from = Math.min(1 - width, Math.max(0, (x0 + x1 - width) / 2));
        img.src = pageUrl(place.file, place.page, { w: 900, x0: from, y0: Math.max(0, y0 - SNIPPET_MARGIN), x1: Math.min(1, from + width), y1: Math.min(1, y1 + SNIPPET_MARGIN) });
        return img;
    }

    function actions(found, blocked) {
        const box = make('div', 'review-actions');
        if (state.editing === found.id) {
            box.append(button('btn btn-ghost', 'cancel', 'leave'), button('btn btn-primary', 'review_save', 'save'));
        } else if (found.state !== 'open') {
            box.append(button('btn btn-secondary', 'review_change', 'open'));
        } else if (!blocked && !found.value && !found.choices.length) {
            box.append(button('btn btn-primary', 'review_type', 'edit'));
        } else if (!blocked && found.kind === 'check') {
            box.append(button('btn btn-primary', 'review_accept', 'accept'));
        } else if (!blocked) {
            box.append(button('btn btn-secondary', 'review_reject', 'reject'), button('btn btn-secondary', 'review_edit', 'edit'), button('btn btn-primary', 'review_accept', 'accept'));
        }
        return box;
    }

    function card(found) {
        const node = make('div', 'review-card');
        node.tabIndex = -1;
        const blocked = rejectedBase(found);
        const head = make('div', 'review-card-head');
        const names = make('div', 'review-card-names');
        if (found.group) names.append(make('p', 'review-group', found.group));
        names.append(make('p', 'review-label', nameOf(found)));
        head.append(names, make('span', 'review-state', t(`review_state_${found.state}`)));
        node.append(steps(found), head);
        const value = words('review-value', valueOf(found));
        value.classList.toggle('is-long', valueOf(found).length > LONG);
        if (found.before) node.append(words('review-before', found.before));
        node.append(value);
        if (found.unsure && found.state === 'open') {
            node.append(make('p', 'review-reason', found.reason.split(' ').map(name => t(reasonKey(name))).join(' ')));
        }
        if (blocked) node.append(make('p', 'review-reason', t('review_blocked', { label: blocked.label })));
        if (found.quote && !translated()) node.append(make('p', 'review-quote', `${t('review_quote')} ${found.quote}`));
        const picture = snippet(found);
        if (picture) node.append(picture);
        if (found.choices.length && found.state === 'open' && !blocked) node.append(choices(found));
        if (state.editing === found.id) {
            const input = make(found.options.length ? 'select' : 'textarea', 'review-input');
            if (found.options.length) {
                input.dataset.native = '';
                input.append(...[...new Set(['', ...found.options])].map(option => new Option(option || t('review_empty'), option)));
            } else {
                input.rows = 1;
            }
            input.value = found.state === 'edited' ? found.answer : state.picked ?? found.value;
            input.setAttribute('aria-label', nameOf(found));
            node.append(input);
        }
        node.append(actions(found, blocked));
        return node;
    }

    function element(found) {
        const node = make('li', classes(found));
        node.dataset.id = node.dataset.leaves = found.id;
        if (found.id === state.current) node.append(row(found), card(found));
        else node.append(row(found));
        return node;
    }

    const nodeOf = id => [...$('reviewList').children].find(node => node.dataset.id === id);

    function repaint(ids) {
        const wanted = new Set(ids);
        [...$('reviewList').children].forEach(node => { if (wanted.has(node.dataset.id)) node.replaceWith(element(item(node.dataset.id))); });
    }

    function paintCounts() {
        const { items, notes, kind } = state.review;
        const count = left();
        const sure = certain().filter(found => kind !== 'form' || found.value).length;
        const unsure = items.filter(found => found.unsure).length;
        $('reviewSummary').textContent = count ? t('review_left', { count }) : t(unsure ? 'review_none_left' : 'review_nothing');
        const buttons = $('reviewFilter').querySelectorAll('button');
        buttons[0].firstChild.textContent = t('review_unsure', { count });
        buttons[1].firstChild.textContent = t('review_all', { count: items.length });
        buttons.forEach(node => node.setAttribute('aria-pressed', node.dataset.filter === state.filter));
        $('reviewSure').classList.toggle('hidden', !sure);
        $('reviewSure').firstChild.textContent = t('review_accept_sure', { count: sure });
        $('reviewApply').firstChild.textContent = t(known(`review_apply_${kind}`) ? `review_apply_${kind}` : 'review_apply');
        $('reviewUndo').disabled = !state.undo.length;
        const empty = items.filter(FILTERS.empty).length;
        buttons[2].firstChild.textContent = t('review_empty_places', { count: empty });
        buttons[2].classList.toggle('hidden', kind !== 'form' || !empty);
        $('reviewNotes').textContent = [OmniJobs.notes(notes), count ? t(kind === 'form' ? 'review_unchecked_form' : 'review_unchecked_note') : ''].filter(Boolean).join(' ');
    }

    function certain() {
        const settled = found => found.state !== 'rejected' && !(found.state === 'open' && found.unsure);
        const free = (found, seen = new Set()) => found.depends_on.every(id => seen.has(id) || (seen.add(id), settled(item(id)) && free(item(id), seen)));
        return state.review.items.filter(found => found.state === 'open' && !found.unsure && free(found));
    }

    function paintList() {
        const list = shown();
        const at = list.findIndex(found => found.id === state.current);
        state.limit = Math.max(state.limit, Math.ceil((at + 1) / PORTION) * PORTION);
        $('reviewList').replaceChildren(...list.slice(0, state.limit).map(element));
        $('reviewMore').classList.toggle('hidden', list.length <= state.limit);
        $('reviewNothing').classList.toggle('hidden', list.length > 0);
        $('reviewNothing').textContent = list.length ? '' : t('review_nothing');
        paintCounts();
    }

    function pageUrl(file, page, values) {
        return `${base}/files/${encodeURIComponent(file)}/page/${page}?${new URLSearchParams(values)}`;
    }

    async function placeOf(id) {
        const key = spotKey(item(id));
        const side = sideOf(item(id)) === 'target' ? '?side=target' : '';
        if (!state.spots.has(key)) state.spots.set(key, await OmniApi.request(`${base}/items/${encodeURIComponent(id)}/place${side}`).catch(() => ({ visual: false })));
        return state.spots.get(key);
    }

    async function showPlace() {
        const id = state.current;
        if (!id) return;
        const key = spotKey(current());
        const seen = state.spots.has(key);
        paintSides();
        const place = await placeOf(id);
        if (state.current !== id || key !== spotKey(current())) return;
        if (!seen && PHONE.matches && state.editing !== id) repaint([id]);
        state.view = place;
        state.page = place.page || 1;
        paintPage();
    }

    function paintSides() {
        const found = current();
        $('reviewSides').classList.toggle('hidden', !found.target || !found.place);
        $('reviewSides').querySelectorAll('button').forEach(node => node.setAttribute('aria-pressed', node.dataset.side === sideOf(found)));
    }

    function excerpt(place) {
        const found = current();
        const [before, after] = place.context || ['', ''];
        const text = make('p', 'review-excerpt');
        if (!place.context && !found.quote) {
            text.classList.add('is-empty');
            text.textContent = t(place.file ? 'review_no_preview' : 'review_no_place');
            return text;
        }
        const inForm = sideOf(found) === 'target';
        text.append(before, make('mark', '', inForm ? (found.value || found.answer ? valueOf(found) : '____') : found.quote), after);
        return text;
    }

    function paintPage() {
        const place = state.view;
        if (!place) return;
        const pages = $('reviewPages');
        $('reviewFile').textContent = place.name || '';
        $('reviewPager').classList.toggle('hidden', !place.visual || place.pages < 2);
        $('reviewZoom').classList.toggle('hidden', !place.visual);
        if (!place.visual) return pages.replaceChildren(excerpt(place));
        $('reviewPageNumber').textContent = `${state.page} / ${place.pages}`;
        $('reviewPager').querySelectorAll('button').forEach(node => { node.disabled = state.page + Number(node.dataset.pageStep) < 1 || state.page + Number(node.dataset.pageStep) > place.pages; });
        $('reviewZoom').querySelectorAll('button').forEach(node => { node.disabled = !ZOOMS[state.zoom + Number(node.dataset.zoom)]; });
        const url = pageUrl(place.file, state.page, { w: PAGE_WIDTHS[state.zoom] });
        let sheet = pages.querySelector('.review-sheet');
        if (sheet?.dataset.url !== url) {
            sheet = make('div', 'review-sheet');
            sheet.dataset.url = url;
            const img = make('img');
            img.alt = t('review_page_alt', { page: state.page });
            img.addEventListener('error', () => { if (sheet.isConnected) pages.replaceChildren(excerpt(place)); });
            img.addEventListener('load', () => {
                sheet.style.aspectRatio = 'auto';
                img.style.height = 'auto';
                reveal();
            });
            img.src = url;
            sheet.append(img);
            pages.replaceChildren(sheet);
        }
        sheet.style.width = `${ZOOMS[state.zoom] * 100}%`;
        if (state.page === place.page) sheet.style.aspectRatio = `${place.width} / ${place.height}`;
        sheet.querySelectorAll('i').forEach(node => node.remove());
        if (state.page === place.page) {
            sheet.append(...place.boxes.map(([x0, y0, x1, y1]) => {
                const box = make('i');
                Object.assign(box.style, { left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` });
                return box;
            }));
        }
        reveal();
    }

    function reveal() {
        const pages = $('reviewPages');
        const box = pages.querySelector('.review-sheet i');
        if (!box) return pages.scrollTo({ top: 0 });
        const [frame, area] = [pages.getBoundingClientRect(), box.getBoundingClientRect()];
        pages.scrollTo({
            top: pages.scrollTop + area.top - frame.top - (frame.height - area.height) / 2,
            left: pages.scrollLeft + area.left - frame.left - (frame.width - area.width) / 2
        });
    }

    function focusCard() {
        const node = nodeOf(state.current);
        const target = root.dataset.shown === 'list' && PHONE.matches ? node?.querySelector('.review-row') : node?.querySelector('.review-card');
        target?.focus({ preventScroll: true });
        node?.scrollIntoView({ block: 'nearest' });
    }

    function choose(id, focus = true) {
        const before = state.current;
        if (id !== before) {
            state.editing = null;
            state.picked = null;
        }
        state.current = id;
        const list = shown();
        const at = list.findIndex(found => found.id === id);
        if (at >= state.limit || (nodeOf(before) && !list.some(found => found.id === before))) OmniMotion.redraw($('reviewList').parentNode, paintList);
        else repaint([before, id]);
        if (focus) focusCard();
        showPlace();
    }

    function step(by) {
        const list = shown();
        const next = list[list.findIndex(found => found.id === state.current) + by];
        if (next) choose(next.id);
    }

    function goNext() {
        const list = shown();
        const at = list.findIndex(found => found.id === state.current);
        const open = found => found.state === 'open' && !rejectedBase(found);
        const next = list.slice(at + 1).find(open) || list.slice(0, Math.max(0, at)).find(open);
        if (next) choose(next.id);
        else focusCard();
    }

    function put(changes) {
        changes.forEach(({ id, state: value, answer = null }) => Object.assign(item(id), { state: value, answer }));
        state.editing = null;
        state.picked = null;
        if (changes.length === 1 && nodeOf(changes[0].id) && !state.review.items.some(found => found.depends_on.length)) {
            repaint([changes[0].id]);
            paintCounts();
        } else {
            OmniMotion.redraw($('reviewList').parentNode, paintList);
        }
    }

    function send(changes, remember = true) {
        const before = changes.map(({ id }) => ({ id, state: item(id).state, answer: item(id).answer }));
        if (remember) state.undo.push(before);
        put(changes);
        saving = saving.then(() => OmniApi.post(`${base}/items`, { changes })).catch(async error => {
            Toast.error(error.message);
            state.undo = [];
            await load().catch(() => null);
        });
        return saving;
    }

    function accept() {
        const found = current();
        if (!found || found.state !== 'open' || rejectedBase(found)) return goNext();
        const answer = found.choices.length ? found.choices[chosen(found)]?.text : found.value;
        if (answer === undefined && !found.value) return Toast.info(t('review_choose'));
        send([answer === undefined || answer === found.value ? { id: found.id, state: 'accepted' } : { id: found.id, state: 'edited', answer }]);
        goNext();
    }

    function edit() {
        state.editing = state.current;
        repaint([state.current]);
        const input = nodeOf(state.current).querySelector('.review-input');
        input.focus();
        input.select?.();
    }

    function save() {
        const found = current();
        const answer = nodeOf(found.id).querySelector('.review-input').value.trim();
        send([answer === found.value ? { id: found.id, state: 'accepted' } : { id: found.id, state: 'edited', answer }]);
        goNext();
    }

    function leave() {
        state.editing = null;
        repaint([state.current]);
        focusCard();
    }

    function pick(index) {
        const found = current();
        if (!found?.choices[index] || found.state !== 'open' || rejectedBase(found)) return;
        state.picked = found.choices[index].text;
        repaint([found.id]);
        focusCard();
    }

    function undo() {
        const changes = state.undo.pop();
        if (!changes) return;
        send(changes, false);
        const first = changes[0].id;
        if (changes.length === 1 && shown().some(found => found.id === first)) choose(first);
    }

    async function acceptSure() {
        $('reviewSure').disabled = true;
        try {
            await saving;
            const { items } = await OmniApi.post(`${base}/accept`);
            if (items.length) state.undo.push(items.map(({ id }) => ({ id, state: 'open', answer: null })));
            put(items);
        } catch (error) {
            Toast.error(error.message);
        } finally {
            $('reviewSure').disabled = false;
        }
    }

    async function apply() {
        $('reviewApply').disabled = true;
        try {
            await saving;
            const made = await OmniApi.task(`${base}/apply`, {});
            Toast.success(t('review_saved', { name: made.filename }));
            location.href = made.download_url;
            OmniJobs.refresh();
        } catch (error) {
            Toast.error(error.message);
        } finally {
            $('reviewApply').disabled = false;
        }
    }

    function show(view) {
        root.dataset.shown = view;
        $('reviewTabs').querySelectorAll('button').forEach(node => node.setAttribute('aria-pressed', node.dataset.show === view));
        if (view === 'page') paintPage();
    }

    async function load() {
        state.review = await OmniApi.request(base);
        state.byId = new Map(state.review.items.map(found => [found.id, found]));
        $('reviewTitle').textContent = state.review.title;
        if (!state.review.items.some(found => found.unsure)) state.filter = 'all';
        if (!current()) state.current = (shown().find(found => found.state === 'open') || shown()[0])?.id ?? null;
        $('reviewBody').classList.remove('hidden');
        $('reviewFoot').classList.remove('hidden');
        paintList();
        await showPlace();
    }

    const ACTIONS = {
        accept, edit, save, leave,
        reject: () => { send([{ id: state.current, state: 'rejected' }]); goNext(); },
        open: () => { send([{ id: state.current, state: 'open' }]); focusCard(); },
        step: node => step(Number(node.dataset.step)),
        pick: node => pick(Number(node.dataset.index)),
        choose: node => {
            if (PHONE.matches) show('card');
            choose(node.closest('.review-item').dataset.id);
        }
    };

    $('reviewList').addEventListener('click', event => {
        const node = event.target.closest('[data-action]');
        if (node) ACTIONS[node.dataset.action](node);
    });
    $('reviewFilter').addEventListener('click', event => {
        const node = event.target.closest('[data-filter]');
        if (!node) return;
        Object.assign(state, { filter: node.dataset.filter, limit: PORTION, editing: null, picked: null });
        const list = shown();
        if (!list.includes(current())) state.current = (list.find(found => found.state === 'open') || list[0])?.id ?? null;
        paintList();
        showPlace();
    });
    $('reviewMore').addEventListener('click', () => { state.limit += PORTION; paintList(); });
    $('reviewTabs').addEventListener('click', event => {
        const node = event.target.closest('[data-show]');
        if (node) show(node.dataset.show);
    });
    $('reviewPager').addEventListener('click', event => {
        const node = event.target.closest('[data-page-step]');
        if (!node) return;
        state.page += Number(node.dataset.pageStep);
        paintPage();
    });
    $('reviewZoom').addEventListener('click', event => {
        const node = event.target.closest('[data-zoom]');
        if (!node) return;
        state.zoom += Number(node.dataset.zoom);
        paintPage();
    });
    $('reviewSides').addEventListener('click', event => {
        const node = event.target.closest('[data-side]');
        if (!node) return;
        state.side = node.dataset.side;
        showPlace();
    });
    $('reviewUndo').addEventListener('click', undo);
    $('reviewSure').addEventListener('click', acceptSure);
    $('reviewApply').addEventListener('click', apply);
    document.addEventListener('keydown', event => {
        if (!state.review || event.isComposing || event.altKey || document.querySelector('dialog[open]')) return;
        if (event.target.matches('.review-input')) {
            if (event.key === 'Escape') leave();
            else if (event.key === 'Enter' && !event.shiftKey) save();
            else return;
            return event.preventDefault();
        }
        if (event.target.closest('input, textarea, select, [contenteditable], .review-pages, .nav-header')) return;
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z' && !event.shiftKey) undo();
        else if (event.ctrlKey || event.metaKey) return;
        else if (event.key === 'ArrowDown') step(1);
        else if (event.key === 'ArrowUp') step(-1);
        else if (/^[1-9]$/.test(event.key) && current()?.choices[event.key - 1]) pick(event.key - 1);
        else if (event.key === 'Enter' && !event.repeat && !event.target.closest('button, a, summary')) accept();
        else return;
        event.preventDefault();
    });
    PHONE.addEventListener('change', () => { if (state.review) { paintList(); paintPage(); } });
    document.addEventListener('languagechange', () => {
        if (!state.review || state.editing) return;
        paintList();
        paintPage();
    });
    load().catch(error => {
        if (state.review) return Toast.error(error.message);
        error.show($('reviewProblem'));
        $('reviewProblem').classList.remove('hidden');
    });
})();
