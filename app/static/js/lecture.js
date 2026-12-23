const OmniLecture = (() => {
    const LAST_KEY = 'omniconv_lecture_job';
    const PHASES = { live_waiting: 'live_waiting', live_note: 'live_note', live_listening: 'conv_status_listening', live_loading: 'conv_status_listening', lecture_reading: 'lecture_reading' };
    const area = document.getElementById('toolsArea');
    const recordings = area.dataset.recordings.split(',');

    const status = ({ queued, phase }) => ({ key: queued ? 'status_queued' : PHASES[phase] || 'live_sound' });

    function open({ library_id: id, note_id: note, problem, model, skipped = [] }) {
        const failed = (problem ? `&problem=${encodeURIComponent(problem)}&model=${encodeURIComponent(model)}` : '')
            + (skipped.length ? `&skipped=${encodeURIComponent(skipped.join(', '))}` : '');
        location.href = `/chat?library=${encodeURIComponent(id)}&tab=${note ? 'note' : 'talk'}${failed}`;
    }

    function remember(id) {
        try { id ? sessionStorage.setItem(LAST_KEY, id) : sessionStorage.removeItem(LAST_KEY); } catch (e) {}
    }

    async function unfinished() {
        let id = null;
        try { id = sessionStorage.getItem(LAST_KEY); } catch (e) {}
        if (!id) return null;
        const job = await OmniApi.request(`/api/anki/jobs/${encodeURIComponent(id)}`).catch(() => null);
        if (job?.status === 'processing') return id;
        remember(null);
        return null;
    }

    function step(catalogue) {
        return {
            id: 'lecture', order: ['language'], options: { language: catalogue.byId.transcript.options.language },
            accepts: [...recordings, ...area.dataset.slides.split(',')]
        };
    }

    const work = {
        needs: files => (files.some(file => recordings.includes(OmniFormats.extension(file.name))) ? ['speech'] : []),
        start: async (fileIds, options) => {
            const { job_id: id } = await OmniApi.post('/api/lecture-notes', { file_ids: fileIds, ...options });
            remember(id);
            return id;
        },
        end: () => remember(null),
        status,
        open
    };

    return { status, open, step, work, unfinished };
})();
