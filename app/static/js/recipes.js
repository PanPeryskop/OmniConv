(async () => {
    const $ = id => document.getElementById(id);
    const POLL_MS = 500;
    const ICONS = {
        up: '<path d="m6 15 6-6 6 6"/>',
        down: '<path d="m6 9 6 6 6-6"/>',
        remove: '<path d="M18 6 6 18M6 6l12 12"/>'
    };
    const state = { catalogue: { steps: [], byId: {}, ready: [], recipes: [] }, chosen: [], id: null, builtIn: null, open: null, planning: null };

    let opened = null;
    const runner = OmniStepsRun.create({
        trial: true,
        ready: new Promise(resolve => { opened = resolve; }),
        accepts: () => {
            const first = state.catalogue.byId[state.chosen[0]?.id];
            return first ? first.accepts : [...new Set(state.catalogue.steps.flatMap(step => step.accepts))];
        },
        steps: () => state.chosen.map(({ id, options }) => ({ id, options })),
        recipe: () => (state.builtIn ? t(`recipe_${state.builtIn}`) : $('recipeName').value.trim()),
        onView: view => $('recipeTop').classList.toggle('hidden', !['source', 'setup'].includes(view))
    });

    function button(action, index, key, disabled) {
        return `<button type="button" class="icon-btn" data-action="${action}" data-index="${index}" ${disabled ? 'disabled' : ''} title="${escapeHtml(t(key))}" aria-label="${escapeHtml(t(key))}"><svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[action]}</svg></button>`;
    }

    function summary(step, options) {
        return step.order.map(name => [name, step.options[name]])
            .filter(([name, rule]) => options[name] !== undefined && options[name] !== rule.default && Object.entries(rule.when || {}).every(([other, wanted]) => options[other] === wanted))
            .map(([name, rule]) => (rule.type === 'switch' ? `${t(OmniSteps.optionKey(step.id, name))}: ${t(options[name] ? 'recipes_yes' : 'recipes_no')}` : rule.type === 'text' && rule.kind !== 'glossary' ? options[name] : OmniSteps.valueText(name, rule, options[name])))
            .join(' · ');
    }

    function renderSteps() {
        $('recipeSteps').replaceChildren(...state.chosen.map((chosen, index) => {
            const step = state.catalogue.byId[chosen.id];
            const row = document.createElement('li');
            row.className = 'recipe-step';
            row.dataset.step = chosen.id;
            const details = document.createElement('details');
            details.open = state.open === chosen;
            details.innerHTML = `<summary><span class="recipe-number">${index + 1}</span><span class="recipe-text"><strong>${escapeHtml(t(`step_${chosen.id}`))}${step.aside ? ` <small>${escapeHtml(t('recipes_side'))}</small>` : ''}</strong><span class="recipe-about"></span></span></summary>`;
            const about = details.querySelector('.recipe-about');
            const describe = () => { about.textContent = summary(step, chosen.options) || t(`step_${chosen.id}_desc`); };
            const { box } = OmniSteps.form(step, chosen.options, options => {
                chosen.options = options;
                describe();
            });
            describe();
            details.append(box);
            details.addEventListener('toggle', () => {
                if (details.open) state.open = chosen;
                else if (state.open === chosen) state.open = null;
            });
            const tools = document.createElement('div');
            tools.className = 'recipe-tools';
            tools.innerHTML = button('up', index, 'recipes_up', index === 0) + button('down', index, 'recipes_down', index === state.chosen.length - 1) + button('remove', index, 'recipes_remove_step');
            row.append(details, tools);
            return row;
        }));
        $('recipeEmpty').classList.toggle('hidden', state.chosen.length > 0);
        $('recipeSave').classList.toggle('hidden', !state.chosen.length);
        runner.refresh();
    }

    function card(kind, id, title, steps, active) {
        return `<button type="button" class="mode-option ${active ? 'active' : ''}" aria-pressed="${active}" data-kind="${kind}" data-id="${escapeHtml(id)}"><span class="mode-title">${escapeHtml(title)}</span><span class="mode-desc">${steps.map(step => escapeHtml(t(`step_${step.id}`))).join(' → ')}</span></button>`;
    }

    function renderCards() {
        $('recipesReady').innerHTML = state.catalogue.ready.map(item => card('ready', item.id, t(`recipe_${item.id}`), item.steps, item.id === state.builtIn)).join('');
        $('recipesMine').innerHTML = state.catalogue.recipes.map(item => card('mine', item.id, item.title, item.steps, item.id === state.id)).join('');
        $('recipesMineBox').classList.toggle('hidden', !state.catalogue.recipes.length);
        $('recipeDelete').classList.toggle('hidden', !state.id);
    }

    function use(steps, { id = null, builtIn = null, title = '' } = {}) {
        Object.assign(state, { chosen: structuredClone(steps), id, builtIn, open: null });
        $('recipeName').value = title;
        renderSteps();
        renderCards();
    }

    function change(work) {
        work();
        state.builtIn = null;
        renderSteps();
        renderCards();
    }

    function fillStepList() {
        $('recipeAdd').replaceChildren(new Option(t('recipes_choose_step'), ''), ...state.catalogue.steps.map(step => new Option(t(`step_${step.id}`), step.id)));
    }

    async function plan() {
        if (state.planning) return OmniApi.cancel(state.planning);
        if ($('recipePlan').disabled) return;
        const wish = $('recipeWish').value.trim();
        const note = $('recipeWishNote');
        note.classList.remove('is-error');
        i18n.set(note, 'recipes_wish_working');
        $('recipePlan').disabled = true;
        try {
            const { job_id: id } = await OmniApi.post('/api/steps/plan', { wish, file_ids: runner.files().map(file => file.id).filter(Boolean) });
            state.planning = id;
            $('recipePlan').disabled = false;
            i18n.set($('recipePlan'), 'cancel');
            let job;
            do {
                await new Promise(resolve => setTimeout(resolve, POLL_MS));
                job = await OmniApi.request(`/api/anki/jobs/${encodeURIComponent(id)}`);
            } while (job.status === 'processing');
            if (job.status === 'cancelled') return i18n.set(note, 'err_cancelled');
            if (job.status !== 'completed') throw new AppError(OmniSteps.known(job.error?.code) ? { key: job.error.code, vars: job.error.details } : { message: job.error?.message });
            use(job.result.steps);
            if (job.result.missing) i18n.set(note, 'recipes_missing', { missing: job.result.missing });
            else i18n.set(note, 'recipes_wish_check');
            $('recipeSteps').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        } catch (error) {
            note.classList.add('is-error');
            error.show(note);
        } finally {
            state.planning = null;
            $('recipePlan').disabled = false;
            i18n.set($('recipePlan'), 'recipes_wish_button');
        }
    }

    async function save() {
        try {
            const data = await OmniApi.post('/api/recipes', { id: state.id, title: $('recipeName').value.trim(), steps: state.chosen });
            state.catalogue.recipes = data.recipes;
            Object.assign(state, { id: data.id, builtIn: null });
            renderCards();
            Toast.success(t('recipes_saved'));
        } catch (error) {
            Toast.error(error.message);
            if (error.key === 'err_recipe_title') $('recipeName').focus();
        }
    }

    async function remove() {
        const recipe = state.catalogue.recipes.find(item => item.id === state.id);
        if (!recipe || !await OmniDialog.confirm(t('recipes_delete_ask', { title: recipe.title }), { action: 'recipes_delete', danger: true })) return;
        try {
            state.catalogue.recipes = (await OmniApi.request(`/api/recipes/${encodeURIComponent(recipe.id)}`, { method: 'DELETE' })).recipes;
            use([]);
        } catch (error) {
            Toast.error(error.message);
        }
    }

    $('recipeTop').addEventListener('click', event => {
        const found = event.target.closest('[data-kind]');
        if (!found) return;
        const list = found.dataset.kind === 'ready' ? state.catalogue.ready : state.catalogue.recipes;
        const recipe = list.find(item => item.id === found.dataset.id);
        use(recipe.steps, found.dataset.kind === 'ready' ? { builtIn: recipe.id } : { id: recipe.id, title: recipe.title });
    });
    $('recipeSteps').addEventListener('click', event => {
        const pressed = event.target.closest('[data-action]');
        if (!pressed) return;
        const index = Number(pressed.dataset.index);
        const { action } = pressed.dataset;
        change(() => {
            const [step] = state.chosen.splice(index, 1);
            if (action !== 'remove') state.chosen.splice(index + (action === 'up' ? -1 : 1), 0, step);
        });
    });
    $('recipeAdd').addEventListener('change', event => {
        const step = state.catalogue.byId[event.target.value];
        if (!step) return;
        change(() => state.chosen.push({ id: step.id, options: OmniSteps.defaults(step) }));
        event.target.value = '';
    });
    $('recipeNew').addEventListener('click', () => use([]));
    $('recipePlan').addEventListener('click', plan);
    $('recipeWish').addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.shiftKey) return;
        event.preventDefault();
        plan();
    });
    $('recipeSaveButton').addEventListener('click', save);
    $('recipeDelete').addEventListener('click', remove);
    document.addEventListener('languagechange', () => {
        fillStepList();
        renderSteps();
        renderCards();
    });

    try {
        state.catalogue = await OmniSteps.load();
    } catch (error) {
        opened(false);
        return Toast.error(error.message);
    }
    fillStepList();
    const query = new URLSearchParams(location.search);
    const [wanted, wish] = [query.get('recipe'), query.get('wish')];
    const first = state.catalogue.recipes.find(item => item.id === wanted);
    use(first ? first.steps : [], first ? { id: first.id, title: first.title } : {});
    opened();
    if (!wish) return;
    query.delete('wish');
    history.replaceState(null, '', `${location.pathname}${query.size ? `?${query}` : ''}`);
    $('recipeWish').value = wish.slice(0, $('recipeWish').maxLength);
    await runner.handed;
    plan();
})();
