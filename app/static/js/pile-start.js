(() => {
    const formats = document.getElementById('toolsArea').dataset.formats.split(',');

    async function read(fileIds, onStart, onProgress) {
        const { job_id: jobId } = await OmniApi.post('/api/pile/read', { file_ids: fileIds, ui_language: i18n.currentLang });
        onStart(jobId);
        OmniJobs.refresh();
        return OmniApi.waitForJob(jobId, (progress, queued) => onProgress({ progress, queued }));
    }

    i18n.set(document.querySelector('#stepsStart span'), 'pile_start');
    OmniStepsRun.create({
        accepts: () => formats,
        steps: () => ['pile'],
        uploadPath: () => '/api/pile/upload',
        job: { view: 'pileOpening', run: read, show: result => location.assign(`/pile/${encodeURIComponent(result.reviews[0].id)}`) }
    }).refresh();
})();
