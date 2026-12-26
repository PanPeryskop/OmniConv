(() => {
    const $ = id => document.getElementById(id);
    const LEVELS = ['saving', 'middle', 'best'];
    const OFFICE = { word: 'Word', powerpoint: 'PowerPoint', excel: 'Excel' };
    let found = null;

    function describe(computer) {
        const parts = computer.card?.gb ? [t('abilities_card', computer.card)] : [];
        return [...parts, t('abilities_ram', { gb: computer.ram_gb }), ...computer.office.map(name => OFFICE[name])].join(' · ');
    }

    function renderLevel() {
        const select = $('abilitiesLevel');
        const auto = new Option(t('abilities_level_auto', { level: t(`abilities_level_${found.level_now}`) }), 'auto');
        select.replaceChildren(auto, ...LEVELS.map(level => new Option(t(`abilities_level_${level}`), level)));
        select.value = found.level;
        const high = LEVELS.indexOf(found.level) > LEVELS.indexOf(found.level_now);
        if (found.fixed_model) i18n.set($('abilitiesLevelHint'), 'abilities_level_fixed', { model: found.fixed_model });
        else i18n.set($('abilitiesLevelHint'), high ? 'abilities_level_high' : 'abilities_level_desc');
    }

    function row(answer) {
        const item = OmniAbilities.row(answer, load);
        if (item.querySelector('.btn')) return item;
        const state = document.createElement('span');
        state.className = `settings-state ability-state${answer.state === 'ready' ? ' is-on' : ''}`;
        i18n.set(state, `ability_state_${answer.state}`);
        item.append(state);
        return item;
    }

    function render(value) {
        found = value;
        $('abilitiesComputer').classList.toggle('hidden', !found.computer);
        delete $('abilitiesComputer').dataset.i18n;
        if (found.computer) $('abilitiesComputer').textContent = describe(found.computer);
        $('abilitiesMemory').classList.toggle('hidden', !found.low_memory);
        renderLevel();
        $('abilitiesList').replaceChildren(...found.abilities.map(row));
    }

    function pack({ name, size }) {
        const item = document.createElement('div');
        item.className = 'settings-row ability-row';
        item.dataset.pack = name;
        const about = document.createElement('div');
        const title = document.createElement('strong');
        i18n.set(title, name === 'ocr' ? 'packs_ocr' : `ability_${name}`);
        const text = document.createElement('span');
        text.className = 'settings-hint';
        const vars = { size: OmniSpeech.size(size) };
        i18n.set(text, 'packs_size', vars);
        about.append(title, text);
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-outline btn-danger';
        i18n.set(button, 'packs_delete');
        button.addEventListener('click', async () => {
            if (!await OmniDialog.confirm(t('packs_delete_ask', vars), { action: 'packs_delete', danger: true })) return;
            try {
                await OmniApi.request(`/api/models/${name}`, { method: 'DELETE' });
                Toast.success(t('packs_deleted'));
            } catch (error) {
                Toast.error(error.message);
            }
            load();
        });
        item.append(about, button);
        return item;
    }

    async function loadPacks() {
        const { models } = await OmniApi.request('/api/models');
        $('packs').classList.toggle('hidden', !models.length);
        $('packsList').replaceChildren(...models.map(pack));
    }

    async function load(refresh = false) {
        $('abilitiesRefresh').disabled = true;
        try {
            render(await (refresh === true ? OmniApi.post('/api/abilities/refresh') : OmniApi.request('/api/abilities')));
            if (found.computer) await loadPacks();
            document.dispatchEvent(new CustomEvent('abilitieschange'));
        } catch (error) {
            if (found) Toast.error(error.message);
            else i18n.set($('abilitiesComputer'), 'abilities_failed');
        } finally {
            $('abilitiesRefresh').disabled = false;
        }
    }

    $('abilitiesLevel').addEventListener('change', async event => {
        try {
            await OmniApi.post('/api/settings', { machine_level: event.target.value });
            Toast.success(t('settings_saved'));
        } catch (error) {
            Toast.error(error.message);
        }
        load();
    });
    $('abilitiesRefresh').addEventListener('click', () => load(true));
    document.addEventListener('languagechange', () => { if (found) render(found); });
    load();
})();
