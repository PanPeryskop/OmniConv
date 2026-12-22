const OmniSteps = (() => {
    let loading = null;
    let uid = 0;
    const NAMED = ['language', 'target', 'pause', 'form', 'look', 'voice', 'speed', 'level', 'type'];

    const load = (fresh = false) => {
        if (!loading || fresh) {
            loading = OmniApi.request('/api/steps').then(data => ({ ...data, byId: Object.fromEntries(data.steps.map(step => [step.id, step])) }));
            loading.catch(() => { loading = null; });
        }
        return loading;
    };

    const known = key => key in translations.en;
    const optionKey = (step, name) => (known(`opt_${step}_${name}`) ? `opt_${step}_${name}` : `opt_${name}`);
    const time = seconds => new Date(seconds * 1000).toLocaleTimeString(i18n.currentLang, { hour: '2-digit', minute: '2-digit' });

    function valueText(name, rule, value) {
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
            field.replaceChildren(...rule.values.map(item => new Option(valueText(name, rule, item), item)));
            field.value = chosen;
        };
        label();
        field.relabel = label;
        return field;
    }

    function control(step, name, rule, value) {
        if (rule.type === 'choice') return select(name, rule, value);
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

    function form(step, given, onChange = () => null) {
        const values = { ...defaults(step), ...given };
        const box = document.createElement('div');
        box.className = 'step-form';
        const rows = step.order.map(name => {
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
            row.append(label, field);
            field.addEventListener(rule.type === 'text' ? 'input' : 'change', () => {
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

    return { offerNight, load, form, defaults, describe, time, known, valueText, optionKey };
})();
