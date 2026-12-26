const OmniSteps = (() => {
    let loading = null;
    let uid = 0;
    let glossaries = [];
    const NAMED = ['language', 'target', 'pause', 'form', 'look', 'voice', 'speed', 'level', 'type', 'output', 'kind', 'way', 'order'];

    const load = (fresh = false) => {
        if (!loading || fresh) {
            loading = OmniApi.request('/api/steps').then(data => {
                glossaries = data.glossaries || [];
                return { ...data, byId: Object.fromEntries(data.steps.map(step => [step.id, step])) };
            });
            loading.catch(() => { loading = null; });
        }
        return loading;
    };

    const known = key => key in translations.en;
    const optionKey = (step, name) => (known(`opt_${step}_${name}`) ? `opt_${step}_${name}` : `opt_${name}`);
    const time = seconds => new Date(seconds * 1000).toLocaleTimeString(i18n.currentLang, { hour: '2-digit', minute: '2-digit' });

    function valueText(name, rule, value) {
        if (rule.kind === 'glossary') return glossaries.find(item => item.id === value)?.title || t('glossary_none');
        const key = `val_${name}_${value}`;
        if (known(key)) return t(key);
        if (rule.kind === 'language') {
            const text = new Intl.DisplayNames([i18n.currentLang], { type: 'language' }).of(value);
            return text.charAt(0).toUpperCase() + text.slice(1);
        }
        if (NAMED.includes(name)) return value;
        return name === 'count' ? value : { docx: 'Word (DOCX)', md: 'Markdown (MD)', srt: 'SRT' }[value] || value.toUpperCase();
    }

    function defaults(step) {
        return Object.fromEntries(Object.entries(step.options).map(([name, rule]) => [name, rule.default]));
    }

    function select(name, rule, value) {
        const field = document.createElement('select');
        field.className = 'settings-select';
        const label = () => {
            const chosen = field.value || value;
            const values = rule.kind === 'glossary' ? ['', ...glossaries.map(item => item.id)] : rule.values;
            field.replaceChildren(...values.map(item => new Option(valueText(name, rule, item), item)));
            field.value = values.includes(chosen) ? chosen : values[0];
        };
        label();
        field.relabel = label;
        return field;
    }

    function control(step, name, rule, value) {
        if (rule.type === 'choice' || rule.kind === 'glossary') return select(name, rule, value);
        const field = document.createElement('input');
        if (rule.type === 'switch') {
            field.type = 'checkbox';
            field.className = 'settings-check';
            field.checked = value;
        } else {
            field.type = 'text';
            field.className = 'text-input';
            field.maxLength = 300;
            field.value = value;
            field.dataset.i18n = `${optionKey(step, name)}_hint`;
            field.placeholder = t(field.dataset.i18n);
        }
        return field;
    }

    function form(step, given, onChange = () => null, skipped = []) {
        const values = { ...defaults(step), ...given };
        const box = document.createElement('div');
        box.className = 'step-form';
        const rows = step.order.filter(name => !skipped.includes(name)).map(name => {
            const rule = step.options[name];
            const row = document.createElement('div');
            row.className = 'settings-row';
            row.dataset.option = name;
            const label = document.createElement('label');
            const field = control(step.id, name, rule, values[name]);
            field.id = `step-option-${++uid}`;
            label.htmlFor = field.id;
            const title = document.createElement('strong');
            i18n.set(title, optionKey(step.id, name));
            label.append(title);
            const manage = rule.kind === 'glossary' && document.createElement('a');
            if (manage) {
                manage.href = '/glossaries';
                manage.className = 'step-manage';
                i18n.set(manage, 'glossary_manage');
            }
            const names = manage && document.createElement('div');
            if (manage) names.append(label, manage);
            row.append(names || label, field);
            field.addEventListener(field.type === 'text' ? 'input' : 'change', () => {
                values[name] = rule.type === 'switch' ? field.checked : field.value;
                refresh();
                onChange({ ...values });
            });
            return { row, rule, field };
        });

        function refresh() {
            rows.forEach(({ row, rule }) => {
                row.classList.toggle('hidden', !Object.entries(rule.when || {}).every(([name, wanted]) => values[name] === wanted));
            });
        }

        refresh();
        box.append(...rows.map(({ row }) => row));
        document.addEventListener('languagechange', () => rows.forEach(({ field }) => field.relabel?.()));
        return { box, values: () => ({ ...values }) };
    }

    const PICTURES = ['jpg', 'jpeg', 'png', 'webp', 'tif', 'tiff', 'bmp', 'heic', 'heif'];
    const FORMS = { docx: ['same', 'below', 'beside'], pdf: ['same', 'pages'] };

    function translation(step, given, extension) {
        const word = ['docx', 'doc'].includes(extension);
        const outputs = extension === 'pdf' ? ['pdf', 'docx'] : PICTURES.includes(extension) ? ['docx', 'pdf', 'picture'] : null;
        const box = document.createElement('div');
        let made = null;

        function build(values) {
            const output = outputs ? (outputs.includes(values.output) ? values.output : outputs[0]) : word ? 'docx' : null;
            const forms = FORMS[output];
            const options = { ...step.options };
            if (outputs) options.output = { ...options.output, values: outputs, default: outputs[0] };
            if (forms) options.form = { ...options.form, values: forms };
            const skipped = [...(outputs ? [] : ['output']), ...(forms ? [] : ['form']), ...(word ? [] : ['changes', 'comments'])];
            const wanted = { ...values, output: outputs ? output : 'auto', form: forms?.includes(values.form) ? values.form : 'same' };
            made = form({ ...step, options }, wanted, found => { if (outputs && found.output !== output) rebuild(found); }, skipped);
            const more = document.createElement('details');
            more.className = 'more-formats';
            const title = document.createElement('summary');
            i18n.set(title, 'translate_more');
            const rest = [...made.box.children].filter(row => !['target', 'language', 'output', 'form', 'glossary'].includes(row.dataset.option));
            more.append(title, ...rest);
            made.box.append(more);
            box.replaceChildren(made.box);
        }

        function rebuild(values) {
            const open = box.querySelector('details').open;
            build(values);
            box.querySelector('details').open = open;
            box.querySelector('[data-option=output] select').focus();
        }

        build(given);
        return { box, values: () => made.values(), read: Boolean(outputs) };
    }

    function describe(job) {
        const label = job.dst || '';
        if (label.startsWith('recipe:')) return `${t('steps_recipe')} · ${label.slice(7)}`;
        if (label.startsWith('many:')) return t('steps_count', { count: Number(label.slice(5)) });
        return known(`step_${label}`) ? t(`step_${label}`) : null;
    }

    function offerNight(button, start) {
        load().then(({ night_starts_at: at }) => {
            const later = at * 1000 > Date.now() + 60000;
            button.classList.toggle('hidden', !later);
            if (later) i18n.set(button.querySelector('span'), 'steps_tonight', { time: time(at) });
        }).catch(() => null);
        button.addEventListener('click', start);
    }

    return { offerNight, load, form, translation, defaults, describe, time, known, valueText, optionKey };
})();
