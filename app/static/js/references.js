const LibraryReferences = tools => {
    const { api, showAlert, copyText, button, body, headHtml, scopeHtml, placeButton, opened, address } = tools;
    const STYLES = [['apa', 'APA 7'], ['iso', ''], ['mla', 'MLA 9'], ['ieee', 'IEEE']];
    const LANGUAGES = [['en', 'English'], ['pl', 'Polski'], ['de', 'Deutsch'], ['es', 'Español']];
    const KINDS = ['article', 'book', 'chapter', 'conference', 'thesis', 'report', 'web', 'other'];
    const PEOPLE = ['authors', 'editors'];
    const FIELDS = ['title', 'authors', 'year', 'container', 'editors', 'volume', 'issue', 'pages', 'publisher', 'place', 'edition', 'doi', 'isbn', 'arxiv', 'url'];
    const FILES = [['docx', 'Word'], ['bib', 'BibTeX'], ['ris', 'RIS']];
    let turn = 0;
    let shown = null;

    const options = (list, chosen) => list.map(([value, label]) => `<option value="${value}" ${value === chosen ? 'selected' : ''}>${escapeHtml(label)}</option>`).join('');
    const runsHtml = runs => runs.map(([text, slanted]) => (slanted ? `<i>${escapeHtml(text)}</i>` : escapeHtml(text))).join('');
    const runsText = runs => runs.map(([text]) => text).join('');
    const joined = people => people.map(person => [person.family, person.given].filter(Boolean).join(', ')).join('; ');
    const split = text => text.split(';').map(name => {
        const [family, ...given] = name.split(',');
        return { family: family.trim(), given: given.join(',').trim() };
    }).filter(person => person.family);

    function html(item) {
        const files = FILES.map(([format, label]) => `<button type="button" class="btn btn-secondary btn-small" data-print="${format}">${label}</button>`).join('');
        return `
            ${headHtml(item, button('data-gather-again', 'gather_topic_refresh'))}
            <div class="refs-bar">
                <label class="field"><span class="field-label">${escapeHtml(t('refs_style'))}</span><select class="select-input" data-cite="style">${options(STYLES.map(([value, label]) => [value, label || t('refs_iso')]), item.body.style || 'apa')}</select></label>
                <label class="field"><span class="field-label">${escapeHtml(t('refs_language'))}</span><select class="select-input" data-cite="language">${options(LANGUAGES, item.body.language || i18n.currentLang)}</select></label>
                <div class="chat-actions">${button('data-refs-copy', 'refs_copy', 'btn-secondary')}${files}</div>
            </div>
            <p class="chat-note" data-refs-count aria-live="polite"></p>
            <ul class="refs-list" data-refs-list></ul>
            <div>${scopeHtml(item.body, 'gather_refs_plain')}</div>`;
    }

    function formHtml({ id, record }) {
        const field = name => {
            const people = PEOPLE.includes(name);
            const value = people ? joined(record[name]) : record[name];
            const wide = people || ['title', 'container', 'url'].includes(name);
            return `<label class="field ${wide ? 'is-wide' : ''}"><span class="field-label">${escapeHtml(t(`refs_${name}`))}</span><input type="text" class="text-input" name="${name}" value="${escapeHtml(value)}" maxlength="${people ? 6000 : 500}" ${people ? `placeholder="${escapeHtml(t('refs_people_hint'))}"` : ''}></label>`;
        };
        return `
            <form class="refs-form" data-refs-form="${id}">
                <label class="field"><span class="field-label">${escapeHtml(t('refs_kind'))}</span><select class="select-input" name="kind">${options(KINDS.map(kind => [kind, t(`refs_kind_${kind}`)]), record.kind)}</select></label>
                ${FIELDS.map(field).join('')}
                <button type="submit" class="btn btn-primary btn-small">${escapeHtml(t('refs_save'))}</button>
            </form>`;
    }

    function entryHtml(entry, line) {
        const { id, record, place, lacking, doubts, same, chosen } = entry;
        const twin = same === null || same === undefined ? null : shown.entries.find(other => other.id === same);
        const notes = [
            !record.title ? t('refs_no_title') : lacking.length ? t('refs_lacking', { fields: lacking.map(name => t(`refs_${name}`).toLowerCase()).join(', ') }) : '',
            doubts.length ? t('refs_doubt') : '',
            twin ? t('refs_same', { file: twin.place.file }) : '',
        ].filter(Boolean);
        return `
            <li class="refs-entry ${chosen ? '' : 'is-off'}">
                <input type="checkbox" data-refs-pick="${id}" ${chosen ? 'checked' : ''} ${record.title ? '' : 'disabled'} aria-label="${escapeHtml(t('refs_include', { file: place.file }))}">
                <div>
                    <p>${line ? runsHtml(line.runs) : escapeHtml(record.title || place.file)}</p>
                    ${notes.map(note => `<p class="chat-note is-warning">${escapeHtml(note)}</p>`).join('')}
                    <div class="note-places">${placeButton(place, record.title)}</div>
                    <details data-refs-open="${id}"><summary>${escapeHtml(t('refs_edit'))}</summary>${formHtml(entry)}</details>
                </div>
            </li>`;
    }

    function paint() {
        const list = body.querySelector('[data-refs-list]');
        if (!list) return;
        const lines = new Map(shown.lines.map(line => [line.id, line]));
        const rest = shown.entries.filter(entry => !lines.has(entry.id));
        const ordered = [...shown.lines.map(line => shown.entries.find(entry => entry.id === line.id)), ...rest];
        list.innerHTML = ordered.map(entry => entryHtml(entry, lines.get(entry.id))).join('');
        body.querySelector('[data-refs-count]').textContent = t('refs_count', { count: shown.lines.length, total: shown.entries.length });
        body.querySelectorAll('[data-print], [data-refs-copy]').forEach(control => { control.disabled = !shown.lines.length; });
    }

    async function cite(change = {}) {
        const item = opened();
        const mine = ++turn;
        try {
            const found = await api(address(item), { json: { ...change, ui_language: i18n.currentLang } });
            if (mine !== turn || opened() !== item) return;
            Object.assign(item.body, { entries: found.entries, style: found.style, language: 'language' in change ? found.language : item.body.language });
            shown = found;
            paint();
        } catch (e) {
            showAlert(e);
        }
    }

    async function copy() {
        const plain = shown.lines.map(line => runsText(line.runs)).join('\n');
        const rich = shown.lines.map(line => `<p>${runsHtml(line.runs)}</p>`).join('');
        try {
            if (!window.ClipboardItem || !navigator.clipboard?.write) throw new Error('plain');
            await navigator.clipboard.write([new ClipboardItem({ 'text/plain': new Blob([plain], { type: 'text/plain' }), 'text/html': new Blob([rich], { type: 'text/html' }) })]);
            Toast.success(t('chat_copied'));
        } catch (e) {
            await copyText(plain);
        }
    }

    body.addEventListener('change', event => {
        const { dataset, value, checked } = event.target;
        if (dataset.cite) cite({ [dataset.cite]: value });
        if (dataset.refsPick) cite({ entry: { id: Number(dataset.refsPick), chosen: checked } });
    });
    body.addEventListener('submit', event => {
        const form = event.target.closest('[data-refs-form]');
        if (!form) return;
        event.preventDefault();
        const record = Object.fromEntries(new FormData(form));
        PEOPLE.forEach(name => { record[name] = split(record[name]); });
        cite({ entry: { id: Number(form.dataset.refsForm), record } });
    });
    body.addEventListener('click', event => {
        if (event.target.closest('[data-refs-copy]')) copy();
    });

    return { html, cite };
};
