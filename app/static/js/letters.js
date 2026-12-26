(() => {
    const $ = id => document.getElementById(id);
    const LAST_KEY = 'omniconv_letters_job';
    const WAYS = ['hand', 'mailbox', 'notice', 'electronic', 'electronic_waiting'];
    const PLACES = ['pl', 'eu', 'far'];
    const DAY_LABELS = { notice: 'letters_day_notice', electronic_waiting: 'letters_day_waiting' };
    const FROM = { receipt: 'letters_from_receipt', letter: 'letters_from_letter', day: 'letters_from_day' };
    const SHORT = ['sender', 'case', 'written', 'amount', 'account'];
    const formats = $('toolsArea').dataset.formats.split(',');
    const state = { job: null, view: null, asking: false, counted: null };

    $('stepsOptions').append($('lettersOptions').content.cloneNode(true));
    i18n.apply();

    const address = (more = '') => `/api/letters/${encodeURIComponent(state.job)}${more}`;
    const quiet = action => (...args) => action(...args).catch(error => Toast.error(error.message));

    function remember(value) {
        try { value === null ? sessionStorage.removeItem(LAST_KEY) : sessionStorage.setItem(LAST_KEY, value); } catch (error) {}
    }

    function make(tag, className = '', text = '') {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function button(text, look, action) {
        const node = make('button', `btn btn-${look} btn-small`, text);
        node.type = 'button';
        node.addEventListener('click', quiet(async () => {
            node.disabled = true;
            try { await action(); } finally { node.disabled = false; }
        }));
        return node;
    }

    function link(text, href, look = 'secondary') {
        const node = make('a', `btn btn-${look} btn-small`, text);
        node.href = href;
        return node;
    }

    function card(title, look, ...content) {
        const node = make('section', `invoice-card ${look}`.trim());
        node.append(make('h3', '', title), ...content.filter(Boolean));
        return node;
    }

    function dayText(value, long = true) {
        const [year, month, day] = value.split('-').map(Number);
        return new Intl.DateTimeFormat(i18n.currentLang, { ...(long && { weekday: 'long' }), day: 'numeric', month: 'long', year: 'numeric' }).format(new Date(year, month - 1, day));
    }

    function today() {
        const now = new Date();
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
    }

    const span = ({ amount, unit }) => t(`letters_${unit}`, { count: amount });
    const purposes = item => (item.purposes.length ? item.purposes : ['none']).map(name => t(`letters_for_${name}`)).join(', ');
    const small = (text, look = 'letter-small') => make('p', look, text);

    function lengthOf(item) {
        if (item.event === 'fixed') return t('letters_fixed');
        const start = item.event === 'day' ? item.start : '';
        return t(FROM[item.event] && (item.event !== 'day' || start) ? FROM[item.event] : 'letters_from_none', { term: span(item), day: start && dayText(start, false) });
    }

    function show(place, quote, name) {
        if (!place || !quote) return null;
        const node = make('button', 'invoice-show', t('letters_show'));
        node.type = 'button';
        node.setAttribute('aria-label', `${t('letters_show')}: ${name}`);
        node.addEventListener('click', () => AnkiPages.showSource({ file_id: place.file_id, page: place.page || 1 }, quote));
        return node;
    }

    function basis(source) {
        const line = make('p', 'letter-small');
        const node = make('a', 'anki-link', t('letters_basis', source));
        Object.assign(node, { href: source.url, target: '_blank', rel: 'noopener noreferrer' });
        line.append(node);
        return line;
    }

    function warningsCard({ warnings }) {
        if (!warnings.length) return null;
        const list = make('ul');
        list.append(...warnings.map(({ code, quote }) => {
            const item = make('li', '', t(`letters_seen_${code}`));
            item.dataset.leaves = `${code} ${quote || ''}`;
            if (quote) item.append(make('small', '', `„${quote}”`));
            return item;
        }));
        list.dataset.leaveList = 'warnings';
        const node = card(t('letters_attention'), 'letter-warned', list, small(t('letters_attention_hint')));
        node.dataset.leaves = 'warnings';
        return node;
    }

    function headCard(view) {
        const value = name => view.fields.find(field => field.name === name).value;
        const node = make('section', 'invoice-card');
        const who = [value('sender'), value('case')].filter(Boolean).join(', ');
        node.append(...[
            make('h2', '', t(`letters_kind_${view.kind}`)), who && make('p', 'letter-who', who), make('p', '', t(`letters_todo_${view.kind}`)),
            view.remark && make('p', '', t(`letters_remark_${view.remark}`)), view.plan.complaint && basis(view.plan.complaint), !view.polish && make('p', '', t('letters_foreign'))
        ].filter(Boolean));
        return node;
    }

    function field(id, text, input) {
        const node = make('div');
        const label = make('label', 'field-label', text);
        input.id = label.htmlFor = id;
        node.append(label, input);
        return node;
    }

    function select(options, value, prefix) {
        const node = make('select', 'select-input');
        node.append(...options.map(name => new Option(t(`${prefix}_${name}`), name)));
        node.value = value || options[0];
        return node;
    }

    function askForm({ asked, kind, polish }) {
        const form = make('form', 'letter-form');
        const day = Object.assign(make('input', 'text-input'), { type: 'date', max: today(), value: asked.received || '', required: true });
        const way = select(WAYS, asked.way, 'letters_way');
        const place = kind === 'order' && polish ? select(PLACES, asked.place, 'letters_place') : null;
        const row = make('div', 'letter-row');
        row.append(...[field('letterWay', t('letters_way'), way), field('letterDay', t(DAY_LABELS[way.value] || 'letters_day'), day), place && field('letterPlace', t('letters_place'), place)].filter(Boolean));
        way.addEventListener('change', () => { day.previousSibling.textContent = t(DAY_LABELS[way.value] || 'letters_day'); });
        const send = make('button', 'btn btn-primary btn-small', t('letters_count'));
        send.type = 'submit';
        form.append(row, send);
        form.addEventListener('submit', event => {
            event.preventDefault();
            quiet(async () => {
                await change({ received: day.value, way: way.value, place: place?.value || 'pl' });
                state.asking = false;
                render();
                $('letterWhen')?.focus();
            })();
        });
        return form;
    }

    function details(item) {
        const source = item.agrees || (item.source === 'law' ? item : null);
        return [
            item.moved && small(t('letters_moved', { day: dayText(item.plain, false) })), item.free && small(t('letters_free')), item.source === 'law' && small(t('letters_by_law')),
            item.agrees && small(t('letters_agrees')), source && basis(source)
        ].filter(Boolean);
    }

    function calendar(item, index) {
        const node = link(t('letters_calendar'), `${address('/calendar.ics')}?${new URLSearchParams({ item: index, ui_language: i18n.currentLang })}`, 'primary');
        node.download = '';
        return node;
    }

    function leftText({ left }) {
        return left ? t('letters_left', { count: left }) : t('letters_today');
    }

    function headline(plan) {
        const item = plan.items[plan.first];
        const day = make('p', 'letter-day', t('letters_last', { day: dayText(item.last) }));
        const actions = make('div', 'invoice-actions');
        const next = plan.next === null ? null : plan.items[plan.next];
        if (!plan.late) actions.append(calendar(item, plan.first));
        else if (next) actions.append(calendar(next, plan.next));
        return [
            day, ...(plan.late ? lateTexts(plan) : [make('p', '', leftText(item))]), small(`${purposes(item)}: ${lengthOf(item)}.`), ...details(item), next && make('p', '', `${t('letters_next_day', { day: dayText(next.last) })} (${purposes(next)})`), actions.childNodes.length && actions
        ].filter(Boolean);
    }

    function lateTexts({ restore }) {
        if (!restore) return [make('p', '', t('letters_late')), make('p', '', t('letters_late_soft'))];
        return [make('p', '', t('letters_late')), make('p', '', restore.amount ? t('letters_restore', { term: span(restore) }) : t('letters_restore_zus')), basis(restore)];
    }

    function whenCard(view) {
        const { plan } = view;
        const node = card(t('letters_when'), '');
        const parts = [];
        const waits = plan.items.filter(item => item.state === 'waiting' && !item.purposes.includes('theirs'));
        if (plan.state === 'dated') parts.push(...headline(plan));
        if (plan.state === 'ask') {
            parts.push(...waits.map(item => make('p', 'letter-day', lengthOf(item))).slice(0, 1), make('p', '', t('letters_ask')), small(t('letters_ask_hint')));
        }
        const unknown = plan.items.find(item => item.state === 'unknown' && !item.purposes.includes('theirs'));
        if (plan.state === 'none' && !plan.undelivered && (plan.items.length || !view.unread)) parts.push(make('p', '', t(unknown ? `letters_why_${unknown.reason}` : plan.items.length ? 'letters_unsorted' : 'letters_none')));
        if (plan.state !== 'none' && unknown) parts.push(make('p', 'letter-who', t('letters_also_unknown')));
        if (plan.differs) parts.push(make('p', 'letter-who', t('letters_differs')));
        if (plan.undelivered) parts.push(make('p', '', t('letters_undelivered')));
        if (plan.early) parts.push(small(t('letters_early')));
        if (plan.delivery && plan.counts_from) parts.push(small(t('letters_delivery', { day: dayText(plan.counts_from, false) })), basis(plan.delivery));
        if (plan.delivery?.note) parts.push(small(t('letters_court_notice')));
        if (view.unread) parts.push(small(t('letters_unread')), small(`„${view.unread}”`));
        const counted = plan.received && (plan.items.some(item => item.event === 'receipt') || plan.undelivered);
        if (plan.state === 'ask' || state.asking || plan.undelivered) parts.push(askForm(view));
        else if (counted) parts.push(button(t('letters_change_day'), 'ghost', async () => { state.asking = true; render(); }));
        node.append(...parts, make('p', 'letter-small letter-advice', t('letters_note')));
        node.id = 'letterWhen';
        node.tabIndex = -1;
        return node;
    }

    function termsCard({ plan }) {
        if (plan.items.length < 2 && plan.first !== null) return null;
        if (!plan.items.length || (plan.items.length < 2 && plan.items[0].state === 'waiting')) return null;
        const list = make('ul', 'letter-terms');
        list.append(...plan.items.map((item, index) => {
            const row = make('li');
            const name = purposes(item);
            row.append(make('b', '', item.state === 'dated' ? dayText(item.last) : name), make('span', '', item.state === 'dated' ? `${name}: ${lengthOf(item)}` : lengthOf(item)));
            if (item.state === 'unknown') row.append(make('small', '', t(`letters_why_${item.reason}`)));
            if (item.quote) row.append(make('small', '', `„${item.quote}”`));
            row.append(...(index === plan.first ? [] : details(item)), ...[show(item.place, item.quote, name)].filter(Boolean));
            return row;
        }));
        return card(t('letters_other_terms'), '', list);
    }

    function nextCard(view) {
        const actions = make('div', 'invoice-actions');
        const every = OmniActions.all();
        const goes = id => OmniActions.link(every.find(action => action.id === id), { files: view.files });
        actions.append(button(t('letters_draft'), 'secondary', async () => {
            const made = await OmniApi.request(address('/reply'), { method: 'POST', body: { ui_language: i18n.currentLang } });
            location.href = made.download_url;
            OmniJobs.refresh();
        }), link(t('action_forms'), goes('forms')));
        if (view.files.length === 1) actions.append(link(t('action_translate'), goes('translate')));
        return card(t('letters_next'), '', actions, small(t('letters_next_hint')));
    }

    function written(name, value) {
        if (name === 'amount' && i18n.currentLang !== 'en') return value.replace('.', ',');
        return name === 'account' ? value.replace(/(.{4})(?=.)/g, '$1 ') : value;
    }

    function shown({ name, value, currency }) {
        if (name === 'written') return dayText(value, false);
        if (name !== 'amount') return written(name, value);
        return `${written(name, value)} ${currency || ''}`.trim();
    }

    function factsCard(view) {
        const list = make('dl', 'letter-facts');
        list.append(...view.fields.map(found => {
            const row = make('div');
            const name = t(`letters_field_${found.name}`);
            const title = make('dt', '', name);
            title.dataset.leaveList = found.name;
            if (found.unsure && found.value) {
                const mark = make('span', 'invoice-level is-look', t('letters_check'));
                mark.dataset.leaves = 'look';
                title.append(mark);
            }
            const values = found.choices.map(choice => shown({ ...choice, name: found.name })).join('; ');
            const text = found.value ? shown(found) : values ? t('letters_several', { values }) : t('letters_missing');
            row.append(...[title, make('dd', found.value || values ? '' : 'is-missing', text), show(found.place, found.quote, name)].filter(Boolean));
            return row;
        }));
        return card(t('letters_facts'), '', list, correctForm(view));
    }

    function correctForm(view) {
        const node = make('details', 'anki-setup-more letter-correct');
        const summary = make('summary');
        summary.append(make('span', '', t('letters_correct')));
        const form = make('form', 'letter-form');
        const chosen = view.fields.filter(found => SHORT.includes(found.name));
        node.open = chosen.some(found => found.choices.length);
        form.append(...chosen.map(found => {
            const input = Object.assign(make('input', 'text-input'), { type: found.name === 'written' ? 'date' : 'text', name: found.name, maxLength: 200, autocomplete: 'off', value: written(found.name, found.value) });
            input.dataset.before = input.value;
            const row = field(`letter_${found.name}`, t(`letters_field_${found.name}`), input);
            row.className = 'invoice-field';
            if (found.choices.length) {
                const choices = make('div', 'invoice-choices');
                choices.append(...found.choices.map(choice => {
                    const pick = button(shown({ ...choice, name: found.name }), 'ghost', async () => { input.value = written(found.name, choice.value); });
                    pick.title = choice.quote;
                    return pick;
                }));
                row.append(choices);
            }
            return row;
        }));
        const send = make('button', 'btn btn-primary btn-small', t('letters_save'));
        send.type = 'submit';
        form.append(send);
        form.addEventListener('submit', event => {
            event.preventDefault();
            const changed = [...form.querySelectorAll('input')].filter(input => input.value !== input.dataset.before);
            quiet(async () => {
                await change({ fields: Object.fromEntries(changed.map(input => [input.name, input.value])), confirmed: true });
                render();
            })();
        });
        node.append(summary, form);
        return node;
    }

    function render() {
        const { view } = state;
        const main = make('div', 'letter-main');
        main.dataset.leaveList = 'cards';
        const side = make('div', 'invoice-side');
        main.append(...[warningsCard(view), headCard(view), whenCard(view), nextCard(view)].filter(Boolean));
        side.append(...[factsCard(view), termsCard(view)].filter(Boolean));
        OmniMotion.redraw($('letterView'), () => $('letterView').replaceChildren(main, side));
        $('letterView').classList.remove('hidden');
        $('lettersHints').textContent = [!view.helped && t('letters_no_model'), view.scanned && t('letters_scanned')].filter(Boolean).join(' ');
        $('lettersRules').textContent = t('letters_rules', { date: dayText(view.checked_on, false) });
    }

    async function change(body) {
        state.view = await OmniApi.request(address(), { method: 'PATCH', body });
    }

    async function open(job) {
        Object.assign(state, { job, view: null, asking: false });
        $('letterView').classList.add('hidden');
        state.view = await OmniApi.request(address());
        render();
    }

    function renderCounted() {
        const found = state.counted;
        $('calcResult').replaceChildren(...(found ? [
            make('p', 'letter-day', t('letters_last', { day: dayText(found.last) })), found.moved && make('p', '', t('letters_moved', { day: dayText(found.plain, false) })), found.free && !found.moved && make('p', '', t('letters_free')),
            make('p', '', t('letters_rules', { date: dayText(found.checked_on, false) }))
        ].filter(Boolean) : []));
    }

    $('letterCalcForm').addEventListener('submit', event => {
        event.preventDefault();
        quiet(async () => {
            state.counted = null;
            renderCounted();
            state.counted = await OmniApi.request('/api/letters/count', { method: 'POST', body: { start: $('calcStart').value, amount: Number($('calcAmount').value), unit: $('calcUnit').value, moves: $('calcMoves').checked } });
            renderCounted();
        })();
    });

    let last = null;
    try { last = sessionStorage.getItem(LAST_KEY); } catch (error) {}

    const runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: () => ['read'],
        onView: view => { $('letterCalc').classList.toggle('wide-area', view === 'result'); if (view === 'source') { state.view = null; remember(null); } },
        job: {
            view: 'lettersResult',
            run: (fileIds, onStart, onProgress) => OmniApi.task('/api/letters/read', { file_ids: fileIds }, { onStart, onProgress: data => onProgress({ ...data, phase: data.phase && 'letters_reading' }) }),
            show: result => {
                remember(result.job_id);
                quiet(open)(result.job_id);
            }
        }
    });

    document.addEventListener('languagechange', () => {
        renderCounted();
        if (state.view) render();
    });

    runner.refresh();
    if (last) {
        OmniApi.follow(last).then(result => {
            if (runner.view() !== 'source') return;
            runner.show('result');
            remember(last);
            return open(result.job_id);
        }).catch(() => remember(null));
    }
})();
