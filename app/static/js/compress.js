(() => {
    const $ = id => document.getElementById(id);
    const MEGABYTE = 1048576;
    const KINDS = ['video', 'audio', 'image', 'pdf'];
    const VIEWS = {
        source: ['uploadZone'],
        setup: ['fileInfo', 'compressionSettings'],
        progress: ['compressionProgress'],
        result: ['downloadSection'],
        error: ['errorMessage'],
        batch: []
    };
    const LEVELS = { small: 0.25, medium: 0.5, large: 0.75 };
    const state = { file: null, again: null, jobId: null, upload: null, mode: 'balanced', level: 'medium', view: 'source' };
    const modes = [...document.querySelectorAll('[data-mode].mode-option')];
    const levels = [...document.querySelectorAll('[data-level]')];
    const slider = SizeSlider.create($('sizeControl'));

    function show(view) {
        state.view = view;
        document.body.classList.toggle('has-work', view !== 'source');
        Object.entries(VIEWS).forEach(([name, ids]) => ids.forEach(id => $(id).classList.toggle('hidden', name !== view)));
    }

    function uploadProgress(percent) {
        $('progressFill').style.width = `${percent}%`;
        $('uploadPercent').textContent = `${Math.round(percent)}%`;
    }

    function takeFiles(files) {
        if (OmniBatch.isOpen()) return OmniBatch.add(files);
        if (state.upload || state.view === 'progress') return Toast.info(t('intake_busy'));
        const keepCurrent = state.view === 'setup';
        if (files.length === 1 && !keepCurrent) return selectFile(files[0]);
        if (keepCurrent) OmniBatch.addUploaded(state.file);
        state.file = null;
        show('batch');
        OmniBatch.add(files);
    }

    async function selectFile(file) {
        if (!$('fileInput').accept.split(',').includes(`.${OmniFormats.extension(file.name)}`)) return fail(new AppError({ key: 'unsupported_compress' }));
        show('source');
        state.upload = new AbortController();
        $('uploadZone').classList.add('uploading');
        uploadProgress(0);
        try {
            const data = await OmniApi.upload(file, { onProgress: uploadProgress, signal: state.upload.signal });
            accept(data, file.name);
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error, () => selectFile(file));
        } finally {
            state.upload = null;
            $('uploadZone').classList.remove('uploading');
        }
    }

    function accept(data, name) {
        if (!KINDS.includes(data.group)) throw new AppError({ key: 'unsupported_compress' });
        state.file = { ...data, name };
        renderSettings();
        show('setup');
    }

    function renderSettings() {
        const { group, name, size } = state.file;
        $('fileName').textContent = name;
        $('fileSize').textContent = SizeSlider.formatSize(size);
        $('fileIcon').innerHTML = OmniFormats.icon(group);
        $('pdfOptions').classList.toggle('hidden', group !== 'pdf');
        $('pdfMoreLink').href = `/pdf?file=${encodeURIComponent(state.file.file_id)}`;
        $('imageOptions').classList.toggle('hidden', group !== 'image');
        $('levelOptions').classList.toggle('hidden', group === 'pdf');
        slider.configure(size, group === 'pdf' ? { ratio: 0.3, minRatio: 0.01 } : { ratio: 0.5, minRatio: 0.1 });
        if (group === 'pdf') setMode(state.mode);
        else setLevel(state.level);
        document.querySelectorAll('[data-level-size]').forEach(hint => {
            i18n.set(hint, 'level_about', { size: SizeSlider.formatSize(size * LEVELS[hint.dataset.levelSize]) });
        });
    }

    function mark(buttons, key, value) {
        buttons.forEach(button => {
            const active = button.dataset[key] === value;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
    }

    function setMode(mode) {
        state.mode = mode;
        mark(modes, 'mode', mode);
        $('sizeControl').classList.toggle('hidden', mode !== 'target');
    }

    function setLevel(level) {
        state.level = level;
        mark(levels, 'level', level);
        $('sizeControl').classList.toggle('hidden', level !== 'custom');
    }

    function targetSize() {
        const ratio = state.file.group === 'pdf' ? null : LEVELS[state.level];
        return ratio ? state.file.size * ratio / MEGABYTE : slider.target();
    }

    function payload() {
        const values = { file_id: state.file.file_id, target_size_mb: targetSize() };
        if (state.file.group === 'pdf') {
            Object.assign(values, { mode: state.mode, grayscale: $('pdfGrayscale').checked, strip_metadata: $('pdfStripMeta').checked });
        }
        if (state.file.group === 'image') values.image_format = $('imageFormat').value;
        return values;
    }

    async function compressTonight() {
        if (!state.file) return;
        try {
            const { starts_at: at } = await OmniApi.post('/api/compress', { ...payload(), tonight: true }, 'err_compress_failed');
            Toast.success(t('steps_waiting_text', { time: OmniSteps.time(at) }));
            OmniJobs.refresh();
            reset();
        } catch (error) {
            fail(error);
        }
    }

    async function compress() {
        if (!state.file || state.jobId) return;
        const target = targetSize() * MEGABYTE;
        show('progress');
        $('cancelCompression').disabled = false;
        progress(0, 'status_starting');
        try {
            const started = await OmniApi.post('/api/compress', payload(), 'err_compress_failed');
            state.jobId = started.job_id;
            OmniJobs.refresh();
            finish(await OmniApi.waitForJob(started.job_id, progress), target);
        } catch (error) {
            if (error instanceof JobCancelled) {
                show('setup');
                Toast.info(t('err_cancelled'));
            } else fail(error);
        } finally {
            state.jobId = null;
            OmniJobs.refresh();
        }
    }

    function progress(percent, queued) {
        const { key, vars } = typeof queued === 'string' ? { key: queued } : queued || {};
        $('compressionPercentage').textContent = `${Math.round(percent)}%`;
        $('compressionFill').style.width = `${percent}%`;
        i18n.set($('compressionStatus'), key || statusKey(percent), vars);
    }

    function statusKey(percent) {
        if (percent < 10) return 'status_analyzing';
        if (percent < 95) return 'status_compressing';
        return 'status_finalizing';
    }

    function noteFor(result, target) {
        const info = result.compression_info || {};
        const { group } = state.file;
        if (info.kept_original) return [group === 'pdf' ? 'note_kept_original' : 'note_kept_original_any'];
        const reached = info.target_reached !== false && (group === 'pdf' || result.output_size <= target * 1.05);
        if (!reached) return ['note_target_missed'];
        const before = OmniFormats.extension(state.file.name).replace('jpeg', 'jpg');
        const after = OmniFormats.extension(result.filename);
        return before === after ? null : ['note_format_changed', { from: before.toUpperCase(), to: after.toUpperCase() }];
    }

    function finish(result, target) {
        const before = result.input_size || state.file.size;
        const after = result.output_size || 0;
        const saved = Math.max(0, (1 - after / before) * 100);
        const extension = OmniFormats.extension(state.file.name);
        $('resultFilename').textContent = result.filename;
        $('originalSize').textContent = SizeSlider.formatSize(before);
        $('finalSize').textContent = SizeSlider.formatSize(after);
        $('savedPercent').textContent = `${saved.toLocaleString(i18n.currentLang, { maximumFractionDigits: saved < 1 ? 1 : 0 })}%`;
        const note = noteFor(result, target);
        $('resultNote').textContent = [note && t(...note), OmniJobs.notes(result.notes)].filter(Boolean).join(' ');
        $('resultNote').classList.toggle('hidden', !$('resultNote').textContent);
        $('downloadBtn').href = `/api/jobs/${result.job_id}/download`;
        $('resultMore').open = false;
        show('result');
        focusNext($('downloadBtn'));
        OmniJobs.showNextSteps($('nextSteps'), result.job_id);
        OmniStats.record({ jobId: result.job_id, kind: 'compression', from: extension, to: OmniFormats.extension(result.filename) || extension, inputSize: before, outputSize: after });
    }

    function fail(error, again = null) {
        state.again = OmniApi.lost(error) ? again : null;
        const canRetry = Boolean(state.again) || Boolean(state.file) && error.key !== 'err_file_missing';
        error.show($('errorText'));
        $('tryAgain').classList.toggle('hidden', !canRetry);
        $('errorAnother').classList.toggle('btn-primary', !canRetry);
        $('errorAnother').classList.toggle('btn-ghost', canRetry);
        show('error');
    }

    function reset() {
        state.file = null;
        show('source');
    }

    OmniIntake.init({ zone: $('uploadZone'), input: $('fileInput'), onFiles: takeFiles });
    OmniBatch.onClose(reset);
    OmniApi.keep(() => [state.file?.file_id]);
    OmniShelf.hold(() => (state.file && ['setup', 'error'].includes(state.view) ? [{ id: state.file.file_id, name: state.file.name }] : []));
    $('addMoreFiles').addEventListener('click', () => $('fileInput').click());
    levels.forEach(button => button.addEventListener('click', () => setLevel(button.dataset.level)));
    modes.forEach(button => button.addEventListener('click', () => setMode(button.dataset.mode)));
    $('compressBtn').addEventListener('click', compress);
    OmniSteps.offerNight($('compressTonight'), compressTonight);
    $('cancelUpload').addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();
        state.upload?.abort();
    });
    $('cancelCompression').addEventListener('click', e => {
        if (!state.jobId) return;
        e.currentTarget.disabled = true;
        i18n.set($('compressionStatus'), 'conv_status_cancelling');
        OmniApi.cancel(state.jobId);
    });
    ['removeFile', 'compressAnother', 'errorAnother'].forEach(id => $(id).addEventListener('click', reset));
    $('tryAgain').addEventListener('click', () => (state.again ? state.again() : show('setup')));
    $('otherSettings').addEventListener('click', () => show('setup'));
    OmniJobs.takeHandoff().then(data => { if (data) accept(data, data.filename); }).catch(fail);
})();
