const PdfToolRun = host => {
    const {
        apiError, els, fetchInfo, file, formatSize, markExpired, mergeEntry, offerCards, openEditor, openTool,
        pageUrl, postJson, renderFile, saveSession, show, showTools, state, ToolError
    } = host;

    function dropRun() {
        if (state.run && state.jobId) OmniApi.cancel(state.jobId);
        state.run = null;
        state.jobId = null;
    }

    async function startJob(tool, spec) {
        dropRun();
        const run = state.run = {};
        let url = '/api/pdf/process';
        let payload = { tool: spec.tool || tool, file_id: file().file_id, options: spec.options || {} };
        let stat = { kind: 'pdf', from: 'pdf', to: tool };
        if (spec.file_id) payload.file_id = spec.file_id;
        if (spec.file_ids) payload.file_ids = spec.file_ids;
        if (spec.convert) {
            url = '/api/convert';
            payload = { file_id: file().file_id, output_format: spec.convert, options: spec.options || {}, ui_language: i18n.currentLang };
            stat = tool === 'ocr' ? { kind: 'pdf', from: 'pdf', to: 'ocr' } : { kind: 'conversion', from: 'pdf', to: spec.convert };
        } else if (spec.tool === 'to_images') {
            stat = { kind: 'conversion', from: 'pdf', to: spec.options.format };
        }

        i18n.set(els.progressTitle, `pdf_tool_${tool}`);
        setProgress(0);
        els.cancel.disabled = false;
        show(els.progress);

        try {
            const { status, body } = await postJson(url, payload);
            if (state.run !== run) {
                if (body.success) OmniApi.cancel(body.data.job_id);
                return;
            }
            if (!body.success) {
                if (status === 404) markExpired();
                throw apiError(body.error, null, 'pdf_err_failed');
            }
            state.jobId = body.data.job_id;
            OmniJobs.refresh();
            waitForResult(tool, stat, run);
        } catch (err) {
            if (state.run !== run) return;
            state.run = null;
            showError(err);
        }
    }

    els.cancel.addEventListener('click', async () => {
        if (!state.jobId) return;
        els.cancel.disabled = true;
        await postJson(`/api/cancel/${state.jobId}`).catch(() => {});
    });

    function setProgress(value) {
        els.progressPercent.textContent = `${Math.round(value)}%`;
        els.progressFill.style.width = `${value}%`;
    }

    async function waitForResult(tool, stat, run) {
        const jobId = state.jobId;
        let data;
        try {
            data = await OmniApi.waitForJob(jobId, percent => setProgress(percent));
        } catch (err) {
            if (state.run !== run) return;
            state.run = null;
            OmniJobs.refresh();
            if (err instanceof JobCancelled) {
                Toast.info(t('err_cancelled'));
                if (tool === 'edit') {
                    showTools();
                    openEditor(state.editOps);
                } else openTool(tool);
            } else showError(new ToolError(err.key, err.key ? null : err.message, null, err.vars));
            return;
        }
        if (state.run !== run) return;
        OmniJobs.refresh();
        if (tool === 'edit') PdfEditor.committed();
        OmniStats.record({ jobId, ...stat, inputSize: data.input_size, outputSize: data.output_size });
        await showResult(tool, data, run);
        if (state.run === run) state.run = null;
    }

    async function showResult(tool, data, run) {
        OmniActions.finished({ kind: 'pdf', dst: tool });
        els.resultName.textContent = data.filename;
        els.resultDownload.href = `/api/jobs/${state.jobId}/download`;
        els.resultSaving.classList.add('hidden');
        if (data.input_size && data.output_size) {
            i18n.set(els.resultSize, 'pdf_result_size', { before: formatSize(data.input_size), after: formatSize(data.output_size) });
            if (['compress', 'ocr', 'organize', 'metadata'].includes(tool) || data.output_size < data.input_size) {
                const change = Math.max(-99, Math.round((data.output_size / data.input_size - 1) * 100));
                els.resultSaving.textContent = `${change > 0 ? '+' : ''}${change}%`;
                els.resultSaving.classList.toggle('worse', change >= 0);
                els.resultSaving.classList.remove('hidden');
            }
        } else {
            els.resultSize.textContent = '';
        }

        const lines = [];
        const ocr = data.ocr_info || {};
        if (data.compression_info?.kept_original) lines.push(['note_kept_original']);
        else if (data.compression_info?.target_reached === false) lines.push(['note_target_missed']);
        else if (ocr.pages_ocr !== undefined) {
            lines.push([ocr.pages_skipped ? 'pdf_ocr_result_skipped' : 'pdf_ocr_result', { count: ocr.pages_ocr, skipped: ocr.pages_skipped }]);
        }
        if (ocr.correction_failed) lines.push(['ocr_correction_failed']);
        (data.notes || []).forEach(({ code, count }) => lines.push([code, { count }]));
        els.resultNote.innerHTML = lines.map(([key, vars]) => i18n.html(key, vars)).join(' ');
        els.resultNote.classList.toggle('hidden', !lines.length);

        OmniJobs.showReviews(els.resultReviews, data.reviews);
        els.resultOcr.classList.toggle('hidden', !OmniJobs.unread(data.notes));
        els.resultOcr.dataset.format = OmniFormats.extension(data.filename);

        els.resultThumbs.classList.add('hidden');
        let locked = false;
        if (data.result_file_id) {
            try {
                const info = await fetchInfo(data.result_file_id);
                if (state.run !== run) return;
                locked = info.encrypted;
                state.versions = state.versions.slice(0, state.current + 1);
                state.versions.push({ ...info, label: tool });
                state.current = state.versions.length - 1;
                state.merge = [mergeEntry(info), ...(tool === 'merge' ? [] : state.merge.slice(1))];
                renderFile();
                saveSession();
                if (!info.encrypted) {
                    els.resultThumbs.innerHTML = Array.from({ length: Math.min(4, info.pages) }, (_, i) => `<img loading="lazy" src="${pageUrl(info.file_id, i, 160)}" alt="">`).join('');
                    els.resultThumbs.classList.remove('hidden');
                }
                if (!lines.length) {
                    els.resultNote.innerHTML = i18n.html('pdf_saved_as_version');
                    els.resultNote.classList.remove('hidden');
                }
            } catch (err) {}
        }
        if (state.run !== run) return;
        offerCards(state.jobId, data.filename, locked);
        show(els.result);
        Toast.success(t('all_done'));
    }

    function showError(err) {
        if (err.key) i18n.set(els.errorText, err.key, err.vars);
        else {
            delete els.errorText.dataset.i18n;
            delete els.errorText.dataset.i18nVars;
            els.errorText.textContent = err.message;
        }
        show(els.error);
        Toast.error(els.errorText.textContent);
    }

    return { dropRun, startJob };
};
