(() => {
    const $ = id => document.getElementById(id);
    const VIDEO_OUTPUTS = ['mp4', 'webm', 'avi', 'mkv', 'mov'];
    const VIEWS = {
        source: ['sourceTabs', 'uploadZone'],
        setup: ['fileInfo', 'formatSelection'],
        progress: ['conversionProgress'],
        result: ['downloadSection'],
        error: ['errorMessage'],
        batch: []
    };
    const UNUSABLE = ['err_file_missing', 'err_file_empty', 'err_pdf_damaged', 'err_pdf_not_pdf', 'err_office_damaged', 'err_image_damaged', 'err_film_damaged', 'err_document_empty', 'err_document_too_large', 'err_book_locked', 'err_speech_no_audio'];
    const DAMAGED = ['err_pdf_damaged', 'err_pdf_not_pdf', 'err_office_damaged', 'err_image_damaged', 'err_film_damaged'];
    const state = { file: null, again: null, wanted: new URLSearchParams(location.search).get('format'), format: null, jobId: null, upload: null, engines: null, rapid: null, translate: null, tab: 'upload', view: 'source' };

    function show(view) {
        state.view = view;
        document.body.classList.toggle('has-work', view !== 'source');
        Object.entries(VIEWS).forEach(([name, ids]) => ids.forEach(id => $(id).classList.toggle('hidden', name !== view)));
        $('urlZone').classList.add('hidden');
        if (view === 'source') switchTab(state.tab);
        if (view === 'batch') return;
        const ready = view === 'setup';
        OmniStart.update({ files: ready ? [{ name: state.file.name, id: state.file.file_id }] : [], hidden: !ready && view !== 'source' });
    }

    function chooseFormat(format) {
        if (state.view !== 'setup' || !state.file.output_formats.includes(format)) return false;
        selectFormat(format);
        $('formatSelection').scrollIntoView({ block: 'nearest' });
        $('convertBtn').focus();
        return true;
    }

    function switchTab(tab) {
        state.tab = tab;
        document.querySelectorAll('#sourceTabs [data-tab]').forEach(button => {
            const active = button.dataset.tab === tab;
            button.classList.toggle('active', active);
            button.setAttribute('aria-selected', active);
        });
        $('uploadZone').classList.toggle('hidden', tab !== 'upload');
        $('urlZone').classList.toggle('hidden', tab !== 'url');
        if (tab === 'url') $('urlInput').focus();
    }

    function setUploading(active, key = 'uploading') {
        $('uploadZone').classList.toggle('uploading', active);
        $('progressFill').classList.toggle('indeterminate', active && key === 'url_downloading');
        $('progressPercent').textContent = '';
        $('progressFill').style.width = '0%';
        i18n.set($('progressText'), key);
        $('cancelUpload').classList.toggle('hidden', !active);
    }

    function uploadProgress(percent) {
        $('progressFill').style.width = `${percent}%`;
        $('progressPercent').textContent = `${Math.round(percent)}%`;
    }

    const isXml = file => OmniFormats.extension(file.name) === 'xml';

    function takeFiles(given) {
        const files = given.filter(file => !isXml(file));
        const together = files.length || OmniBatch.isOpen();
        if (together && files.length < given.length) Toast.info(t('intake_xml'));
        if (together && !files.length) return;
        if (OmniBatch.isOpen()) return OmniBatch.add(files);
        if (state.upload || state.view === 'progress') return Toast.info(t('intake_busy'));
        if (!files.length) return readInvoices(given);
        const [first] = files;
        const keepCurrent = state.view === 'setup';
        if (files.length === 1 && !keepCurrent && !OmniIntake.isArchive(first.name)) return selectFile(first);
        if (keepCurrent) OmniBatch.addUploaded(state.file);
        state.file = null;
        show('batch');
        OmniBatch.add(files);
    }

    async function selectFile(file) {
        if (!isSupported(file.name)) return recognize(file);
        state.tab = 'upload';
        show('source');
        state.upload = new AbortController();
        setUploading(true);
        try {
            const data = await OmniApi.upload(file, { onProgress: uploadProgress, signal: state.upload.signal });
            accept(data, file.name, file);
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error, () => selectFile(file));
        } finally {
            state.upload = null;
            setUploading(false);
        }
    }

    async function recognize(file) {
        try {
            const known = await OmniIntake.recognize(file);
            takeFiles([known]);
        } catch (error) {
            fail(OmniApi.lost(error) ? OmniFormats.unsupported(file.name) : error);
        }
    }

    async function readInvoices(files) {
        const ids = [];
        state.tab = 'upload';
        show('source');
        state.upload = new AbortController();
        setUploading(true);
        try {
            for (const file of files) {
                const onProgress = percent => uploadProgress((ids.length * 100 + percent) / files.length);
                ids.push((await OmniApi.upload(file, { path: '/api/invoices/upload', onProgress, signal: state.upload.signal })).file_id);
            }
            location.href = OmniActions.link(OmniActions.all().find(action => action.id === 'invoices'), { files: ids });
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error, () => readInvoices(files));
        } finally {
            state.upload = null;
            setUploading(false);
        }
    }

    function isSupported(name) {
        return !OmniIntake.isArchive(name) && $('fileInput').accept.split(',').includes(`.${OmniFormats.extension(name)}`);
    }

    async function submitUrl() {
        const url = $('urlInput').value.trim();
        if (!url || state.upload) return;
        if (!/^https?:\/\//i.test(url)) return Toast.error(t('yt_invalid_url'));
        show('source');
        state.upload = new AbortController();
        $('uploadZone').classList.remove('hidden');
        $('urlZone').classList.add('hidden');
        setUploading(true, 'url_downloading');
        try {
            const data = await OmniApi.uploadLink(url, state.upload.signal);
            accept(data, data.filename);
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error, submitUrl);
        } finally {
            state.upload = null;
            setUploading(false);
        }
    }

    function accept(data, name, source) {
        state.file = { ...data, name };
        const extension = OmniFormats.extension(name);
        const choice = data.output_formats.includes(state.wanted) ? state.wanted : OmniFormats.preferred(data.group, data.output_formats, data.default_format, extension);
        renderFile(source);
        renderFormats(extension);
        selectFormat(choice);
        show('setup');
        $('convertBtn').focus({ preventScroll: true });
    }

    function renderFile(source) {
        $('fileName').textContent = state.file.name;
        renderFileType();
        $('fileIcon').innerHTML = OmniFormats.icon(state.file.group);
        $('fileIcon').classList.remove('has-thumb');
        if (source && state.file.group === 'image') imageThumb(source);
        if (source && state.file.group === 'video') videoThumb(source);
    }

    function renderFileType() {
        $('fileType').textContent = `${t(`file_type_${state.file.file_type}`)} · ${SizeSlider.formatSize(state.file.size)}`;
    }

    function useThumb(url) {
        const image = new Image();
        image.className = 'file-thumb';
        image.alt = '';
        image.addEventListener('load', () => {
            $('fileIcon').replaceChildren(image);
            $('fileIcon').classList.add('has-thumb');
            URL.revokeObjectURL(url);
        });
        image.addEventListener('error', () => URL.revokeObjectURL(url));
        image.src = url;
    }

    function imageThumb(source) {
        useThumb(URL.createObjectURL(source));
    }

    function videoThumb(source) {
        const video = document.createElement('video');
        const url = URL.createObjectURL(source);
        video.muted = true;
        video.preload = 'metadata';
        video.addEventListener('loadeddata', () => { video.currentTime = Math.min(1, video.duration / 2 || 0); });
        video.addEventListener('seeked', () => {
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 96;
            const scale = Math.max(96 / video.videoWidth, 96 / video.videoHeight);
            const width = video.videoWidth * scale;
            const height = video.videoHeight * scale;
            canvas.getContext('2d').drawImage(video, (96 - width) / 2, (96 - height) / 2, width, height);
            video.removeAttribute('src');
            video.load();
            URL.revokeObjectURL(url);
            useThumb(canvas.toDataURL());
        }, { once: true });
        video.addEventListener('error', () => URL.revokeObjectURL(url));
        video.src = url;
    }

    function formatButton(format, detailed) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = detailed ? 'format-option format-card' : 'format-option';
        button.dataset.format = format;
        button.setAttribute('role', 'radio');
        const name = document.createElement('span');
        name.className = 'format-name';
        name.textContent = OmniFormats.label(format);
        button.append(name);
        const description = detailed && OmniFormats.describe(format, state.file.group);
        if (description) {
            const hint = document.createElement('span');
            hint.className = 'format-hint';
            hint.textContent = description;
            button.append(hint);
        }
        button.addEventListener('click', () => selectFormat(format));
        return button;
    }

    function renderFormats(extension) {
        const { output_formats: formats, popular_formats: popular } = state.file;
        const main = popular.filter(format => format !== extension);
        const rest = formats.filter(format => !main.includes(format) && format !== extension);
        $('formatGrid').replaceChildren(...main.map(format => formatButton(format, true)));
        $('moreFormatGrid').replaceChildren(...rest.map(format => formatButton(format, false)));
        $('moreFormats').classList.toggle('hidden', !rest.length);
        $('moreFormats').open = false;
    }

    function selectFormat(format) {
        state.format = format;
        document.querySelectorAll('#formatSelection .format-option').forEach(button => {
            const active = button.dataset.format === format;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
            if (active && $('moreFormats').contains(button)) $('moreFormats').open = true;
        });
        showChoice();
        const video = state.file.group === 'video';
        $('videoOptions').classList.toggle('hidden', !(video && VIDEO_OUTPUTS.includes(format)));
        $('gifOptions').classList.toggle('hidden', !(video && format === 'gif'));
        $('ocrOptions').classList.toggle('hidden', !format.startsWith('ocr-'));
        if (format.startsWith('ocr-')) loadOcrEngines();
        $('speechOptions').classList.toggle('hidden', !isSpeech(format));
        if (isSpeech(format)) OmniSpeech.languageOptions($('speechLanguage'));
        $('translateOptions').classList.toggle('hidden', format !== 'translate');
        if (format === 'translate') showTranslation();
        $('pdfMore').classList.toggle('hidden', state.file.group !== 'pdf');
        $('pdfMore').querySelector('a').href = `/pdf?file=${encodeURIComponent(state.file.file_id)}&tool=convert`;
        renderConvertLabel();
    }

    function showChoice() {
        const before = state.choice;
        state.choice = OmniFormats.choice(state.file.group, state.format);
        $('choiceOptions').classList.toggle('hidden', !state.choice);
        if (!state.choice) return;
        const { name, label, select } = state.choice;
        if (before?.name === name) select.value = before.select.value;
        select.className = 'preset-dropdown';
        select.setAttribute('aria-labelledby', 'choiceLabel');
        i18n.set($('choiceLabel'), label);
        $('choiceBox').replaceChildren(select);
    }

    function renderConvertLabel() {
        if (state.format === 'translate') return i18n.set($('convertLabel'), 'convert_translate');
        i18n.set($('convertLabel'), 'convert_to_format', { format: OmniFormats.label(state.format) });
    }

    async function showTranslation() {
        const file = state.file;
        const box = $('translateOptions');
        try {
            const { byId } = await OmniSteps.load();
            if (state.file !== file || state.format !== 'translate') return;
            const given = state.translate?.values() || { target: byId.translate.options.target.values.includes(i18n.currentLang) ? i18n.currentLang : 'en' };
            state.translate = OmniSteps.translation(byId.translate, given, OmniFormats.extension(file.name));
            box.replaceChildren(state.translate.box);
            if (state.translate.read) offerLayout(box);
        } catch (error) {
            Toast.error(error.message);
        }
    }

    function options() {
        const format = state.format;
        if (format === 'translate') return state.translate?.values() || {};
        if (format.startsWith('ocr-')) return ocrValues();
        if (isSpeech(format)) return { speech_language: $('speechLanguage').value };
        if (state.choice) return { [state.choice.name]: state.choice.select.value };
        if (state.file.group !== 'video') return {};
        if (format === 'gif') {
            return { start: Number($('gifStart').value) || 0, max_duration: Number($('gifLength').value) || 10, width: Number($('gifWidth').value) };
        }
        return VIDEO_OUTPUTS.includes(format) ? { preset: $('presetSelect').value } : {};
    }

    async function convertTonight() {
        if (!state.file || !state.format) return;
        const invalid = $('formatSelection').querySelector('input:invalid');
        if (invalid && !invalid.closest('.hidden')) return invalid.reportValidity();
        try {
            if (isSpeech(state.format)) {
                show('progress');
                if (!await speechReady()) return show('setup');
            }
            const { starts_at: at } = await OmniApi.post('/api/convert', { file_id: state.file.file_id, output_format: state.format, options: options(), tonight: true, ui_language: i18n.currentLang }, 'err_conversion_failed');
            Toast.success(t('steps_waiting_text', { time: OmniSteps.time(at) }));
            OmniJobs.refresh();
            reset();
        } catch (error) {
            if (error instanceof JobCancelled) show('setup');
            else fail(error);
        } finally {
            state.jobId = null;
        }
    }

    async function convert() {
        if (!state.file || !state.format || $('convertBtn').closest('.hidden')) return;
        const invalid = $('formatSelection').querySelector('input:invalid');
        if (invalid && !invalid.closest('.hidden')) return invalid.reportValidity();
        show('progress');
        $('cancelConversion').disabled = false;
        conversionProgress(0, 'conv_status_starting');
        let cancelled = false;
        try {
            if (isSpeech(state.format) && !await speechReady()) return show('setup');
            const started = await OmniApi.post('/api/convert', {
                file_id: state.file.file_id, output_format: state.format, options: options(), ui_language: i18n.currentLang
            }, 'err_conversion_failed');
            state.jobId = started.job_id;
            OmniJobs.refresh();
            finish(await OmniApi.waitForJob(started.job_id, conversionProgress));
        } catch (error) {
            cancelled = error instanceof JobCancelled;
            if (cancelled) {
                show('setup');
                Toast.info(t('err_cancelled'));
            } else fail(error);
        } finally {
            state.jobId = null;
            OmniJobs.refresh();
        }
    }

    const layoutModels = OmniSpeech.model('ocr');

    async function renderLayout() {
        const format = state.format;
        const engine = $('ocrSelect').value || 'rapid';
        const shown = engine === 'rapid' && format !== 'ocr-pdf';
        $('ocrLayout').classList.toggle('hidden', !shown);
        if (!shown || state.layoutBusy) return;
        const found = await layoutModels.status().catch(() => null);
        if (!found || state.layoutBusy || state.format !== format) return;
        const tables = format === 'ocr-xlsx';
        const missing = tables ? 'ocr_layout_needed' : 'ocr_layout_missing';
        const kept = tables ? 'ocr_layout_tables' : $('useLLM').checked ? 'ocr_layout_corrected' : 'ocr_layout_ready';
        const tip = !found.ready && ['ocr-md', 'ocr-html', 'ocr-docx'].includes(format) && state.engines?.qwen?.available;
        $('ocrLayoutHint').textContent = [t(found.ready ? kept : missing), tip && t('ocr_tip_structure')].filter(Boolean).join(' ');
        i18n.set($('ocrLayoutButton'), 'ocr_layout_download', { size: OmniSpeech.size(found.size) });
        $('ocrLayoutButton').classList.toggle('hidden', found.ready);
    }

    async function offerLayout(box) {
        const found = await layoutModels.status().catch(() => null);
        if (!found || found.ready || !box.contains(state.translate.box)) return;
        const hint = document.createElement('p');
        hint.className = 'preset-hint';
        hint.setAttribute('role', 'status');
        i18n.set(hint, 'translate_layout');
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-ghost night-btn';
        i18n.set(button, 'ocr_layout_download', { size: OmniSpeech.size(found.size) });
        button.addEventListener('click', async () => {
            button.disabled = true;
            try {
                await layoutModels.ready(percent => { hint.textContent = `${t('ocr_model_loading')} ${percent}%`; });
                hint.remove();
                button.remove();
            } catch (error) {
                i18n.set(hint, 'translate_layout');
                button.disabled = false;
                if (error.code !== 'err_cancelled') Toast.error(t(error.code || 'err_page_model_download', error.details));
            }
        });
        const needed = () => [hint, button].forEach(node => node.classList.toggle('hidden', state.translate.values().output !== 'docx'));
        state.translate.box.addEventListener('change', needed);
        needed();
        box.append(hint, button);
    }

    async function downloadLayout() {
        if (state.layoutBusy) return;
        state.layoutBusy = true;
        $('ocrLayoutButton').disabled = true;
        try {
            await layoutModels.ready(percent => { $('ocrLayoutHint').textContent = `${t('ocr_model_loading')} ${percent}%`; });
        } catch (error) {
            if (error.code !== 'err_cancelled') Toast.error(t(error.code || 'err_page_model_download', error.details));
        }
        state.layoutBusy = false;
        $('ocrLayoutButton').disabled = false;
        renderOcr();
    }

    const isSpeech = format => format.startsWith('speech-');

    async function speechReady() {
        try {
            return await OmniSpeech.ready(percent => conversionProgress(percent, 'speech_model_loading'), id => { state.jobId = id; });
        } catch (error) {
            if (error.code === 'err_cancelled') throw new JobCancelled();
            throw new AppError({ key: error.code || 'err_speech_download', vars: error.details });
        }
    }

    function conversionProgress(percent, queued) {
        const { key, vars } = typeof queued === 'string' ? { key: queued } : queued || {};
        $('conversionPercentage').textContent = `${Math.round(percent)}%`;
        $('conversionFill').style.width = `${percent}%`;
        i18n.set($('conversionStatus'), key || statusKey(percent), vars);
    }

    function statusKey(progress) {
        if (progress < 15) return 'conv_status_preparing';
        if (progress < 95) return state.format === 'translate' ? 'conv_status_translating' : isSpeech(state.format || '') ? 'conv_status_listening' : 'conv_status_converting';
        return 'conv_status_finalizing';
    }

    function finish(result) {
        const jobId = result.job_id;
        $('outputFilename').textContent = [result.filename, SizeSlider.formatSize(result.output_size || 0)].join(' · ');
        $('downloadBtn').href = `/api/jobs/${jobId}/download`;
        const note = [result.ocr_info?.correction_failed && t('ocr_correction_failed'), OmniJobs.notes(result.notes)].filter(Boolean).join(' ');
        $('resultNote').classList.toggle('hidden', !note);
        $('resultNote').textContent = note;
        $('resultOcr').classList.toggle('hidden', !OmniJobs.unread(result.notes));
        show('result');
        focusNext($('downloadBtn'));
        OmniJobs.showReviews($('resultReviews'), result.reviews);
        OmniJobs.showNextSteps($('nextSteps'), jobId);
        OmniStats.record({
            jobId, kind: 'conversion', from: OmniFormats.extension(state.file.name), to: state.format === 'translate' ? OmniFormats.extension(result.filename) : OmniFormats.extensionOf(state.format),
            inputSize: result.input_size, outputSize: result.output_size
        });
    }

    function fail(error, again = null) {
        state.again = OmniApi.lost(error) ? again : null;
        const canRetry = Boolean(state.again) || Boolean(state.file) && !UNUSABLE.includes(error.key);
        error.show ? error.show($('errorText')) : i18n.set($('errorText'), 'err_conversion_failed');
        $('errorFormats').classList.toggle('hidden', !(['err_unsupported_ext', 'unsupported_format'].includes(error.key) || error.key?.startsWith('err_kind_')));
        $('tryAgain').classList.toggle('hidden', !canRetry);
        const scanned = error.key === 'err_pdf_no_text' && Boolean(state.file);
        $('errorOcr').classList.toggle('hidden', !scanned);
        if (scanned) $('tryAgain').classList.add('hidden');
        const damaged = DAMAGED.includes(error.key) && Boolean(state.file?.file_id);
        $('errorRepair').classList.toggle('hidden', !damaged);
        if (damaged) $('errorRepair').href = OmniApi.repairLink(state.file.file_id);
        $('errorAnother').classList.toggle('btn-primary', !canRetry && !damaged);
        $('errorAnother').classList.toggle('btn-ghost', canRetry || damaged);
        show('error');
        focusNext(scanned ? $('errorOcr') : damaged ? $('errorRepair') : canRetry ? $('tryAgain') : $('errorAnother'));
    }

    function chooseOcr() {
        const wanted = `ocr-${state.format}`;
        selectFormat(state.file.output_formats.includes(wanted) ? wanted : 'ocr-txt');
        show('setup');
    }

    function recognizeInstead() {
        chooseOcr();
        $('convertBtn').focus();
    }

    async function recognizeNow() {
        chooseOcr();
        await loadOcrEngines();
        convert();
    }

    $('errorOcr').addEventListener('click', recognizeInstead);
    $('resultOcr').addEventListener('click', recognizeNow);

    function reset() {
        state.file = null;
        state.format = null;
        show('source');
    }

    async function loadOcrEngines() {
        if (!state.engines) {
            state.engines = await OmniApi.request('/api/ocr/engines').catch(() => ({ rapid: { available: true } }));
        }
        const previous = $('ocrSelect').value || 'rapid';
        $('ocrSelect').replaceChildren(...['rapid', 'qwen'].map(id => {
            const available = Boolean(state.engines[id]?.available) && !(id === 'qwen' && state.format === 'ocr-xlsx');
            const option = new Option(t(`ocr_engine_${id}`) + (available ? '' : ` (${t('ocr_unavailable')})`), id);
            option.disabled = !available;
            return option;
        }));
        $('ocrSelect').value = state.engines[previous]?.available && state.format !== 'ocr-xlsx' ? previous : 'rapid';
        renderOcr();
    }

    function renderOcr() {
        const engine = $('ocrSelect').value;
        const correction = state.engines.correction || { available: false, reason: 'llm_offline' };
        const rapid = engine === 'rapid';
        const correctable = rapid && state.format !== 'ocr-xlsx';
        const hints = engine ? [t(`ocr_engine_${engine}_desc`)] : [];
        ['rapid', 'qwen'].forEach(id => {
            const info = state.engines[id];
            if (info && !info.available) hints.push(`${t(`ocr_engine_${id}`)}: ${t(`ocr_reason_${info.reason}`, { model: info.model || '' })}`);
        });
        $('ocrEngineHint').textContent = hints.join(' ');
        state.rapid ??= OcrRapidOptions.init(document.querySelector('#ocrOptions [data-ocr-rapid]'));
        state.rapid?.setVisible(rapid);

        $('useLLM').closest('.check-row').classList.toggle('hidden', !correctable);
        $('ocrCorrectHint').classList.toggle('hidden', !correctable);
        $('useLLM').disabled = !correction.available;
        if (!correction.available) $('useLLM').checked = false;
        $('ocrCorrectHint').textContent = correction.available
            ? t('ocr_ai_correction_desc') : t(`ocr_reason_${correction.reason}`, { model: correction.model || '' });

        $('ocrThemeContainer').classList.toggle('hidden', state.format !== 'ocr-html');
        renderLayout();
    }

    function ocrValues() {
        const engine = $('ocrSelect').value || 'rapid';
        const values = { ocr_engine: engine, use_llm: engine === 'rapid' && $('useLLM').checked };
        if (engine === 'rapid' && state.rapid) Object.assign(values, state.rapid.values());
        if (state.format === 'ocr-html') values.ocr_theme = $('ocrThemeSelect').value;
        return values;
    }

    OmniApi.request('/api/capabilities').then(found => { $('graphicsPreset').hidden = !found.graphics_encoder; }).catch(() => null);
    OmniIntake.init({ zone: $('uploadZone'), input: $('fileInput'), onFiles: takeFiles });
    OmniBatch.onClose(reset);
    OmniBatch.onChange(OmniStart.update);
    OmniStart.onFormat(chooseFormat);
    OmniApi.keep(() => [state.file?.file_id]);
    OmniShelf.hold(() => (state.file && ['setup', 'error'].includes(state.view) ? [{ id: state.file.file_id, name: state.file.name }] : []));

    document.querySelectorAll('#sourceTabs [data-tab]').forEach(button => button.addEventListener('click', () => switchTab(button.dataset.tab)));
    $('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') submitUrl(); });
    $('urlSubmit').addEventListener('click', submitUrl);
    $('cancelUpload').addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();
        state.upload?.abort();
    });
    $('addMoreFiles').addEventListener('click', () => $('fileInput').click());
    $('removeFile').addEventListener('click', reset);
    $('convertAnother').addEventListener('click', reset);
    $('errorAnother').addEventListener('click', reset);
    $('otherFormat').addEventListener('click', () => show('setup'));
    $('tryAgain').addEventListener('click', () => (state.again ? state.again() : show('setup')));
    $('convertBtn').addEventListener('click', convert);
    OmniSteps.offerNight($('convertTonight'), convertTonight);
    $('cancelConversion').addEventListener('click', e => {
        if (!state.jobId) return;
        e.currentTarget.disabled = true;
        i18n.set($('conversionStatus'), 'conv_status_cancelling');
        OmniApi.cancel(state.jobId);
    });
    $('ocrLayoutButton').addEventListener('click', downloadLayout);
    ['ocrSelect', 'useLLM'].forEach(id => $(id).addEventListener('change', renderOcr));
    document.addEventListener('keydown', e => { if (e.ctrlKey && e.key === 'Enter') convert(); });
    document.addEventListener('languagechange', () => {
        if (!state.file) return;
        const { format } = state;
        renderFileType();
        renderFormats(OmniFormats.extension(state.file.name));
        selectFormat(format);
    });

    OmniActions.announce();
    OmniBatch.prefer(state.wanted);
    OmniJobs.takeHandoff().then(data => { if (data) accept(data, data.filename); }).catch(fail);
})();
