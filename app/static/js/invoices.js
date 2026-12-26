(() => {
    const $ = id => document.getElementById(id);
    const LAST_KEY = 'omniconv_invoices_job';
    const AMOUNTS = ['net', 'vat', 'total'];
    const WIDE = ['seller_name', 'buyer_name', 'account'];
    const LEVELS = { bad: 'invoices_level_bad', look: 'invoices_level_look', note: 'invoices_level_note' };
    const HISTORY = { first: 'invoices_history_first', same: 'invoices_history_same', other: 'invoices_history_other', unknown: 'invoices_history_unknown', lost: 'invoices_history_lost' };
    const TROUBLES = { lost: 'invoices_trouble_lost', busy: 'invoices_trouble_busy' };
    const HISTORY_FAR = { ...HISTORY, same: 'invoices_history_same_far', other: 'invoices_history_other_far' };
    const REASONS = {
        schema: 'invoices_reason_schema', paid: 'invoices_reason_paid', correction: 'invoices_reason_correction', advance: 'invoices_reason_advance', check: 'invoices_reason_check', amount: 'invoices_reason_amount',
        no_account: 'invoices_reason_no_account', many_accounts: 'invoices_reason_many_accounts', account: 'invoices_reason_account', currency: 'invoices_reason_currency', names: 'invoices_reason_names',
        split: 'invoices_reason_split', title: 'invoices_reason_title', other_account: 'invoices_reason_other_account', history_lost: 'invoices_reason_history_lost', ksef: 'invoices_reason_ksef'
    };
    const NOTES = { ksef_soon: 'invoices_note_ksef_soon', factor: 'invoices_note_factor' };
    const local = 'local' in $('toolsArea').dataset;
    const formats = $('toolsArea').dataset.formats.split(',');
    const state = { result: null, rows: [], checkedOn: '', index: 0, view: null, private: false, known: false, turn: 0 };

    $('stepsOptions').append($('invoicesOptions').content.cloneNode(true));
    i18n.apply();

    const address = (more = '') => `/api/invoices/${encodeURIComponent(state.result.job_id)}${more}`;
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

    function card(title, ...content) {
        const node = make('section', 'invoice-card');
        node.append(make('h3', '', title), ...content.filter(Boolean));
        return node;
    }

    function level(name) {
        return make('span', `invoice-level is-${name}`, LEVELS[name] ? t(LEVELS[name]) : '');
    }

    function renderList() {
        const marked = state.rows.filter(row => row.level).length;
        const { failed, without_model: alone } = state.result;
        $('invoicesSummary').textContent = state.rows.length ? [t('invoices_count', { count: state.rows.length }), marked && t('invoices_marked', { count: marked })].filter(Boolean).join(' ') : t('invoices_none');
        $('invoicesExcel').disabled = $('invoicesZip').disabled = !state.rows.length;
        $('invoicesSaveAll')?.classList.toggle('hidden', state.rows.length < 2);
        $('invoicesModel').classList.toggle('hidden', !alone);
        $('invoicesModel').textContent = alone ? t('invoices_no_model', { count: alone }) : '';
        $('invoicesFailed').classList.toggle('hidden', !failed.length);
        $('invoicesFailed').replaceChildren(...failed.map(item => make('li', '', `${item.file}: ${t(item.code in translations.en ? item.code : 'err_invoice_failed', { name: item.file })}`)));
        $('invoicesList').classList.toggle('hidden', state.rows.length < 2);
        $('invoicesList').replaceChildren(...state.rows.map(row => {
            const item = make('li');
            const choose = make('button');
            choose.type = 'button';
            choose.dataset.index = row.index;
            choose.title = row.file;
            choose.setAttribute('aria-current', row.index === state.index);
            choose.append(
                make('span', '', row.number || t('invoices_no_number')), make('span', 'is-seller is-quiet', row.seller || row.file), make('span', 'is-due is-quiet', row.due ? t('invoices_due', { date: row.due }) : row.issued),
                make('span', 'is-sum', `${row.total} ${row.currency}`.trim()), level(row.level));
            item.append(choose);
            return item;
        }));
        $('invoicesRules').textContent = t('invoices_rules', { date: state.checkedOn });
    }

    function problemsCard(view) {
        const list = make('ul', 'invoice-problems');
        list.dataset.leaveList = 'problems';
        if (!view.problems.length) return card(t('invoices_checks'), make('p', '', t('invoices_clear')), list);
        list.append(...view.problems.map(problem => {
            const item = make('li');
            item.dataset.leaves = problem.text;
            item.append(level(problem.level), document.createTextNode(problem.text));
            return item;
        }));
        return card(t('invoices_checks'), list);
    }

    async function save(other) {
        if (other && !await OmniDialog.confirm(t('invoices_save_other'), { action: 'invoices_save' })) return;
        const { kept } = await OmniApi.request(address('/remember'), { method: 'POST', body: { indexes: [state.index], other } });
        if (kept) Toast.success(t('invoices_saved'));
        else Toast.info(t('invoices_kept', { kept: 0, skipped: 1 }));
        await reload();
    }

    function historyCard({ history }) {
        if (!local) return card(t('invoices_history'), make('p', '', t(HISTORY_FAR[history.state])), make('p', '', t('invoices_history_far')));
        const text = make('p', '', t(HISTORY[history.state], { count: history.count }));
        if (history.saved) return card(t('invoices_history'), text, make('p', '', t('invoices_saved')));
        return card(t('invoices_history'), text, history.state === 'unknown' ? null : button(t('invoices_save'), 'secondary', () => save(history.state === 'other')));
    }

    async function copy(text) {
        try {
            await navigator.clipboard.writeText(text);
        } catch (error) {
            const area = Object.assign(make('textarea'), { value: text });
            area.style.cssText = 'position:fixed;opacity:0';
            document.body.append(area);
            area.select();
            document.execCommand('copy');
            area.remove();
        }
        Toast.success(t('invoices_copied'));
    }

    function tick(text, checked, action) {
        const label = make('label', 'invoice-tick');
        const box = make('input');
        box.type = 'checkbox';
        box.checked = checked;
        box.addEventListener('change', quiet(() => action(box.checked)));
        label.append(box, make('span', '', text));
        return label;
    }

    function ksefForm(view) {
        const form = make('form', 'invoice-ksef');
        const input = make('input', 'text-input');
        input.type = 'text';
        input.maxLength = 60;
        input.id = 'invoiceKsef';
        input.autocomplete = 'off';
        const label = make('label', 'field-label', t('invoices_ksef'));
        label.htmlFor = input.id;
        const send = make('button', 'btn btn-secondary btn-small', t('invoices_ksef_save'));
        send.type = 'submit';
        form.append(make('p', '', t('invoices_no_ksef')), label, input, send);
        form.addEventListener('submit', event => {
            event.preventDefault();
            if (input.value.trim()) quiet(() => change({ ksef: input.value }))();
        });
        return view.ksef ? null : form;
    }

    function transferCard(view) {
        const { transfer } = view;
        const rows = [
            ['invoices_receiver', transfer.name], ['invoices_account', transfer.account], ['invoices_amount', `${transfer.amount} ${transfer.currency}`.trim(), transfer.amount],
            ['invoices_transfer_title', transfer.title], ['invoices_ksef', transfer.ksef]
        ].filter(([, value]) => value);
        const list = make('dl', 'invoice-copy');
        list.append(...rows.map(([key, value, plain = value]) => {
            const row = make('div');
            const name = t(key);
            const send = button(t('invoices_copy'), 'ghost', () => copy(plain));
            send.setAttribute('aria-label', `${t('invoices_copy')}: ${name}`);
            row.append(make('dt', '', name), make('dd', '', value), send);
            return row;
        }));
        let picture = null;
        if (transfer.picture) {
            picture = make('img', 'invoice-code');
            picture.src = transfer.picture;
            picture.alt = t('invoices_code');
        }
        const said = transfer.reason ? t(REASONS[transfer.reason]) : t(transfer.kind === 'epc' ? 'invoices_scan_epc' : 'invoices_scan_zbp');
        return card(
            t('invoices_transfer'), picture, make('p', '', said), ...transfer.notes.map(note => make('p', '', t(NOTES[note]))),
            ['other_account', 'history_lost'].includes(transfer.reason) || state.known ? tick(t('invoices_known'), state.known, value => reload({ known: value })) : null,
            transfer.reason === 'ksef' || state.private ? tick(t('invoices_private'), state.private, value => reload({ private: value })) : null,
            ['paid', 'correction'].includes(transfer.reason) ? null : list, transfer.companies ? ksefForm(view) : null);
    }

    function written(name, value) {
        if (AMOUNTS.includes(name) && i18n.currentLang !== 'en') return value.replace('.', ',');
        return name === 'account' ? value.replace(/^PL(\d{26})$/, '$1').replace(/^(\d{2})(?=\d{24}$)/, '$1 ').replace(/(\d{4})(?=(?:\d{4})*$)/g, '$1 ').trim() : value;
    }

    function fieldRow(field, view) {
        const row = make('div', `invoice-field${field.unsure ? ' is-unsure' : ''}${WIDE.includes(field.name) ? ' is-wide' : ''}`);
        const input = make('input', 'text-input');
        input.type = 'text';
        input.id = `invoice_${field.name}`;
        input.name = field.name;
        input.autocomplete = 'off';
        input.maxLength = 300;
        input.value = input.dataset.before = written(field.name, field.value);
        const label = make('label', '', field.label);
        label.htmlFor = input.id;
        label.dataset.leaveList = field.name;
        if (field.unsure) {
            const mark = level('look');
            mark.dataset.leaves = 'look';
            label.append(mark);
        }
        row.append(label, input);
        if (field.choices.length) {
            const choices = make('div', 'invoice-choices', t('invoices_choose'));
            choices.append(...field.choices.map(choice => {
                const pick = button(written(field.name, choice.value), 'ghost', async () => { input.value = written(field.name, choice.value); });
                pick.title = choice.quote;
                return pick;
            }));
            row.append(choices);
        }
        if (field.quote) {
            row.append(make('small', '', `„${field.quote}”`));
            const show = make('button', 'invoice-show', t('invoices_show'));
            show.type = 'button';
            show.setAttribute('aria-label', `${t('invoices_show')}: ${field.label}`);
            show.addEventListener('click', () => AnkiPages.showSource({ file_id: view.file_id, page: field.page || 1 }, field.quote));
            row.append(show);
        }
        return row;
    }

    function fieldsCard(view) {
        const form = make('form');
        const fields = make('div', 'invoice-fields');
        fields.append(...view.fields.map(field => fieldRow(field, view)));
        const actions = make('div', 'invoice-actions');
        const confirm = make('button', 'btn btn-primary btn-small', t('invoices_confirm'));
        confirm.type = 'submit';
        actions.append(confirm, pdfButton());
        form.append(make('p', '', t('invoices_fields_hint')), fields, actions, make('p', 'invoice-paper-foot', t('invoices_not_proof')));
        form.addEventListener('submit', event => {
            event.preventDefault();
            const changed = [...form.querySelectorAll('input')].filter(input => input.value !== input.dataset.before);
            quiet(() => change({ fields: Object.fromEntries(changed.map(input => [input.name, input.value])), confirmed: true }))();
        });
        return card(t('invoices_fields'), form);
    }

    const pdfButton = () => button(t('invoices_pdf'), 'secondary', () => take({ format: 'pdf', index: state.index }));

    function paperCard(view) {
        const paper = make('section', 'invoice-card invoice-paper');
        paper.innerHTML = view.html;
        paper.querySelectorAll('table').forEach(table => {
            const scroll = make('div', 'invoice-table');
            scroll.tabIndex = 0;
            table.replaceWith(scroll);
            scroll.append(table);
        });
        const actions = make('div', 'invoice-actions invoice-paper-foot');
        actions.append(pdfButton());
        paper.append(actions);
        return paper;
    }

    function renderView() {
        const { view } = state;
        const side = make('div', 'invoice-side');
        side.append(...[problemsCard(view), historyCard(view), transferCard(view)].filter(Boolean));
        const draw = () => $('invoiceView').replaceChildren(view.fields.length ? fieldsCard(view) : paperCard(view), side);
        if (state.drawn === state.index) OmniMotion.redraw($('invoiceView'), draw);
        else draw();
        state.drawn = state.index;
        $('invoiceView').classList.remove('hidden');
    }

    async function loadList() {
        const { rows, history, checked_on: checkedOn } = await OmniApi.request(address(`?${new URLSearchParams({ ui_language: i18n.currentLang })}`));
        Object.assign(state, { rows, checkedOn });
        renderList();
        showTrouble(history);
        loadStore();
    }

    async function open(index) {
        const turn = ++state.turn;
        const asked = new URLSearchParams({ ui_language: i18n.currentLang, private: state.private ? 1 : 0, known: state.known ? 1 : 0 });
        const view = await OmniApi.request(address(`/${index}?${asked}`));
        if (turn !== state.turn) return;
        Object.assign(state, { index, view });
        $('invoicesList').querySelectorAll('[data-index]').forEach(node => node.setAttribute('aria-current', Number(node.dataset.index) === index));
        renderView();
    }

    async function reload(choice = {}) {
        Object.assign(state, choice);
        await Promise.all([loadList(), open(state.index)]);
    }

    async function change(body) {
        await OmniApi.request(address(`/${state.index}`), { method: 'PATCH', body: { ...body, ui_language: i18n.currentLang } });
        await reload();
    }

    async function take(body) {
        const made = await OmniApi.request(address('/export'), { method: 'POST', body: { ...body, ui_language: i18n.currentLang } });
        location.href = made.download_url;
        OmniJobs.refresh();
    }

    function showTrouble(trouble) {
        $('invoicesTrouble').classList.toggle('hidden', !trouble);
        $('invoicesTroubleSeen')?.classList.toggle('hidden', trouble !== 'lost');
        $('invoicesTroubleText').textContent = trouble ? t(TROUBLES[trouble]) : '';
    }

    async function loadStore() {
        if (!local) return;
        const size = await OmniApi.request('/api/invoices/accounts').catch(() => null);
        $('invoicesStore').classList.toggle('hidden', !size?.invoices);
        if (!size) return;
        $('invoicesStoreText').textContent = t('invoices_store', size);
        showTrouble(size.trouble);
    }

    async function show(result) {
        Object.assign(state, { result, rows: [], view: null, index: 0, drawn: null, private: false, known: false });
        $('invoiceView').classList.add('hidden');
        await loadList();
        if (state.rows.length) await open((state.rows.find(row => row.level === 'bad') || state.rows[0]).index);
    }

    let last = null;
    try { last = sessionStorage.getItem(LAST_KEY); } catch (error) {}

    const runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: () => ['read'],
        uploadPath: () => '/api/invoices/upload',
        onView: view => { if (view === 'source') { state.result = null; remember(null); } },
        job: {
            view: 'invoicesResult',
            run: (fileIds, onStart, onProgress) => OmniApi.task('/api/invoices/read', { file_ids: fileIds }, {
                onStart,
                onProgress: data => onProgress({ ...data, phase: data.phase && 'invoices_reading' })
            }),
            show: result => {
                remember(result.job_id);
                quiet(show)(result);
            }
        }
    });

    $('invoicesList').addEventListener('click', event => {
        const chosen = event.target.closest('[data-index]');
        if (!chosen) return;
        state.private = state.known = false;
        quiet(async () => {
            await open(Number(chosen.dataset.index));
            $('invoiceView').focus({ preventScroll: true });
            $('invoiceView').scrollIntoView({ block: 'nearest' });
        })();
    });
    $('invoicesExcel').addEventListener('click', quiet(async () => {
        $('invoicesExcel').disabled = true;
        try { await take({ format: 'xlsx' }); } finally { $('invoicesExcel').disabled = false; }
    }));
    $('invoicesZip').addEventListener('click', quiet(async () => {
        const text = $('invoicesZip').querySelector('span');
        $('invoicesZip').disabled = true;
        try {
            const made = await OmniApi.task(address('/export'), { format: 'zip' }, { onProgress: data => i18n.set(text, 'invoices_packing', { progress: Math.round(data.progress) }) });
            location.href = made.download_url;
            OmniJobs.refresh();
        } finally {
            i18n.set(text, 'invoices_zip');
            $('invoicesZip').disabled = false;
        }
    }));
    $('invoicesSaveAll')?.addEventListener('click', quiet(async () => {
        const counts = await OmniApi.request(address('/remember'), { method: 'POST', body: {} });
        Toast.info(t('invoices_kept', counts));
        await reload();
    }));
    $('invoicesForget')?.addEventListener('click', quiet(async () => {
        if (!await OmniDialog.confirm(t('invoices_forget_ask'), { action: 'invoices_forget', danger: true })) return;
        await OmniApi.request('/api/invoices/accounts', { method: 'DELETE' });
        if (state.result) await reload();
        else await loadStore();
    }));
    $('invoicesTroubleSeen')?.addEventListener('click', quiet(async () => {
        await OmniApi.request('/api/invoices/accounts/seen', { method: 'POST' });
        if (state.result) await reload();
        else await loadStore();
    }));
    document.addEventListener('languagechange', () => {
        if (state.result) quiet(reload)();
        else loadStore();
    });

    runner.refresh();
    loadStore();
    if (last) {
        OmniApi.follow(last).then(result => {
            if (runner.view() !== 'source') return;
            runner.show('result');
            remember(last);
            return show(result);
        }).catch(() => remember(null));
    }
})();
