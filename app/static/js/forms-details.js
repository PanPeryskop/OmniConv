const OmniDetails = (() => {
    const $ = id => document.getElementById(id);
    const GROUPS = [
        ['person', ['first_name', 'second_name', 'surname', 'maiden_name', 'pesel', 'birth_date', 'birth_place', 'citizenship', 'father_name', 'mother_name']],
        ['address', ['street', 'house', 'flat', 'postcode', 'town', 'post', 'commune', 'county', 'region', 'country']],
        ['contact', ['phone', 'email']],
        ['papers', ['id_card', 'passport', 'nip', 'regon', 'krs', 'tax_office']],
        ['money', ['iban', 'bank', 'company']]
    ];
    const RELATIONS = ['self', 'spouse', 'child', 'company', 'other'];
    const state = { people: [], current: 0, onSaved: () => null };

    const nameOf = person => [person.details.first_name, person.details.surname].filter(Boolean).join(' ') || person.details.company || '';
    const title = person => [t(`forms_relation_${person.relation}`), nameOf(person)].filter(Boolean).join(': ');

    function make(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function input(key, person) {
        const box = make('label', 'field');
        const field = make('input', 'text-input');
        field.name = key;
        field.maxLength = 200;
        field.autocomplete = 'off';
        field.spellcheck = false;
        field.type = key === 'birth_date' ? 'date' : 'text';
        if (['pesel', 'nip', 'regon', 'krs'].includes(key)) field.inputMode = 'numeric';
        field.value = person.details[key] || '';
        box.append(make('span', 'field-label', t(`forms_key_${key}`)), field);
        if (person.wrong?.includes(key)) {
            field.setAttribute('aria-invalid', 'true');
            box.append(make('span', 'form-wrong', t(key === 'birth_date' ? 'forms_wrong_date' : 'forms_wrong')));
        }
        return box;
    }

    function paint() {
        const person = state.people[state.current];
        $('detailsPeople').replaceChildren(...state.people.map((other, index) => {
            const node = make('button', 'form-person', title(other));
            node.type = 'button';
            node.dataset.person = index;
            node.setAttribute('aria-pressed', index === state.current);
            return node;
        }));
        const relation = make('label', 'field');
        const choice = make('select', 'select-input');
        choice.name = 'relation';
        choice.append(...RELATIONS.map(value => new Option(t(`forms_relation_${value}`), value)));
        choice.value = person.relation;
        relation.append(make('span', 'field-label', t('forms_relation')), choice);
        $('detailsForm').replaceChildren(relation, ...GROUPS.map(([name, keys]) => {
            const group = make('fieldset', 'form-group');
            const grid = make('div', 'form-grid');
            grid.append(...keys.map(key => input(key, person)));
            group.append(make('legend', '', t(`forms_group_${name}`)), grid);
            return group;
        }));
    }

    function collect() {
        const person = state.people[state.current];
        const values = new FormData($('detailsForm'));
        person.relation = values.get('relation');
        person.details = Object.fromEntries(GROUPS.flatMap(([, keys]) => keys).map(key => [key, (values.get(key) || '').trim()]).filter(([, value]) => value));
    }

    async function load() {
        state.people = (await OmniApi.request('/api/forms/profile')).profiles;
        return state.people;
    }

    async function save(event) {
        event?.preventDefault();
        collect();
        $('detailsSave').disabled = true;
        try {
            const kept = state.people.filter(person => Object.keys(person.details).length);
            const current = state.people[state.current];
            const { profiles } = await OmniApi.request('/api/forms/profile', { method: 'PUT', body: { profiles: kept.map(({ id, relation, details }) => ({ id, relation, details })) } });
            state.current = Math.max(0, kept.indexOf(current));
            state.people = profiles;
            state.onSaved(profiles);
            if (profiles[state.current]?.wrong.length) {
                paint();
                $('detailsForm').querySelector('[aria-invalid]')?.focus();
                return Toast.info(t('forms_saved_wrong'));
            }
            $('detailsDialog').close();
            Toast.success(t('forms_saved'));
        } catch (error) {
            Toast.error(error.message);
        } finally {
            $('detailsSave').disabled = false;
        }
    }

    async function open(id) {
        try {
            await load();
        } catch (error) {
            return Toast.error(error.message);
        }
        if (!state.people.length) state.people = [{ relation: 'self', details: {} }];
        state.current = Math.max(0, state.people.findIndex(person => person.id === id));
        paint();
        $('detailsDialog').showModal();
    }

    $('detailsForm').addEventListener('submit', save);
    $('detailsClose').addEventListener('click', () => $('detailsDialog').close());
    $('detailsDialog').addEventListener('close', () => $('detailsForm').replaceChildren());
    $('detailsAdd').addEventListener('click', () => {
        collect();
        state.people.push({ relation: state.people.some(person => person.relation === 'spouse') ? 'other' : 'spouse', details: {} });
        state.current = state.people.length - 1;
        paint();
    });
    $('detailsPeople').addEventListener('click', event => {
        const node = event.target.closest('[data-person]');
        if (!node) return;
        collect();
        state.current = Number(node.dataset.person);
        paint();
    });
    $('detailsRemove').addEventListener('click', async () => {
        if (!await OmniDialog.confirm(t('forms_remove_ask', { name: title(state.people[state.current]) }), { action: 'forms_person_remove', danger: true })) return;
        state.people.splice(state.current, 1);
        if (!state.people.length) state.people = [{ relation: 'self', details: {} }];
        state.current = 0;
        paint();
    });

    return { load, open, title, onSaved: action => { state.onSaved = action; } };
})();
