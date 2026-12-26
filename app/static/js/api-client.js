const loadScript = (() => {
    const loading = new Map();
    return name => {
        if (!loading.has(name)) {
            loading.set(name, new Promise((resolve, reject) => {
                const script = document.createElement('script');
                script.src = document.documentElement.dataset[name];
                script.onload = () => resolve();
                script.onerror = () => {
                    loading.delete(name);
                    script.remove();
                    reject(new Error(name));
                };
                document.head.append(script);
            }));
        }
        return loading.get(name);
    };
})();

class AppError extends Error {
    constructor({ key = null, vars = null, message = null } = {}) {
        super(message || (key ? t(key, vars) : t('err_generic')));
        this.key = key;
        this.vars = vars;
    }

    show(el) {
        if (this.key) i18n.set(el, this.key, this.vars);
        else {
            delete el.dataset.i18n;
            delete el.dataset.i18nVars;
            el.textContent = this.message;
        }
    }
}

class JobCancelled extends AppError {
    constructor() {
        super({ key: 'err_cancelled' });
    }
}

const OmniApi = (() => {
    const POLL_MS = 1500;
    const FIRST_POLL_MS = 300;
    const TASK_POLL_MS = 500;
    const MAX_FAILED_POLLS = 20;
    const KEEP_MS = 10 * 60 * 1000;
    const TYPE_KEYS = {
        NotFoundError: 'err_file_missing',
        NoFileError: 'err_no_file',
        FileTooLargeError: 'err_too_large',
        UnsupportedError: 'unsupported_compress',
        BusyError: 'err_busy'
    };
    const watchers = new Map();
    let socket = null;

    const lost = error => ['err_upload_failed', 'err_connection'].includes(error.key || error.code);

    function toError(error, fallbackKey = 'err_generic') {
        const key = error?.code || TYPE_KEYS[error?.type];
        if (key && key in translations.en) return new AppError({ key, vars: error.details || null });
        if (error?.message) return new AppError({ message: error.message });
        return new AppError({ key: fallbackKey });
    }

    async function connect() {
        await loadScript('socket');
        if (socket) return;
        socket = io();
        ['conversion_progress', 'conversion_complete', 'conversion_error'].forEach(name => {
            socket.on(name, data => {
                watchers.get(data.job_id)?.(name === 'conversion_progress' ? data.progress : null);
                if (name !== 'conversion_progress' && typeof OmniJobs !== 'undefined') OmniJobs.refresh();
            });
        });
    }

    async function request(path, { method = 'GET', body, fallbackKey, signal } = {}) {
        let response;
        let data;
        try {
            response = await fetch(path, {
                method,
                signal,
                cache: 'no-store',
                headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
                body: body === undefined ? undefined : JSON.stringify(body)
            });
            data = await response.json();
        } catch (e) {
            if (signal?.aborted) throw new JobCancelled();
            throw new AppError({ key: 'err_connection' });
        }
        if (!data.success) throw toError(data.error, fallbackKey);
        return data.data;
    }

    async function send(path, form) {
        let data;
        try {
            data = await (await fetch(path, { method: 'POST', body: form })).json();
        } catch (e) {
            throw new AppError({ key: 'err_connection' });
        }
        if (!data.success) throw toError(data.error);
        return data.data;
    }

    const repairLink = fileId => `/repair?${new URLSearchParams({ file: fileId, start: 1 })}`;

    function askRepair(message, fileId) {
        Toast.ask(message, [
            { label: t('repair_try'), primary: true, run: () => { location.href = repairLink(fileId); } },
            { label: t('close'), run: () => null }
        ]);
    }

    function upload(file, { path = '/api/upload', onProgress, signal } = {}) {
        return new Promise((resolve, reject) => {
            const form = new FormData();
            form.append('file', file);
            const xhr = new XMLHttpRequest();
            const abort = () => xhr.abort();
            signal?.addEventListener('abort', abort);
            xhr.open('POST', path);
            xhr.upload.addEventListener('progress', e => {
                if (e.lengthComputable) onProgress?.(e.loaded / e.total * 100);
            });
            xhr.addEventListener('load', () => {
                let body = null;
                try { body = JSON.parse(xhr.responseText); } catch (e) {}
                if (body?.success) resolve(body.data);
                else if (body) reject(toError(body.error, 'err_upload_failed'));
                else reject(new AppError({ key: xhr.status === 413 ? 'err_too_large' : 'err_upload_failed' }));
            });
            xhr.addEventListener('error', () => reject(new AppError({ key: 'err_upload_failed' })));
            xhr.addEventListener('abort', () => reject(new JobCancelled()));
            xhr.addEventListener('loadend', () => signal?.removeEventListener('abort', abort));
            xhr.send(form);
        });
    }

    function waitForJob(jobId, onProgress) {
        connect().catch(() => null);
        return new Promise((resolve, reject) => {
            let timer = null;
            let failures = 0;
            let busy = false;
            let settled = false;

            function settle(action, value) {
                settled = true;
                clearTimeout(timer);
                watchers.delete(jobId);
                action(value);
            }

            async function check() {
                if (busy || settled) return;
                busy = true;
                clearTimeout(timer);
                try {
                    const data = await request(`/api/status/${jobId}`, { fallbackKey: 'err_file_missing' });
                    failures = 0;
                    if (data.status === 'completed') return settle(resolve, data);
                    if (data.status === 'cancelled') return settle(reject, new JobCancelled());
                    if (data.status === 'failed') {
                        return settle(reject, toError({ code: data.error_code, message: data.error, details: data.error_details }, 'err_conversion_failed'));
                    }
                    onProgress?.(data.progress || 0, data.waiting ? { key: data.queue_position ? 'status_queue_position' : 'status_queued', vars: { position: data.queue_position } } : undefined, data);
                } catch (error) {
                    failures += 1;
                    if (error.key !== 'err_connection' || failures >= MAX_FAILED_POLLS) return settle(reject, error);
                } finally {
                    busy = false;
                }
                timer = setTimeout(check, POLL_MS * Math.min(4, 1 + failures));
            }

            watchers.set(jobId, progress => {
                if (progress === null) check();
                else onProgress?.(progress);
            });
            timer = setTimeout(check, FIRST_POLL_MS);
        });
    }

    async function follow(jobId, onProgress) {
        let failures = 0;
        for (;;) {
            await new Promise(resolve => setTimeout(resolve, TASK_POLL_MS * Math.min(8, 1 + failures)));
            let data;
            try {
                data = await request(`/api/anki/jobs/${encodeURIComponent(jobId)}`);
                failures = 0;
            } catch (error) {
                failures += 1;
                if (error.key !== 'err_connection' || failures >= MAX_FAILED_POLLS) throw error;
                continue;
            }
            if (data.status === 'completed') return data.result;
            if (data.status === 'cancelled') throw new JobCancelled();
            if (data.status === 'failed') throw toError(data.error, 'err_generic');
            onProgress?.(data);
        }
    }

    async function task(path, body, { onStart, onProgress } = {}) {
        const { job_id: jobId } = await request(path, { method: 'POST', body: { ...body, ui_language: i18n.currentLang } });
        onStart?.(jobId);
        return follow(jobId, onProgress);
    }

    function keep(fileIds) {
        setInterval(() => {
            new Set(fileIds().filter(Boolean)).forEach(id => {
                request(`/api/files/${encodeURIComponent(id)}/touch`, { method: 'POST' }).catch(() => null);
            });
        }, KEEP_MS);
    }

    async function uploadLink(url, signal) {
        const requestId = [...crypto.getRandomValues(new Uint32Array(4))].map(number => number.toString(36)).join('');
        const stop = () => request('/api/upload-url/cancel', { method: 'POST', body: { request_id: requestId } }).catch(() => null);
        signal.addEventListener('abort', stop);
        try {
            return await request('/api/upload-url', { method: 'POST', body: { url, request_id: requestId }, fallbackKey: 'err_url_failed', signal });
        } finally {
            signal.removeEventListener('abort', stop);
        }
    }

    return {
        askRepair, repairLink,
        request, send,
        upload,
        uploadLink,
        lost,
        keep,
        waitForJob,
        follow,
        task,
        post: (path, body, fallbackKey) => request(path, { method: 'POST', body: body || {}, fallbackKey }),
        cancel: jobId => request(`/api/cancel/${jobId}`, { method: 'POST', body: {} }).catch(() => null)
    };
})();
