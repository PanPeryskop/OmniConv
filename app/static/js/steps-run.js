const OmniStepsRun = (() => {
    const $ = id => document.getElementById(id);
    const VIEWS = { source: 'stepsSource', setup: 'stepsSetup', progress: 'stepsProgress', waiting: 'stepsWaiting', result: 'stepsResult', error: 'stepsError' };
    const LOOK_MS = 200;
    const TRIAL_FILES = 2;
    const REMOVE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';

    function create({ accepts, steps, recipe = () => '', onFiles = () => null, onView = () => null, onTake = () => true, ready = null, job = null, trial = false, own = () => null, uploadPath = () => undefined }) {
        const views = { ...VIEWS, ...(job ? { result: job.view } : {}) };
        const state = { files: [], view: 'source', uploading: 0, jobId: null, download: null, nightAt: null, tried: false };
        const looked = { key: '', timer: null };

        function show(view) {
            state.view = view;
            document.body.classList.toggle('has-work', view !== 'source');
            Object.entries(views).forEach(([name, id]) => $(id).classList.toggle('hidden', name !== view));
            onView(view);
        }

        function supported(name) {
            return accepts().includes(OmniFormats.extension(name));
        }

        function renderFiles() {
            $('stepsFiles').replaceChildren(...state.files.map(file => {
                const row = document.createElement('li');
                row.className = 'steps-file';
                row.classList.toggle('is-wrong', !supported(file.name));
                const name = document.createElement('span');
                name.className = 'steps-file-name';
                name.textContent = file.name;
                const about = document.createElement('span');
                about.className = 'steps-file-about';
                about.textContent = file.id ? formatBytes(file.size) : `${Math.round(file.progress)}%`;
                const remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'icon-btn';
                remove.dataset.i18nAria = 'remove_file';
                remove.setAttribute('aria-label', t('remove_file'));
                remove.innerHTML = REMOVE;
                remove.addEventListener('click', () => drop(file));
                row.append(name, about, remove);
                return row;
            }));
            update();
        }

        function update() {
            const ready = state.files.length > 0 && state.files.every(file => file.id && supported(file.name)) && steps().length > 0;
            $('stepsStart').disabled = !ready;
            $('stepsTonight').disabled = !ready;
            $('stepsTry').disabled = !ready;
            $('stepsTry').classList.toggle('hidden', !trial || state.files.length <= TRIAL_FILES + 1);
            lookAhead();
        }

        const stoppers = needs => (needs.some(({ blocks }) => blocks) ? needs.filter(({ ready }) => !ready) : []);

        function lookAhead(again = false) {
            const chosen = job || own() ? [] : steps();
            const key = JSON.stringify(chosen);
            if (state.view !== 'setup' || (key === looked.key && !again)) return;
            looked.key = key;
            clearTimeout(looked.timer);
            looked.timer = setTimeout(async () => {
                const found = chosen.length ? await OmniApi.post('/api/steps/check', { steps: chosen }).catch(() => null) : { needs: [] };
                if (!found) looked.key = '';
                if (found && looked.key === key) OmniAbilities.notice($('stepsNeeds'), stoppers(found.needs), () => lookAhead(true));
            }, LOOK_MS);
        }

        function drop(file) {
            file.upload?.abort();
            state.files = state.files.filter(other => other !== file);
            if (!state.files.length && state.view === 'setup') show('source');
            renderFiles();
            onFiles(state.files);
        }

        async function add(list) {
            if (await ready === false) return;
            if (['progress'].includes(state.view)) return Toast.info(t('intake_busy'));
            if (!onTake()) return;
            const wanted = [...list].filter(file => {
                if (supported(file.name)) return true;
                Toast.error(t('steps_wrong_file', { name: file.name }));
                return false;
            });
            if (!wanted.length) return;
            if (['result', 'waiting', 'error'].includes(state.view)) state.files = [];
            const entries = wanted.map(file => ({ name: file.name, size: file.size, progress: 0, id: null, upload: new AbortController(), source: file }));
            state.files.push(...entries);
            show('setup');
            renderFiles();
            onFiles(state.files);
            const lost = [];
            for (const entry of entries) {
                if (entry.upload.signal.aborted) continue;
                try {
                    const data = await OmniApi.upload(entry.source, { path: uploadPath(), signal: entry.upload.signal, onProgress: value => { entry.progress = value; renderFiles(); } });
                    entry.id = data.file_id;
                    onFiles(state.files);
                } catch (error) {
                    if (OmniApi.lost(error)) lost.push(entry.source);
                    else if (!(error instanceof JobCancelled)) Toast.error(`${entry.name}: ${error.message}`);
                    drop(entry);
                }
                delete entry.source;
                renderFiles();
            }
            if (lost.length) Toast.retry(t('err_upload_failed'), () => add(lost));
        }

        function accept(data) {
            if (!supported(data.filename)) return Toast.error(t('steps_wrong_file', { name: data.filename }));
            state.files.push({ name: data.filename, size: data.size, progress: 100, id: data.file_id });
            show('setup');
            renderFiles();
            onFiles(state.files);
        }

        async function prepare(chosen, fileIds) {
            const { needs } = await OmniApi.post('/api/steps/check', { steps: chosen, file_ids: fileIds });
            const missing = stoppers(needs);
            OmniAbilities.notice($('stepsNeeds'), missing, () => lookAhead(true));
            if (missing.length) {
                setTimeout(() => $('stepsNeeds').focus());
                return false;
            }
            return download(needs.filter(({ ready }) => !ready).map(({ name }) => name));
        }

        async function download(names) {
            for (const name of names) {
                const model = OmniSpeech.model(name);
                show('progress');
                progress(0, { key: 'steps_model', vars: { progress: 0 } });
                try {
                    const has = await model.ready(value => progress(value, { key: 'steps_model', vars: { progress: value } }), id => { state.download = id; });
                    if (!has) return false;
                } catch (error) {
                    if (error.code === 'err_cancelled') return false;
                    throw new AppError({ key: error.code && OmniSteps.known(error.code) ? error.code : 'err_generic', vars: error.details });
                } finally {
                    state.download = null;
                }
            }
            return true;
        }

        async function attempt(action) {
            $('stepsStart').disabled = true;
            $('stepsTonight').disabled = true;
            $('stepsTry').disabled = true;
            try {
                await action();
            } catch (error) {
                if (error instanceof JobCancelled) {
                    back();
                    Toast.info(t('err_cancelled'));
                } else {
                    error.show($('stepsErrorText'));
                    show('error');
                }
            } finally {
                state.jobId = null;
                update();
                OmniJobs.refresh();
            }
        }

        function run(tonight = false, few = false) {
            if (state.jobId || $('stepsStart').disabled) return;
            const chosen = steps();
            const fileIds = state.files.map(file => file.id);
            const work = own();
            attempt(async () => {
                if (job) return runJob(fileIds);
                if (work) return runOwn(work, fileIds, chosen[0].options);
                if (!await prepare(chosen, fileIds)) return show('setup');
                const started = await OmniApi.post('/api/steps/run', { steps: chosen, file_ids: fileIds, recipe: recipe(), tonight, trial: few, ui_language: i18n.currentLang });
                OmniJobs.refresh();
                if (tonight && started.starts_at * 1000 > Date.now() + 60000) {
                    i18n.set($('stepsWaitingText'), 'steps_waiting_text', { time: OmniSteps.time(started.starts_at) });
                    return show('waiting');
                }
                state.tried = few;
                await watch(started.job_id);
            });
        }

        async function watch(id) {
            state.jobId = id;
            show('progress');
            progress(0);
            finish(await OmniApi.waitForJob(id, (value, queued, data) => progress(value, queued || (data?.phase && { key: data.phase }))));
        }

        const follow = start => attempt(async () => watch((await start()).job_id));

        async function runOwn(work, fileIds, options) {
            if (!await download(work.needs(state.files))) return show('setup');
            await followOwn(work, await work.start(fileIds, options));
        }

        async function followOwn(work, id) {
            state.jobId = id;
            show('progress');
            progress(0);
            let result;
            try {
                result = await OmniApi.follow(id, data => progress(data.progress, work.status(data)));
            } finally {
                work.end();
            }
            work.open(result);
        }

        const back = () => show(state.files.length ? 'setup' : 'source');

        async function runJob(fileIds) {
            show('progress');
            progress(0);
            const result = await job.run(fileIds, id => { state.jobId = id; }, data => progress(data.progress, data.queued ? { key: 'status_queued' } : data.phase && { key: data.phase }));
            show('result');
            job.show(result);
        }

        function progress(percent, status) {
            $('stepsPercent').textContent = `${Math.round(percent)}%`;
            $('stepsBar').style.width = `${percent}%`;
            if (status) i18n.set($('stepsStatus'), status.key, status.vars);
            else if (!percent) i18n.set($('stepsStatus'), 'status_starting');
        }

        function finish(result) {
            $('stepsResultNames').textContent = (result.result_names || [result.filename]).join(', ');
            const notes = OmniJobs.notes(result.notes);
            $('stepsResultNote').textContent = notes;
            $('stepsResultNote').classList.toggle('hidden', !notes);
            $('stepsDownload').href = `/api/jobs/${encodeURIComponent(result.job_id)}/download`;
            $('stepsAll').classList.toggle('hidden', !state.tried);
            $('stepsDownload').classList.toggle('btn-primary', !state.tried);
            $('stepsDownload').classList.toggle('btn-secondary', state.tried);
            if (state.tried) i18n.set($('stepsAll'), 'steps_all', { count: state.files.length });
            OmniJobs.showReviews($('stepsReviews'), result.reviews);
            show('result');
            focusNext($(state.tried ? 'stepsAll' : 'stepsDownload'));
            state.tried = false;
            OmniJobs.showNextSteps($('stepsNext'), result.job_id);
        }

        function reset() {
            state.files = [];
            renderFiles();
            show('source');
            onFiles(state.files);
        }

        function refresh() {
            $('stepsInput').accept = accepts().map(extension => `.${extension}`).join(',');
            renderFiles();
        }

        OmniIntake.init({ zone: $('stepsSource'), input: $('stepsInput'), onFiles: add });
        OmniApi.keep(() => state.files.map(file => file.id));
        OmniShelf.hold(() => (state.view === 'setup' ? state.files.filter(file => file.id) : []));
        $('stepsAdd').addEventListener('click', () => $('stepsInput').click());
        $('stepsStart').addEventListener('click', () => run());
        $('stepsTry').addEventListener('click', () => run(false, true));
        $('stepsAll').addEventListener('click', () => run());
        $('stepsCancel').addEventListener('click', () => {
            const id = state.jobId || state.download;
            if (id) OmniApi.cancel(id);
        });
        $('stepsBack').addEventListener('click', back);
        document.querySelectorAll('[data-steps-reset]').forEach(button => button.addEventListener('click', reset));
        if (!job) OmniSteps.offerNight($('stepsTonight'), () => run(true));
        const startNow = new URLSearchParams(location.search).has('start');
        const handed = OmniJobs.takeHandoffs().then(async files => {
            if (!files.length) return;
            await OmniSteps.load();
            await new Promise(resolve => setTimeout(resolve));
            files.forEach(accept);
            if (startNow) run();
        }).catch(error => Toast.error(error.message));
        show('source');

        return { handed, show, refresh, follow, resume: (work, id) => attempt(() => followOwn(work, id)), add, accept, reset, update, files: () => state.files, view: () => state.view };
    }

    return { create };
})();
