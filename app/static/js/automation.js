const OmniAutomation = (() => {
    const $ = id => document.getElementById(id);
    let data = null;

    const nameOf = action => {
        const [kind, name] = action.split(':');
        return t(kind === 'ready' ? `recipe_${name}` : `step_${name}`);
    };

    function choices(select, chosen) {
        select.append(...data.actions.map(action => new Option(nameOf(action), action)), ...data.recipes.map(recipe => new Option(recipe.title, recipe.action)));
        if (![...select.options].some(option => option.value === chosen)) select.prepend(new Option('-', chosen));
        select.value = chosen;
    }

    function folderRow(folder) {
        const row = document.createElement('div');
        row.className = 'settings-row watched-row';
        const text = document.createElement('div');
        const path = document.createElement('strong');
        path.className = 'settings-path';
        path.textContent = folder.path;
        const state = document.createElement('span');
        state.className = `settings-state ${folder.state === 'ok' ? 'is-on' : ''}`;
        state.textContent = t(`auto_state_${folder.state}`);
        text.append(path, state);
        const tools = document.createElement('div');
        tools.className = 'watched-tools';
        const select = document.createElement('select');
        select.className = 'settings-select';
        select.setAttribute('aria-label', t('auto_action', { path: folder.path }));
        choices(select, folder.action);
        select.addEventListener('change', () => change(`/api/local/folders/${folder.id}`, { method: 'PUT', body: { action: select.value } }, 'settings_saved'));
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'btn btn-outline';
        remove.textContent = t('auto_folder_remove');
        remove.addEventListener('click', () => change(`/api/local/folders/${folder.id}`, { method: 'DELETE' }, 'settings_saved'));
        tools.append(select, remove);
        row.append(text, tools);
        return row;
    }

    function render() {
        if (!data) return;
        $('watchedList').replaceChildren(...data.folders.map(folderRow));
        $('watchedEmpty').classList.toggle('hidden', data.folders.length > 0);
        $('menuPanel').classList.toggle('hidden', !data.menu.supported);
        $('menuToggle').checked = data.menu.on;
        const clock = new Intl.DateTimeFormat(i18n.currentLang, { hour: '2-digit', minute: '2-digit' });
        $('nightHour').replaceChildren(...Array.from({ length: 24 }, (_, hour) => new Option(clock.format(new Date(2026, 0, 1, hour)), hour)));
        $('nightHour').value = data.night_hour;
    }

    async function change(path, options, done) {
        try {
            data = await OmniApi.request(path, options);
            if (done) Toast.success(t(done));
        } catch (error) {
            Toast.error(error.message);
            render();
            return false;
        }
        render();
        return true;
    }

    const addFolder = path => change('/api/local/folders', { method: 'POST', body: { path, action: 'step:searchable', ui_language: i18n.currentLang } }, 'auto_folder_added');

    async function pickFolder() {
        $('watchedAdd').disabled = true;
        try {
            const { path } = await OmniApi.post('/api/local/pick-folder');
            if (path) await addFolder(path);
        } catch (error) {
            Toast.error(error.message);
            if (error.key !== 'err_watched_picker') return;
            $('watchedForm').classList.remove('hidden');
            $('watchedPath').focus();
        } finally {
            $('watchedAdd').disabled = false;
        }
    }

    function init() {
        $('watchedAdd').addEventListener('click', pickFolder);
        $('watchedForm').addEventListener('submit', async event => {
            event.preventDefault();
            if (await addFolder($('watchedPath').value)) {
                $('watchedPath').value = '';
                $('watchedForm').classList.add('hidden');
            }
        });
        $('menuToggle').addEventListener('change', () => change('/api/local/automation', { method: 'POST', body: { menu: $('menuToggle').checked, ui_language: i18n.currentLang } }, 'settings_saved'));
        $('nightHour').addEventListener('change', () => change('/api/local/automation', { method: 'POST', body: { night_hour: Number($('nightHour').value) } }, 'settings_saved'));
        document.addEventListener('languagechange', render);
        const load = () => OmniApi.request('/api/local/automation').then(value => {
            const same = JSON.stringify(value) === JSON.stringify(data);
            data = value;
            if (!same) render();
        }).catch(() => null);
        load();
        setInterval(() => { if (!$('watched').hidden && !document.hidden && !$('watched').contains(document.activeElement)) load(); }, 5000);
    }

    return { init };
})();
