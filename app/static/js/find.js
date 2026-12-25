const OmniFind = (() => {
    const PAGES = [
        ['nav_convert', '/'], ['compress_btn', '/compress'], ['nav_recordings', '/recordings'], ['nav_recipes', '/recipes'], ['nav_photo', '/photo'], ['youtube_btn', '/youtube'], ['sharepoint_btn', '/sharepoint'],
        ['pdf_btn', '/pdf'], ['nav_scan', '/scan'], ['nav_listen', '/listen'], ['nav_compare', '/compare'], ['nav_table', '/table'], ['nav_repair', '/repair'], ['nav_forms', '/forms'], ['nav_invoices', '/invoices'], ['nav_check', '/check'], ['nav_letters', '/letters'], ['nav_pile', '/pile'], ['nav_library', '/chat'], ['anki_btn', '/anki'],
        ['jobs_title', '/jobs'], ['stats_btn', '/dashboard'], ['settings_btn', '/settings']
    ];
    const ICONS = {
        file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
        note: '<path d="M4 4h16v12l-4 4H4z"/><path d="M8 9h8M8 13h5"/>',
        deck: '<rect x="3" y="7" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 0 1 2 2v12"/>',
        talk: '<path d="M4 4h16v12H9l-5 4z"/>',
        job: '<path d="M12 4v11m-4-4 4 4 4-4M5 20h14"/>',
        action: '<path d="M13 3 5 14h6l-1 7 8-11h-6z"/>',
        ask: '<path d="M4 4h16v12H9l-5 4z"/><path d="M9.5 8.5a2.5 2.5 0 1 1 3 2.4V12M12.5 14h.01"/>',
        page: '<path d="M5 12h14m-6-6 6 6-6 6"/>'
    };
    const WAIT = 120;
    const MOST_ACTIONS = 5;
    let dialog = null;
    let timer = null;
    let request = null;
    let chosen = 0;
    let shown = null;
    let last = { items: [], jobs: [] };
    let abilities = {};

    const { fold } = OmniActions;
    const svg = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
    const options = () => [...dialog.querySelectorAll('[role="option"]')];
    const url = (path, values) => `${path}?${new URLSearchParams(Object.entries(values).filter(([, value]) => value !== undefined))}`;

    function clock(seconds) {
        const parts = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
        return (parts[0] ? parts : parts.slice(1)).map((part, index) => (index ? String(part).padStart(2, '0') : part)).join(':');
    }

    function urlOf(item, place = {}) {
        const source = item.kind === 'file' ? { source: item.id, unit: place.unit || 1, quote: place.quote } : {};
        if (item.library) return url('/chat', { library: item.library, ...(item.kind === 'note' ? { tab: 'note', note: item.id } : {}), ...(item.kind === 'talk' ? { talk: item.id } : {}), ...source });
        return url('/anki', { deck: item.deck, card: place.card, ...source });
    }

    function marked({ text, marks }) {
        let html = '', from = 0;
        for (const [start, end] of marks) {
            html += `${escapeHtml(text.slice(from, start))}<mark>${escapeHtml(text.slice(start, end))}</mark>`;
            from = end;
        }
        return html + escapeHtml(text.slice(from));
    }

    function whereOf(place) {
        if (place.time !== undefined) return clock(place.time);
        return place.page ? t('find_page', { page: place.page }) : '';
    }

    const option = (href, html, extra = '', action = '') => `<a class="find-option ${extra}" role="option" aria-selected="false" tabindex="-1" ${action && `data-action="${action}"`} href="${escapeHtml(href)}">${html}</a>`;

    function itemHtml(item) {
        const about = [item.kind === 'deck' && item.count ? t('find_cards', { count: item.count }) : '', item.parent].filter(Boolean).join(' · ');
        const head = option(urlOf(item, item.kind === 'file' ? item.places[0] : {}), `${svg(item.kind)}<strong>${escapeHtml(item.title || t('find_untitled'))}</strong>${about ? `<small>${escapeHtml(about)}</small>` : ''}`, 'find-item');
        return head + item.places.map(place => option(urlOf(item, place), `<b>${escapeHtml(whereOf(place))}</b><span>${marked(place)}</span>`, 'find-place')).join('');
    }

    function pagesFor(question) {
        const wanted = fold(question.trim());
        return PAGES.filter(([key]) => !wanted || fold(t(key)).split(/\s+/).some(word => word.startsWith(wanted)) || fold(t(key)).startsWith(wanted));
    }

    function actionHtml(action) {
        const missing = OmniActions.missing(action, abilities);
        const note = missing ? `<small>${escapeHtml(t(missing.text, missing.details))}</small>` : '';
        return option(OmniActions.link(action), `${svg('action')}<strong>${escapeHtml(OmniActions.name(action))}</strong>${note}`, 'find-item', action.id);
    }

    function askHtml(question) {
        return question && option(url('/chat', { ask: question }), `${svg('ask')}<strong>${escapeHtml(t('find_ask'))}</strong><small>${escapeHtml(question)}</small>`, 'find-item find-ask', 'ask-library');
    }

    function named(question, found) {
        const wanted = fold(question).split(/\s+/).filter(Boolean);
        const titles = [...found.items.map(item => item.title || ''), ...found.jobs.map(job => job.name)];
        return titles.some(title => wanted.every(word => fold(title).includes(word)));
    }

    function group(title, html) {
        return html ? `<div role="group" aria-label="${escapeHtml(t(title))}"><p class="find-group" aria-hidden="true">${escapeHtml(t(title))}</p>${html}</div>` : '';
    }

    function render(question, found) {
        last = found;
        const groups = { file: '', note: '', deck: '', talk: '' };
        found.items.forEach(item => { groups[item.kind] += itemHtml(item); });
        const jobs = found.jobs.map(job => option(`/api/jobs/${encodeURIComponent(job.id)}/download`, `${svg('job')}<strong>${escapeHtml(job.name)}</strong>`, 'find-item')).join('');
        const places = pagesFor(question);
        const pages = places.map(([key, path]) => option(path, `${svg('page')}<strong>${escapeHtml(t(key))}</strong>`, 'find-item')).join('');
        const possible = OmniActions.find(question).slice(0, MOST_ACTIONS);
        const actions = question.trim() ? group('find_actions', possible.map(actionHtml).join('')) : group('find_mine', OmniActions.mine().slice(0, MOST_ACTIONS).map(actionHtml).join(''));
        const content = group('find_files', groups.file) + group('find_notes', groups.note) + group('find_decks', groups.deck) + group('find_talks', groups.talk) + group('find_jobs', jobs) + group('find_pages', pages);
        const first = !question.trim() || possible[0]?.whole && !places.length && !named(question, found);
        const listed = first ? actions + content : content + actions;
        const ask = askHtml(question.trim());
        const html = question.trim().endsWith('?') ? ask + listed : listed + ask;
        const list = dialog.querySelector('.find-list');
        list.innerHTML = html;
        list.scrollTop = 0;
        dialog.querySelector('.find-status').textContent = listed ? '' : t('find_nothing');
        options().forEach((element, index) => { element.id = `findOption${index}`; });
        select(0);
    }

    function select(index) {
        const all = options();
        chosen = all.length ? (index + all.length) % all.length : 0;
        all.forEach((element, number) => element.setAttribute('aria-selected', number === chosen));
        dialog.querySelector('input').setAttribute('aria-activedescendant', all.length ? all[chosen].id : '');
        if (index) all[chosen]?.scrollIntoView({ block: 'nearest' });
    }

    async function search() {
        const question = dialog.querySelector('input').value;
        clearTimeout(timer);
        request?.abort();
        request = new AbortController();
        const mine = request;
        try {
            const found = await OmniApi.request(`/api/find?q=${encodeURIComponent(question)}`, { signal: mine.signal });
            if (mine !== request) return;
            shown = question;
            render(question, found);
        } catch (error) {
            if (mine === request && !mine.signal.aborted) dialog.querySelector('.find-status').textContent = error.message;
        }
    }

    async function enter(input) {
        const question = input.value;
        if (question !== shown) await search();
        if (dialog.open && question === shown && question === input.value) options()[chosen]?.click();
    }

    function build() {
        dialog = document.createElement('dialog');
        dialog.className = 'find-dialog';
        dialog.innerHTML = `
            <div class="find-head"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>
            <input type="search" role="combobox" aria-expanded="true" aria-controls="findList" aria-autocomplete="list" maxlength="200" autocomplete="off" spellcheck="false">
            <button type="button" class="icon-btn"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
            <p class="find-status" role="status"></p>
            <div class="find-list" id="findList" role="listbox"></div>`;
        const input = dialog.querySelector('input');
        input.addEventListener('input', () => {
            clearTimeout(timer);
            timer = setTimeout(search, WAIT);
        });
        dialog.addEventListener('keydown', event => {
            event.stopPropagation();
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                select(chosen + (event.key === 'ArrowDown' ? 1 : -1));
            } else if (event.key === 'Enter' && event.target === input) {
                event.preventDefault();
                enter(input);
            } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
                event.preventDefault();
                dialog.close();
            } else if (event.key === 'Escape') {
                event.preventDefault();
                dialog.close();
            }
        });
        dialog.addEventListener('click', event => {
            const ask = event.target.closest('.find-ask');
            if (ask) sessionStorage.setItem('omniconv_ask', new URL(ask.href).searchParams.get('ask'));
            if (event.target === dialog || event.target.closest('button') || event.target.closest('a')) dialog.close();
        });
        dialog.addEventListener('close', () => request?.abort());
        document.body.append(dialog);
    }

    function open() {
        if (dialog?.open || document.querySelector('dialog[open]')) return;
        if (!dialog) build();
        const input = dialog.querySelector('input');
        input.placeholder = t('find_hint');
        input.setAttribute('aria-label', t('find_title'));
        dialog.setAttribute('aria-label', t('find_title'));
        dialog.querySelector('button').setAttribute('aria-label', t('close'));
        input.value = '';
        shown = null;
        toggleNav(false);
        render('', { items: [], jobs: [] });
        dialog.showModal();
        input.focus();
        search();
        OmniActions.load().then(found => {
            abilities = found;
            if (!dialog.open || shown === null) return;
            const place = chosen;
            render(shown, last);
            select(place);
        });
    }

    document.addEventListener('keydown', event => {
        if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== 'k') return;
        event.preventDefault();
        open();
    });
    document.getElementById('findOpen')?.addEventListener('click', open);

    return { open };
})();
