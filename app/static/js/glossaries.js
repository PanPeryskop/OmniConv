(async () => {
    const $ = id => document.getElementById(id);
    const state = { glossaries: [], remembered: 0, id: '', dirty: false };

    function input(name, value) {
        const field = document.createElement('input');
        field.type = 'text';
        field.className = 'glossary-input';
        field.maxLength = 120;
        field.name = name;
        field.value = value;
        field.autocomplete = 'off';
        field.dataset.i18n = `glossaries_${name}`;
        field.dataset.i18nAria = `glossaries_${name}`;
        field.placeholder = t(`glossaries_${name}`);
        field.setAttribute('aria-label', field.placeholder);
        return field;
    }

    function row({ term = '', translation = '', kept = false, note = '' } = {}) {
        const line = document.createElement('li');
        line.className = 'glossary-term';
        line.dataset.note = note;
        const wanted = input('translation', translation);
        const keep = document.createElement('label');
        keep.className = 'glossary-keep';
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.checked = kept;
        const words = document.createElement('span');
        i18n.set(words, 'glossaries_keep');
        keep.append(box, words);
        const update = () => { wanted.disabled = box.checked; };
        box.addEventListener('change', update);
        update();
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'glossary-remove';
        remove.setAttribute('aria-label', t('glossaries_remove'));
        remove.dataset.i18nAria = 'glossaries_remove';
        remove.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
        remove.addEventListener('click', () => {
            line.remove();
            state.dirty = true;
            $('glossaryAdd').focus();
        });
        line.append(input('term', term), wanted, keep, remove);
        return line;
    }

    const terms = () => [...$('glossaryTerms').children].map(line => ({
        term: line.querySelector('[name=term]').value, translation: line.querySelector('[name=translation]').value,
        kept: line.querySelector('[type=checkbox]').checked, note: line.dataset.note
    }));

    function renderList() {
        $('glossarySelect').replaceChildren(new Option(t('glossaries_unsaved'), ''), ...state.glossaries.map(item => new Option(`${item.title} (${item.count})`, item.id)));
        $('glossarySelect').value = state.id;
        i18n.set($('memoryCount'), 'memory_count', { count: state.remembered });
        $('memoryClear').disabled = !state.remembered;
        $('glossaryDelete').classList.toggle('hidden', !state.id);
        $('glossaryExport').classList.toggle('hidden', !state.id);
        $('glossaryExport').href = `/api/glossaries/${encodeURIComponent(state.id)}/export`;
    }

    function take(data) {
        state.glossaries = data.glossaries;
        state.remembered = data.remembered;
    }

    async function open(id) {
        const found = id ? await OmniApi.request(`/api/glossaries/${encodeURIComponent(id)}`) : { title: '', terms: [] };
        state.id = id;
        state.dirty = false;
        $('glossaryName').value = found.title;
        $('glossaryTerms').replaceChildren(...(found.terms.length ? found.terms : [{}, {}]).map(row));
        renderList();
    }

    async function leave() {
        return !state.dirty || await OmniDialog.confirm(t('glossaries_leave'), { action: 'dialog_continue', danger: true });
    }

    function guard(work) {
        return async event => {
            try {
                await work(event);
            } catch (error) {
                Toast.error(error.message);
                renderList();
            }
        };
    }

    $('glossarySelect').addEventListener('change', guard(async () => {
        const wanted = $('glossarySelect').value;
        if (await leave()) await open(wanted);
        else $('glossarySelect').value = state.id;
    }));
    $('glossaryNew').addEventListener('click', guard(async () => {
        if (!await leave()) return;
        await open('');
        $('glossaryName').focus();
    }));
    $('glossaryAdd').addEventListener('click', () => {
        const line = row();
        $('glossaryTerms').append(line);
        line.querySelector('input').focus();
    });
    $('glossaryForm').addEventListener('input', () => { state.dirty = true; });
    $('glossaryForm').addEventListener('submit', guard(async event => {
        event.preventDefault();
        const data = await OmniApi.post('/api/glossaries', { id: state.id || null, title: $('glossaryName').value, terms: terms() });
        take(data);
        await open(data.id);
        Toast.success(t('glossaries_saved'));
    }));
    $('glossaryDelete').addEventListener('click', guard(async () => {
        if (!await OmniDialog.confirm(t('glossaries_delete_ask', { title: $('glossaryName').value }), { action: 'glossaries_delete', danger: true })) return;
        take(await OmniApi.request(`/api/glossaries/${encodeURIComponent(state.id)}`, { method: 'DELETE' }));
        await open(state.glossaries[0]?.id || '');
    }));
    $('glossaryImport').addEventListener('change', guard(async () => {
        const [file] = $('glossaryImport').files;
        $('glossaryImport').value = '';
        if (!file || !await leave()) return;
        const data = await OmniApi.upload(file, { path: '/api/glossaries/import' });
        take(data);
        await open(data.id);
        Toast.success(t('glossaries_saved'));
    }));
    $('memoryClear').addEventListener('click', guard(async () => {
        if (!await OmniDialog.confirm(t('memory_clear_ask'), { action: 'memory_clear', danger: true })) return;
        take(await OmniApi.request('/api/translation-memory', { method: 'DELETE' }));
        renderList();
    }));
    window.addEventListener('beforeunload', event => { if (state.dirty) event.preventDefault(); });
    document.addEventListener('languagechange', renderList);

    await guard(async () => {
        take(await OmniApi.request('/api/glossaries'));
        await open(state.glossaries[0]?.id || '');
    })();
})();
