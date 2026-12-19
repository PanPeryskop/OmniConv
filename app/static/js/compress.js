(() => {
    const $ = id => document.getElementById(id);
    const MEGABYTE = 1048576;
    const KINDS = ['video', 'audio', 'image', 'pdf'];
    const VIEWS = {
        source: ['uploadZone'],
        setup: ['fileInfo', 'compressionSettings'],
        progress: ['compressionProgress'],
        result: ['downloadSection'],
        error: ['errorMessage']
    };
    const state = { file: null, jobId: null, upload: null, mode: 'balanced' };
    const modes = [...document.querySelectorAll('.mode-option')];
    const slider = SizeSlider.create($('sizeControl'));

    function show(view) {
        Object.entries(VIEWS).forEach(([name, ids]) => ids.forEach(id => $(id).classList.toggle('hidden', name !== view)));
    }

    function uploadProgress(percent) {
        $('progressFill').style.width = `${percent}%`;
        $('uploadPercent').textContent = `${Math.round(percent)}%`;
    }

    async function selectFile(file) {
        if (state.upload) return;
        if (!$('fileInput').accept.split(',').includes(`.${OmniFormats.extension(file.name)}`)) return fail(new AppError({ key: 'unsupported_compress' }));
        state.upload = new AbortController();
        $('uploadZone').classList.add('uploading');
        uploadProgress(0);
        try {
            const data = await OmniApi.upload(file, { onProgress: uploadProgress, signal: state.upload.signal });
            accept(data, file.name);
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error);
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
        $('imageOptions').classList.toggle('hidden', group !== 'image');
        if (group === 'pdf') setMode(state.mode);
        else $('sizeControl').classList.remove('hidden');
        slider.configure(size, group === 'pdf' ? { ratio: 0.3, minRatio: 0.01 } : { ratio: 0.6, minRatio: 0.1 });
    }

    function setMode(mode) {
        state.mode = mode;
        modes.forEach(button => {
            const active = button.dataset.mode === mode;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
        $('sizeControl').classList.toggle('hidden', mode !== 'target');
    }

    function payload() {
        const values = { file_id: state.file.file_id, target_size_mb: slider.target() };
        if (state.file.group === 'pdf') {
            Object.assign(values, { mode: state.mode, grayscale: $('pdfGrayscale').checked, strip_metadata: $('pdfStripMeta').checked });
        }
        if (state.file.group === 'image') values.image_format = $('imageFormat').value;
        return values;
    }

    async function compress() {
        if (!state.file || state.jobId) return;
        const target = slider.target() * MEGABYTE;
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

    function progress(percent, key) {
        $('compressionPercentage').textContent = `${Math.round(percent)}%`;
        $('compressionFill').style.width = `${percent}%`;
        i18n.set($('compressionStatus'), key || statusKey(percent));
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
        $('savedPercent').textContent = `${saved > 0 && saved < 1 ? saved.toFixed(1) : saved.toFixed(0)}%`;
        const note = noteFor(result, target);
        if (note) i18n.set($('resultNote'), ...note);
        $('resultNote').classList.toggle('hidden', !note);
        $('downloadBtn').href = `/api/jobs/${result.job_id}/download`;
        show('result');
        focusNext($('downloadBtn'));
        OmniJobs.showNextSteps($('nextSteps'), result.job_id);
        Toast.success(t('compression_complete'));
        OmniStats.record({ jobId: result.job_id, kind: 'compression', from: extension, to: OmniFormats.extension(result.filename) || extension, inputSize: before, outputSize: after });
    }

    function fail(error) {
        const canRetry = Boolean(state.file) && error.key !== 'err_file_missing';
        error.show($('errorText'));
        $('tryAgain').classList.toggle('hidden', !canRetry);
        $('errorAnother').classList.toggle('btn-primary', !canRetry);
        $('errorAnother').classList.toggle('btn-ghost', canRetry);
        show('error');
    }

    function reset() {
        state.file = null;
        $('fileInput').value = '';
        show('source');
    }

    const zone = $('uploadZone');
    ['dragenter', 'dragover'].forEach(name => zone.addEventListener(name, e => {
        e.preventDefault();
        zone.classList.add('dragging');
    }));
    ['dragleave', 'drop'].forEach(name => zone.addEventListener(name, e => {
        e.preventDefault();
        zone.classList.remove('dragging');
    }));
    zone.addEventListener('drop', e => { if (e.dataTransfer.files.length) selectFile(e.dataTransfer.files[0]); });
    $('fileInput').addEventListener('change', e => { if (e.target.files.length) selectFile(e.target.files[0]); });
    modes.forEach(button => button.addEventListener('click', () => setMode(button.dataset.mode)));
    $('compressBtn').addEventListener('click', compress);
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
    ['tryAgain', 'otherSettings'].forEach(id => $(id).addEventListener('click', () => show('setup')));
    OmniJobs.takeHandoff().then(data => { if (data) accept(data, data.filename); }).catch(fail);
})();
