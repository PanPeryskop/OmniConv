const LibraryGathering = tools => {
    const { api, follow, cancelJob, showAlert, hideAlert, placeOf, button, dateText, libraryUrl, ready, sources, everywhere } = tools;
    const LAYOUT_MS = 250;
    const FEW = 6;
    const MAX_PLACES = 4;
    const PHASES = { describing: 'gather_phase_describing', reading: 'gather_phase_reading', picking: 'gather_phase_picking', pairs: 'gather_phase_pairs', judging: 'gather_phase_judging', facts: 'gather_phase_facts', arranging: 'gather_phase_arranging', taught: 'gather_phase_taught', noted: 'gather_phase_noted', sought: 'gather_phase_sought', search: 'chat_state_search', index: 'chat_state_index', loading: 'chat_state_loading' };
    const TOP_GAPS = 10;
    const NOTE_NAMES = /notat|notiz|mitschrift|apunte|(?<!lecture[ _-]?|class[ _-]?|[a-z])notes?(?![a-z])/i;
    const WRITTEN = /\.(docx?|md|txt|rtf|odt)$/i;
    const LECTURED = /\.(pdf|pptx?|odp)$/i;
    const GROUPS = ['formula', 'definition', 'number'];
    const $ = id => document.getElementById(id);
    const panel = $('gatherPanel');
    const body = $('gatherBody');
    const blank = () => ({ library: null, items: [], kind: 'sheet', open: {}, job: null, off: new Set(), notes: new Map(), shown: false });
    const state = blank();
    let preferred = 'sheet';
    let progress = null;
    let starting = false;
    let layoutTimer = null;
    let layoutTurn = 0;

    const url = (id, action = '') => `/api/library/gathered/${encodeURIComponent(id)}${action}`;
    const ofKind = kind => state.items.filter(item => item.kind === kind);
    const opened = () => state.open[state.kind] || null;
    const number = (value, digits = 1) => value.toLocaleString(i18n.currentLang, { maximumFractionDigits: digits });
    const wantedFiles = () => sources().filter(source => !state.off.has(source.file_id)).map(source => source.file_id);
    const isLecture = source => source.kind === 'speech' || LECTURED.test(source.filename);
    const guessed = source => {
        const named = sources().some(other => NOTE_NAMES.test(other.filename));
        return named ? NOTE_NAMES.test(source.filename) : WRITTEN.test(source.filename) && !isLecture(source) && sources().some(isLecture);
    };
    const isNote = source => state.notes.get(source.file_id) ?? guessed(source);
    const noteIds = () => sources().filter(source => !state.off.has(source.file_id) && isNote(source)).map(source => source.file_id);
    const need = () => {
        if (state.kind !== 'gaps') return '';
        const [chosen, notes] = [wantedFiles().length, noteIds().length];
        return sources().length < 2 ? 'files' : !notes ? 'notes' : notes === chosen ? 'material' : '';
    };
    const canStart = () => !need() && !state.job && !starting && (everywhere() || ready() && wantedFiles().length >= (state.kind === 'check' ? 2 : 1)) && (state.kind !== 'topic' || Boolean($('gatherTopic').value.trim()));
    const placeButton = (place, quote) => `<button type="button" class="note-place" data-source="${escapeHtml(JSON.stringify(place))}" data-words="${escapeHtml(quote || '')}" title="${escapeHtml(t('chat_open_quote'))}">${'time' in place ? '▶ ' : ''}${escapeHtml(placeOf(place))}</button>`;

    const printButtons = [['pdf', 'PDF'], ['docx', 'Word']].map(([format, label]) => `<button type="button" class="btn btn-secondary btn-small" data-print="${format}">${label}</button>`).join('');
    const dayText = day => new Intl.DateTimeFormat(i18n.currentLang, { dateStyle: 'medium' }).format(new Date(`${day}T12:00`));

    function paintProgress() {
        const { phase, queued, parts_seen: seen = 0, parts_total: total = 0, progress: done = 0 } = progress || {};
        $('gatherState').textContent = queued ? t('ai_queued') : t(PHASES[phase] || 'chat_state_waiting', { seen: Math.min(seen + 1, total), total });
        $('gatherFill').style.width = `${done}%`;
    }

    function paintNeed() {
        const lacking = need();
        $('gatherNeed').classList.toggle('hidden', !lacking);
        $('gatherNeed').textContent = lacking ? t(`gather_gaps_need_${lacking}`) : '';
        $('gatherStart').disabled = !canStart();
    }

    function fileHtml(source) {
        const id = escapeHtml(source.file_id);
        const chosen = !state.off.has(source.file_id);
        const row = `<label class="check-row"><input type="checkbox" value="${id}" ${chosen ? 'checked' : ''}><span>${escapeHtml(source.filename)}</span></label>`;
        if (state.kind !== 'gaps') return row;
        return `<div class="gather-role">${row}<label class="check-row"><input type="checkbox" data-mine="${id}" ${isNote(source) ? 'checked' : ''} ${chosen ? '' : 'disabled'} aria-label="${escapeHtml(t('gather_gaps_mine_of', { file: source.filename }))}"><span>${escapeHtml(t('gather_gaps_mine'))}</span></label></div>`;
    }

    function paintForms() {
        const running = state.job?.kind === state.kind;
        const many = sources().length > 1;
        $('gatherKinds').querySelectorAll('[data-gather]').forEach(tab => {
            const active = tab.dataset.gather === state.kind;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-pressed', active);
        });
        $('gatherSetup').classList.toggle('hidden', running || Boolean(opened()));
        $('gatherProgress').classList.toggle('hidden', !running);
        i18n.set($('gatherHint'), `gather_${state.kind}_hint`);
        i18n.set($('gatherStart'), `gather_${state.kind}_start`);
        $('gatherTopicField').classList.toggle('hidden', state.kind !== 'topic');
        $('gatherFiles').classList.toggle('hidden', !many);
        $('gatherFileList').innerHTML = many ? sources().map(fileHtml).join('') : '';
        paintNeed();
        paintProgress();
        paintList();
    }

    function paintList() {
        const items = ofKind(state.kind);
        const current = opened()?.id;
        $('gatherList').classList.toggle('hidden', !items.length || (items.length === 1 && items[0].id === current));
        $('gatherList').innerHTML = items.map(item => `<button type="button" class="chat-chip ${item.id === current ? 'is-active' : ''}" data-gathered="${escapeHtml(item.id)}">${escapeHtml(item.title || t(`gather_${item.kind}`))}<small>${escapeHtml(dateText(item.updated_at))}</small></button>`).join('');
    }

    const headHtml = (item, buttons) => `
        <div class="study-head">
            <h2>${escapeHtml(item.title || t(`gather_${item.kind}`))}</h2>
            <div class="chat-actions">${buttons}${button('data-gather-new', `gather_${item.kind}_new`)}${button('data-gather-remove', 'gather_remove')}</div>
        </div>`;

    function scopeHtml({ files = [], unsearched = [], left_out: hidden = [], unwritten, lost }, plain) {
        const names = unsearched.map(item => `<li>${escapeHtml(item.file)}: ${escapeHtml(t(`library_unread_${item.reason}`))}</li>`).join('');
        return `
            ${unwritten ? `<p class="chat-note">${escapeHtml(t(plain))}</p>` : ''}
            ${lost ? `<p class="chat-note is-warning">${escapeHtml(t('gather_lost', { count: lost }))}</p>` : ''}
            ${hidden.length ? `<p class="chat-note is-warning">${escapeHtml(t('library_left_out', { files: hidden.map(item => item.file).join(', ') }))}</p>` : ''}
            <p class="chat-note">${escapeHtml(t('gather_read', { count: files.length }))}</p>
            ${names && `<details class="chat-note"><summary>${escapeHtml(t('library_unsearched', { count: unsearched.length }))}</summary><ul>${names}</ul></details>`}`;
    }

    function shapeHtml(item) {
        if (item.picture) return `<img class="gather-formula" src="${escapeHtml(item.picture.data)}" alt="${escapeHtml(item.text)}" style="width:${Number(item.picture.width)}em">`;
        if (item.pieces) return item.pieces.map(([text, level]) => (level === 'sup' || level === 'sub' ? `<${level}>${escapeHtml(text)}</${level}>` : escapeHtml(text))).join('');
        const text = item.short || item.text;
        return item.term && text.startsWith(item.term) ? `<strong>${escapeHtml(item.term)}</strong>${escapeHtml(text.slice(item.term.length))}` : escapeHtml(text);
    }

    function sheetHtml(item) {
        const { items, chosen } = item.body;
        const wanted = new Set(chosen);
        const rows = rowsOf => rowsOf.map(row => `
            <li class="gather-item">
                <label><input type="checkbox" data-pick="${row.id}" ${wanted.has(row.id) ? 'checked' : ''}><span>${row.label ? `<strong>${escapeHtml(row.label)}:</strong> ` : ''}${shapeHtml(row)}</span></label>
                ${placeButton(row.place, row.quote)}
            </li>`).join('');
        const listHtml = own => {
            const first = own.filter(row => wanted.has(row.id));
            const rest = own.filter(row => !wanted.has(row.id));
            if (rest.length < FEW) return `<ul class="gather-items">${rows(own)}</ul>`;
            return `${first.length ? `<ul class="gather-items">${rows(first)}</ul>` : ''}<details class="gather-rest"><summary>${escapeHtml(t('gather_rest', { count: rest.length }))}</summary><ul class="gather-items">${rows(rest)}</ul></details>`;
        };
        const groups = GROUPS.map(kind => [kind, items.filter(row => row.kind === kind)]).filter(([, own]) => own.length).map(([kind, own]) => `
            <section><h3>${escapeHtml(t(`gather_group_${kind}`))}</h3>${listHtml(own)}</section>`).join('');
        return `
            ${headHtml(item, '')}
            ${scopeHtml(item.body, 'gather_sheet_plain')}
            <div class="gather-sheet">
                <div class="gather-fit" aria-live="polite">
                    <p data-fit></p>
                    <div class="progress-track"><div class="progress-bar" data-fit-fill></div></div>
                    <div class="chat-actions">
                        ${button('data-fit-trim', 'gather_trim', 'btn-secondary')}
                        ${printButtons}
                    </div>
                </div>
                <div class="gather-groups">${groups}</div>
                <figure class="gather-page"><img data-fit-page alt="${escapeHtml(t('gather_preview'))}"></figure>
            </div>`;
    }

    const chosenIds = () => [...body.querySelectorAll('[data-pick]:checked')].map(box => Number(box.dataset.pick));

    function paintFit({ fits, size, fill, remove, preview }) {
        const none = !preview;
        const part = name => body.querySelector(`[data-${name}]`);
        part('fit').textContent = none ? t('gather_none') : fits ? t('gather_fits', { size: number(size), fill: Math.round(fill * 100) }) : t('gather_over', { size: number(size), count: remove });
        body.querySelector('.gather-fit').classList.toggle('is-over', !fits);
        part('fit-fill').style.width = `${Math.round(fill * 100)}%`;
        part('fit-trim').classList.toggle('hidden', fits);
        part('fit-trim').dataset.remove = remove;
        body.querySelectorAll('[data-print]').forEach(print => { print.disabled = none || !fits; });
        part('fit-page').closest('figure').classList.toggle('hidden', none);
        if (preview) part('fit-page').src = preview;
    }

    async function layOut() {
        const item = opened();
        if (item?.kind !== 'sheet' || !item.body.items) return;
        const turn = ++layoutTurn;
        item.body.chosen = chosenIds();
        try {
            const found = await api(url(item.id, '/layout'), { json: { chosen: item.body.chosen, ui_language: i18n.currentLang } });
            if (turn === layoutTurn && opened() === item) paintFit(found);
        } catch (e) {
            showAlert(e);
        }
    }

    function trim() {
        const ranks = new Map(opened().body.items.map(item => [item.id, item.rank]));
        const boxes = [...body.querySelectorAll('[data-pick]:checked')].sort((first, second) => ranks.get(Number(second.dataset.pick)) - ranks.get(Number(first.dataset.pick)));
        boxes.slice(0, Number(body.querySelector('[data-fit-trim]').dataset.remove)).forEach(box => { box.checked = false; });
        layOut();
    }

    const sideHtml = ({ value, ...side }) => `
        <div class="gather-side">
            <p>${sideText(side, value)}</p>
            ${placeButton(side.place, side.quote)}
            ${side.place.added ? `<p class="chat-note">${escapeHtml(t('library_added', { date: dayText(side.place.added) }))}</p>` : ''}
        </div>`;

    function sideText(side, value) {
        if (side.pieces) return shapeHtml(side);
        const start = side.text.toLowerCase().indexOf(value.toLowerCase());
        if (start < 0) return escapeHtml(side.text);
        return `${escapeHtml(side.text.slice(0, start))}<mark>${escapeHtml(side.text.slice(start, start + value.length))}</mark>${escapeHtml(side.text.slice(start + value.length))}`;
    }

    function checkHtml(item) {
        const { pairs, compared, other_scope: other, skipped } = item.body;
        return `
            ${headHtml(item, pairs.length ? printButtons : '')}
            <p>${escapeHtml(pairs.length ? t('gather_check_found', { count: pairs.length }) : t('gather_check_nothing'))}</p>
            <ol class="gather-pairs">${pairs.map(pair => `<li class="gather-pair">${pair.sides.map(sideHtml).join('')}</li>`).join('')}</ol>
            <div>
                <p class="chat-note">${escapeHtml(t('gather_check_scope', { compared, other }))}</p>
                ${skipped ? `<p class="chat-note is-warning">${escapeHtml(t('gather_check_skipped', { count: skipped }))}</p>` : ''}
                ${scopeHtml(item.body, 'gather_check_plain')}
            </div>`;
    }

    const sourcesHtml = facts => {
        const places = facts.flatMap(fact => fact.sources);
        const known = new Set();
        return places.filter(({ place }) => {
            const key = placeOf(place);
            return !known.has(key) && known.add(key);
        }).slice(0, MAX_PLACES).map(({ place, quote }) => placeButton(place, quote)).join('');
    };

    function topicHtml(item) {
        const { facts, intro, sections, missing, news } = item.body;
        const factHtml = number => `
            <li class="gather-fact"><p>${facts[number].fresh ? `<span class="gather-fresh">${escapeHtml(t('gather_topic_fresh'))}</span> ` : ''}${shapeHtml(facts[number])}</p><div class="note-places">${sourcesHtml([facts[number]])}</div></li>`;
        return `
            ${headHtml(item, `${facts.length ? printButtons : ''}${button('data-gather-again', 'gather_topic_refresh')}`)}
            ${news ? `<p class="gather-news">${escapeHtml(t('gather_topic_news', news))}</p>` : ''}
            ${facts.length ? '' : `<p>${escapeHtml(t('gather_topic_nothing'))}</p>`}
            ${intro.length ? `<div class="note-summary">${intro.map(line => `<p>${escapeHtml(line.text)}</p><div class="note-places">${sourcesHtml(line.facts.map(number => facts[number]))}</div>`).join('')}</div>` : ''}
            ${sections.map(section => `<section><h3>${escapeHtml(section.title || t('gather_topic_rest'))}</h3><ul class="gather-facts">${section.facts.map(factHtml).join('')}</ul></section>`).join('')}
            <div>
                ${missing.length ? `<p class="chat-note">${escapeHtml(t('gather_topic_missing', { words: missing.join(', ') }))}</p>` : ''}
                ${scopeHtml(item.body, 'gather_topic_plain')}
            </div>`;
    }

    function gapHtml(fact) {
        const partly = fact.status === 'partly' ? `
                <p class="gather-noted">${escapeHtml(t('gather_gaps_noted'))} <q>${shapeHtml(fact.note)}</q></p>
                ${fact.lacking ? `<p class="gather-lacking">${escapeHtml(t('gather_gaps_lacking'))} <strong>${escapeHtml(fact.lacking)}</strong></p>` : ''}` : '';
        return `
            <li class="gather-gap ${fact.done ? 'is-done' : ''}">
                <p>${shapeHtml(fact)}</p>${partly}
                <div class="note-places">${sourcesHtml([fact])}${fact.note ? placeButton(fact.note.place, fact.note.quote) : ''}</div>
                <label class="check-row"><input type="checkbox" data-tick="${fact.id}" ${fact.done ? 'checked' : ''} aria-label="${escapeHtml(t('gather_gaps_tick_of', { text: fact.text }))}"><span>${escapeHtml(t('gather_gaps_tick'))}</span></label>
            </li>`;
    }

    function gapsHtml(item) {
        const { facts, counts, pairs, unwritten, unsearched, skipped } = item.body;
        const list = own => `<ul class="gather-gaps">${own.map(gapHtml).join('')}</ul>`;
        const [missing, partly] = ['missing', 'partly'].map(status => facts.filter(fact => fact.status === status));
        const rest = missing.slice(TOP_GAPS);
        const any = missing.length || partly.length || pairs.length;
        const more = [!unwritten && counts.conflict && t('gather_gaps_conflicts', { count: counts.conflict }), !unwritten && counts.unsure && t('gather_gaps_unsure', { count: counts.unsure })].filter(Boolean).join(' ');
        return `
            ${headHtml(item, `${any ? printButtons : ''}${button('data-gather-again', 'gather_topic_refresh')}`)}
            <p class="gather-news">${escapeHtml(counts.total ? t(unwritten ? 'gather_gaps_counts_plain' : 'gather_gaps_counts', counts) : t('gather_gaps_untaught'))} ${escapeHtml(more)}</p>
            ${unsearched.length ? `<p class="chat-note is-warning">${escapeHtml(t('gather_gaps_unread', { files: unsearched.map(file => `${file.file} (${t(`library_unread_${file.reason}`)})`).join(', ') }))}</p>` : ''}
            ${any || !counts.total ? '' : `<p>${escapeHtml(t('gather_gaps_nothing'))}</p>`}
            ${missing.length ? `<section><h3>${escapeHtml(t('gather_gaps_missing'))}</h3>${list(missing.slice(0, TOP_GAPS))}${rest.length ? `<details class="gather-rest"><summary>${escapeHtml(t('gather_rest', { count: rest.length }))}</summary>${list(rest)}</details>` : ''}</section>` : ''}
            ${partly.length ? `<section><h3>${escapeHtml(t('gather_gaps_partly'))}</h3>${list(partly)}</section>` : ''}
            ${pairs.length ? `<section><h3>${escapeHtml(t('gather_gaps_against'))}</h3><ol class="gather-pairs">${pairs.map(pair => `<li class="gather-pair">${pair.sides.map(sideHtml).join('')}</li>`).join('')}</ol></section>` : ''}
            <div>
                ${skipped ? `<p class="chat-note is-warning">${escapeHtml(t('gather_gaps_skipped', { limit: facts.length, count: skipped }))}</p>` : ''}
                ${scopeHtml({ ...item.body, unsearched: [] }, 'gather_gaps_plain')}
            </div>`;
    }

    async function tick(box) {
        const item = opened();
        const fact = item.body.facts.find(found => found.id === Number(box.dataset.tick));
        const done = box.checked;
        try {
            await api(url(item.id, '/tick'), { json: { id: fact.id, done } });
            fact.done = done;
        } catch (e) {
            box.checked = !done;
            showAlert(e);
        }
        box.closest('.gather-gap').classList.toggle('is-done', box.checked);
    }

    const refs = LibraryReferences({ ...tools, body, headHtml, scopeHtml, placeButton, opened, address: item => url(item.id, '/cite') });
    const VIEWS = { sheet: sheetHtml, check: checkHtml, topic: topicHtml, gaps: gapsHtml, refs: refs.html };

    function stoppedHtml(item) {
        const failure = item.body.error;
        const reason = failure ? t(failure.code in translations.en ? failure.code : 'err_gather_failed', failure.details || {}) : t('gather_stopped');
        return `<p class="chat-note ${failure ? 'is-error' : ''}">${escapeHtml(reason)}</p><div class="chat-actions">${button('data-gather-again', 'gather_continue', 'btn-secondary')}</div>`;
    }

    function paintBody() {
        const item = opened();
        const running = state.job?.kind === state.kind;
        body.classList.toggle('hidden', !item || running);
        if (!item || running) return body.replaceChildren();
        const stopped = item.body.state === 'stopped' ? stoppedHtml(item) : '';
        body.innerHTML = item.body.files ? stopped + VIEWS[item.kind](item) : headHtml(item, '') + stopped;
        if (item.kind === 'sheet') layOut();
        if (item.kind === 'refs' && item.body.entries) refs.cite();
    }

    function paint() {
        if (!state.library) return;
        paintForms();
        paintBody();
    }

    async function openItem(id, kind) {
        const here = state.library;
        let item;
        try { item = await api(url(id)); } catch (e) { return showAlert(e); }
        if (here !== state.library) return;
        state.open[kind] = item;
        if (item.body.state === 'working' && !state.job) return track({ id: item.body.job, kind, study: id });
        paint();
    }

    function openLatest() {
        const latest = ofKind(state.kind)[0];
        if (latest && !opened() && !state.job) openItem(latest.id, state.kind);
    }

    async function track(job) {
        const here = state.library;
        const wanted = () => state.library === here && state.job?.id === job.id;
        state.job = job;
        progress = null;
        paint();
        try {
            await follow(job.id, data => {
                if (!wanted()) return;
                progress = data;
                paintProgress();
            }, wanted);
        } catch (e) {
            if (!wanted()) return;
            if (!['err_cancelled', 'err_file_missing'].includes(e.code)) showAlert(e);
        }
        if (!wanted()) return;
        try { state.items = (await api(libraryUrl())).studies; } catch (e) {}
        if (here !== state.library) return;
        state.job = null;
        await openItem(job.study, job.kind);
    }

    async function begin(kind, address, json) {
        if (state.job || starting) return;
        hideAlert();
        const here = state.library;
        let started;
        starting = true;
        try { started = await api(address, { json }); } catch (e) { return showAlert(e); } finally { starting = false; }
        if (here === state.library) await track({ id: started.job_id, kind, study: started.study_id });
    }

    const start = () => begin(state.kind, `${libraryUrl()}/gather`, { kind: state.kind, file_ids: wantedFiles(), note_ids: state.kind === 'gaps' ? noteIds() : undefined, topic: state.kind === 'topic' ? $('gatherTopic').value : '' });

    async function remove() {
        const item = opened();
        if (!await OmniDialog.confirm(t('gather_remove_confirm'), { action: 'jobs_remove', danger: true })) return;
        try { await api(url(item.id), { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        state.items = state.items.filter(other => other.id !== item.id);
        state.open[item.kind] = null;
        paint();
    }

    async function print(format) {
        try {
            const { download_url: address } = await api(url(opened().id, '/print'), { json: { format, ui_language: i18n.currentLang } });
            Object.assign(document.createElement('a'), { href: address, download: '' }).click();
            OmniJobs.refresh();
        } catch (e) {
            showAlert(e);
        }
    }

    function fresh() {
        $('gatherTopic').value = '';
        state.open[state.kind] = null;
        paint();
    }

    function use(data) {
        if (state.library !== data.id) Object.assign(state, blank(), { library: data.id, shown: state.shown, kind: data.id === 'all' && ['sheet', 'gaps', 'refs'].includes(preferred) ? 'check' : preferred });
        state.items = data.studies;
        paintForms();
    }

    function show(tab) {
        state.shown = tab === 'gather';
        panel.classList.toggle('hidden', !state.shown);
        if (!state.shown) return;
        paint();
        openLatest();
    }

    function leave() {
        Object.assign(state, blank());
        panel.classList.add('hidden');
        body.replaceChildren();
    }

    $('gatherKinds').addEventListener('click', event => {
        const kind = event.target.closest('[data-gather]')?.dataset.gather;
        if (!kind) return;
        state.kind = kind;
        paint();
        openLatest();
    });
    $('gatherFileList').addEventListener('change', event => {
        const { checked, value, dataset } = event.target;
        if (dataset.mine) state.notes.set(dataset.mine, checked);
        else state.off[checked ? 'delete' : 'add'](value);
        const mine = event.target.closest('.gather-role')?.querySelector('[data-mine]');
        if (mine) mine.disabled = state.off.has(mine.dataset.mine);
        paintNeed();
    });
    $('gatherStart').addEventListener('click', start);
    $('gatherTopic').addEventListener('input', () => { $('gatherStart').disabled = !canStart(); });
    $('gatherTopic').addEventListener('keydown', event => { if (event.key === 'Enter' && canStart()) start(); });
    $('gatherStop').addEventListener('click', () => state.job && cancelJob(state.job.id));
    $('gatherList').addEventListener('click', event => {
        const item = event.target.closest('[data-gathered]');
        if (item && !state.job) openItem(item.dataset.gathered, state.kind);
    });
    body.addEventListener('change', event => {
        if (event.target.matches('[data-tick]')) return tick(event.target);
        if (!event.target.matches('[data-pick]')) return;
        clearTimeout(layoutTimer);
        layoutTimer = setTimeout(layOut, LAYOUT_MS);
    });
    body.addEventListener('click', event => {
        const has = name => event.target.closest(`[data-${name}]`);
        const place = has('source');
        if (place) AnkiPages.showSource(JSON.parse(place.dataset.source), place.dataset.words);
        else if (has('gather-new')) fresh();
        else if (has('gather-remove')) remove();
        else if (has('gather-again')) begin(state.kind, url(opened().id, '/again'), {});
        else if (has('fit-trim')) trim();
        else if (has('print')) print(has('print').dataset.print);
    });

    const prefer = kind => { if (kind in VIEWS) preferred = kind; };

    return { prefer, use, show, leave, refresh: () => state.library && paintForms(), languageChanged: () => state.shown && paint(), busy: () => Boolean(state.job) };
};
