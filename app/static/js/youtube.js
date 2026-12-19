(() => {
    const $ = id => document.getElementById(id);
    const API = '/api/youtube';
    const HISTORY_KEY = 'omni_history';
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
        $('thumbnail').classList.toggle('hidden', !info.thumbnail);
        if (info.thumbnail) $('thumbnail').src = info.thumbnail;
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
        if (key) i18n.set($('statusText'), key);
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
        $('resultDownloadBtn').href = `${API}/download-file/${state.jobId}`;
        $('smartRenameBtn').classList.remove('hidden');
        $('smartRenameBtn').disabled = false;
        i18n.set($('renameLabel'), 'yt_ai_rename');
        show('resultSection');
        OmniJobs.showNextSteps($('nextSteps'), state.jobId);
        Toast.success(t('yt_complete'));
        remember(state.info?.title || job.filename || 'Audio', state.url, state.info?.platform || (state.request.label === 'mp3' ? 'MP3' : ''));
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

    function history() {
        try { return JSON.parse(localStorage.getItem(HISTORY_KEY)) || []; } catch (e) { return []; }
    }

    function remember(title, url, platform) {
        const items = [{ title, url, platform, date: new Date().toLocaleDateString(i18n.currentLang) }, ...history().filter(item => item.url !== url)];
        try { localStorage.setItem(HISTORY_KEY, JSON.stringify(items.slice(0, 5))); } catch (e) {}
        renderHistory();
    }

    function renderHistory() {
        const items = history().filter(item => isWebUrl(item.url));
        $('recentHistoryContainer').innerHTML = !items.length ? '' : `
            <div class="history-head">
                <h3 class="section-label">${escapeHtml(t('yt_recent_downloads'))}</h3>
                <button type="button" class="btn btn-ghost jobs-clear" data-clear-history>${escapeHtml(t('settings_clear_data'))}</button>
            </div>
            <div class="history-list">${items.map((item, index) => `
                <div class="history-item">
                    <span class="history-item-name">${escapeHtml(item.title)}</span>
                    <span class="history-item-time">${escapeHtml([item.date, item.platform].filter(Boolean).join(' · '))}</span>
                    <button type="button" class="btn btn-ghost btn-sm" data-again="${index}">${escapeHtml(t('yt_again'))}</button>
                    <a class="btn btn-ghost btn-sm" href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(t('yt_open'))}</a>
                </div>`).join('')}
            </div>`;
        $('recentHistoryContainer').querySelectorAll('[data-again]').forEach(button => button.addEventListener('click', () => {
            useUrl(items[button.dataset.again].url);
        }));
    }

    $('recentHistoryContainer').addEventListener('click', e => {
        if (!e.target.closest('[data-clear-history]')) return;
        try { localStorage.removeItem(HISTORY_KEY); } catch (error) {}
        renderHistory();
    });

    function useUrl(url) {
        if (!isWebUrl(url) || !$('statusArea').classList.contains('hidden')) return;
        $('urlInput').value = url;
        show('inputSection');
        fetchInfo();
    }

    document.addEventListener('dragover', e => e.preventDefault());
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
    document.addEventListener('languagechange', renderHistory);

    renderHistory();
    const passed = new URLSearchParams(location.search).get('url');
    if (passed) useUrl(passed);
})();
