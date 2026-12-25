const PdfToolIntake = ({ $, fetchInfo, isPdf }) => {
    const MANY = 3;
    const usable = file => isPdf(file) || $('pdfInput').accept.split(',').includes(`.${OmniFormats.extension(file.name)}`);
    const listed = files => files.slice(0, MANY).map(file => file.name).join(', ') + (files.length > MANY ? '…' : '');

    function sort(list) {
        const files = [...list];
        const skipped = files.filter(file => !usable(file));
        if (skipped.length) Toast.warning(t('pdf_skipped', { names: listed(skipped) }));
        return files.filter(usable);
    }

    async function turn(uploaded, onProgress, signal) {
        const { job_id: jobId } = await OmniApi.post('/api/convert', { file_id: uploaded.file_id, output_format: 'pdf', ui_language: i18n.currentLang }, 'err_conversion_failed');
        const stop = () => OmniApi.cancel(jobId);
        signal?.addEventListener('abort', stop);
        if (signal?.aborted) stop();
        try {
            return (await OmniApi.waitForJob(jobId, percent => onProgress?.(percent / 100))).result_file_id;
        } finally {
            signal?.removeEventListener('abort', stop);
            OmniJobs.refresh();
        }
    }

    async function open(list, { onUpload, onTurn, signal } = {}) {
        const infos = [];
        const turned = [];
        for (const file of list) {
            const uploaded = await OmniApi.upload(file, { signal, onProgress: percent => onUpload?.(file, percent / 100) });
            onUpload?.(file, 1);
            if (isPdf(file)) {
                infos.push(await fetchInfo(uploaded.file_id));
                continue;
            }
            const working = onTurn ? null : Toast.info(t('pdf_turning'), 0);
            try {
                infos.push(await fetchInfo(await turn(uploaded, ratio => onTurn?.(ratio), signal)));
                turned.push(file);
            } catch (error) {
                if (error instanceof JobCancelled || error.key === 'err_connection') throw error;
                Toast.error(t('pdf_not_turned', { name: file.name, reason: error.message }));
            } finally {
                Toast.dismiss(working);
            }
        }
        if (turned.length) Toast.info(t('pdf_turned', { names: listed(turned) }));
        return infos;
    }

    async function take(fileId) {
        const uploaded = await OmniApi.request(`/api/files/${encodeURIComponent(fileId)}`);
        return fetchInfo(isPdf({ name: uploaded.filename }) ? fileId : await turn(uploaded));
    }

    function failed(error, again) {
        if (OmniApi.lost(error)) Toast.retry(error.message, again);
        else Toast.error(error.message);
    }

    return { failed, open, sort, take };
};
