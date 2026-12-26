document.addEventListener('DOMContentLoaded', () => {
    const SESSION_KEY = 'omniconv_library_session';
    const KEEPALIVE_MS = 8 * 60 * 1000;
    const POLL_MS = 400;
    const NEAR_BOTTOM = 160;
    const DEEPEST = 3;
    const MAX_MISSES = 5;
    const MISS_MS = 1500;
    const EXAMPLES = ['chat_example_summary', 'chat_example_terms', 'chat_example_numbers'];
    const FILE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/></svg>';
    const AUDIO_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v4"/></svg>';
    const TABS = ['talk', 'note', 'study', 'map', 'gather'];
    const ALL = 'all';
    const ALL_TABS = ['talk', 'gather'];
    const ASK_KEY = 'omniconv_ask';
    const NOTE_FORMATS = ['docx', 'pdf', 'md'];
    const REMOVE_ICON = '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>';

    const $ = id => document.getElementById(id);
    const formats = $('chatApp').dataset.formats.split(',');
    const els = {
        hero: $('chatHero'), alert: $('chatAlert'), alertText: $('chatAlertText'), drop: $('chatDrop'), input: $('chatInput'), uploadFill: $('chatUploadFill'),
        sources: $('chatSources'), cards: $('chatCards'), clear: $('chatClear'), thread: $('chatThread'), suggestions: $('chatSuggestions'),
        home: $('libraryHome'), list: $('libraryList'), open: $('libraryOpen'), title: $('libraryTitle'), tabs: $('libraryTabs'), talks: $('chatTalks'),
        talkPick: $('chatTalkPick'), talkRemove: $('chatTalkRemove'), talkPanel: $('talkPanel'), notePanel: $('notePanel'), noteList: $('noteList'), noteBody: $('noteBody'),
        form: $('chatForm'), question: $('chatQuestion'), send: $('chatSend'), stop: $('chatStop')
    };
    const blank = () => ({ library: null, title: '', sources: [], talks: [], notes: [], talk: null, turns: [], note: null, tab: 'talk', draft: '', job: null, noteJob: null });
    const state = blank();
    let visit = 0;
    let noteProgress = null;
    const reading = new Map();
    let uploading = false;
    let canSearchBetter = false;
    let stopping = false;
    let alertShown = null;
    let saveTimer = null;

    class ApiError extends Error {
        constructor(code, details) {
            super(code);
            this.code = code;
            this.details = details || {};
        }
    }

    async function api(url, options = {}) {
        let body;
        try {
            const { json, ...rest } = options;
            const init = json === undefined ? rest : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(json), ...rest };
            const response = await fetch(url, { cache: 'no-store', ...init });
            body = await response.json();
        } catch (e) {
            throw new ApiError('err_connection');
        }
        if (!body.success) throw new ApiError(body.error?.code, body.error?.details);
        return body.data;
    }

    const sourceUrl = id => `/api/anki/sources/${encodeURIComponent(id)}`;
    const errorText = ({ code, details }) => t(code in translations.en ? code : 'err_chat_failed', details || {});
    const libraryUrl = (id = state.library) => `/api/library/${encodeURIComponent(id)}`;
    const talkUrl = id => `/api/library/talks/${encodeURIComponent(id)}`;
    const noteUrl = id => `/api/library/notes/${encodeURIComponent(id)}`;
    const hasText = source => !['needs_ocr', 'needs_speech', 'empty'].includes(source.status);
    const everywhere = () => state.library === ALL;
    const canAsk = () => !state.job && !uploading && (everywhere() || !reading.size && state.sources.length > 0 && state.sources.every(hasText));
    const button = (attributes, key, style = 'btn-ghost') => `<button type="button" class="btn ${style} btn-small" ${attributes}>${escapeHtml(t(key))}</button>`;
    const cancelJob = id => api(`/api/cancel/${encodeURIComponent(id)}`, { method: 'POST' }).catch(() => {});

    function save() {
        clearTimeout(saveTimer);
        try { sessionStorage.setItem(SESSION_KEY, JSON.stringify({ library: state.library, talk: state.talk, note: state.note?.id || null, tab: state.tab, draft: state.draft, noteJob: state.noteJob })); } catch (e) {}
    }

    function saveSoon() {
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 300);
    }

    function showAlert(...errors) {
        alertShown = errors;
        els.alertText.textContent = errors.map(errorText).join(' ');
        els.alert.classList.remove('hidden');
        els.alert.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function hideAlert() {
        alertShown = null;
        els.alert.classList.add('hidden');
    }

    function inline(text) {
        return escapeHtml(text).replace(/\*\*(?=\S)(.+?)\*\*/g, '<strong>$1</strong>').replace(/\*\*/g, '');
    }

    function richText(text) {
        const parts = [];
        const indents = [];
        const levelOf = line => {
            const indent = /^\s*/.exec(line)[0].replace(/\t/g, '    ').length;
            while (indents.length > 1 && indent < indents.at(-1)) indents.pop();
            if (!indents.length || indent > indents.at(-1) + 1) indents.push(indent);
            return Math.min(indents.length - 1, DEEPEST);
        };
        const listItems = kind => {
            if (parts.at(-1)?.kind !== kind) parts.push({ kind, items: [] });
            return parts.at(-1).items;
        };
        AnkiMath.withMathjax(text).split('\n').forEach(line => {
            const bullet = /^\s*[-*•]\s+(.+)$/.exec(line);
            const numbered = /^\s*(\d+)[.)]\s+(.+)$/.exec(line);
            const heading = /^\s*#{1,6}\s+(.+)$/.exec(line);
            const level = bullet || numbered ? levelOf(line) : 0;
            if (bullet && !(level && parts.at(-1)?.kind === 'ol')) listItems('ul').push({ text: bullet[1], level });
            else if (bullet) parts.at(-1).items.push({ text: bullet[1], level });
            else if (numbered) listItems('ol').push({ text: numbered[2], level, number: Number(numbered[1]) });
            else if (line.trim()) {
                indents.length = 0;
                parts.push({ kind: heading ? 'h3' : 'p', items: [{ text: heading ? heading[1] : line.trim() }] });
            }
        });
        const itemHtml = (item, index, items) => {
            if (item.level) return `<li class="is-nested" data-level="${item.level}">${inline(item.text)}</li>`;
            const counted = items.slice(0, index).filter(other => !other.level).length;
            return `<li${items[0].number ? ` value="${items[0].number + counted}"` : ''}>${inline(item.text)}</li>`;
        };
        return parts.map(({ kind, items }) => {
            const body = kind === 'ul' || kind === 'ol' ? items.map(itemHtml).join('') : inline(items[0].text);
            return `<${kind}>${body}</${kind}>`;
        }).join('');
    }

    function metaOf(source) {
        if (source.status === 'needs_speech') return t('anki_meta_needs_speech', { length: OmniSpeech.clock(source.seconds || 0) });
        if (!hasText(source)) return t(source.status === 'needs_ocr' ? 'chat_ocr_hint' : 'anki_meta_empty');
        return [
            source.seconds && OmniSpeech.clock(source.seconds),
            source.pages && t('anki_meta_pages', { count: source.pages }),
            t('anki_meta_chars', { chars: source.chars.toLocaleString(i18n.currentLang) }),
            source.status === 'partial' && t('anki_meta_missing', { count: source.missing_pages })
        ].filter(Boolean).join(' · ');
    }

    const readingText = source => t(source.kind === 'speech' ? 'chat_speech_running' : 'chat_ocr_running', { progress: reading.get(source.file_id) });

    function renderSources() {
        els.sources.innerHTML = state.sources.map(source => {
            const id = escapeHtml(source.file_id);
            const busy = reading.has(source.file_id);
            const offer = !busy && { needs_ocr: 'chat_ocr', partial: 'chat_ocr', needs_speech: 'anki_speech_run' }[source.status];
            return `
                <div class="anki-source ${source.status.replace('_', '-')}" role="listitem">
                    ${source.kind === 'speech' ? AUDIO_ICON : FILE_ICON}
                    <div class="anki-source-main">
                        <p class="anki-source-name" title="${escapeHtml(source.filename)}">${escapeHtml(source.filename)}</p>
                        <p class="anki-source-meta" data-meta="${id}">${escapeHtml(busy ? readingText(source) : metaOf(source))}</p>
                    </div>
                    ${offer ? button(`data-read="${id}"`, offer, 'btn-secondary') : ''}
                    <button type="button" class="icon-btn danger" data-remove="${id}" aria-label="${escapeHtml(t('anki_remove_source', { name: source.filename }))}">${REMOVE_ICON}</button>
                </div>`;
        }).join('');
        renderControls();
    }

    function renderControls() {
        const loaded = state.sources.length > 0;
        const opened = Boolean(state.library);
        const talking = state.tab === 'talk';
        $('chatApp').classList.toggle('is-all', everywhere());
        els.hero.classList.toggle('is-small', opened);
        els.home.classList.toggle('hidden', opened);
        els.open.classList.toggle('hidden', !opened);
        els.drop.classList.toggle('hidden', (loaded || everywhere()) && !uploading);
        els.cards.classList.toggle('hidden', !loaded);
        els.cards.href = `/anki?file=${state.sources.map(source => encodeURIComponent(source.file_id)).join(',')}`;
        if (document.activeElement !== els.title) els.title.value = state.title;
        els.tabs.querySelectorAll('[data-tab]').forEach(tab => {
            const active = tab.dataset.tab === state.tab;
            tab.classList.toggle('active', active);
            tab.setAttribute('aria-selected', active);
            if (active) els.tabs.scrollLeft = tab.offsetLeft - els.tabs.offsetLeft - (els.tabs.clientWidth - tab.offsetWidth) / 2;
        });
        i18n.set(els.tabs.querySelector('[data-tab="note"]'), state.notes.length ? 'library_tab_notes_count' : 'library_tab_notes', { count: state.notes.length });
        els.talkPanel.classList.toggle('hidden', !opened || !talking);
        els.notePanel.classList.toggle('hidden', !opened || state.tab !== 'note');
        if (opened) [study, gathering].forEach(part => part.refresh());
        renderTalks();
        const typing = opened && (loaded || everywhere()) && talking;
        els.question.dataset.i18n = everywhere() ? 'library_all_placeholder' : 'chat_placeholder';
        els.question.placeholder = t(els.question.dataset.i18n);
        $('chatAllHint').classList.toggle('hidden', !everywhere() || Boolean(state.turns.length));
        if (typing === els.form.classList.contains('hidden')) {
            els.form.classList.toggle('hidden', !typing);
            fitQuestion();
        }
        els.suggestions.classList.toggle('hidden', !talking || everywhere() || Boolean(state.turns.length) || !canAsk());
        els.suggestions.innerHTML = EXAMPLES.map(key => `<button type="button" class="chat-chip" data-example="${key}">${escapeHtml(t(key))}</button>`).join('');
        els.send.classList.toggle('hidden', Boolean(state.job));
        els.stop.classList.toggle('hidden', !state.job);
        els.stop.disabled = stopping;
        els.send.disabled = !canAsk() || !els.question.value.trim();
        renderNotes();
    }

    const dateText = seconds => new Intl.DateTimeFormat(i18n.currentLang, { dateStyle: 'medium', timeStyle: 'short' }).format(seconds * 1000);

    function renderTalks() {
        els.talks.classList.toggle('hidden', !state.talks.length);
        els.talkPick.replaceChildren(...(state.talk ? [] : [new Option(t('chat_clear'), '')]), ...state.talks.map(talk => new Option(talk.title, talk.id)));
        els.talkPick.value = state.talk || '';
        els.clear.classList.toggle('hidden', !state.talk);
        els.talkRemove.classList.toggle('hidden', !state.talk || Boolean(state.job));
    }

    async function renderLibrary() {
        let items;
        try { ({ items } = await api('/api/library')); } catch (e) { return showAlert(e); }
        $('libraryBox').classList.toggle('hidden', !items.length);
        els.list.innerHTML = items.map(item => {
            const details = [t('library_files', { count: item.files }), item.talks && t('library_talks', { count: item.talks }), item.notes && t('library_notes', { count: item.notes }), dateText(item.updated_at)];
            return `
                <li class="anki-deck-row">
                    <button type="button" class="anki-deck-open" data-library="${escapeHtml(item.id)}">
                        <span class="anki-source-name">${escapeHtml(item.title || t('library_untitled'))}</span>
                        <span class="anki-source-meta">${escapeHtml(details.filter(Boolean).join(' · '))}</span>
                    </button>
                    <button type="button" class="icon-btn danger" data-library-remove="${escapeHtml(item.id)}" aria-label="${escapeHtml(`${t('library_remove')}: ${item.title}`)}" title="${escapeHtml(t('library_remove'))}">${REMOVE_ICON}</button>
                </li>`;
        }).join('');
    }

    const canWork = () => !uploading && !reading.size && state.sources.length > 0 && state.sources.every(hasText);
    const canWrite = () => !state.noteJob && canWork();

    function renderNotes() {
        $('noteCreate').classList.toggle('hidden', Boolean(state.noteJob));
        $('noteCreate').disabled = !canWrite();
        i18n.set($('noteCreate'), state.notes.length ? 'note_create_again' : 'note_create');
        $('noteHint').classList.toggle('hidden', Boolean(state.noteJob || state.notes.length));
        $('noteProgress').classList.toggle('hidden', !state.noteJob);
        if (state.noteJob) paintNoteProgress();
        els.noteList.classList.toggle('hidden', state.notes.length < 2);
        els.noteList.innerHTML = state.notes.map(note => `<button type="button" class="chat-chip ${note.id === state.note?.id ? 'is-active' : ''}" data-note="${escapeHtml(note.id)}">${escapeHtml(note.title)}<small>${escapeHtml(dateText(note.updated_at))}</small></button>`).join('');
    }

    function paintNoteProgress() {
        const { phase, queued, parts_seen: seen = 0, parts_total: total = 0, progress = 0 } = noteProgress || {};
        const steps = { answer: 'note_progress_summary', loading: 'chat_state_loading' };
        $('noteState').textContent = queued ? t('ai_queued')
            : phase === 'notes' ? t('note_progress_parts', { seen: Math.min(seen + 1, total), total }) : t(steps[phase] || 'chat_state_waiting');
        $('noteFill').style.width = `${progress}%`;
    }

    const placeName = place => ('time' in place ? OmniSpeech.clock(place.time) : place.page ? t('chat_page', { page: place.page }) : place.file);

    function placesHtml(places) {
        return places.map(place => `<button type="button" class="note-place" data-place="${escapeHtml(JSON.stringify(place))}" title="${escapeHtml(place.file)}">${'time' in place ? '▶ ' : ''}${escapeHtml(placeName(place))}</button>`).join('');
    }

    function agreedHtml(items, title) {
        const rows = items.map(item => `<li class="${item.outdated ? 'is-outdated' : ''}">${item.who ? `<strong>${inline(item.who)}</strong>: ` : ''}${inline(item.text)}
            ${item.due ? `<span class="note-due">${escapeHtml(t('note_due', { due: item.due }))}</span>` : ''}${item.outdated ? `<span class="note-due">${escapeHtml(t('note_outdated'))}</span>` : ''}
            ${item.unsure ? `<span class="note-due">${escapeHtml(t('note_unsure'))}</span>` : ''}${placesHtml(item.places)}${item.check.length ? `<span class="chat-note is-warning">${escapeHtml(t('note_check', { numbers: item.check.join(', ') }))}</span>` : ''}</li>`).join('');
        return rows && `<div class="note-stressed note-agreed"><h3>${escapeHtml(t(title))}</h3><ul>${rows}</ul></div>`;
    }

    function renderNote() {
        const note = state.note?.body;
        els.noteBody.classList.toggle('hidden', !note);
        if (!note) return;
        const sections = note.sections.map(section => `
            <section class="note-section">
                <h3>${inline(section.title)}</h3>
                <div class="note-places">${placesHtml(section.places)}</div>
                <div class="chat-answer">${richText(section.text)}</div>
                ${section.check.length ? `<p class="chat-note is-warning">${escapeHtml(t('note_check', { numbers: section.check.join(', ') }))}</p>` : ''}
            </section>`).join('');
        const stressed = note.stressed.map(item => `<li>${inline(item.text)} ${placesHtml(item.places)}</li>`).join('');
        const agreed = [['decisions', 'note_decisions'], ['tasks', 'note_tasks'], ['questions', 'note_questions']].map(([kind, title]) => agreedHtml(note[kind] || [], title)).join('');
        const marks = (note.marks || []).map(item => `<li>${inline(item.text)} ${placesHtml(item.places)}</li>`).join('');
        const lost = (note.lost || []).map(({ places }) => `<li>${places.map(place => placesHtml([place])).join(' – ')}</li>`).join('');
        const terms = note.terms.map(item => `<div><dt>${inline(item.term)}</dt><dd>${inline(item.meaning)}</dd></div>`).join('');
        els.noteBody.innerHTML = `
            <div class="note-head"><h2>${inline(note.title)}</h2>
                <div class="chat-actions">${NOTE_FORMATS.map(format => button(`data-export="${format}"`, `note_export_${format}`, 'btn-secondary')).join('')}${button('data-note-cards', 'note_cards')}${button('data-note-remove', 'note_remove')}</div>
            </div>
            ${lost && `<div class="note-stressed"><h3>${escapeHtml(t('note_lost'))}</h3><p>${escapeHtml(t('note_lost_hint'))}</p><ul>${lost}</ul></div>`}
            ${note.summary && `<div class="note-summary"><h3>${escapeHtml(t('note_summary'))}</h3><div class="chat-answer">${richText(note.summary)}</div></div>`}
            ${agreed}
            ${stressed && `<div class="note-stressed"><h3>${escapeHtml(t('note_stressed'))}</h3><ul>${stressed}</ul></div>`}
            ${marks && `<div class="note-stressed"><h3>${escapeHtml(t('note_marks'))}</h3><ul>${marks}</ul></div>`}
            ${sections}
            ${terms && `<div class="note-terms"><h3>${escapeHtml(t('note_terms'))}</h3><dl>${terms}</dl></div>`}`;
        AnkiMath.paint(els.noteBody);
    }

    function placeOf(quote) {
        const details = [quote.page && t('chat_page', { page: quote.page }), 'time' in quote && OmniSpeech.clock(quote.time), quote.chapter].filter(Boolean);
        if (everywhere() || state.sources.length > 1 || !details.length) details.unshift(quote.file);
        return details.join(' · ');
    }

    function noteOf({ found, overview, whole, verified, read, total }) {
        if (!found) return whole ? null : { text: t('chat_note_missing', { read, total }) };
        if (overview) return whole ? null : { text: read < total ? t('chat_note_sampled', { read, total }) : t('chat_note_overview') };
        return verified ? null : { text: t('chat_note_unverified'), warning: true };
    }

    function stateText(turn) {
        const { phase, queued, parts_seen: seen = 0, parts_total: total = 0 } = turn.progress || {};
        if (queued) return t('ai_queued');
        const key = `chat_state_${phase}`;
        return t(key in translations.en ? key : 'chat_state_waiting', { seen: Math.min(seen + 1, total), total });
    }

    function pendingHtml(turn) {
        return `<div class="chat-answer" data-answer>${richText(turn.answer)}</div><p class="chat-state" data-state>${escapeHtml(stateText(turn))}</p>`;
    }

    const dayText = day => new Intl.DateTimeFormat(i18n.currentLang, { dateStyle: 'medium' }).format(new Date(`${day}T12:00`));

    function marked({ text, marks }) {
        let html = '', from = 0;
        for (const [start, end] of marks) {
            html += `${escapeHtml(text.slice(from, start))}<mark>${escapeHtml(text.slice(start, end))}</mark>`;
            from = end;
        }
        return html + escapeHtml(text.slice(from));
    }

    function placeList(turn, kind, dated = false) {
        const repeated = item => kind === 'quotes' && turn.differences?.some(other => other.file_id === item.file_id && other.quote === item.quote);
        const items = turn[kind].map((item, number) => {
            if (repeated(item)) return '';
            const place = [placeOf(item), dated && item.added && t('library_added', { date: dayText(item.added) })].filter(Boolean).join(' · ');
            return `<li><button type="button" class="chat-quote" data-kind="${kind}" data-quote="${number}" title="${escapeHtml(t('chat_open_quote'))}"><q>${item.marks ? marked(item) : escapeHtml(item.quote)}</q><span>${escapeHtml(place)}</span></button></li>`;
        }).join('');
        return items && `<ul class="chat-quotes">${items}</ul>`;
    }

    function scopeHtml(turn) {
        const names = turn.unsearched.map(item => `<li>${escapeHtml(item.file)}: ${escapeHtml(t(`library_unread_${item.reason}`))}</li>`).join('');
        return `
            ${turn.left_out.length ? `<p class="chat-note is-warning">${escapeHtml(t('library_left_out', { files: turn.left_out.map(item => item.file).join(', ') }))}</p>` : ''}
            <p class="chat-note">${escapeHtml(t('library_searched', { searched: turn.searched, used: turn.used }))}</p>
            ${names && `<details class="chat-note"><summary>${escapeHtml(t('library_unsearched', { count: turn.unsearched.length }))}</summary><ul>${names}</ul></details>`}`;
    }

    function everywhereHtml(turn) {
        const answer = turn.unwritten && turn.found ? t('library_unwritten') : turn.answer || t('library_missing');
        return `
            <div class="chat-answer">${richText(answer)}</div>
            ${turn.fragments.length && !turn.unwritten ? `<p class="chat-note">${escapeHtml(t('library_nearest'))}</p>` : ''}
            ${placeList(turn, 'fragments')}
            ${placeList(turn, 'quotes')}
            ${turn.differences.length ? `<div class="chat-differences"><p class="chat-note is-warning">${escapeHtml(t('library_differences'))}</p>${placeList(turn, 'differences', true)}</div>` : ''}
            ${turn.check.length ? `<p class="chat-note is-warning">${escapeHtml(t('note_check', { numbers: turn.check.join(', ') }))}</p>` : ''}
            ${scopeHtml(turn)}
            ${betterSearch(turn)}
            <div class="chat-actions">${button('data-copy', 'chat_copy')}</div>`;
    }

    function betterSearch(turn) {
        return canSearchBetter && !turn.whole && !turn.overview && turn === state.turns.at(-1) ? `<p class="chat-note">${escapeHtml(t('chat_better_search'))} <a href="/settings#search">${escapeHtml(t('chat_better_search_link'))}</a></p>` : '';
    }

    function doneHtml(turn) {
        if ('searched' in turn) return everywhereHtml(turn);
        const quotes = placeList(turn, 'quotes');
        const note = noteOf(turn);
        return `
            <div class="chat-answer">${richText(turn.answer || t('chat_missing'))}</div>
            ${quotes}
            ${note ? `<p class="chat-note ${note.warning ? 'is-warning' : ''}">${escapeHtml(note.text)}</p>` : ''}
            ${betterSearch(turn)}
            <div class="chat-actions">${button('data-copy', 'chat_copy')}</div>`;
    }

    function endedHtml(turn, last) {
        const retry = last ? `<div class="chat-actions">${button('data-retry', 'chat_retry')}</div>` : '';
        if (turn.status === 'failed') return `<p class="chat-note is-error">${escapeHtml(errorText(turn.error))}</p>${retry}`;
        if (turn.status === 'gone') return `<p class="chat-note">${escapeHtml(t('library_gone'))}</p>${retry}`;
        return `<div class="chat-answer">${richText(turn.answer)}</div><p class="chat-note">${escapeHtml(t('chat_stopped'))}</p>${retry}`;
    }

    function turnHtml(turn, index) {
        const views = { pending: pendingHtml, done: doneHtml };
        const body = (views[turn.status] || endedHtml)(turn, index === state.turns.length - 1);
        return `<article class="chat-turn" data-turn="${index}" aria-busy="${turn.status === 'pending'}"><p class="chat-question">${escapeHtml(turn.question)}</p>${body}</article>`;
    }

    const turnElement = turn => els.thread.querySelector(`[data-turn="${state.turns.indexOf(turn)}"]`);

    function renderThread() {
        els.thread.innerHTML = state.turns.map(turnHtml).join('');
        AnkiMath.paint(els.thread);
        renderControls();
    }

    function followBottom(change) {
        const page = document.documentElement;
        const follow = page.scrollHeight - innerHeight - scrollY < NEAR_BOTTOM;
        change();
        if (follow) scrollTo({ top: page.scrollHeight });
    }

    function renderPending(turn) {
        const box = turnElement(turn);
        followBottom(() => {
            box.querySelector('[data-answer]').innerHTML = richText(turn.answer);
            box.querySelector('[data-state]').textContent = stateText(turn);
        });
    }

    function fitQuestion() {
        els.question.style.height = 'auto';
        if (els.question.scrollHeight) els.question.style.height = `${els.question.scrollHeight}px`;
    }

    function setDraft(text) {
        state.draft = text;
        els.question.value = text;
        fitQuestion();
    }

    function useLibrary(data) {
        Object.assign(state, { library: data.id, title: data.title, sources: data.files, talks: data.talks, notes: data.notes });
        [study, gathering].forEach(part => part.use(data));
    }

    async function addSource(source, place) {
        const stayed = () => state.library === place.library;
        let data;
        if (place.library) {
            const files = stayed() ? state.sources : (await api(libraryUrl(place.library))).files;
            data = await api(libraryUrl(place.library), { method: 'PUT', json: { file_ids: [...files.map(other => other.file_id), source.file_id] } });
        } else {
            data = await api('/api/library', { json: { title: source.filename.replace(/\.[^.]+$/, ''), file_ids: [source.file_id] } });
            if (stayed()) Object.assign(state, blank(), { draft: state.draft });
        }
        if (stayed()) {
            useLibrary(data);
            save();
        }
        place.library = data.id;
        renderSources();
    }

    async function whileUploading(work) {
        uploading = true;
        hideAlert();
        els.drop.classList.add('uploading');
        renderControls();
        try {
            await work();
        } finally {
            uploading = false;
            els.drop.classList.remove('uploading');
            renderSources();
        }
    }

    async function addFiles(fileList, place = { library: state.library }) {
        const files = Array.from(fileList);
        const extension = file => (/\.([^.]+)$/.exec(file.name)?.[1] || '').toLowerCase();
        const accepted = files.filter(file => formats.includes(extension(file)));
        const rejected = files.find(file => !accepted.includes(file));
        const failures = rejected ? [{ code: 'err_anki_format', details: { name: rejected.name, format: extension(rejected).toUpperCase() || '?' } }] : [];
        const lost = [];
        await whileUploading(async () => {
            for (const [index, file] of accepted.entries()) {
                els.uploadFill.style.width = `${Math.round((index + 0.5) / accepted.length * 100)}%`;
                const body = new FormData();
                body.append('file', file);
                try { await addSource(await api('/api/anki/sources', { method: 'POST', body }), place); } catch (e) {
                    if (OmniApi.lost(e)) lost.push(file);
                    else failures.push(e);
                }
            }
        });
        if (lost.length) Toast.retry(t('err_upload_failed'), () => addFiles(lost, place));
        els.input.value = '';
        if (failures.length) showAlert(failures[0]);
        else if (canAsk() && matchMedia('(hover: hover)').matches) els.question.focus();
    }

    async function follow(jobId, onProgress, wanted = () => true) {
        let misses = 0;
        for (;;) {
            let data;
            if (!wanted()) throw new ApiError('left');
            try {
                data = await api(`/api/anki/jobs/${encodeURIComponent(jobId)}`);
            } catch (e) {
                if (e.code !== 'err_connection' || ++misses > MAX_MISSES) throw e;
                await new Promise(resolve => setTimeout(resolve, MISS_MS));
                continue;
            }
            misses = 0;
            if (data.status === 'completed') return data.result;
            if (data.status !== 'processing') throw new ApiError(data.status === 'cancelled' ? 'err_cancelled' : data.error?.code, data.error?.details);
            onProgress(data);
            await new Promise(resolve => setTimeout(resolve, POLL_MS));
        }
    }

    async function read(fileId) {
        const source = state.sources.find(other => other.file_id === fileId);
        const spoken = source.kind === 'speech';
        hideAlert();
        reading.set(fileId, 0);
        renderSources();
        const report = text => {
            const meta = els.sources.querySelector(`[data-meta="${CSS.escape(fileId)}"]`);
            if (meta) meta.textContent = text;
        };
        let failure = null;
        try {
            const ready = !spoken || await OmniSpeech.ready(progress => report(`${t('speech_model_loading')} ${progress}%`));
            if (ready) {
                const json = spoken ? { file_ids: state.sources.map(other => other.file_id) } : { options: { ocr_engine: 'rapid' } };
                const job = await api(`${sourceUrl(fileId)}/${spoken ? 'speech' : 'ocr'}`, { json });
                const result = await follow(job.job_id, data => {
                    reading.set(fileId, Math.round(data.progress));
                    report(data.phase === 'loading' ? t('chat_state_loading') : readingText(source));
                });
                if (result.source) state.sources = state.sources.map(other => (other.file_id === fileId ? result.source : other));
            }
        } catch (e) {
            failure = e;
        }
        reading.delete(fileId);
        renderSources();
        if (failure && state.sources.some(other => other.file_id === fileId)) showAlert(failure);
    }

    function endTurn(turn, changes) {
        delete turn.progress;
        Object.assign(turn, changes);
        state.job = null;
        stopping = false;
        followBottom(renderThread);
        save();
    }

    function failTurn(turn, { code, details }) {
        endTurn(turn, { status: code === 'err_cancelled' ? 'stopped' : 'failed', error: { code, details } });
    }

    async function track(turn) {
        const wanted = () => state.turns.includes(turn);
        state.job = turn.job;
        renderControls();
        try {
            const result = await follow(turn.job, data => {
                if (!wanted()) return;
                turn.progress = { phase: data.phase, queued: data.queued, parts_seen: data.parts_seen, parts_total: data.parts_total };
                turn.answer = data.answer || '';
                renderPending(turn);
            }, wanted);
            if (wanted()) endTurn(turn, { ...result, status: 'done' });
        } catch (e) {
            if (wanted()) failTurn(turn, e);
        }
    }

    async function ask(question, replace = null) {
        if (!canAsk() || !question) return;
        hideAlert();
        const here = visit;
        const turn = { question, answer: '', status: 'pending' };
        state.turns = [...state.turns.filter(other => !replace || other.id !== replace), turn];
        state.job = 'starting';
        renderThread();
        turnElement(turn).scrollIntoView({ behavior: 'smooth', block: 'start' });
        let started;
        try {
            started = await api('/api/chat/ask', { json: { library_id: state.library, talk_id: state.talk, question, replace } });
        } catch (e) {
            if (here === visit) failTurn(turn, e);
            return;
        }
        if (here !== visit) return;
        Object.assign(turn, { id: started.turn_id, job: started.job_id });
        if (stopping) cancelJob(started.job_id);
        if (!state.talk) state.talks = [{ id: started.talk_id, title: question, updated_at: Date.now() / 1000 }, ...state.talks];
        state.talk = started.talk_id;
        save();
        await track(turn);
    }

    function submit() {
        const question = els.question.value.trim();
        if (!canAsk() || !question) return;
        setDraft('');
        ask(question);
    }

    function startTalk() {
        visit++;
        Object.assign(state, { talk: null, turns: [], job: null });
        stopping = false;
        renderThread();
        save();
    }

    async function openTalk(id) {
        startTalk();
        const here = visit;
        let talk;
        try { talk = await api(talkUrl(id)); } catch (e) { return showAlert(e); }
        if (here !== visit) return;
        Object.assign(state, { talk: talk.id, turns: talk.turns });
        renderThread();
        save();
        const pending = state.turns.find(turn => turn.status === 'pending');
        if (pending) track(pending);
    }

    async function removeTalk() {
        if (!state.talk || !await OmniDialog.confirm(t('chat_talk_remove_confirm'), { action: 'jobs_remove', danger: true })) return;
        const id = state.talk;
        try { await api(talkUrl(id), { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        state.talks = state.talks.filter(talk => talk.id !== id);
        startTalk();
    }

    async function openNote(id) {
        const here = state.library;
        let note;
        try { note = await api(noteUrl(id)); } catch (e) { return showAlert(e); }
        if (here !== state.library) return;
        state.note = note;
        renderNote();
        renderNotes();
        save();
    }

    async function trackNote() {
        const here = state.library;
        const wanted = () => state.library === here;
        renderControls();
        try {
            const { note_id: id } = await follow(state.noteJob, data => {
                if (!wanted()) return;
                noteProgress = data;
                paintNoteProgress();
            }, wanted);
            if (!wanted()) return;
            state.noteJob = null;
            state.notes = (await api(libraryUrl())).notes;
            renderControls();
            await openNote(id);
        } catch (e) {
            if (!wanted()) return;
            state.noteJob = null;
            renderControls();
            if (e.code !== 'err_cancelled' && e.code !== 'err_file_missing') showAlert(e);
        }
        save();
    }

    async function writeNote() {
        if (!canWrite()) return;
        hideAlert();
        noteProgress = null;
        const here = state.library;
        try {
            const job = await api(`${libraryUrl()}/notes`, { json: { ui_language: i18n.currentLang } });
            if (here !== state.library) return;
            state.noteJob = job.job_id;
        } catch (e) {
            return showAlert(e);
        }
        save();
        await trackNote();
    }

    async function exportNote(format) {
        try {
            const { download_url: url } = await api(`${noteUrl(state.note.id)}/export`, { json: { format, ui_language: i18n.currentLang } });
            Object.assign(document.createElement('a'), { href: url, download: '' }).click();
            OmniJobs.refresh();
        } catch (e) {
            showAlert(e);
        }
    }

    async function noteCards() {
        try {
            const source = await api(`${noteUrl(state.note.id)}/source`, { json: { ui_language: i18n.currentLang } });
            location.href = `/anki?file=${encodeURIComponent(source.file_id)}`;
        } catch (e) {
            showAlert(e);
        }
    }

    async function removeNote() {
        if (!await OmniDialog.confirm(t('note_remove_confirm'), { action: 'jobs_remove', danger: true })) return;
        const { id } = state.note;
        try { await api(noteUrl(id), { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        state.notes = state.notes.filter(note => note.id !== id);
        state.note = null;
        renderNote();
        renderControls();
        if (state.notes.length) openNote(state.notes[0].id);
    }

    function selectTab(tab) {
        state.tab = tab;
        renderControls();
        [study, gathering].forEach(part => part.show(tab));
        save();
        if (tab === 'note' && !state.note && state.notes.length) openNote(state.notes[0].id);
    }

    function goHome() {
        visit++;
        Object.assign(state, blank());
        [study, gathering].forEach(part => part.leave());
        setDraft('');
        hideAlert();
        renderSources();
        renderThread();
        renderNote();
        save();
        renderLibrary();
    }

    async function openLibrary(id, { talk, note, tab = 'talk', draft = '', noteJob = null } = {}) {
        const here = ++visit;
        hideAlert();
        let data;
        try {
            data = await api(libraryUrl(id));
        } catch (e) {
            goHome();
            if (e.code !== 'err_library_missing') showAlert(e);
            return;
        }
        if (here !== visit) return;
        tab = id === ALL && !ALL_TABS.includes(tab) ? 'talk' : tab;
        Object.assign(state, blank(), { tab, noteJob });
        useLibrary(data);
        [study, gathering].forEach(part => part.show(tab));
        setDraft(draft);
        renderSources();
        renderThread();
        renderNote();
        save();
        if (noteJob) trackNote();
        if (note || (tab === 'note' && state.notes.length)) openNote(note || state.notes[0].id);
        const latest = talk === undefined ? state.talks[0]?.id : talk;
        if (latest) await openTalk(latest);
    }

    async function removeLibrary(id) {
        if (!await OmniDialog.confirm(t('library_remove_confirm'), { action: 'jobs_remove', danger: true })) return;
        try { await api(libraryUrl(id), { method: 'DELETE' }); } catch (e) { return showAlert(e); }
        renderLibrary();
    }

    async function rename() {
        const title = els.title.value.trim();
        if (!title || title === state.title) return renderControls();
        state.title = title;
        try { await api(libraryUrl(), { method: 'PUT', json: { title } }); } catch (e) { showAlert(e); }
    }

    async function removeSource(id) {
        hideAlert();
        const ids = state.sources.map(source => source.file_id).filter(other => other !== id);
        try { useLibrary(await api(libraryUrl(), { method: 'PUT', json: { file_ids: ids } })); } catch (e) { return showAlert(e); }
        renderSources();
    }

    async function copyText(text) {
        try {
            await navigator.clipboard.writeText(text);
        } catch (e) {
            const area = Object.assign(document.createElement('textarea'), { value: text });
            area.style.cssText = 'position:fixed;opacity:0';
            document.body.appendChild(area);
            area.select();
            document.execCommand('copy');
            area.remove();
        }
        Toast.success(t('chat_copied'));
    }

    function copyTurn(turn) {
        const places = [...turn.quotes, ...(turn.fragments || []), ...(turn.differences || []).filter(item => !turn.quotes.some(quote => quote.quote === item.quote))];
        const quotes = places.map(quote => `"${quote.text || quote.quote}" (${[quote.file, quote.page && t('chat_page', { page: quote.page }), 'time' in quote && OmniSpeech.clock(quote.time)].filter(Boolean).join(', ')})`);
        const answer = turn.unwritten && turn.found ? t('library_unwritten') : turn.answer || t('searched' in turn ? 'library_missing' : 'chat_missing');
        return copyText([answer.replace(/\*\*/g, ''), ...quotes].join('\n\n'));
    }

    els.input.addEventListener('change', () => { if (els.input.files.length) addFiles(els.input.files); });
    const takeFiles = files => {
        if (everywhere()) goHome();
        addFiles(files);
    };
    $('chatAdd').addEventListener('click', () => { if (canAdd()) els.input.click(); });
    $('chatAlertClose').addEventListener('click', hideAlert);
    els.sources.addEventListener('click', e => {
        const remove = e.target.closest('[data-remove]');
        const unread = e.target.closest('[data-read]');
        if (unread) return read(unread.dataset.read);
        if (remove && !state.job && !state.noteJob && !study.busy() && !gathering.busy()) removeSource(remove.dataset.remove);
    });
    els.clear.addEventListener('click', startTalk);
    els.talkPick.addEventListener('change', () => (els.talkPick.value ? openTalk(els.talkPick.value) : startTalk()));
    els.talkRemove.addEventListener('click', removeTalk);
    $('libraryBack').addEventListener('click', goHome);
    $('libraryAll').addEventListener('click', () => openLibrary(ALL));
    els.title.addEventListener('change', rename);
    els.title.addEventListener('keydown', e => { if (e.key === 'Enter') els.title.blur(); });
    els.list.addEventListener('click', e => {
        const opened = e.target.closest('[data-library]');
        const removed = e.target.closest('[data-library-remove]');
        if (opened) openLibrary(opened.dataset.library);
        if (removed) removeLibrary(removed.dataset.libraryRemove);
    });
    els.tabs.addEventListener('click', e => {
        const tab = e.target.closest('[data-tab]');
        if (tab) selectTab(tab.dataset.tab);
    });
    $('noteCreate').addEventListener('click', writeNote);
    $('noteStop').addEventListener('click', () => cancelJob(state.noteJob));
    els.noteList.addEventListener('click', e => {
        const note = e.target.closest('[data-note]');
        if (note) openNote(note.dataset.note);
    });
    els.noteBody.addEventListener('click', e => {
        const place = e.target.closest('[data-place]');
        const format = e.target.closest('[data-export]');
        if (place) AnkiPages.showSource(JSON.parse(place.dataset.place), '');
        else if (format) exportNote(format.dataset.export);
        else if (e.target.closest('[data-note-cards]')) noteCards();
        else if (e.target.closest('[data-note-remove]')) removeNote();
    });
    els.suggestions.addEventListener('click', e => {
        const chip = e.target.closest('[data-example]');
        if (chip) ask(t(chip.dataset.example));
    });
    els.thread.addEventListener('click', e => {
        const turn = state.turns[Number(e.target.closest('[data-turn]')?.dataset.turn)];
        const place = e.target.closest('[data-quote]')?.dataset;
        const quote = place && turn?.[place.kind]?.[Number(place.quote)];
        if (quote) AnkiPages.showSource(quote, quote.quote);
        else if (e.target.closest('[data-copy]')) copyTurn(turn);
        else if (e.target.closest('[data-retry]') && canAsk()) {
            if (!turn.id) state.turns = state.turns.filter(other => other !== turn);
            ask(turn.question, turn.id);
        }
    });
    els.form.addEventListener('submit', e => { e.preventDefault(); submit(); });
    els.stop.addEventListener('click', () => {
        stopping = true;
        els.stop.disabled = true;
        if (state.job !== 'starting') cancelJob(state.job);
    });
    els.question.addEventListener('input', () => {
        state.draft = els.question.value;
        fitQuestion();
        els.send.disabled = !canAsk() || !state.draft.trim();
        saveSoon();
    });
    els.question.addEventListener('keydown', e => {
        if (e.key !== 'Enter' || e.shiftKey || e.isComposing || matchMedia('(pointer: coarse)').matches) return;
        e.preventDefault();
        submit();
    });

    let dragDepth = 0;
    const hasFiles = e => Array.from(e.dataTransfer?.types || []).includes('Files');
    const canAdd = () => !state.job && !uploading;
    document.addEventListener('dragenter', e => { if (hasFiles(e)) { dragDepth++; document.body.classList.add('drag-over'); } });
    document.addEventListener('dragleave', e => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; document.body.classList.remove('drag-over'); } });
    document.addEventListener('dragover', e => { if (hasFiles(e)) e.preventDefault(); });
    document.addEventListener('drop', e => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth = 0;
        document.body.classList.remove('drag-over');
        if (e.dataTransfer.files.length && canAdd()) takeFiles(e.dataTransfer.files);
    });
    document.addEventListener('paste', e => {
        const files = Array.from(e.clipboardData?.files || []);
        if (!files.length || !canAdd()) return;
        e.preventDefault();
        takeFiles(files);
    });
    document.addEventListener('languagechange', () => {
        renderSources();
        renderThread();
        renderNote();
        [study, gathering].forEach(part => part.languageChanged());
        if (!state.library) renderLibrary();
        if (alertShown) els.alertText.textContent = alertShown.map(errorText).join(' ');
    });
    const keepAlive = () => state.sources.forEach(source => api(sourceUrl(source.file_id)).catch(() => {}));
    setInterval(keepAlive, KEEPALIVE_MS);
    document.addEventListener('visibilitychange', () => (document.visibilityState === 'visible' ? keepAlive() : save()));

    async function openHandoff(handoffs, tab) {
        goHome();
        let failure = null;
        const place = { library: null };
        await whileUploading(async () => {
            for (const json of handoffs) {
                try { await addSource(await api('/api/anki/sources', { json }), place); } catch (e) { failure = e; }
            }
        });
        if (state.library && tab !== state.tab) selectTab(tab);
        if (failure) showAlert(failure);
    }

    async function start() {
        let saved = {};
        try { saved = JSON.parse(sessionStorage.getItem(SESSION_KEY)) || {}; } catch (e) {}
        const query = new URLSearchParams(location.search);
        const handoffs = query.get('job') ? [{ job_id: query.get('job') }] : (query.get('file') || '').split(',').filter(Boolean).map(id => ({ file_id: id }));
        const library = query.get('library');
        const question = (query.get('ask') || '').trim();
        const opened = { tab: TABS.includes(query.get('tab')) ? query.get('tab') : 'talk', note: query.get('note') || undefined, talk: query.get('talk') || undefined };
        if (location.search) history.replaceState(null, '', location.pathname);
        gathering.prefer(query.get('gather'));
        if (handoffs.length) return openHandoff(handoffs, opened.tab);
        if (question) {
            const wanted = sessionStorage.getItem(ASK_KEY) === question;
            sessionStorage.removeItem(ASK_KEY);
            await openLibrary(ALL, { talk: null, draft: question });
            if (wanted) submit();
            return;
        }
        if (library) {
            await openLibrary(library, opened);
            const problems = [
                query.get('problem') in translations.en && { code: query.get('problem'), details: { model: query.get('model') || '' } },
                query.get('skipped') && { code: 'err_lecture_skipped', details: { files: query.get('skipped') } }
            ].filter(Boolean);
            if (problems.length) showAlert(...problems);
            if (query.get('source')) AnkiPages.showSource({ file_id: query.get('source'), unit: Number(query.get('unit')) }, query.get('quote') || '');
            return;
        }
        if (opened.tab === 'gather' && !['sheet', 'gaps', 'refs'].includes(query.get('gather'))) return openLibrary(ALL, { tab: 'gather' });
        if (saved.library && !query.get('gather')) return openLibrary(saved.library, saved);
        goHome();
    }

    const tools = {
        api, follow, cancelJob, showAlert, hideAlert, copyText, placesHtml, placeOf, inline, button, dateText, libraryUrl,
        ready: canWork, sources: () => state.sources, everywhere
    };
    const study = LibraryStudy(tools);
    const gathering = LibraryGathering(tools);

    OmniSpeech.search.status().then(({ ready }) => {
        canSearchBetter = !ready;
        if (canSearchBetter && !state.job) renderThread();
    }).catch(() => null);
    start();
});
