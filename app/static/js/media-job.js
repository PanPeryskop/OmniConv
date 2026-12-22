const MediaJob = (() => {
    const POLL_MS = 1000;
    const MAX_POLL_MS = 8000;
    const MAX_FAILED_POLLS = 40;
    const RING = 339.292;
    const CATEGORIES = [
        'auth', 'geo_blocked', 'age_restricted', 'rate_limited', 'private', 'not_found',
        'network', 'unsupported', 'format_error', 'invalid_url', 'disk_full', 'cancelled'
    ];

    class MediaError extends Error {
        constructor(message, category = 'unknown', retry = true) {
            super(message || '');
            this.category = category;
            this.retry = retry;
        }
    }

    async function call(path, body) {
        let data;
        try {
            const response = await fetch(path, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body || {})
            });
            data = await response.json();
        } catch (e) {
            throw new MediaError(t('err_connection'), 'connection');
        }
        if (!data.success) {
            const message = typeof data.error === 'object' ? data.error?.message : data.error;
            throw new MediaError(message, data.category, data.retry_possible !== false);
        }
        return data.data;
    }

    function watch(base, jobId, onUpdate) {
        let timer = null;
        let stopped = false;
        const promise = new Promise((resolve, reject) => {
            let failures = 0;
            async function poll() {
                let job = null;
                try {
                    const response = await fetch(`${base}/status/${jobId}`, { cache: 'no-store' });
                    job = (await response.json()).data;
                    if (response.status === 404) return reject(new MediaError(t('err_file_missing'), 'missing'));
                    failures = 0;
                } catch (e) {
                    failures += 1;
                    if (failures >= MAX_FAILED_POLLS) return reject(new MediaError(t('err_connection'), 'connection'));
                }
                if (stopped) return;
                if (job?.status === 'completed') return resolve(job);
                if (job?.status === 'cancelled') return reject(new MediaError('', 'cancelled', true));
                if (job?.status === 'error') return reject(new MediaError(job.error, job.category, job.retry_possible !== false));
                if (job) onUpdate(job);
                timer = setTimeout(poll, Math.min(POLL_MS * 2 ** Math.min(failures, 3), MAX_POLL_MS));
            }
            timer = setTimeout(poll, POLL_MS / 2);
        });
        return {
            promise,
            stop() {
                stopped = true;
                clearTimeout(timer);
            }
        };
    }

    function setRing(percent) {
        const value = Math.max(0, Math.min(100, Math.round(percent || 0)));
        document.getElementById('progressPercent').textContent = `${value}%`;
        document.getElementById('progressCircle').style.strokeDashoffset = RING * (1 - value / 100);
    }

    function formatTime(seconds) {
        if (!seconds || Number.isNaN(seconds)) return '';
        if (seconds < 60) return `${Math.ceil(seconds)} s`;
        if (seconds < 3600) return `${Math.ceil(seconds / 60)} min`;
        return `${Math.floor(seconds / 3600)} h ${Math.ceil((seconds % 3600) / 60)} min`;
    }

    function formatDuration(seconds) {
        if (!seconds || Number.isNaN(seconds)) return '';
        const h = Math.floor(seconds / 3600);
        const m = Math.floor((seconds % 3600) / 60);
        const s = String(Math.floor(seconds % 60)).padStart(2, '0');
        return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
    }

    function setRaw(el, text) {
        delete el.dataset.i18n;
        delete el.dataset.i18nVars;
        el.textContent = text;
    }

    function setThumbnail(image, url) {
        image.hidden = !url;
        image.onerror = () => { image.hidden = true; };
        if (url) image.src = `/api/thumbnail?url=${encodeURIComponent(url)}`;
        else image.removeAttribute('src');
    }

    return { setThumbnail,
        CATEGORIES, MediaError, call, watch, setRing, formatTime, formatDuration, setRaw,
        cancel: (base, jobId) => call(`${base}/cancel/${jobId}`).catch(() => null)
    };
})();
