const OmniBatch = (() => {
    const $ = id => document.getElementById(id);
    const MAX_FILES = 50;
    const PARALLEL = 2;
    const LEVELS = ['small', 'medium', 'large'];
    const PDF_LEVELS = { small: 'strong', medium: 'balanced', large: 'lossless' };
    const RATIOS = { small: 0.25, medium: 0.5, large: 0.75 };
    const MEGABYTE = 1048576;
    const compressing = $('batchArea').dataset.mode === 'compress';
    const COMPRESSIBLE = ['pdf', 'image', 'audio', 'video'];
    const GROUP_ORDER = ['pdf', 'word', 'slides', 'ebook', 'markdown', 'open', 'text', 'notebook', 'sheet', 'page', 'captions', 'image', 'drawing', 'audio', 'video', 'other'];
    const STATUS_ICONS = {
        processing: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>',
        done: '<svg viewBox="0 0 24 24" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
        error: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>'
    };
    const GIF_FIELDS = [
        { name: 'start', label: 'gif_start', value: 0, min: 0, step: 0.5 },
        { name: 'max_duration', label: 'gif_length', value: 10, min: 0.5, max: 60, step: 0.5 },
        { name: 'width', label: 'gif_width', value: 480, choices: [320, 480, 720, 1080] }
    ];
    const state = { items: [], wanted: null, formats: {}, options: {}, engines: null, capabilities: null, running: false, starting: false, stopped: false, collapsed: new Set(), nextId: 1, open: false, onClose: () => null, onChange: () => null };

    const ready = OmniApi.request('/api/capabilities').then(value => { state.capabilities = value; });

    function groupOf(name) {
        const extension = OmniFormats.extension(name);
        const groups = compressing ? COMPRESSIBLE : [...OmniFormats.GROUPS, ...OmniFormats.TRANSLATE_ONLY];
        return groups.find(group => state.capabilities[group]?.input.includes(extension)) || 'other';
    }

    function formatFor(group) {
        const capability = state.capabilities[group];
        if (!capability) return null;
        if (state.formats[group]) return state.formats[group];
        if (compressing) return 'medium';
        if (capability.output.includes(state.wanted)) return state.wanted;
        const present = new Set(state.items.filter(item => item.group === group).map(item => OmniFormats.extension(item.name).replace('jpeg', 'jpg')));
        const preferred = OmniFormats.preferred(group, capability.output, capability.default);
        return [preferred, ...capability.popular].find(format => !present.has(format)) || preferred;
    }

    function pending() {
        return state.items.filter(item => item.status !== 'done' && item.group !== 'other');
    }

    function addItem(values) {
        state.items.push({ id: state.nextId++, status: 'waiting', progress: 0, error: null, group: groupOf(values.name), ...values });
    }

    function open() {
        state.open = true;
        $('batchArea').classList.remove('hidden');
    }

    function addUploaded(entry) {
        open();
        ready.then(() => {
            addItem({ name: entry.name, size: entry.size, fileId: entry.file_id });
            render();
        }).catch(error => Toast.error(error.message));
    }

    async function addFiles(list) {
        if (state.running) return Toast.info(t('intake_busy'));
        open();
        try {
            await ready;
        } catch (error) {
            return Toast.error(error.message);
        }
        let left = 0;
        const unsupported = [];
        let reason = null;
        for (const given of list) {
            let file = given;
            if (!compressing && !OmniIntake.isArchive(file.name) && groupOf(file.name) === 'other') {
                try {
                    file = await OmniIntake.recognize(file);
                } catch (error) {
                    reason = OmniApi.lost(error) ? null : error.message;
                }
            }
            if (OmniIntake.isArchive(file.name)) {
                left += await addArchive(file);
            } else if (groupOf(file.name) === 'other') {
                unsupported.push(file.name);
            } else if (state.items.length >= MAX_FILES) {
                left += 1;
            } else {
                addItem({ name: file.name, size: file.size, file });
            }
        }
        if (unsupported.length === 1 && reason) Toast.warning(t('batch_unsupported_reason', { name: unsupported[0], reason }));
        else if (unsupported.length) Toast.warning(t('batch_unsupported', { names: unsupported.slice(0, 3).join(', ') + (unsupported.length > 3 ? '…' : '') }));
        if (left) Toast.warning(t('batch_limit', { count: left, max: MAX_FILES }));
        if (state.items.length) render();
        else clear();
    }

    async function addArchive(file) {
        const toast = Toast.info(t('batch_extracting', { name: file.name }), 0);
        try {
            const { files, skipped } = await OmniApi.upload(file, { path: '/api/upload-archive' });
            const room = Math.max(0, MAX_FILES - state.items.length);
            files.slice(0, room).forEach(entry => addItem({ name: entry.filename, size: entry.size, fileId: entry.file_id }));
            Toast.success(t('batch_extracted', { count: Math.min(room, files.length), name: file.name }));
            if (skipped) Toast.warning(t('batch_archive_skipped', { count: skipped, name: file.name }));
            return Math.max(0, files.length - room);
        } catch (error) {
            const reason = t('batch_extract_failed_reason', { name: file.name, reason: error.message });
            if (error.vars?.file_id) OmniApi.askRepair(reason, error.vars.file_id);
            else Toast.error(reason);
            return 0;
        } finally {
            Toast.dismiss(toast);
        }
    }

    function element(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text !== undefined) el.textContent = text;
        return el;
    }

    function renderSelect(group) {
        const select = element('select', 'file-group-select');
        const { popular, output } = state.capabilities[group];
        if (compressing) select.append(...LEVELS.map(level => new Option(t(`level_${level}`), level)));
        else [...new Set([...popular, ...output])].forEach(format => select.append(new Option(OmniFormats.label(format), format)));
        select.value = formatFor(group);
        select.disabled = state.running;
        select.setAttribute('aria-label', t(compressing ? 'batch_target_level' : 'batch_target_format', { group: t(`batch_group_${group}`) }));
        select.addEventListener('change', () => {
            state.formats[group] = select.value;
            state.items.filter(item => item.group === group && item.status === 'error').forEach(resetItem);
            render();
        });
        return select;
    }

    function chosen(group) {
        return state.options[`${group}:${formatFor(group)}`] ||= {};
    }

    function optionField(label, control, values, name, read) {
        const field = element('label', 'file-group-option');
        field.append(element('span', '', t(label)), control);
        control.disabled = state.running;
        control.addEventListener('change', () => {
            if (control.checkValidity()) values[name] = read();
            else control.reportValidity();
        });
        return field;
    }

    function listEngines(control, value) {
        control.replaceChildren(...['rapid', 'qwen'].map(id => {
            const available = Boolean(state.engines[id]?.available);
            const option = new Option(t(`ocr_engine_${id}`) + (available ? '' : ` (${t('ocr_unavailable')})`), id);
            option.disabled = !available;
            return option;
        }));
        control.value = value;
    }

    async function translateOptions(box, values, group) {
        try {
            const { byId } = await OmniSteps.load();
            values.target ??= byId.translate.options.target.values.includes(i18n.currentLang) ? i18n.currentLang : 'en';
            const { output } = byId.translate.options;
            const step = group === 'pdf' ? { ...byId.translate, options: { ...byId.translate.options, output: { ...output, values: output.values.filter(name => name !== 'picture') } } } : byId.translate;
            const { box: form } = OmniSteps.form(step, values, found => Object.assign(values, found), byId.translate.order.filter(name => !['target', 'language', 'glossary', ...(group === 'word' ? ['form'] : ['pdf', 'image'].includes(group) ? ['output'] : [])].includes(name)));
            form.querySelectorAll('select, input').forEach(field => { field.disabled = state.running; });
            box.replaceChildren(form);
        } catch (error) {
            Toast.error(error.message);
        }
    }

    function renderOptions(group, format) {
        const values = chosen(group);
        const box = element('div', 'file-group-options');
        const choice = OmniFormats.choice(group, format);
        if (choice) {
            const { name, label, select } = choice;
            select.className = 'file-group-control';
            values[name] ??= select.value;
            select.value = values[name];
            box.append(optionField(label, select, values, name, () => select.value));
        } else if (format === 'gif' && group === 'video') {
            box.append(...GIF_FIELDS.map(({ name, label, value, choices, ...limits }) => {
                const control = element(choices ? 'select' : 'input', 'file-group-control');
                if (choices) control.append(...choices.map(width => new Option(`${width} px`, width)));
                else Object.assign(control, { type: 'number', ...limits });
                values[name] ??= value;
                control.value = values[name];
                return optionField(label, control, values, name, () => Number(control.value));
            }));
        } else if (format.startsWith('speech-')) {
            const control = element('select', 'file-group-control');
            control.dataset.languages = $('speechLanguage').dataset.languages;
            OmniSpeech.languageOptions(control);
            values.speech_language ??= 'auto';
            control.value = values.speech_language;
            box.append(optionField('speech_language', control, values, 'speech_language', () => control.value));
        } else if (format.startsWith('ocr-')) {
            values.ocr_engine ??= 'rapid';
            if (!state.engines) {
                state.engines = { rapid: { available: true } };
                OmniApi.request('/api/ocr/engines').then(found => {
                    state.engines = found;
                    document.querySelectorAll('.file-group-engine').forEach(select => listEngines(select, select.value));
                }).catch(() => null);
            }
            const control = element('select', 'file-group-control file-group-engine');
            listEngines(control, values.ocr_engine);
            box.append(optionField('ocr_engine', control, values, 'ocr_engine', () => control.value));
        } else if (format === 'translate') translateOptions(box, values, group);
        else return null;
        return box;
    }

    function renderGroup(group, items) {
        const box = element('div', 'file-group');
        const collapsed = state.collapsed.has(group);
        box.classList.toggle('collapsed', collapsed);
        const header = element('div', 'file-group-header');
        const toggle = element('button', 'file-group-info');
        toggle.type = 'button';
        toggle.setAttribute('aria-expanded', !collapsed);
        toggle.innerHTML = `<span class="file-group-toggle"><svg viewBox="0 0 24 24" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg></span><span class="file-group-icon type-${group}">${OmniFormats.icon(group)}</span>`;
        toggle.append(element('span', 'file-group-title', t(`batch_group_${group}`)), element('span', 'file-group-count', items.length));
        toggle.addEventListener('click', () => {
            const now = !box.classList.toggle('collapsed');
            state.collapsed[now ? 'delete' : 'add'](group);
            toggle.setAttribute('aria-expanded', now);
        });
        header.append(toggle, group === 'other' ? element('span', 'queue-count', t('batch_no_conversion')) : renderSelect(group));
        const body = element('div', 'file-group-body');
        const options = group !== 'other' && !compressing && renderOptions(group, formatFor(group));
        if (options) body.append(options);
        body.append(...items.map(renderItem));
        box.append(header, body);
        return box;
    }

    function renderItem(item) {
        const row = element('div', 'file-item');
        row.dataset.id = item.id;
        const info = element('div', 'file-item-info');
        const names = element('div', 'file-item-text');
        names.append(element('span', 'file-item-name', item.name), element('span', 'file-item-size'));
        info.append(names);
        const actions = element('div', 'file-item-actions');
        row.append(info, element('span', 'file-item-status'), actions);
        updateItem(item, row);
        return row;
    }

    function updateItem(item, row = document.querySelector(`.file-item[data-id="${item.id}"]`)) {
        if (!row) return;
        const note = row.querySelector('.file-item-size');
        note.className = `file-item-size ${item.status === 'error' ? 'is-error' : ''}`;
        note.textContent = item.status === 'error' ? item.error
            : item.status === 'processing' ? `${t(item.phase)} ${Math.round(item.progress)}%`
            : item.status === 'done' ? [`${item.result} · ${compressing ? `${SizeSlider.formatSize(item.inputSize)} → ${SizeSlider.formatSize(item.resultSize)}` : SizeSlider.formatSize(item.resultSize)}`, OmniJobs.notes(item.notes)].filter(Boolean).join(' · ')
            : SizeSlider.formatSize(item.size);
        const status = row.querySelector('.file-item-status');
        status.className = `file-item-status ${item.status}`;
        status.innerHTML = STATUS_ICONS[item.status] || '';
        const actions = row.querySelector('.file-item-actions');
        actions.replaceChildren();
        if (item.status === 'done') {
            const link = element('a', 'btn btn-ghost btn-sm', t('jobs_download'));
            link.href = `/api/jobs/${item.jobId}/download`;
            link.download = '';
            const doubts = item.reviews.find(review => review.unsure);
            if (doubts) {
                const look = element('a', 'btn btn-ghost btn-sm', t('review_to_check', { count: doubts.unsure }));
                look.href = `/review/${encodeURIComponent(doubts.id)}`;
                actions.append(look);
            }
            actions.append(link);
        } else if (!state.running) {
            const remove = element('button', 'file-item-remove');
            remove.type = 'button';
            remove.title = t('remove_file');
            remove.setAttribute('aria-label', `${t('remove_file')}: ${item.name}`);
            remove.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
            remove.addEventListener('click', () => {
                state.items = state.items.filter(other => other !== item);
                if (state.items.length) render();
                else clear();
            });
            actions.append(remove);
        }
    }

    function render() {
        const failed = state.items.filter(item => item.status === 'error');
        const done = state.items.filter(item => item.status === 'done');
        const waiting = state.items.filter(item => item.status === 'waiting');
        const finished = !state.running && done.length + failed.length > 0 && !waiting.length;

        $('fileGroups').replaceChildren(...GROUP_ORDER.flatMap(group => {
            const items = state.items.filter(item => item.group === group);
            return items.length ? [renderGroup(group, items)] : [];
        }));
        i18n.set($('queueCount'), 'batch_file_count', { count: state.items.length });
        $('addFilesBtn').classList.toggle('hidden', state.running || state.items.length >= MAX_FILES);
        $('clearAllBtn').classList.toggle('hidden', state.running);
        $('batchActions').classList.toggle('hidden', state.running || !waiting.length);
        $('batchProgress').classList.toggle('hidden', !state.running);
        $('batchComplete').classList.toggle('hidden', !finished);
        if (finished) renderSummary(done, failed);
        if (state.running) renderProgress();
        state.onChange({ files: state.items.map(({ name, fileId }) => ({ name, id: fileId })), send, hidden: state.running });
    }

    async function send(onProgress) {
        const items = [...state.items];
        for (const [index, item] of items.entries()) {
            if (!item.fileId) item.fileId = (await OmniApi.upload(item.file, { onProgress: percent => onProgress((index + percent / 100) / items.length * 100) })).file_id;
        }
        return items.map(item => item.fileId);
    }

    function renderSummary(done, failed) {
        i18n.set($('batchHeading'), done.length ? 'all_done' : 'batch_failed_heading');
        i18n.set($('batchCompleteText'), compressing ? 'batch_compressed_text' : 'batch_complete_text', { done: done.length, count: state.items.length });
        $('batchResultIcon').classList.toggle('is-error', !done.length);
        $('downloadAllBtn').classList.toggle('hidden', !done.length);
        $('downloadAllBtn').href = OmniJobs.zipUrl(done.map(item => item.jobId));
        $('retryFailed').classList.toggle('hidden', !failed.length);
    }

    function renderProgress() {
        const active = state.items.filter(item => item.inRun);
        const finished = active.filter(item => ['done', 'error'].includes(item.status)).length;
        const total = active.reduce((sum, item) => sum + (['done', 'error'].includes(item.status) ? 100 : item.progress), 0);
        $('batchProgressCount').textContent = `${finished} / ${active.length}`;
        $('batchProgressBar').style.width = `${active.length ? total / active.length : 0}%`;
    }

    function resetItem(item) {
        Object.assign(item, { status: 'waiting', progress: 0, error: null, jobId: null });
    }

    function progress(item, phase, percent) {
        Object.assign(item, { phase, progress: percent });
        updateItem(item);
        renderProgress();
    }

    function compression(item, level) {
        const values = { file_id: item.fileId, target_size_mb: item.size * RATIOS[level] / MEGABYTE };
        return item.group === 'pdf' ? { ...values, mode: PDF_LEVELS[level] } : values;
    }

    async function convert(item) {
        const format = formatFor(item.group);
        item.status = 'processing';
        try {
            if (!compressing && OmniFormats.extension(item.name) === format) throw new AppError({ key: 'batch_same_format', vars: { format: OmniFormats.label(format) } });
            if (!item.fileId) {
                progress(item, 'uploading', 0);
                item.controller = new AbortController();
                const uploaded = await OmniApi.upload(item.file, {
                    signal: item.controller.signal,
                    onProgress: percent => progress(item, 'uploading', percent * 0.3)
                });
                item.fileId = uploaded.file_id;
            }
            if (state.stopped) throw new JobCancelled();
            const working = compressing ? 'status_compressing' : format === 'translate' ? 'conv_status_translating' : 'conv_status_converting';
            progress(item, working, 30);
            const job = compressing
                ? await OmniApi.post('/api/compress', compression(item, format), 'err_compress_failed')
                : await OmniApi.post('/api/convert', { file_id: item.fileId, output_format: format, options: chosen(item.group), ui_language: i18n.currentLang }, 'err_conversion_failed');
            item.jobId = job.job_id;
            if (state.stopped) OmniApi.cancel(item.jobId);
            OmniJobs.refresh();
            const result = await OmniApi.waitForJob(job.job_id, (percent, queued) => progress(item, queued?.key || working, 30 + percent * 0.7));
            Object.assign(item, { status: 'done', result: result.filename, resultSize: result.output_size || 0, notes: result.notes, reviews: result.reviews || [], inputSize: result.input_size || item.size });
            OmniStats.record({
                jobId: job.job_id, kind: compressing ? 'compression' : 'conversion', from: OmniFormats.extension(item.name),
                to: compressing ? OmniFormats.extension(result.filename) : format === 'translate' ? OmniFormats.extension(result.filename) : OmniFormats.extensionOf(format),
                inputSize: result.input_size, outputSize: result.output_size
            });
        } catch (error) {
            if (error instanceof JobCancelled) resetItem(item);
            else {
                if (error.key === 'err_file_missing' && item.file) item.fileId = null;
                Object.assign(item, { status: 'error', error: error.message });
            }
        } finally {
            item.controller = null;
            updateItem(item);
            renderProgress();
        }
    }

    async function speechReady(queue) {
        if (compressing || !queue.some(item => formatFor(item.group).startsWith('speech-'))) return true;
        try {
            return await OmniSpeech.ready(percent => {
                $('batchProgress').classList.remove('hidden');
                $('batchActions').classList.add('hidden');
                $('batchProgressCount').textContent = `${t('speech_model_loading')} ${percent}%`;
                $('batchProgressBar').style.width = `${percent}%`;
            }, id => { state.modelJob = id; });
        } catch (error) {
            if (error.code === 'err_cancelled') Toast.info(t('err_cancelled'));
            else Toast.error(t(error.code || 'err_speech_download', error.details));
            return false;
        } finally {
            state.modelJob = null;
            render();
        }
    }

    async function start() {
        if (state.running || state.starting) return;
        const queue = pending();
        if (!queue.length) return;
        state.starting = true;
        const allowed = await speechReady(queue);
        state.starting = false;
        if (!allowed) return;
        state.running = true;
        state.stopped = false;
        state.items.forEach(item => { item.inRun = queue.includes(item); });
        queue.forEach(resetItem);
        $('stopBatch').disabled = false;
        render();
        const worker = async () => {
            while (queue.length && !state.stopped) await convert(queue.shift());
        };
        await Promise.all(Array.from({ length: PARALLEL }, worker));
        state.running = false;
        OmniJobs.refresh();
        render();
        if (state.stopped) Toast.info(t('err_cancelled'));
    }

    function stop() {
        if (state.modelJob) return OmniSpeech.cancel(state.modelJob).catch(error => Toast.error(t(error.code)));
        state.stopped = true;
        $('stopBatch').disabled = true;
        state.items.filter(item => item.status === 'processing').forEach(item => {
            if (item.controller) item.controller.abort();
            else if (item.jobId) OmniApi.cancel(item.jobId);
        });
    }

    function clear() {
        state.items = [];
        state.formats = {};
        state.options = {};
        state.collapsed.clear();
        state.open = false;
        $('batchArea').classList.add('hidden');
        state.onClose();
    }

    $('addFilesBtn').addEventListener('click', () => $('fileInput').click());
    $('clearAllBtn').addEventListener('click', clear);
    $('batchAnother').addEventListener('click', clear);
    $('startBatchBtn').addEventListener('click', start);
    $('retryFailed').addEventListener('click', start);
    $('stopBatch').addEventListener('click', stop);
    window.addEventListener('beforeunload', e => { if (state.running) e.preventDefault(); });
    document.addEventListener('languagechange', () => { if (state.items.length) render(); });
    OmniApi.keep(() => state.items.map(item => item.fileId));

    return { add: addFiles, addUploaded, isOpen: () => state.open, prefer: format => { state.wanted = format; }, onClose: action => { state.onClose = action; }, onChange: action => { state.onChange = action; } };
})();
