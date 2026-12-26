window.OmniCleanPreview = (() => {
    const box = document.getElementById('cleanPreview');
    if (!box) return { update: () => null };
    const $ = name => box.querySelector(`[data-clean="${name}"]`);
    const model = OmniSpeech.model('clean');
    const SIDES = ['before', 'after'];
    const state = { key: null, request: null, job: null, side: 'after', turn: 0 };

    function reset() {
        state.turn += 1;
        if (state.job) OmniApi.cancel(state.job);
        state.job = null;
        SIDES.forEach(side => { $(side).pause(); $(side).removeAttribute('src'); });
        $('result').classList.add('hidden');
        idle();
    }

    function idle() {
        i18n.set($('start'), 'clean_preview_start');
        $('start').dataset.busy = '';
        $('start').disabled = false;
        $('status').textContent = '';
        delete $('status').dataset.i18n;
    }

    function choose(side) {
        const old = $(state.side), next = $(side);
        const playing = !old.paused;
        SIDES.forEach(name => {
            $(name).classList.toggle('hidden', name !== side);
            const button = box.querySelector(`[data-side="${name}"]`);
            button.classList.toggle('active', name === side);
            button.setAttribute('aria-checked', name === side);
        });
        if (old === next) return;
        old.pause();
        next.currentTime = old.currentTime;
        state.side = side;
        if (playing) next.play().catch(() => null);
    }

    function show(found, job) {
        SIDES.forEach(side => { $(side).src = `/api/clean/preview/${encodeURIComponent(job)}/${side}`; });
        i18n.set($('place'), 'clean_preview_place', { name: state.request.name, time: OmniSpeech.clock(found.start) });
        const verdict = found.clean ? 'clean_preview_clean' : found.quieter ? 'note_clean_quieter' : null;
        $('verdict').classList.toggle('hidden', !verdict);
        if (verdict) i18n.set($('verdict'), verdict, { count: found.quieter });
        $('result').classList.remove('hidden');
        choose('after');
    }

    async function start() {
        if ($('start').dataset.busy) return reset();
        reset();
        const { turn } = state;
        const current = () => turn === state.turn;
        const begun = id => {
            if (!current()) return OmniApi.cancel(id);
            state.job = id;
        };
        $('start').dataset.busy = '1';
        i18n.set($('start'), 'cancel');
        try {
            if (!await model.ready(progress => { if (current()) i18n.set($('status'), 'steps_model', { progress }); }, begun)) return;
            if (!current()) return;
            state.job = null;
            i18n.set($('status'), 'clean_preview_working');
            let job = null;
            const found = await OmniApi.task('/api/clean/preview', { file_id: state.request.file, strength: state.request.strength }, { onStart: id => { job = id; begun(id); } });
            state.job = null;
            if (current()) show(found, job);
        } catch (error) {
            state.job = null;
            if (current() && !(error instanceof JobCancelled) && error.code !== 'err_cancelled') {
                Toast.error(error instanceof AppError ? error.message : t(error.code in translations.en ? error.code : 'err_generic', error.details));
            }
        } finally {
            if (current()) idle();
        }
    }

    function update(request) {
        const key = request && JSON.stringify(request);
        box.classList.toggle('hidden', !request);
        if (key === state.key) return;
        state.key = key;
        state.request = request;
        reset();
    }

    $('start').addEventListener('click', start);
    box.querySelectorAll('[data-side]').forEach(button => button.addEventListener('click', () => choose(button.dataset.side)));
    return { update };
})();
