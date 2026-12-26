(async () => {
    const area = document.getElementById('toolsArea');
    const choice = document.getElementById('toolChoice');
    const options = document.getElementById('stepsOptions');
    const tools = area.dataset.tools.split(',');
    const query = new URLSearchParams(location.search);
    const forms = {};
    let catalogue = { byId: {} };
    let current = null;
    const heading = document.querySelector('#stepsSource .drop-heading');
    const dropKey = heading.dataset.i18n;
    const hint = document.querySelector('#stepsProgress .job-bg-hint a');
    const own = () => (current === 'lecture' ? OmniLecture.work : null);

    let opened = null;
    const runner = OmniStepsRun.create({
        ready: new Promise(resolve => { opened = resolve; }),
        accepts: () => (catalogue.byId[current] ? catalogue.byId[current].accepts : []),
        steps: () => (forms[current] ? [{ id: current, options: forms[current].values() }] : []),
        own,
        uploadPath: () => (current === 'repair' ? '/api/repair/upload' : undefined),
        onFiles: files => {
            if (tools.includes('lecture')) OmniLecture.files(files);
            showPreview(files);
        },
        onTake: () => {
            if (current !== 'live') return true;
            choose('lecture');
            if (current !== 'lecture') return false;
            useOption('language', document.getElementById('liveLanguage').value);
            useOption('about', document.getElementById('liveAbout').value);
            OmniLecture.openMarks();
            return true;
        },
        onView: view => {
            choice.classList.toggle('hidden', !['source', 'setup'].includes(view) || tools.length < 2);
            if (forms.clean) showPreview();
        }
    });

    function showPreview(files = runner.files()) {
        if (!window.OmniCleanPreview) return;
        const file = files.find(({ id }) => id);
        const wanted = current === 'clean' && file && !['progress', 'waiting', 'result'].includes(runner.view());
        OmniCleanPreview.update(wanted ? { file: file.id, name: file.name, strength: forms.clean.values().strength } : null);
    }

    function useOption(name, value) {
        const field = forms.lecture.box.querySelector(`[data-option="${name}"] select`);
        if (value === 'auto') return;
        field.value = value;
        field.dispatchEvent(new Event('change'));
    }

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
        const lecture = Boolean(own());
        i18n.set(heading, lecture ? 'lecture_drop' : dropKey);
        i18n.set(hint, lecture ? 'lecture_bg_link' : 'jobs_bg_hint_link');
        hint.href = lecture ? '/chat' : '/jobs';
        document.getElementById('stepsSetup').classList.toggle('is-own', lecture);
        forms[id] = forms[id] || OmniSteps.form(step, {}, () => {
            runner.update();
            showPreview();
        });
        options.replaceChildren(forms[id].box);
        runner.refresh();
        showPreview();
    }

    try {
        catalogue = await OmniSteps.load();
        if (tools.includes('lecture')) catalogue.byId.lecture = OmniLecture.step(catalogue);
    } catch (error) {
        opened(false);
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
    document.addEventListener('recordings', event => runner.add(event.detail.files));
    const wanted = query.get('tool');
    const running = tools.includes('lecture') && !query.has('file') && [null, 'lecture'].includes(wanted) ? await OmniLecture.unfinished() : null;
    choose(tools.includes(wanted) ? wanted : tools[0]);
    opened();
    if (running && runner.view() === 'source') runner.resume(OmniLecture.work, running);
})();
