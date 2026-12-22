(async () => {
    const area = document.getElementById('toolsArea');
    const choice = document.getElementById('toolChoice');
    const options = document.getElementById('stepsOptions');
    const tools = area.dataset.tools.split(',');
    const forms = {};
    let catalogue = { byId: {} };
    let current = null;

    const runner = OmniStepsRun.create({
        accepts: () => (catalogue.byId[current] ? catalogue.byId[current].accepts : []),
        steps: () => (forms[current] ? [{ id: current, options: forms[current].values() }] : []),
        onView: view => {
            choice.classList.toggle('hidden', !['source', 'setup'].includes(view) || tools.length < 2);
        }
    });

    function choose(id) {
        if (window.OmniLive?.busy()) return Toast.info(t('live_leave'));
        current = id;
        choice.querySelectorAll('[data-tool]').forEach(button => {
            const active = button.dataset.tool === id;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
        document.dispatchEvent(new CustomEvent('toolchange', { detail: { id } }));
        const step = catalogue.byId[id];
        try { history.replaceState(null, '', `${location.pathname}?tool=${encodeURIComponent(id)}${location.hash}`); } catch (e) {}
        document.getElementById('stepsArea').classList.toggle('hidden', !step);
        if (!step) return;
        forms[id] = forms[id] || OmniSteps.form(step, {}, () => runner.update());
        options.replaceChildren(forms[id].box);
        runner.refresh();
    }

    try {
        catalogue = await OmniSteps.load();
    } catch (error) {
        return Toast.error(error.message);
    }
    choice.innerHTML = tools.map(id => `
        <button type="button" class="mode-option" role="radio" data-tool="${id}">
            <span class="mode-title" data-i18n="step_${id}">${escapeHtml(t(`step_${id}`))}</span>
            <span class="mode-desc" data-i18n="step_${id}_desc">${escapeHtml(t(`step_${id}_desc`))}</span>
        </button>`).join('');
    choice.addEventListener('click', event => {
        const button = event.target.closest('[data-tool]');
        if (button) choose(button.dataset.tool);
    });
    const wanted = new URLSearchParams(location.search).get('tool');
    choose(tools.includes(wanted) ? wanted : tools[0]);
})();
