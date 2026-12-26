(() => {
    const $ = id => document.getElementById(id);
    const API = '/api/youtube';
    const MP3_FORMAT = 'bestaudio/best';
    const SECTIONS = ['inputSection', 'videoInfo', 'statusArea', 'resultSection', 'errorSection'];
    const state = { url: '', info: null, format: null, request: null, jobId: null, watcher: null };

    function show(id) {
        SECTIONS.forEach(section => $(section).classList.toggle('hidden', section !== id));
    }

    function isWebUrl(text) {
        return /^https?:\/\/\S+$/i.test(text);
    }

    function readUrl() {
        const url = $('urlInput').value.trim();
        if (!url) Toast.warning(t('yt_enter_url'));
        else if (!isWebUrl(url)) Toast.warning(t('yt_invalid_url'));
        else return url;
        return null;
    }

    function busy(active) {
        ['fetchBtn', 'quickMp3Btn', 'urlInput'].forEach(id => { $(id).disabled = active; });
        i18n.set($('fetchLabel'), active ? 'yt_loading' : 'yt_get_info');
    }

    async function fetchInfo() {
        const url = readUrl();
        if (!url || $('fetchBtn').disabled) return;
        state.url = url;
        state.request = null;
        busy(true);
        try {
            state.info = await MediaJob.call(`${API}/info`, { url });
            renderInfo();
            show('videoInfo');
        } catch (error) {
            fail(error);
        } finally {
            busy(false);
        }
    }

    function renderInfo() {
        const info = state.info;
        MediaJob.setThumbnail($('thumbnail'), info.thumbnail);
        if (info.title) MediaJob.setRaw($('videoTitle'), info.title);
        else i18n.set($('videoTitle'), 'yt_unknown_title');
        $('videoUploader').textContent = info.uploader || '';
        $('videoDuration').textContent = MediaJob.formatDuration(info.duration);
        const named = info.platform && info.platform !== 'other';
        $('platformBadge').classList.toggle('hidden', !named);
        $('platformBadge').textContent = named ? info.platform : '';
        $('playlistInfo').classList.toggle('hidden', !info.is_playlist);
        if (info.is_playlist) {
            const count = info.playlist_count || info.entries?.length;
            i18n.set($('playlistCount'), count ? 'yt_playlist_count' : 'yt_playlist_count_unknown', count ? { count } : undefined);
        }
        renderFormats(info.is_playlist ? [] : info.formats || []);
    }

    function formatButton(id, label, detail) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'format-option';
        button.dataset.format = id;
        button.setAttribute('role', 'radio');
        button.append(label);
        if (detail) button.append(Object.assign(document.createElement('small'), { textContent: detail }));
        button.addEventListener('click', () => selectFormat(id));
        return button;
    }

    function renderFormats(formats) {
        const seen = new Set();
        const buttons = [];
        formats.forEach(format => {
            const label = format.resolution || format.note || format.ext || t('yt_unknown_format');
            if (seen.has(label)) return;
            seen.add(label);
            buttons.push(formatButton(format.format_id || 'best', label, format.filesize ? SizeSlider.formatSize(format.filesize) : ''));
        });
        if (!buttons.length) buttons.push(formatButton('best', t('yt_best_quality')));
        if (!formats.some(format => format.format_id === MP3_FORMAT)) buttons.push(formatButton(MP3_FORMAT, 'MP3'));
        $('formatOptions').replaceChildren(...buttons);
        selectFormat(buttons[0].dataset.format);
    }

    function selectFormat(id) {
        state.format = id;
        $('formatOptions').querySelectorAll('button').forEach(button => {
            const active = button.dataset.format === id;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
    }

    function startDownload() {
        const { info, format, url } = state;
        download({
            url,
            format_id: format,
            is_playlist: Boolean(info?.is_playlist && $('playlistCheckbox').checked),
            title: info?.title || '',
            label: format === MP3_FORMAT ? 'mp3' : info?.formats?.find(item => item.format_id === format)?.resolution || ''
        });
    }

    function quickMp3() {
        const url = readUrl();
        if (!url) return;
        state.url = url;
        state.info = null;
        download({ url, format_id: MP3_FORMAT, is_playlist: false, title: '', label: 'mp3' });
    }

    async function download(request) {
        Object.assign(state, { request, jobId: null, cancelled: false });
        show('statusArea');
        MediaJob.setRing(0);
        $('speedText').textContent = '';
        $('cancelDownload').disabled = false;
        i18n.set($('statusText'), request.label === 'mp3' ? 'yt_status_mp3' : 'yt_status_starting');
        try {
            const started = await MediaJob.call(`${API}/download`, request);
            state.jobId = started.job_id;
            if (state.cancelled) MediaJob.cancel(API, state.jobId);
            OmniJobs.refresh();
            state.watcher = MediaJob.watch(API, started.job_id, renderStatus);
            finish(await state.watcher.promise);
        } catch (error) {
            if (error.category === 'cancelled') {
                Toast.info(t('err_cancelled'));
                show(state.info ? 'videoInfo' : 'inputSection');
            } else fail(error);
        } finally {
            OmniJobs.refresh();
        }
    }

    function renderStatus(job) {
        MediaJob.setRing(job.progress);
        const key = { processing: 'yt_status_processing', queued: 'yt_status_queued' }[job.status_text]
            || (job.status === 'pending' ? 'yt_status_waiting' : null);
        if (job.status_text === 'queued' && job.queue_position) i18n.set($('statusText'), 'yt_status_queue_position', { position: job.queue_position });
        else if (key) i18n.set($('statusText'), key);
        else if (job.status_text) MediaJob.setRaw($('statusText'), job.status_text);
        else i18n.set($('statusText'), 'yt_status_downloading');
        const eta = MediaJob.formatTime(job.eta);
        $('speedText').textContent = [
            job.speed ? `${SizeSlider.formatSize(job.speed)}/s` : '',
            eta ? t('yt_remaining', { time: eta }) : ''
        ].filter(Boolean).join(' · ');
    }

    function finish(job) {
        $('resultFilename').textContent = job.filename || '';
        const missing = job.missing || [];
        $('missingFilms').classList.toggle('hidden', !missing.length);
        i18n.set($('missingTitle'), 'yt_missing', { count: missing.length, total: job.wanted || 0 });
        $('missingList').replaceChildren(...missing.map(film => Object.assign(document.createElement('li'), { textContent: `${film.number}. ${film.title}` })));
        $('resultDownloadBtn').href = `${API}/download-file/${state.jobId}`;
        $('smartRenameBtn').classList.remove('hidden');
        $('smartRenameBtn').disabled = false;
        i18n.set($('renameLabel'), 'yt_ai_rename');
        show('resultSection');
        OmniJobs.showNextSteps($('nextSteps'), state.jobId);
    }

    function fail(error) {
        const text = $('errorText');
        if (MediaJob.CATEGORIES.includes(error.category)) i18n.set(text, `yt_err_${error.category}`);
        else if (error.message) MediaJob.setRaw(text, error.message);
        else i18n.set(text, 'yt_failed');
        const hint = { auth: 'yt_hint_auth', age_restricted: 'yt_hint_auth', rate_limited: 'yt_hint_rate_limited' }[error.category];
        $('errorHint').classList.toggle('hidden', !hint);
        if (hint) i18n.set($('errorHintText'), hint);
        $('retryBtn').classList.toggle('hidden', error.retry === false);
        show('errorSection');
    }

    function retry() {
        if (state.request) return download(state.request);
        show('inputSection');
        fetchInfo();
    }

    function reset() {
        state.watcher?.stop();
        Object.assign(state, { url: '', info: null, format: null, request: null, jobId: null, watcher: null });
        $('urlInput').value = '';
        show('inputSection');
        $('urlInput').focus();
    }

    async function rename() {
        const button = $('smartRenameBtn');
        button.disabled = true;
        i18n.set($('renameLabel'), 'yt_thinking');
        try {
            const data = await MediaJob.call(`${API}/smart-rename/${state.jobId}`);
            $('resultFilename').textContent = data.new_name;
            button.classList.add('hidden');
            Toast.success(t('yt_renamed'));
        } catch (error) {
            Toast.error(error.message || t('yt_rename_failed'));
            button.disabled = false;
            i18n.set($('renameLabel'), 'yt_ai_rename');
        }
    }

    function useUrl(url) {
        if (!isWebUrl(url) || !$('statusArea').classList.contains('hidden')) return;
        $('urlInput').value = url;
        show('inputSection');
        fetchInfo();
    }

    document.addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('text/uri-list')) e.preventDefault(); });
    document.addEventListener('drop', e => {
        e.preventDefault();
        useUrl((e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text')).trim());
    });
    document.addEventListener('paste', e => {
        if (!['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) useUrl(e.clipboardData.getData('text').trim());
    });
    $('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') fetchInfo(); });
    $('fetchBtn').addEventListener('click', fetchInfo);
    $('quickMp3Btn').addEventListener('click', quickMp3);
    $('downloadBtn').addEventListener('click', startDownload);
    $('backBtn').addEventListener('click', () => show('inputSection'));
    $('cancelDownload').addEventListener('click', e => {
        e.currentTarget.disabled = true;
        i18n.set($('statusText'), 'conv_status_cancelling');
        state.cancelled = true;
        if (state.jobId) MediaJob.cancel(API, state.jobId);
    });
    $('retryBtn').addEventListener('click', retry);
    $('smartRenameBtn').addEventListener('click', rename);
    ['anotherBtn', 'otherUrlBtn'].forEach(id => $(id).addEventListener('click', reset));

    const passed = new URLSearchParams(location.search).get('url');
    if (passed) useUrl(passed);
})();
