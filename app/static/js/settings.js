(() => {
    const $ = id => document.getElementById(id);
    const local = document.querySelector('.settings-area').classList.contains('is-local');
    let data = null;
    let studio = null;
    let capabilities = null;
    const desktopChrome = /Chrome\//.test(navigator.userAgent) && !/Android|Mobile|Tablet/.test(navigator.userAgent) && matchMedia('(any-pointer: fine)').matches;
    const desktopFirefox = /Firefox\//.test(navigator.userAgent) && !/Android|Mobile|Tablet/.test(navigator.userAgent) && matchMedia('(any-pointer: fine)').matches;

    async function clearStored(confirmKey, doneKey, clear) {
        if (!await OmniDialog.confirm(t(confirmKey), { action: 'dialog_clear', danger: true })) return;
        clear();
        Toast.success(t(doneKey));
    }

    function renderDefaults() {
        if (!capabilities) return;
        $('defaultFormats').replaceChildren(...OmniFormats.GROUPS.map(group => {
            const row = document.createElement('label');
            row.className = 'settings-row';
            const name = document.createElement('strong');
            name.textContent = t(`batch_group_${group}`);
            const select = document.createElement('select');
            select.className = 'settings-select';
            const formats = capabilities[group].output.filter(format => !format.startsWith('ocr-') && format !== 'translate');
            select.append(...formats.map(format => new Option(OmniFormats.label(format), format)));
            select.value = OmniFormats.preferred(group, formats, capabilities[group].default);
            select.addEventListener('change', () => {
                OmniFormats.save(group, select.value === capabilities[group].default ? null : select.value);
                Toast.success(t('settings_saved'));
            });
            row.append(name, select);
            return row;
        }));
    }

    function renderServer() {
        if (!data) return;
        const select = $('retentionSelect');
        const choices = new Set([...data.retention_choices, data.retention_hours]);
        select.replaceChildren(...[...choices].map(hours => new Option(hours ? t('settings_hours', { hours }) : t('settings_keep_forever'), hours)));
        select.value = data.retention_hours;
        $('resultsFolder').textContent = data.results_folder || '';
        $('startPageSelect').value = data.start_page;
        if (!local) i18n.set($('settingsRemoteNote'), 'settings_remote_note', { url: `http://localhost:${data.port}/settings` });

        const other = data.other_data;
        $('adoptRow').classList.toggle('hidden', !other || !(other.jobs + other.decks + other.library));
        if (other) i18n.set($('adoptHint'), 'settings_adopt_desc', other);
        renderExtensions();
    }

    function renderModels() {
        if (!studio) return;
        i18n.set($('lmStatus'), studio.online ? 'settings_lm_online' : 'settings_lm_offline');
        $('lmStatus').classList.toggle('is-on', studio.online);
        $('lmModels').replaceChildren(...studio.models.map(model => {
            const item = document.createElement('li');
            const name = document.createElement('span');
            name.textContent = `${model.roles.map(role => t(`settings_lm_${role}`)).join(', ')}: ${model.model}`;
            const state = document.createElement('span');
            state.className = `settings-state ${model.status === 'ok' ? 'is-on' : ''}`;
            state.textContent = t(model.status === 'ok' ? 'settings_model_ready' : model.status === 'llm_offline' ? 'settings_model_unknown' : 'settings_model_missing');
            item.append(name, state);
            return item;
        }));
    }

    function renderExtensions() {
        const extensions = data?.extensions;
        const known = Boolean(extensions && (extensions.allowed || extensions.waiting));
        const installable = Boolean(data?.extension_version) && desktopFirefox && window.isSecureContext;
        const loadable = Boolean(data?.chrome_folder) && desktopChrome;
        $('extensionPanel').classList.toggle('hidden', !known && !installable && !loadable);
        $('chromeRow').classList.toggle('hidden', !loadable);
        $('chromeFolder').textContent = data?.chrome_folder || '';
        $('extensionInstallRow').classList.toggle('hidden', !installable);
        $('extensionRow').classList.toggle('hidden', !known);
        if (installable) i18n.set($('extensionInstallHint'), 'settings_extension_install_desc', { version: data.extension_version });
        renderMenu();
        if (!extensions) return;
        i18n.set($('extensionHint'), extensions.waiting ? 'settings_extension_waiting' : 'settings_extension_allowed');
        i18n.set($('extensionAction'), extensions.waiting ? 'settings_extension_allow' : 'settings_extension_forget');
    }

    function renderNetwork(state) {
        $('tailnetRow').classList.toggle('hidden', !state.tailnet);
        if (state.tailnet) {
            const { enabled, url } = state.tailnet;
            i18n.set($('tailnetStatus'), enabled ? 'settings_tailnet_on' : 'network_is_off', { url: state.install_url || url });
            $('tailnetStatus').classList.toggle('is-on', enabled);
            i18n.set($('tailnetToggle'), enabled ? 'network_disable' : 'network_enable');
        }
        i18n.set($('networkStatus'), state.running ? 'network_is_on' : 'network_is_off');
        $('networkStatus').classList.toggle('is-on', state.running);
        renderMenu();
    }

    $('retentionSelect').addEventListener('change', async e => {
        const hours = Number(e.target.value);
        const shorter = hours && (!data.retention_hours || hours < data.retention_hours);
        if (shorter && !await OmniDialog.confirm(t('settings_retention_confirm', { hours }), { danger: true })) return renderServer();
        try {
            data = await OmniApi.post('/api/settings', { retention_hours: hours });
            Toast.success(t('settings_saved'));
        } catch (error) {
            Toast.error(error.message);
        }
        renderServer();
    });
    $('adoptButton').addEventListener('click', async () => {
        if (!await OmniDialog.confirm(t('settings_adopt_confirm'))) return;
        try {
            data = await OmniApi.post('/api/settings/adopt');
            Toast.success(t('settings_adopt_done'));
            OmniJobs.refresh();
        } catch (error) {
            Toast.error(error.message);
        }
        renderServer();
    });
    $('openResults').addEventListener('click', () => {
        OmniApi.post('/api/settings/open-results').catch(error => Toast.error(error.message));
    });
    $('tailnetToggle').addEventListener('click', () => {
        OmniNetwork.update({ tailnet: !OmniNetwork.get().tailnet.enabled }).catch(error => Toast.error(error.message));
    });
    document.querySelectorAll('.chrome-copy').forEach(button => button.addEventListener('click', async () => {
        try {
            await navigator.clipboard.writeText(button.textContent);
            Toast.success(t('settings_copied'));
        } catch (e) {
            getSelection().selectAllChildren(button);
        }
    }));

    $('extensionAction').addEventListener('click', async () => {
        try {
            data = await OmniApi.post('/api/settings/extensions', data.extensions.waiting ? { allow: true } : {});
            Toast.success(t('settings_saved'));
        } catch (error) {
            Toast.error(error.message);
        }
        renderServer();
    });
    let searchState = null;
    let searchJob = null;

    function renderSearch(progress = null) {
        if (!searchState) return;
        const { ready, size, broken } = searchState;
        const key = progress !== null ? 'settings_search_progress' : ready ? 'settings_search_ready' : broken ? 'settings_search_broken' : 'settings_search_missing';
        i18n.set($('searchStatus'), key, { progress, size: OmniSpeech.size(size) });
        $('searchStatus').classList.toggle('is-on', ready);
        $('searchAction').classList.toggle('hidden', ready);
        i18n.set($('searchAction'), progress !== null ? 'cancel' : 'settings_search_download');
    }

    async function downloadSearch(progress) {
        renderSearch(progress);
        try {
            searchState = await OmniSpeech.search.download(percent => renderSearch(percent), id => { searchJob = id; });
            Toast.success(t('settings_search_done'));
        } catch (error) {
            if (error.code !== 'err_cancelled') Toast.error(t(error.code || 'err_search_model_download'));
        }
        searchJob = null;
        renderSearch();
    }

    $('searchAction').addEventListener('click', async () => {
        if (searchJob) return OmniSpeech.search.cancel(searchJob).catch(() => null);
        if (await OmniDialog.confirm(t('search_model_ask', { size: OmniSpeech.size(searchState.size) }), { action: 'dialog_download' })) downloadSearch(0);
    });
    $('networkOpen').addEventListener('click', () => openPhoneDialog());
    $('languageSelect').value = i18n.chosen();
    $('languageSelect').addEventListener('change', e => i18n.setLanguage(e.target.value));
    $('startPageSelect').addEventListener('change', async e => {
        try {
            data = await OmniApi.post('/api/settings', { start_page: e.target.value });
            Toast.success(t('settings_saved'));
        } catch (error) {
            Toast.error(error.message);
        }
        renderServer();
    });
    $('notifyRow').classList.toggle('hidden', !OmniJobs.alerts.supported);
    $('notifyToggle').checked = OmniJobs.alerts.enabled();
    $('notifyToggle').addEventListener('change', async e => {
        const wanted = e.target.checked;
        e.target.checked = await OmniJobs.alerts.set(wanted);
        if (wanted && !e.target.checked) Toast.warning(t('settings_notify_blocked'));
        else Toast.success(t('settings_saved'));
    });
    OcrRapidOptions.init(document.querySelector('#ocr [data-ocr-rapid]'));
    $('themeSelect').addEventListener('change', e => OmniTheme.choose(e.target.value, e.target.closest('.settings-row')));
    buildPalette();
    $('clearStatsBtn').addEventListener('click', () => clearStored('settings_clear_stats_confirm', 'settings_stats_cleared', () => OmniStats.clear()));

    $('clearAllBtn').addEventListener('click', async e => {
        const button = e.currentTarget;
        if (!await OmniDialog.confirm(t('settings_clear_all_confirm'), { action: 'settings_clear_all_button', danger: true })) return;
        button.disabled = true;
        try {
            await OmniApi.request('/api/data', { method: 'DELETE' });
            Object.keys(localStorage).filter(key => key.startsWith('pe-draft:')).forEach(key => localStorage.removeItem(key));
            window.indexedDB?.deleteDatabase('omniconv-pdf-editor');
            sessionStorage.clear();
            OmniStats.clear();
            OmniActions.forget();
            OmniJobs.refresh();
            Toast.success(t('settings_all_cleared'));
        } catch (error) {
            Toast.error(error.message);
        } finally {
            button.disabled = false;
        }
    });

    function shownPanels() {
        const open = element => !element.classList.contains('hidden') && (local || !('local' in element.dataset));
        return [...document.querySelectorAll('.settings-panel')].filter(panel => open(panel) && [...panel.children].slice(1).some(open));
    }

    function currentSection() {
        const wanted = location.hash.slice(1);
        const panels = shownPanels();
        const found = panels.find(panel => panel.dataset.section === wanted || panel.id === wanted);
        return (found || panels[0]).dataset.section;
    }

    function renderMenu() {
        const current = currentSection(), panels = shownPanels();
        const sections = new Set(panels.map(panel => panel.dataset.section));
        document.querySelectorAll('.settings-panel').forEach(panel => { panel.hidden = panel.dataset.section !== current || !panels.includes(panel); });
        $('settingsMenu').replaceChildren(...[...sections].map(section => {
            const link = document.createElement('a');
            link.href = `#${section}`;
            link.textContent = t(`settings_tab_${section}`);
            if (section === current) link.setAttribute('aria-current', 'page');
            return link;
        }));
        const menu = $('settingsMenu'), chosen = menu.querySelector('[aria-current]');
        menu.scrollLeft = chosen.offsetLeft - menu.offsetLeft - (menu.clientWidth - chosen.offsetWidth) / 2;
    }

    function loadModels() {
        OmniApi.request('/api/settings/models').then(value => {
            studio = value;
            renderModels();
        }).catch(() => i18n.set($('lmStatus'), 'settings_lm_offline'));
    }

    window.addEventListener('hashchange', renderMenu);
    document.addEventListener('abilitieschange', () => {
        renderMenu();
        if (local) loadModels();
    });

    function swatch(name, input) {
        const label = document.createElement('label');
        label.className = 'palette-swatch';
        label.dataset.colour = name;
        input.dataset.i18nAria = label.dataset.i18nTitle = `palette_${name}`;
        const dot = document.createElement('span');
        dot.className = 'palette-dot';
        label.append(input, dot);
        return label;
    }

    function buildPalette() {
        const ready = OmniPalette.themes.map(name => {
            const input = Object.assign(document.createElement('input'), { type: 'radio', name: 'palette', value: name });
            const node = swatch(name, input);
            input.addEventListener('change', () => OmniTheme.paint(name, node));
            return node;
        });
        const picker = Object.assign(document.createElement('input'), { type: 'color', id: 'paletteOwn' });
        const own = swatch('own', picker);
        own.lastChild.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';
        picker.addEventListener('input', () => OmniTheme.paint(picker.value));
        $('paletteList').replaceChildren(...ready, own);
        i18n.apply();
    }

    function renderTheme() {
        $('themeSelect').value = OmniTheme.chosen();
        const [mode, colour] = [document.documentElement.dataset.theme, OmniTheme.colour()];
        const custom = !OmniPalette.themes.includes(colour);
        const accent = value => { const seed = OmniPalette.seedOf(value); return seed ? OmniPalette.shades(seed)[mode]['--accent-primary'] : mode === 'dark' ? '#ffffff' : '#000000'; };
        $('paletteList').querySelectorAll('.palette-swatch').forEach(node => {
            const own = node.dataset.colour === 'own';
            const chosen = own ? custom : node.dataset.colour === colour;
            node.classList.toggle('is-chosen', chosen);
            if (!own) node.firstChild.checked = chosen;
            const dot = node.lastChild;
            dot.style.setProperty('--dot', own && !custom ? 'transparent' : accent(own ? colour : node.dataset.colour));
            dot.style.setProperty('--dot-ink', own && custom ? 'var(--bg-primary)' : 'currentColor');
        });
        $('paletteOwn').value = OmniPalette.seedOf(colour) || '#2f6fde';
    }

    document.addEventListener('themechange', renderTheme);
    renderTheme();
    renderMenu();
    OmniNetwork.subscribe(renderNetwork);
    document.addEventListener('extensionaccess', () => {
        OmniApi.request('/api/settings').then(value => {
            data = value;
            renderServer();
        }).catch(() => null);
    });
    document.addEventListener('languagechange', () => {
        renderDefaults();
        renderServer();
        renderModels();
        renderMenu();
    });
    i18n.set($('lmStatus'), 'settings_lm_checking');
    if (local) loadModels();
    if (local) OmniAutomation.init();
    OmniNetwork.load().catch(() => null);
    if (local) OmniSpeech.search.status().then(found => {
        searchState = found;
        if (found.progress === null) renderSearch();
        else downloadSearch(Math.round(found.progress));
    }).catch(() => null);
    OmniApi.request('/api/capabilities').then(value => {
        capabilities = value;
        renderDefaults();
    }).catch(error => Toast.error(error.message));
    OmniApi.request('/api/settings').then(value => {
        data = value;
        renderServer();
    }).catch(error => Toast.error(error.message));
})();
