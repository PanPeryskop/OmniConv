const OmniLecture = (() => {
    const LAST_KEY = 'omniconv_lecture_job';
    const PHASES = { live_waiting: 'live_waiting', live_note: 'live_note', live_listening: 'conv_status_listening', live_loading: 'conv_status_listening', lecture_reading: 'lecture_reading' };
    const area = document.getElementById('toolsArea');
    const recordings = area.dataset.recordings.split(',');

    const $ = id => document.getElementById(id);
    const sound = $('lectureSound');
    const kept = new Map();
    let shown = null;
    let loaded = null;
    let unsent = false;

    const isRecording = file => recordings.includes(OmniFormats.extension(file.name));
    const marksOf = file => kept.get(file)?.marks || [];

    function files(list) {
        const wanted = list.filter(isRecording);
        [...kept].filter(([file]) => !wanted.includes(file)).forEach(([file, { url }]) => {
            if (url) URL.revokeObjectURL(url);
            kept.delete(file);
        });
        wanted.filter(file => !kept.has(file)).forEach(file => kept.set(file, { marks: [], url: file.source ? URL.createObjectURL(file.source) : null, local: Boolean(file.source) }));
        $('lectureMarks').classList.toggle('hidden', !wanted.length);
        if (!wanted.length) $('lectureMarks').open = false;
        $('lectureFile').replaceChildren(...wanted.map((file, index) => new Option(file.name, index)));
        $('lectureFile').classList.toggle('hidden', wanted.length < 2);
        if (!wanted.includes(shown)) choose(wanted[0] || null);
        $('lectureFile').value = String(Math.max(0, wanted.indexOf(shown)));
        load();
        paint();
    }

    function choose(file) {
        shown = file;
        loaded = null;
        sound.pause();
        sound.removeAttribute('src');
        sound.load();
        load();
        paint();
    }

    function load() {
        if (!shown || !$('lectureMarks').open) return;
        const { url, local } = kept.get(shown);
        const address = local ? url : shown.id && `/api/lecture-notes/sound/${encodeURIComponent(shown.id)}`;
        if (address === loaded) return;
        say(local ? '' : 'lecture_sound_wait');
        if (!address) return;
        loaded = address;
        sound.src = address;
        sound.defaultPlaybackRate = sound.playbackRate = Number($('lectureSpeed').value);
    }

    function say(key) {
        const box = $('lectureSoundState');
        if (key) return i18n.set(box, key);
        delete box.dataset.i18n;
        box.textContent = '';
    }

    function paint() {
        const ready = Boolean(shown && loaded && sound.readyState);
        $('lectureMark').disabled = !ready;
        $('lectureMarkList').innerHTML = marksOf(shown).map((at, index) => {
            const time = OmniSpeech.clock(at);
            const button = (name, key, text) => `<button type="button" data-${name}="${index}" title="${escapeHtml(t(key, { time }))}" aria-label="${escapeHtml(t(key, { time }))}">${text}</button>`;
            return `<li class="lecture-mark">${button('go', 'lecture_mark_go', `▶ ${time}`)}${button('drop', 'live_mark_remove', '×')}</li>`;
        }).join('');
        const count = [...kept.values()].reduce((total, { marks }) => total + marks.length, 0);
        $('lectureMarksCount').textContent = count || '';
    }

    function mark() {
        if ($('lectureMark').disabled) return;
        const marks = marksOf(shown);
        const at = Math.round(sound.currentTime * 10) / 10;
        if (!marks.includes(at)) marks.push(at);
        unsent = true;
        marks.sort((one, other) => one - other);
        paint();
        $('lectureMark').animate([{ transform: 'scale(1)' }, { transform: 'scale(1.04)' }, { transform: 'scale(1)' }], 200);
    }

    function openMarks() {
        $('lectureMarks').open = true;
    }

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
            id: 'lecture', order: ['about', 'language'], options: { about: catalogue.byId.note.options.about, language: catalogue.byId.transcript.options.language },
            accepts: [...recordings, ...area.dataset.slides.split(',')]
        };
    }

    const work = {
        needs: files => (files.some(isRecording) ? ['speech'] : []),
        start: async (fileIds, options) => {
            sound.pause();
            const marks = Object.fromEntries([...kept].filter(([, { marks: times }]) => times.length).map(([file, { marks: times }]) => [file.id, times]));
            const { job_id: id } = await OmniApi.post('/api/lecture-notes', { file_ids: fileIds, marks, ui_language: i18n.currentLang, ...options });
            unsent = false;
            remember(id);
            return id;
        },
        end: () => remember(null),
        status,
        open
    };

    $('lectureMarks').addEventListener('toggle', event => (event.target.open ? load() : sound.pause()));
    $('lectureFile').addEventListener('change', event => choose([...kept.keys()][Number(event.target.value)]));
    $('lectureSpeed').addEventListener('change', event => { sound.defaultPlaybackRate = sound.playbackRate = Number(event.target.value); });
    $('lectureMark').addEventListener('click', mark);
    $('lectureMarkList').addEventListener('click', event => {
        const { go, drop } = event.target.dataset;
        if (go) {
            sound.currentTime = marksOf(shown)[Number(go)];
            sound.play().catch(() => null);
        }
        if (!drop) return;
        marksOf(shown).splice(Number(drop), 1);
        paint();
    });
    sound.addEventListener('loadedmetadata', () => {
        say('');
        paint();
    });
    sound.addEventListener('error', () => {
        if (!shown || !loaded) return;
        const file = kept.get(shown);
        if (!file.local) say('lecture_sound_failed');
        file.local = false;
        if (loaded === file.url) load();
        paint();
    });
    document.addEventListener('keydown', event => {
        if (event.key.toLowerCase() !== 'w' || event.ctrlKey || event.metaKey || event.altKey || event.repeat || ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName)) return;
        if ($('lectureMarks').open && $('lectureMarks').offsetParent) mark();
    });
    document.addEventListener('toolchange', () => sound.pause());
    window.addEventListener('beforeunload', event => { if (unsent && [...kept.values()].some(({ marks }) => marks.length)) event.preventDefault(); });
    document.addEventListener('languagechange', paint);

    return { status, open, step, work, unfinished, files, openMarks };
})();
