const OmniSpeech = (() => {
    const POLL_MS = 500;
    const clock = seconds => {
        const whole = Math.floor(seconds);
        const tail = String(whole % 60).padStart(2, '0');
        return whole < 3600 ? `${Math.floor(whole / 60)}:${tail}` : `${Math.floor(whole / 3600)}:${String(Math.floor(whole % 3600 / 60)).padStart(2, '0')}:${tail}`;
    };

    async function request(url, options) {
        let body;
        try {
            body = await (await fetch(url, { cache: 'no-store', ...options })).json();
        } catch (e) {
            throw Object.assign(new Error('err_connection'), { code: 'err_connection' });
        }
        if (!body.success) throw Object.assign(new Error(body.error?.code), { code: body.error?.code, details: body.error?.details });
        return body.data;
    }

    const size = bytes => bytes < 1e9 ? `${Math.max(1, Math.round(bytes / 1e6))} MB` : `${(bytes / 1e9).toLocaleString(i18n.currentLang, { maximumFractionDigits: 1 })} GB`;

    function model(name) {
        let known = null;

        async function status(fresh = false) {
            if (!known || fresh || !known.ready) known = await request(`/api/${name}/status`);
            return known;
        }

        async function download(onProgress, onStart) {
            const { job_id: id } = await request(`/api/${name}/model`, { method: 'POST' });
            onStart?.(id);
            for (;;) {
                const job = await request(`/api/anki/jobs/${encodeURIComponent(id)}`);
                if (job.status === 'completed') return status(true);
                if (job.status !== 'processing') {
                    const code = job.status === 'cancelled' ? 'err_cancelled' : job.error?.code;
                    throw Object.assign(new Error(code), { code, details: job.error?.details });
                }
                onProgress(Math.round(job.progress));
                await new Promise(resolve => setTimeout(resolve, POLL_MS));
            }
        }

        async function ready(onProgress, onStart) {
            const { ready: has, size: bytes, can_download: allowed } = await status();
            if (has) return true;
            if (!allowed) throw Object.assign(new Error('err_model_local_only'), { code: 'err_model_local_only' });
            if (!await OmniDialog.confirm(t(`${name}_model_ask`, { size: size(bytes) }), { action: 'dialog_download' })) return false;
            await download(onProgress, onStart);
            return true;
        }

        return { status, download, ready, cancel: id => request(`/api/cancel/${encodeURIComponent(id)}`, { method: 'POST' }) };
    }

    function languageOptions(select) {
        const names = new Intl.DisplayNames([i18n.currentLang], { type: 'language' });
        const chosen = select.value || 'auto';
        select.replaceChildren(...select.dataset.languages.split(',').map(code => {
            const name = code === 'auto' ? t('speech_language_auto') : names.of(code);
            return new Option(name.charAt(0).toUpperCase() + name.slice(1), code);
        }));
        select.value = chosen;
    }

    return { ...model('speech'), model, clock, size, languageOptions, search: model('search') };
})();
