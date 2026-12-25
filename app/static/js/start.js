const OmniStart = (() => {
    const $ = id => document.getElementById(id);
    const MOST = 4;
    const WAIT = 100;
    const GROUPS = [
        ['nav_convert', ['/', '/compress', '/recipes']], ['pdf_btn', ['/pdf', '/scan', '/listen', '/compare', '/table']],
        ['nav_recordings', ['/recordings']], ['start_learn', ['/chat', '/anki']], ['nav_download', ['/youtube', '/sharepoint']]
    ];
    const state = { files: [], possible: OmniActions.all(), send: null, choose: null, abilities: {}, all: false, sending: null };
    let timer = null;

    const words = () => $('startWish').value.trim();
    const pathOf = action => action.url.split('?')[0];
    const ids = () => state.files.map(file => file.id).filter(Boolean);

    function linkAction(address) {
        const host = new URL(address).hostname;
        const page = /(^|\.)sharepoint\.com$/.test(host) ? 'sharepoint' : 'youtube';
        const action = OmniActions.all().find(({ id }) => id === page);
        return [{ ...action, url: `${action.url}?url=${encodeURIComponent(address)}` }];
    }

    function isLink(text) {
        try {
            return /^https?:$/.test(new URL(text).protocol);
        } catch (error) {
            return false;
        }
    }

    function possible(files) {
        if (!files.length) return OmniActions.all();
        const works = action => OmniActions.works(action, state.abilities);
        const fits = OmniActions.forFiles(files.map(file => file.name));
        return [...fits.filter(works), ...fits.filter(action => !works(action))];
    }

    function chosen() {
        const text = words();
        if (!state.files.length && isLink(text)) return linkAction(text);
        if (text) return OmniActions.find(text, state.possible);
        return state.files.length ? state.possible : [];
    }

    function card(action) {
        const missing = OmniActions.missing(action, state.abilities);
        const link = document.createElement('a');
        link.className = 'start-option';
        link.dataset.action = action.id;
        link.href = OmniActions.link(action, { files: ids() });
        const title = document.createElement('span');
        i18n.set(title, `action_${action.id}`);
        link.append(title);
        if (missing) {
            const note = document.createElement('small');
            i18n.set(note, missing.text, missing.details);
            link.append(note);
            link.classList.toggle('is-off', !OmniActions.works(action, state.abilities));
        }
        link.addEventListener('click', event => open(event, action, link));
        return link;
    }

    async function open(event, action, link) {
        const format = new URL(link.href).searchParams.get('format');
        if (state.sending) return event.preventDefault();
        if (state.files.length === 1 && format && state.choose?.(format)) return event.preventDefault();
        if (!state.send) return;
        event.preventDefault();
        const note = link.querySelector('small') || link.appendChild(document.createElement('small'));
        state.sending = action.id;
        try {
            const files = await state.send(percent => { note.textContent = `${t('uploading')} ${Math.round(percent)}%`; });
            location.href = OmniActions.link(action, { files });
        } catch (error) {
            if (OmniApi.lost(error)) Toast.retry(error.message, () => link.click());
            else Toast.error(error.message);
            render();
        } finally {
            state.sending = null;
        }
    }

    function groups(actions) {
        return GROUPS.flatMap(([key, paths]) => {
            const mine = actions.filter(action => paths.includes(pathOf(action)));
            if (!mine.length) return [];
            const title = document.createElement('h3');
            title.className = 'start-group';
            i18n.set(title, key);
            const list = document.createElement('div');
            list.className = 'start-options';
            list.append(...mine.map(card));
            return [title, list];
        });
    }

    function render() {
        const actions = chosen();
        i18n.set($('startTitle'), state.files.length ? 'start_other' : 'start_wish');
        $('startBest').replaceChildren(...(state.all && !words() ? [] : actions.slice(0, MOST).map(card)));
        $('startNone').classList.toggle('hidden', !words() || actions.length > 0);
        i18n.set($('startAllLabel'), state.all ? 'start_less' : 'start_all');
        $('startAll').setAttribute('aria-expanded', state.all);
        $('startEvery').classList.toggle('hidden', !state.all);
        $('startEvery').replaceChildren(...(state.all ? groups(state.possible) : []));
    }

    function update({ files = [], send = null, hidden = false } = {}) {
        const names = list => list.map(file => file.name).join('\n');
        if (names(files) !== names(state.files)) {
            state.possible = possible(files);
            state.all = false;
            $('startWish').value = '';
        }
        Object.assign(state, { files, send });
        $('startBox').classList.toggle('hidden', hidden);
        render();
    }

    $('startWish').addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(render, WAIT);
    });
    $('startWish').addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.ctrlKey) return;
        event.preventDefault();
        clearTimeout(timer);
        render();
        if (words()) $('startBest').querySelector('a')?.click();
    });
    $('startAll').addEventListener('click', () => {
        state.all = !state.all;
        render();
    });
    OmniActions.load().then(abilities => {
        state.abilities = abilities;
        if (!state.sending) render();
    });
    render();

    return { update, onFormat: choose => { state.choose = choose; } };
})();
