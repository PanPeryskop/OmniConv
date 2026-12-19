(() => {
    const $ = id => document.getElementById(id);
    const VIDEO_OUTPUTS = ['mp4', 'webm', 'avi', 'mkv', 'mov'];
    const VIEWS = {
        source: ['sourceTabs', 'uploadZone'],
        setup: ['fileInfo', 'formatSelection'],
        progress: ['conversionProgress'],
        result: ['downloadSection'],
        error: ['errorMessage']
    };
    const UNUSABLE = ['err_file_missing', 'err_file_empty', 'err_pdf_damaged', 'err_office_damaged', 'err_document_empty', 'err_document_too_large', 'err_book_locked', 'err_speech_no_audio'];
    const state = { file: null, format: null, jobId: null, upload: null, engines: null, rapid: null, tab: 'upload' };

    function show(view) {
        Object.entries(VIEWS).forEach(([name, ids]) => ids.forEach(id => $(id).classList.toggle('hidden', name !== view)));
        $('urlZone').classList.add('hidden');
        if (view === 'source') switchTab(state.tab);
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

    async function selectFile(file) {
        if (state.upload) return;
        if (!isSupported(file.name)) return fail(OmniFormats.unsupported(file.name));
        state.upload = new AbortController();
        setUploading(true);
        try {
            const data = await OmniApi.upload(file, { onProgress: uploadProgress, signal: state.upload.signal });
            accept(data, file.name, file);
        } catch (error) {
            if (error instanceof JobCancelled) reset();
            else fail(error);
        } finally {
            state.upload = null;
            setUploading(false);
        }
    }

    function isSupported(name) {
        return $('fileInput').accept.split(',').includes(`.${OmniFormats.extension(name)}`);
    }

    async function submitUrl() {
        const url = $('urlInput').value.trim();
        if (!url || state.upload) return;
        if (!/^https?:\/\//i.test(url)) return Toast.error(t('yt_invalid_url'));
        const controller = state.upload = new AbortController();
        $('uploadZone').classList.remove('hidden');
        $('urlZone').classList.add('hidden');
        setUploading(true, 'url_downloading');
        try {
            const data = await OmniApi.post('/api/upload-url', { url }, 'err_url_failed');
            if (!controller.signal.aborted) accept(data, data.filename);
        } catch (error) {
            if (!controller.signal.aborted) fail(error);
        } finally {
            if (state.upload === controller) {
                state.upload = null;
                setUploading(false);
            }
        }
    }

    function accept(data, name, source) {
        state.file = { ...data, name };
        const extension = OmniFormats.extension(name);
        const choice = OmniFormats.preferred(data.group, data.output_formats, data.default_format, extension);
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
        const video = state.file.group === 'video';
        $('videoOptions').classList.toggle('hidden', !(video && VIDEO_OUTPUTS.includes(format)));
        $('gifOptions').classList.toggle('hidden', !(video && format === 'gif'));
        $('ocrOptions').classList.toggle('hidden', !format.startsWith('ocr-'));
        if (format.startsWith('ocr-')) loadOcrEngines();
        $('speechOptions').classList.toggle('hidden', !isSpeech(format));
        if (isSpeech(format)) OmniSpeech.languageOptions($('speechLanguage'));
        renderConvertLabel();
    }

    function renderConvertLabel() {
        i18n.set($('convertLabel'), 'convert_to_format', { format: OmniFormats.label(state.format) });
    }

    function options() {
        const format = state.format;
        if (format.startsWith('ocr-')) return ocrValues();
        if (isSpeech(format)) return { speech_language: $('speechLanguage').value };
        if (state.file.group !== 'video') return {};
        if (format === 'gif') {
            return { start: Number($('gifStart').value) || 0, max_duration: Number($('gifLength').value) || 10, width: Number($('gifWidth').value) };
        }
        return VIDEO_OUTPUTS.includes(format) ? { preset: $('presetSelect').value } : {};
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
                file_id: state.file.file_id, output_format: state.format, options: options()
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

    const isSpeech = format => format.startsWith('speech-');

    async function speechReady() {
        try {
            return await OmniSpeech.ready(percent => conversionProgress(percent, 'speech_model_loading'), id => { state.jobId = id; });
        } catch (error) {
            if (error.code === 'err_cancelled') throw new JobCancelled();
            throw new AppError({ key: error.code || 'err_speech_download', vars: error.details });
        }
    }

    function conversionProgress(percent, key) {
        $('conversionPercentage').textContent = `${Math.round(percent)}%`;
        $('conversionFill').style.width = `${percent}%`;
        i18n.set($('conversionStatus'), key || statusKey(percent));
    }

    function statusKey(progress) {
        if (progress < 15) return 'conv_status_preparing';
        if (progress < 95) return isSpeech(state.format || '') ? 'conv_status_listening' : 'conv_status_converting';
        return 'conv_status_finalizing';
    }

    function finish(result) {
        const jobId = result.job_id;
        $('outputFilename').textContent = [result.filename, SizeSlider.formatSize(result.output_size || 0)].join(' · ');
        $('downloadBtn').href = `/api/jobs/${jobId}/download`;
        const note = result.ocr_info?.correction_failed ? 'ocr_correction_failed' : result.ocr_info?.simple_layout ? 'simple_layout_note' : '';
        $('resultNote').classList.toggle('hidden', !note);
        if (note) i18n.set($('resultNote'), note);
        show('result');
        focusNext($('downloadBtn'));
        OmniJobs.showNextSteps($('nextSteps'), jobId);
        Toast.success(t('complete'));
        remember(result.filename);
        OmniStats.record({
            jobId, kind: 'conversion', from: OmniFormats.extension(state.file.name), to: OmniFormats.extensionOf(state.format),
            inputSize: result.input_size, outputSize: result.output_size
        });
    }

    function fail(error) {
        const canRetry = Boolean(state.file) && !UNUSABLE.includes(error.key);
        error.show ? error.show($('errorText')) : i18n.set($('errorText'), 'err_conversion_failed');
        $('errorFormats').classList.toggle('hidden', !['err_unsupported_ext', 'unsupported_format'].includes(error.key));
        $('tryAgain').classList.toggle('hidden', !canRetry);
        $('errorAnother').classList.toggle('btn-primary', !canRetry);
        $('errorAnother').classList.toggle('btn-ghost', canRetry);
        show('error');
        focusNext(canRetry ? $('tryAgain') : $('errorAnother'));
    }

    function reset() {
        state.file = null;
        state.format = null;
        $('fileInput').value = '';
        show('source');
    }

    async function loadOcrEngines() {
        if (!state.engines) {
            state.engines = await OmniApi.request('/api/ocr/engines').catch(() => ({ rapid: { available: true } }));
        }
        const previous = $('ocrSelect').value || 'rapid';
        $('ocrSelect').replaceChildren(...['rapid', 'qwen'].map(id => {
            const available = Boolean(state.engines[id]?.available);
            const option = new Option(t(`ocr_engine_${id}`) + (available ? '' : ` (${t('ocr_unavailable')})`), id);
            option.disabled = !available;
            return option;
        }));
        $('ocrSelect').value = state.engines[previous]?.available ? previous : 'rapid';
        renderOcr();
    }

    function renderOcr() {
        const engine = $('ocrSelect').value;
        const correction = state.engines.correction || { available: false, reason: 'llm_offline' };
        const rapid = engine === 'rapid';
        const hints = engine ? [t(`ocr_engine_${engine}_desc`)] : [];
        if (rapid && ['ocr-md', 'ocr-html', 'ocr-docx'].includes(state.format) && state.engines.qwen?.available) hints.push(t('ocr_tip_structure'));
        ['rapid', 'qwen'].forEach(id => {
            const info = state.engines[id];
            if (info && !info.available) hints.push(`${t(`ocr_engine_${id}`)}: ${t(`ocr_reason_${info.reason}`, { model: info.model || '' })}`);
        });
        $('ocrEngineHint').textContent = hints.join(' ');
        state.rapid ??= OcrRapidOptions.init(document.querySelector('#ocrOptions [data-ocr-rapid]'));
        state.rapid?.setVisible(rapid);

        $('useLLM').closest('.check-row').classList.toggle('hidden', !rapid);
        $('ocrCorrectHint').classList.toggle('hidden', !rapid);
        $('useLLM').disabled = !correction.available;
        if (!correction.available) $('useLLM').checked = false;
        $('ocrCorrectHint').textContent = correction.available
            ? t('ocr_ai_correction_desc') : t(`ocr_reason_${correction.reason}`, { model: correction.model || '' });

        const isHtml = state.format === 'ocr-html';
        const styled = isHtml && (!rapid || $('useLLM').checked);
        $('ocrThemeContainer').classList.toggle('hidden', !isHtml);
        $('ocrCssContainer').classList.toggle('hidden', !styled);
        $('ocrCssSliderContainer').classList.toggle('hidden', !styled || !$('ocrLimitCss').checked);
        $('ocrCssValueDisplay').textContent = t('ocr_css_chars', { count: Number($('ocrCssLength').value) });
    }

    function ocrValues() {
        const engine = $('ocrSelect').value || 'rapid';
        const values = { ocr_engine: engine, use_llm: engine === 'rapid' && $('useLLM').checked };
        if (engine === 'rapid' && state.rapid) Object.assign(values, state.rapid.values());
        if (state.format === 'ocr-html') values.ocr_theme = $('ocrThemeSelect').value;
        if ($('ocrLimitCss').checked && !$('ocrCssContainer').classList.contains('hidden')) {
            values.css_limit_enabled = true;
            values.css_limit_value = Number($('ocrCssLength').value);
        }
        return values;
    }

    function history() {
        try { return JSON.parse(localStorage.getItem('omniconv_history')) || []; } catch (e) { return []; }
    }

    function remember(outputFilename) {
        const items = history();
        items.unshift({
            inputName: state.file.name,
            inputFormat: OmniFormats.extension(state.file.name).toUpperCase() || '?',
            outputFormat: OmniFormats.extension(outputFilename).toUpperCase() || '?',
            outputFilename,
            type: state.file.group,
            timestamp: Date.now()
        });
        try { localStorage.setItem('omniconv_history', JSON.stringify(items.slice(0, 50))); } catch (e) {}
        renderHistory();
    }

    function timeAgo(timestamp) {
        const formatter = new Intl.RelativeTimeFormat(i18n.currentLang, { numeric: 'auto' });
        const minutes = Math.round((timestamp - Date.now()) / 60000);
        if (Math.abs(minutes) < 1) return t('just_now');
        if (Math.abs(minutes) < 60) return formatter.format(minutes, 'minute');
        if (Math.abs(minutes) < 1440) return formatter.format(Math.round(minutes / 60), 'hour');
        return formatter.format(Math.round(minutes / 1440), 'day');
    }

    function renderHistory() {
        const items = history().slice(0, 5);
        $('recentHistory').innerHTML = !items.length ? '' : `
            <div class="history-head">
                <h3 class="section-label">${escapeHtml(t('recent_conversions'))}</h3>
                <button type="button" class="btn btn-ghost jobs-clear" data-clear-history>${escapeHtml(t('settings_clear_data'))}</button>
            </div>
            <div class="history-list">${items.map(item => `
                <div class="history-item">
                    <div class="history-item-info">
                        <div class="history-item-icon">${OmniFormats.icon(item.type)}</div>
                        <span class="history-item-name">${escapeHtml(item.inputName)}</span>
                    </div>
                    <span class="history-item-badge">${escapeHtml(item.inputFormat)} → ${escapeHtml(item.outputFormat)}</span>
                    <span class="history-item-time">${escapeHtml(timeAgo(item.timestamp))}</span>
                </div>`).join('')}
            </div>`;
    }

    $('recentHistory').addEventListener('click', e => {
        if (!e.target.closest('[data-clear-history]')) return;
        try { localStorage.removeItem('omniconv_history'); } catch (error) {}
        renderHistory();
    });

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
    document.addEventListener('paste', e => {
        if (['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName) || state.file) return;
        const item = [...(e.clipboardData?.items || [])].find(entry => entry.kind === 'file');
        if (!item) return;
        e.preventDefault();
        selectFile(item.getAsFile());
    });

    document.querySelectorAll('#sourceTabs [data-tab]').forEach(button => button.addEventListener('click', () => switchTab(button.dataset.tab)));
    $('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') submitUrl(); });
    $('urlSubmit').addEventListener('click', submitUrl);
    $('cancelUpload').addEventListener('click', e => {
        e.preventDefault();
        e.stopPropagation();
        const viaLink = $('progressFill').classList.contains('indeterminate');
        state.upload?.abort();
        if (viaLink) {
            state.upload = null;
            setUploading(false);
            reset();
        }
    });
    $('removeFile').addEventListener('click', reset);
    $('convertAnother').addEventListener('click', reset);
    $('errorAnother').addEventListener('click', reset);
    $('otherFormat').addEventListener('click', () => show('setup'));
    $('tryAgain').addEventListener('click', () => show('setup'));
    $('convertBtn').addEventListener('click', convert);
    $('cancelConversion').addEventListener('click', e => {
        if (!state.jobId) return;
        e.currentTarget.disabled = true;
        i18n.set($('conversionStatus'), 'conv_status_cancelling');
        OmniApi.cancel(state.jobId);
    });
    ['ocrSelect', 'useLLM', 'ocrLimitCss'].forEach(id => $(id).addEventListener('change', renderOcr));
    $('ocrCssLength').addEventListener('input', renderOcr);
    document.addEventListener('keydown', e => { if (e.ctrlKey && e.key === 'Enter') convert(); });
    document.addEventListener('languagechange', () => {
        renderHistory();
        if (!state.file) return;
        const { format } = state;
        renderFileType();
        renderFormats(OmniFormats.extension(state.file.name));
        selectFormat(format);
    });

    renderHistory();
    OmniJobs.takeHandoff().then(data => { if (data) accept(data, data.filename); }).catch(fail);
})();
