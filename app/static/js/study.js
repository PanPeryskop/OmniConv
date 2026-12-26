const LibraryStudy = tools => {
    const { api, follow, cancelJob, showAlert, hideAlert, placesHtml, placeOf, inline, button, dateText, libraryUrl, ready, sources } = tools;
    const JOB_KEY = 'omniconv_study_job';
    const SAVE_MS = 700;
    const SHEET_KINDS = { exam: 'test', explain: 'explain', past: 'past' };
    const PHASES = {
        questions: 'study_phase_questions', checking: 'study_phase_checking', search: 'chat_state_search', comparing: 'study_phase_comparing', past: 'study_phase_past',
        grouping: 'study_phase_grouping', linking: 'study_phase_linking', concepts: 'study_phase_concepts', loading: 'chat_state_loading'
    };
    const $ = id => document.getElementById(id);
    const panels = { study: $('studyPanel'), map: $('mapPanel') };
    const blank = () => ({ library: null, items: [], sheet: 'exam', open: { test: null, explain: null, past: null, map: null }, job: null, off: new Set(), concept: null });
    const state = blank();
    let progress = null;
    let answerTimer = null;
    let pickConcept = null;
    let reading = false;
    let starting = false;

    const studyUrl = (id, action = '') => `/api/library/studies/${encodeURIComponent(id)}${action}`;
    const ofKind = kind => state.items.filter(item => item.kind === kind);
    const kindOfSheet = () => SHEET_KINDS[state.sheet];
    const percent = (got, max) => Math.round(got / max * 100);
    const number = value => value.toLocaleString(i18n.currentLang);
    const levelOf = share => (share >= 0.85 ? 'good' : share >= 0.4 ? 'half' : 'bad');
    const quoteHtml = item => (item.source ? `<button type="button" class="chat-quote" data-source="${escapeHtml(JSON.stringify(item.source))}" data-words="${escapeHtml(item.quote || '')}" title="${escapeHtml(t('chat_open_quote'))}">${item.quote ? `<q>${escapeHtml(item.quote)}</q>` : ''}<span>${escapeHtml(placeOf(item.source))}</span></button>` : '');

    function keepJob() {
        try {
            if (state.job) sessionStorage.setItem(JOB_KEY, JSON.stringify({ library: state.library, ...state.job }));
            else sessionStorage.removeItem(JOB_KEY);
        } catch (e) {}
    }

    function savedJob() {
        try { return JSON.parse(sessionStorage.getItem(JOB_KEY)); } catch (e) { return null; }
    }

    function paintProgress() {
        const { phase, queued, parts_seen: seen = 0, parts_total: total = 0, progress: done = 0 } = progress || {};
        document.querySelectorAll('[data-study-state]').forEach(element => {
            element.textContent = queued ? t('ai_queued') : t(PHASES[phase] || 'chat_state_waiting', { seen: Math.min(seen + 1, total), total });
        });
        document.querySelectorAll('[data-study-fill]').forEach(element => { element.style.width = `${done}%`; });
    }

    function paintForms() {
        const free = ready() && !state.job && !reading;
        const many = sources().length > 1;
        const past = ofKind('past').length > 0;
        $('studySheets').querySelectorAll('[data-sheet]').forEach(tab => {
            const active = tab.dataset.sheet === state.sheet;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-pressed', active);
        });
        const running = state.job?.kind;
        ['exam', 'explain', 'past'].forEach(sheet => {
            const shown = sheet === state.sheet;
            $(`${sheet}Setup`).classList.toggle('hidden', !shown || running === SHEET_KINDS[sheet] || (sheet === 'exam' && Boolean(state.open.test)));
        });
        $('studyProgress').classList.toggle('hidden', running !== kindOfSheet());
        $('mapProgress').classList.toggle('hidden', running !== 'map');
        $('mapSetup').classList.toggle('hidden', running === 'map');
        $('mapHint').classList.toggle('hidden', Boolean(state.open.map));
        i18n.set($('mapDraw'), state.open.map ? 'map_draw_again' : 'map_draw');
        $('mapDraw').classList.toggle('btn-primary', !state.open.map);
        $('mapDraw').classList.toggle('btn-secondary', Boolean(state.open.map));
        $('examFiles').classList.toggle('hidden', !many);
        $('examFileList').innerHTML = many ? sources().map(source => `<label class="check-row"><input type="checkbox" value="${escapeHtml(source.file_id)}" ${state.off.has(source.file_id) ? '' : 'checked'}><span>${escapeHtml(source.filename)}</span></label>`).join('') : '';
        $('examLikeRow').classList.toggle('hidden', !past);
        $('examStart').disabled = !free || (many && sources().every(source => state.off.has(source.file_id)));
        $('explainStart').disabled = !free;
        $('pastAdd').disabled = !free;
        $('mapDraw').disabled = !free;
        $('pastState').classList.toggle('hidden', !reading);
        paintProgress();
        paintList();
    }

    function paintList() {
        const kind = kindOfSheet();
        const items = kind === 'past' ? [] : ofKind(kind);
        const opened = state.open[kind]?.id;
        $('studyList').classList.toggle('hidden', !items.length || (items.length === 1 && items[0].id === opened));
        $('studyList').innerHTML = items.map(item => {
            const score = item.score ? `${percent(item.score.got, item.score.max)}% · ` : '';
            return `<button type="button" class="chat-chip ${item.id === opened ? 'is-active' : ''}" data-study="${escapeHtml(item.id)}">${escapeHtml(item.title)}<small>${escapeHtml(score + dateText(item.updated_at))}</small></button>`;
        }).join('');
    }

    function fieldHtml(question, given) {
        const id = escapeHtml(question.id);
        if (question.kind === 'open') return `<textarea class="text-input" rows="3" maxlength="4000" name="${id}" aria-label="${escapeHtml(question.question)}">${escapeHtml(given || '')}</textarea>`;
        return question.options.map(option => `<label class="study-option"><input type="radio" name="${id}" value="${escapeHtml(option)}" ${option === given ? 'checked' : ''}><span>${inline(option)}</span></label>`).join('');
    }

    function resultHtml(question, given, result) {
        const options = question.kind === 'choice' ? question.options.map(option => {
            const mark = option === question.answer ? 'is-good' : option === given ? 'is-bad' : '';
            return `<li class="study-option ${mark}">${option === question.answer ? '✓' : option === given ? '✗' : '·'} <span>${inline(option)}</span></li>`;
        }).join('') : '';
        const listOf = (key, items) => (items.length ? `<div><h4>${escapeHtml(t(key))}</h4><ul>${items.map(item => `<li>${inline(item)}</li>`).join('')}</ul></div>` : '');
        return `
            ${options ? `<ul class="study-options">${options}</ul>` : `<div><h4>${escapeHtml(t('study_your_answer'))}</h4><p class="study-given">${escapeHtml(given || t('study_no_answer'))}</p></div>`}
            ${listOf('study_mistakes', result.mistakes)}
            ${question.kind === 'open' && given && result.score < 1 ? listOf('study_missing', result.missing) : ''}
            ${question.kind === 'open' ? `<div><h4>${escapeHtml(t('study_right_answer'))}</h4><p>${inline(question.answer)}</p></div>` : ''}
            ${quoteHtml(question)}`;
    }

    const lostHtml = (key, lost) => (lost?.length ? `<div class="study-lost"><p class="chat-note is-warning">${escapeHtml(t(key))}</p><div class="note-places">${lost.map(({ places }) => placesHtml(places)).join('')}</div></div>` : '');
    const partHtml = ({ read, total }) => (read < total ? `<p class="option-hint">${escapeHtml(t('study_sampled', { read, total }))}</p>` : '');

    function testHtml(item) {
        const { questions, answers, result, wanted } = item.body;
        const rows = questions.map((question, index) => {
            const scored = result?.questions[question.id];
            return `
                <li class="study-question ${scored ? `is-${levelOf(scored.score)}` : ''}">
                    <p class="study-ask"><span class="study-number">${index + 1}.</span> ${inline(question.question)}${scored ? `<span class="study-points">${number(scored.score)}/1</span>` : ''}</p>
                    ${scored ? resultHtml(question, answers[question.id], scored) : fieldHtml(question, answers[question.id])}
                </li>`;
        }).join('');
        const weak = result ? questions.filter(question => result.questions[question.id].score < 1).length : 0;
        const topics = result ? result.topics.map(topic => `
            <li><span>${inline(topic.topic)}</span><span class="study-bar is-${levelOf(topic.got / topic.max)}"><i data-share="${percent(topic.got, topic.max)}"></i></span><span>${number(topic.got)}/${topic.max}</span></li>`).join('') : '';
        const head = result ? `
            <section class="study-result">
                <p class="study-score"><strong>${percent(result.got, result.max)}%</strong> ${escapeHtml(t('study_score', { got: number(result.got), max: result.max }))}</p>
                <ul class="study-topics">${topics}</ul>
                <div class="chat-actions">${weak ? button('data-test-cards', 'study_cards', 'btn-primary') : ''}${button('data-test-again', 'study_again', 'btn-secondary')}</div>
                ${weak ? `<p class="option-hint">${escapeHtml(t('study_cards_hint', { count: weak }))}</p>` : ''}
            </section>` : '';
        return `
            <div class="study-head"><h2>${inline(item.title)}</h2><div class="chat-actions">${button('data-test-new', 'study_new_test')}${button('data-study-remove', 'library_remove')}</div></div>
            ${questions.length < wanted ? `<p class="chat-note is-warning">${escapeHtml(t('study_fewer', { made: questions.length, wanted }))}</p>` : ''}
            ${result ? '' : partHtml(item.body)}
            ${head}
            <ol class="study-questions">${rows}</ol>
            ${result ? '' : `<div class="study-end">${button('data-test-check', 'study_check', 'btn-primary')}<p class="option-hint">${escapeHtml(t('study_check_hint'))}</p></div>`}`;
    }

    function explainHtml(item) {
        const { topic, covered, missing, wrong, unknown, ask } = item.body;
        const block = (key, level, rows) => (rows.length ? `<section class="study-review is-${level}"><h3>${escapeHtml(t(key))}</h3><ul>${rows.map(row => `<li>${row}</li>`).join('')}</ul></section>` : '');
        return `
            <div class="study-head"><h2>${inline(topic)}</h2><div class="chat-actions">${button('data-study-remove', 'library_remove')}</div></div>
            ${block('study_wrong', 'bad', wrong.map(row => `<p><s>${inline(row.said)}</s></p><p>${inline(row.correct)}</p>${quoteHtml(row)}`))}
            ${block('study_gaps', 'half', missing.map(row => `<p>${inline(row.text)}</p>${quoteHtml(row)}`))}
            ${block('study_covered', 'good', covered.map(row => `<p>${inline(row.text)}</p>`))}
            ${block('study_unknown', 'plain', unknown.map(row => `<p>${inline(row)}</p>`))}
            ${ask ? `<p class="study-next"><strong>${escapeHtml(t('study_ask'))}</strong> ${inline(ask)}</p>` : ''}`;
    }

    function pastHtml(item) {
        const { tests, topics } = item.body;
        const chips = tests.map(test => `<li class="study-test"><span>${escapeHtml(test.name)}</span><small>${escapeHtml(t('past_questions', { count: test.questions.length }))}</small><button type="button" class="icon-btn danger" data-past-remove="${escapeHtml(test.id)}" aria-label="${escapeHtml(`${t('library_remove')}: ${test.name}`)}"><svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg></button></li>`).join('');
        const most = Math.max(...topics.map(topic => topic.questions.length));
        const rows = topics.map(topic => `
            <li><details>
                <summary><span class="past-name">${inline(topic.name)}</span><span class="study-bar"><i data-share="${percent(topic.questions.length, most)}"></i></span><span class="past-count">${escapeHtml(tests.length > 1 ? t('past_tests', { count: topic.tests.length, total: tests.length }) : t('past_questions', { count: topic.questions.length }))}</span></summary>
                <ul>${topic.questions.map(question => `<li>${inline(question.text)} <small>${escapeHtml(question.test)}</small></li>`).join('')}</ul>
                ${topic.places.length ? `<p class="option-hint">${escapeHtml(t('past_places'))}</p><div class="note-places">${placesHtml(topic.places)}</div>` : `<p class="option-hint">${escapeHtml(t('past_no_places'))}</p>`}
            </details></li>`).join('');
        return `<ul class="study-tests">${chips}</ul>${lostHtml('study_lost', tests.flatMap(test => test.lost || []))}<ol class="past-topics">${rows}</ol><div class="chat-actions">${button('data-past-test', 'past_make_test', 'btn-secondary')}</div>`;
    }

    function paintBody() {
        const views = { test: testHtml, explain: explainHtml, past: pastHtml };
        const kind = kindOfSheet();
        const item = state.open[kind];
        const body = $('studyBody');
        body.classList.toggle('hidden', !item || state.job?.kind === kind);
        body.innerHTML = item ? views[kind](item) : '';
        body.querySelectorAll('[data-share]').forEach(bar => { bar.style.width = `${bar.dataset.share}%`; });
        AnkiMath.paint(body);
    }

    function paintConcept(index) {
        state.concept = index;
        const map = state.open.map?.body;
        const concept = map?.concepts[index];
        $('mapConcept').classList.toggle('is-empty', !concept);
        if (!concept) {
            i18n.set($('mapConcept'), 'map_pick');
            return;
        }
        $('mapConcept').removeAttribute('data-i18n');
        const links = map.links.filter(link => link.from === index || link.to === index).map(link => {
            const other = link.from === index ? link.to : link.from;
            const name = `<button type="button" class="map-jump" data-concept="${other}">${inline(map.concepts[other].name)}</button>`;
            return `<li>${link.from === index ? `${inline(concept.name)} <em>${inline(link.text)}</em> ${name}` : `${name} <em>${inline(link.text)}</em> ${inline(concept.name)}`}</li>`;
        }).join('');
        $('mapConcept').innerHTML = `<h3>${inline(concept.name)}</h3><p>${inline(concept.meaning)}</p><div class="note-places">${placesHtml(concept.places)}</div>${links && `<ul>${links}</ul>`}`;
    }

    function paintMap() {
        const map = state.open.map?.body;
        const shown = Boolean(map) && state.job?.kind !== 'map';
        $('mapView').classList.toggle('hidden', !shown);
        $('mapNote').innerHTML = shown ? partHtml(map) + lostHtml('map_lost', map.lost) : '';
        if (!shown) return;
        pickConcept = StudyMap.draw($('mapCanvas'), map, paintConcept);
        pickConcept(state.concept !== null && state.concept < map.concepts.length ? state.concept : null);
    }

    function keepTyped() {
        const item = state.open.test;
        if (item && !item.body.result && $('studyBody').querySelector('[data-test-check]')) item.body.answers = givenAnswers();
    }

    function paint() {
        if (!state.library) return;
        keepTyped();
        paintForms();
        paintBody();
    }

    async function openItem(id, kind) {
        const here = state.library;
        let item;
        try { item = await api(studyUrl(id)); } catch (e) { return showAlert(e); }
        if (here !== state.library) return;
        if (kind === 'test') $('studyBody').replaceChildren();
        state.open[kind] = item;
        if (kind === 'map') {
            state.concept = null;
            paintForms();
            return paintMap();
        }
        if (kind === 'explain') {
            $('explainTopic').value = item.body.topic;
            $('explainText').value = item.body.text;
        }
        paint();
    }

    function openLatest(kind) {
        const latest = ofKind(kind)[0];
        if (latest && !state.open[kind]) openItem(latest.id, kind);
    }

    async function track(job) {
        const here = state.library;
        const wanted = () => state.library === here && state.job?.id === job.id;
        state.job = job;
        progress = null;
        keepJob();
        paint();
        paintMap();
        let done = null;
        try {
            done = await follow(job.id, data => {
                if (!wanted()) return;
                progress = data;
                paintProgress();
            }, wanted);
        } catch (e) {
            if (!wanted()) return;
            if (e.code !== 'err_cancelled' && e.code !== 'err_file_missing') showAlert(e);
        }
        if (!wanted()) return;
        state.job = null;
        keepJob();
        try { state.items = (await api(libraryUrl())).studies; } catch (e) {}
        if (here !== state.library) return;
        paint();
        if (done) await openItem(done.study_id, job.kind);
        else paintMap();
        if (done && job.kind === 'test') $('studyBody').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    async function begin(kind, url, json) {
        if (state.job || starting) return;
        hideAlert();
        const here = state.library;
        let started;
        starting = true;
        try { started = await api(url, { json }); } catch (e) { return showAlert(e); } finally { starting = false; }
        if (here === state.library) await track({ id: started.job_id, kind });
    }

    function startExam() {
        state.open.test = null;
        return begin('test', `${libraryUrl()}/tests`, {
            count: Number($('examCount').value), style: $('examStyle').value, like_past: ofKind('past').length > 0 && $('examLike').checked,
            file_ids: sources().map(source => source.file_id).filter(id => !state.off.has(id))
        });
    }

    function startExplain() {
        const topic = $('explainTopic').value.trim();
        const text = $('explainText').value.trim();
        if (!topic || text.length < 20) return showAlert({ code: 'err_study_short' });
        return begin('explain', `${libraryUrl()}/explanations`, { topic, text });
    }

    async function readTest(file) {
        const body = new FormData();
        body.append('file', file);
        const source = await api('/api/anki/sources', { method: 'POST', body });
        if (source.status !== 'needs_ocr' && source.status !== 'partial') return source.file_id;
        const job = await api(`/api/anki/sources/${encodeURIComponent(source.file_id)}/ocr`, { json: { options: { ocr_engine: 'rapid' } } });
        await follow(job.job_id, data => { $('pastState').textContent = t('chat_ocr_running', { progress: Math.round(data.progress) }); }, () => reading);
        return source.file_id;
    }

    async function addPast(files) {
        if (!files.length || state.job || reading) return;
        hideAlert();
        const here = state.library;
        const ids = [];
        reading = true;
        i18n.set($('pastState'), 'chat_reading');
        paintForms();
        let failure = null;
        for (const file of files) {
            try { ids.push(await readTest(file)); } catch (e) { failure = e; }
        }
        reading = false;
        $('pastInput').value = '';
        if (here !== state.library) return;
        paintForms();
        if (failure) showAlert(failure);
        if (ids.length && !failure) await begin('past', `${libraryUrl()}/past`, { file_ids: ids });
    }

    function givenAnswers() {
        const answers = {};
        state.open.test.body.questions.forEach(question => {
            const name = CSS.escape(question.id);
            const field = $('studyBody').querySelector(question.kind === 'open' ? `textarea[name="${name}"]` : `input[name="${name}"]:checked`);
            if (field?.value) answers[question.id] = field.value;
        });
        return answers;
    }

    function keepAnswers() {
        clearTimeout(answerTimer);
        answerTimer = null;
        const item = state.open.test;
        if (!item || item.body.result) return;
        item.body.answers = givenAnswers();
        api(studyUrl(item.id, '/answers'), { method: 'PUT', json: { answers: item.body.answers }, keepalive: true }).catch(() => {});
    }

    async function checkTest() {
        if (state.job) return Toast.info(t('intake_busy'));
        clearTimeout(answerTimer);
        answerTimer = null;
        const item = state.open.test;
        item.body.answers = givenAnswers();
        const left = item.body.questions.length - Object.keys(item.body.answers).length;
        if (left && !await OmniDialog.confirm(t('study_unanswered', { count: left }), { action: 'study_check' })) return;
        begin('test', studyUrl(item.id, '/check'), { answers: item.body.answers });
    }

    async function repeatTest() {
        try {
            const { study_id: id } = await api(studyUrl(state.open.test.id, '/again'), { json: {} });
            state.items = (await api(libraryUrl())).studies;
            await openItem(id, 'test');
            $('studyBody').scrollIntoView({ block: 'start' });
        } catch (e) {
            showAlert(e);
        }
    }

    async function testCards() {
        try {
            const { deck_id: id } = await api(studyUrl(state.open.test.id, '/cards'), { json: {} });
            location.href = `/anki?deck=${encodeURIComponent(id)}`;
        } catch (e) {
            showAlert(e);
        }
    }

    async function remove(kind) {
        if (!await OmniDialog.confirm(t(kind === 'test' ? 'study_remove_test' : 'study_remove_explain'), { action: 'jobs_remove', danger: true })) return;
        const { id } = state.open[kind];
        try { await api(studyUrl(id), { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        state.items = state.items.filter(item => item.id !== id);
        state.open[kind] = null;
        if (kind === 'explain') $('explainText').value = '';
        paint();
    }

    async function removePast(testId) {
        const { id } = state.open.past;
        if (!await OmniDialog.confirm(t('past_remove'), { action: 'jobs_remove', danger: true })) return;
        try { state.open.past = await api(`${libraryUrl()}/past/${encodeURIComponent(testId)}`, { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        if (!state.open.past) state.items = state.items.filter(item => item.id !== id);
        paint();
    }

    function newTest() {
        if (answerTimer) keepAnswers();
        state.open.test = null;
        paint();
    }

    function selectSheet(sheet) {
        if (answerTimer) keepAnswers();
        state.sheet = sheet;
        paint();
        openLatest(kindOfSheet());
    }

    function use(data) {
        if (state.library !== data.id) {
            Object.assign(state, blank(), { library: data.id });
            ['explainTopic', 'explainText'].forEach(id => { $(id).value = ''; });
            const job = savedJob();
            state.items = data.studies;
            if (job?.library === data.id) track({ id: job.id, kind: job.kind });
        }
        state.items = data.studies;
        paint();
    }

    function show(tab) {
        Object.entries(panels).forEach(([name, panel]) => panel.classList.toggle('hidden', name !== tab));
        if (tab === 'study') {
            paint();
            openLatest(kindOfSheet());
        }
        if (tab === 'map') openLatest('map');
    }

    function leave() {
        if (answerTimer) keepAnswers();
        Object.assign(state, blank());
        Object.values(panels).forEach(panel => panel.classList.add('hidden'));
    }

    function languageChanged() {
        if (!state.library) return;
        paint();
        if (state.open.map) paintConcept(state.concept);
    }

    const openPlace = event => {
        const place = event.target.closest('[data-place]');
        const quote = event.target.closest('[data-source]');
        if (place) AnkiPages.showSource(JSON.parse(place.dataset.place), '');
        if (quote) AnkiPages.showSource(JSON.parse(quote.dataset.source), quote.dataset.words);
        return place || quote;
    };

    $('studySheets').addEventListener('click', event => {
        const sheet = event.target.closest('[data-sheet]');
        if (sheet) selectSheet(sheet.dataset.sheet);
    });
    $('examFileList').addEventListener('change', event => {
        if (event.target.checked) state.off.delete(event.target.value);
        else state.off.add(event.target.value);
        $('examStart').disabled = !ready() || sources().every(source => state.off.has(source.file_id));
    });
    $('examStart').addEventListener('click', startExam);
    $('explainStart').addEventListener('click', startExplain);
    $('pastAdd').addEventListener('click', () => $('pastInput').click());
    $('pastInput').addEventListener('change', () => addPast([...$('pastInput').files]));
    $('mapDraw').addEventListener('click', () => begin('map', `${libraryUrl()}/map`, {}));
    document.querySelectorAll('[data-study-stop]').forEach(stop => stop.addEventListener('click', () => state.job && cancelJob(state.job.id)));
    $('studyList').addEventListener('click', event => {
        const item = event.target.closest('[data-study]');
        if (!item) return;
        if (answerTimer) keepAnswers();
        openItem(item.dataset.study, kindOfSheet());
    });
    $('studyBody').addEventListener('input', () => {
        if (!state.open.test || state.sheet !== 'exam') return;
        clearTimeout(answerTimer);
        answerTimer = setTimeout(keepAnswers, SAVE_MS);
    });
    $('studyBody').addEventListener('click', event => {
        const has = name => event.target.closest(`[data-${name}]`);
        if (openPlace(event)) return;
        if (has('test-check')) checkTest();
        else if (has('test-again')) repeatTest();
        else if (has('test-cards')) testCards();
        else if (has('test-new')) newTest();
        else if (has('study-remove')) remove(kindOfSheet());
        else if (has('past-remove')) removePast(has('past-remove').dataset.pastRemove);
        else if (has('past-test')) {
            $('examLike').checked = true;
            state.open.test = null;
            state.sheet = 'exam';
            paint();
            $('studySheets').scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    });
    $('mapNote').addEventListener('click', openPlace);
    $('mapConcept').addEventListener('click', event => {
        const jump = event.target.closest('[data-concept]');
        if (jump) pickConcept(Number(jump.dataset.concept));
        else openPlace(event);
    });
    addEventListener('pagehide', () => { if (answerTimer) keepAnswers(); });

    return { use, show, leave, refresh: paintForms, languageChanged, busy: () => Boolean(state.job) || reading };
};
