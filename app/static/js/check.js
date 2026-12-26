(() => {
    const $ = id => document.getElementById(id);
    const formats = $('toolsArea').dataset.formats.split(',');
    const state = { files: [], abilities: {}, job: null, made: null };
    let runner = null;

    const shown = (id, visible) => $(id).classList.toggle('hidden', !visible);
    const picked = () => state.files.filter(file => Object.keys(OmniCheckFile.choices(file)).length);

    async function look(file, password = '', onStart, onProgress) {
        try {
            const result = await OmniApi.task('/api/check', { file_id: file.id, password }, { onStart, onProgress });
            return { id: file.id, name: file.name, result, ways: {}, chosen: new Set(result.kinds.filter(kind => kind.chosen).map(kind => kind.kind)) };
        } catch (error) {
            if (error instanceof JobCancelled) throw error;
            return { id: file.id, name: file.name, error, ways: {}, chosen: new Set() };
        }
    }

    async function lookAll(_ids, onStart, onProgress) {
        const files = [...runner.files()];
        const found = [];
        for (const [number, file] of files.entries()) {
            const tell = share => {
                onProgress({ progress: (number * 100 + share) / files.length });
                i18n.set($('stepsStatus'), 'check_now', { name: file.name });
            };
            tell(0);
            found.push(await look(file, '', onStart, data => tell(data.progress || 0)));
        }
        return found;
    }

    function changed() {
        const files = picked();
        state.made = null;
        shown('checkReady', false);
        shown('checkProblem', false);
        shown('checkFinish', state.files.some(file => file.result?.kinds.length));
        $('checkClean').disabled = !files.length || Boolean(state.job);
        i18n.set($('checkHint'), files.length ? 'check_clean_hint' : 'check_clean_none');
        const left = state.files.filter(file => !files.includes(file)).map(file => file.name);
        shown('checkSkipped', files.length && left.length);
        i18n.set($('checkSkipped'), 'check_clean_skipped', { list: left.join(', ') });
    }

    async function retry(file, password) {
        const next = await look(file, password);
        const at = state.files.findIndex(other => other.id === file.id);
        if (at < 0) return;
        state.files[at] = next;
        draw();
        const card = $('checkFiles').children[at];
        (card.querySelector('.check-password input') || card.querySelector('.check-summary')).focus();
    }

    function draw() {
        $('checkFiles').replaceChildren(...state.files.map(file => OmniCheckFile.draw(file, { abilities: state.abilities, onChange: changed, retry })));
        changed();
    }

    function finish(result) {
        const partial = (result.notes || []).some(({ code }) => ['note_check_still', 'note_check_left'].includes(code));
        state.made = result;
        i18n.set($('checkReadyTitle'), partial ? 'check_copy_partial' : 'check_copy_ready');
        $('checkNames').textContent = (result.result_names || [result.filename]).join(', ');
        $('checkNotes').textContent = OmniJobs.notes(result.notes);
        $('checkDownload').href = `/api/jobs/${encodeURIComponent(result.job_id)}/download`;
        shown('checkReady', true);
        $('checkReadyTitle').focus();
        OmniJobs.showNextSteps($('checkNext'), result.job_id);
    }

    function lock(busy) {
        shown('checkWorking', busy);
        document.querySelectorAll('#checkFiles input, #checkFiles select').forEach(input => { input.disabled = busy || input.closest('[data-kind="versions"]') !== null; });
        $('checkClean').disabled = busy || !picked().length;
    }

    async function clean() {
        if (state.job) return;
        const files = picked().map(file => ({ file_id: file.id, chosen: OmniCheckFile.choices(file), signed: file.result.warnings.includes('warn_signed') }));
        state.job = 'starting';
        changed();
        lock(true);
        $('checkBar').style.width = '0%';
        i18n.set($('checkStatus'), 'check_cleaning');
        try {
            const started = await OmniApi.post('/api/check/clean', { files, ui_language: i18n.currentLang });
            state.job = started.job_id;
            finish(await OmniApi.waitForJob(started.job_id, value => { $('checkBar').style.width = `${value}%`; }));
        } catch (error) {
            if (!(error instanceof JobCancelled)) {
                error.show($('checkProblem'));
                shown('checkProblem', true);
            }
        } finally {
            state.job = null;
            i18n.set($('checkStatus'), 'check_clean_over');
            lock(false);
            OmniJobs.refresh();
        }
    }

    i18n.set($('stepsStart').querySelector('span'), 'check_start');
    runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: () => ['check'],
        onView: view => shown('checkOld', view === 'source'),
        uploadPath: () => '/api/check/upload',
        job: {
            view: 'checkDone',
            run: lookAll,
            show: files => {
                state.files = files;
                draw();
                $('checkFiles').querySelector('.check-password input, .check-summary').focus();
            }
        }
    });

    $('checkClean').addEventListener('click', clean);
    $('checkCancel').addEventListener('click', () => { if (state.job && state.job !== 'starting') OmniApi.cancel(state.job); });
    document.addEventListener('languagechange', () => {
        if (runner.view() !== 'result' || state.job) return;
        const made = state.made;
        draw();
        if (made) finish(made);
    });
    OmniActions.load().then(abilities => { state.abilities = abilities; });
    runner.refresh();
})();
