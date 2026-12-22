(() => {
    const $ = id => document.getElementById(id);
    const RATE = 16000;
    const SEND_MS = 1000;
    const STATE_MS = 1500;
    const POLL_MS = 1000;
    const MAX_PIECE = 960000;
    const QUIET_SECONDS = 15;
    const QUIET_LEVEL = 0.004;
    const state = { id: null, waiting: [], sent: 0, recorded: 0, marks: [], cues: 0, paused: false, ending: false, sending: null, silent: 0, behind: false, job: null, close: null, timers: [], heard: 'loading' };

    const url = (id = state.id) => `/api/live/${encodeURIComponent(id)}`;
    const seconds = () => state.recorded / 2 / RATE;
    const show = view => ['live-idle', 'live-running', 'live-finishing'].forEach(name => document.querySelector(`.${name}`).classList.toggle('hidden', name !== view));
    const busy = view => {
        show(view);
        $('toolChoice').classList.toggle('hidden', view !== 'live-idle');
    };

    function joined(buffers) {
        const whole = new Uint8Array(buffers.reduce((total, buffer) => total + buffer.byteLength, 0));
        let at = 0;
        buffers.forEach(buffer => {
            whole.set(new Uint8Array(buffer), at);
            at += buffer.byteLength;
        });
        return whole;
    }

    async function push() {
        while (state.waiting.length) {
            let size = 0;
            const count = state.waiting.findIndex(buffer => (size += buffer.byteLength) >= MAX_PIECE) + 1 || state.waiting.length;
            const whole = joined(state.waiting.slice(0, count));
            state.waiting = [whole.buffer, ...state.waiting.slice(count)];
            const piece = whole.subarray(0, MAX_PIECE);
            const response = await fetch(`${url()}/sound?at=${state.sent}`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: piece });
            const body = await response.json();
            if (!body.success) throw new AppError({ key: body.error?.code || 'err_generic', vars: body.error?.details });
            const taken = Math.max(0, body.data.have - state.sent);
            const [first, ...rest] = state.waiting;
            state.waiting = [...(first.byteLength > taken ? [first.slice(taken)] : []), ...rest];
            state.sent += taken;
            if (!taken) break;
        }
    }

    function send() {
        if (state.sending) return state.sending;
        state.sending = push().then(() => { state.behind = false; }, error => {
            state.behind = true;
            if (error.key === 'err_live_too_long') {
                Toast.error(error.message);
                pause(true);
            }
        }).finally(() => { state.sending = null; paint(); });
        return state.sending;
    }

    function hear(buffer) {
        if (state.paused || state.ending) return;
        state.waiting.push(buffer);
        state.recorded += buffer.byteLength;
        const values = new Int16Array(buffer);
        const level = Math.sqrt(values.reduce((total, value) => total + value * value, 0) / values.length) / 32768;
        state.silent = level < QUIET_LEVEL ? state.silent + values.length / RATE : 0;
        $('liveLevel').style.transform = `scaleX(${Math.min(1, level * 6)})`;
        $('liveTime').textContent = OmniSpeech.clock(seconds());
    }

    function paint() {
        const key = state.behind ? 'live_behind' : state.paused ? 'live_paused' : state.silent > QUIET_SECONDS ? 'live_quiet'
            : state.heard === 'loading' ? 'live_loading' : state.heard === 'off' ? 'live_no_text' : state.cues ? null : 'live_listening';
        $('liveState').classList.toggle('hidden', !key);
        $('liveState').classList.toggle('is-warning', ['live_behind', 'live_quiet', 'live_no_text'].includes(key));
        if (key) i18n.set($('liveState'), key);
    }

    async function look() {
        try {
            const data = await OmniApi.request(`${url()}?since=${state.cues}`);
            const box = $('liveText');
            const bottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
            data.cues.forEach(cue => {
                const line = document.createElement('p');
                const time = document.createElement('time');
                time.textContent = OmniSpeech.clock(cue.start);
                line.append(time, ` ${cue.text}`);
                box.insertBefore(line, $('liveDraft'));
            });
            state.cues += data.cues.length;
            state.heard = data.state;
            $('liveDraft').textContent = data.draft;
            if (bottom) box.scrollTop = box.scrollHeight;
        } catch (error) {
            if (error.key === 'err_live_missing') state.heard = 'off';
        }
        paint();
    }

    function paintMarks() {
        $('liveMarks').innerHTML = state.marks.map((at, index) => {
            const time = OmniSpeech.clock(at);
            return `<button type="button" class="chat-chip" data-mark="${index}" title="${escapeHtml(t('live_mark_remove', { time }))}" aria-label="${escapeHtml(t('live_mark_remove', { time }))}">★ ${time}</button>`;
        }).join('');
    }

    async function saveMarks() {
        paintMarks();
        await OmniApi.request(`${url()}/marks`, { method: 'PUT', body: { marks: state.marks } }).catch(error => Toast.error(error.message));
    }

    function mark() {
        if (!state.id || state.ending) return;
        state.marks.push(Math.round(seconds() * 10) / 10);
        saveMarks();
        $('liveMark').animate([{ transform: 'scale(1)' }, { transform: 'scale(1.06)' }, { transform: 'scale(1)' }], 200);
    }

    async function microphone() {
        if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) throw new AppError({ key: 'err_live_secure' });
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: true, autoGainControl: true } });
        } catch (error) {
            throw new AppError({ key: error.name === 'NotFoundError' ? 'err_live_no_microphone' : 'err_live_microphone' });
        }
        const context = new AudioContext();
        try {
            await context.audioWorklet.addModule($('livePanel').dataset.worklet);
        } catch (error) {
            stream.getTracks().forEach(track => track.stop());
            context.close();
            throw error;
        }
        const node = new AudioWorkletNode(context, 'speech-sound', { numberOfOutputs: 0 });
        node.port.onmessage = event => hear(event.data);
        context.createMediaStreamSource(stream).connect(node);
        await context.resume();
        let lock = null;
        const stayAwake = async () => { if (!document.hidden) lock = await navigator.wakeLock?.request('screen').catch(() => null); };
        stayAwake();
        document.addEventListener('visibilitychange', stayAwake);
        return () => {
            document.removeEventListener('visibilitychange', stayAwake);
            lock?.release();
            stream.getTracks().forEach(track => track.stop());
            return context.close();
        };
    }

    async function start() {
        $('liveStart').disabled = true;
        try {
            if (!await OmniSpeech.ready(progress => i18n.set($('liveIdleState'), 'steps_model', { progress }))) return;
            const close = await microphone();
            try {
                Object.assign(state, { id: null, waiting: [], sent: 0, recorded: 0, marks: [], cues: 0, paused: false, ending: false, silent: 0, behind: false, heard: 'loading' });
                state.id = (await OmniApi.post('/api/live', { language: $('liveLanguage').value })).id;
            } catch (error) {
                close();
                throw error;
            }
            state.close = close;
            $('liveText').querySelectorAll('p:not(#liveDraft)').forEach(line => line.remove());
            $('liveDraft').textContent = '';
            $('liveTime').textContent = '0:00';
            paintMarks();
            i18n.set($('livePause'), 'live_pause');
            state.timers = [setInterval(send, SEND_MS), setInterval(look, STATE_MS)];
            busy('live-running');
            document.body.classList.add('has-work');
            paint();
            $('liveMark').focus();
        } catch (error) {
            Toast.error(OmniSteps.known(error.code) ? t(error.code) : error.message);
        } finally {
            $('liveStart').disabled = false;
            $('liveIdleState').textContent = '';
        }
    }

    function pause(on = !state.paused) {
        state.paused = on;
        state.silent = 0;
        $('liveLevel').style.transform = 'scaleX(0)';
        i18n.set($('livePause'), on ? 'live_resume' : 'live_pause');
        $('livePanel').classList.toggle('is-paused', on);
        paint();
    }

    async function end() {
        if (state.ending) return;
        state.ending = true;
        $('liveEnd').disabled = true;
        await state.sending;
        await send();
        $('liveEnd').disabled = false;
        if (state.waiting.length) {
            state.ending = false;
            return Toast.error(t('live_behind'));
        }
        state.timers.forEach(clearInterval);
        await state.close?.();
        state.close = null;
        const title = $('liveName').value.trim();
        $('liveName').value = '';
        await finish(state.id, title);
    }

    async function finish(id, title) {
        busy('live-finishing');
        try {
            const { job_id: job } = await OmniApi.post(`${url(id)}/finish`, { title });
            state.job = job;
            let data;
            do {
                await new Promise(resolve => setTimeout(resolve, POLL_MS));
                data = await OmniApi.request(`/api/anki/jobs/${encodeURIComponent(job)}`);
                $('liveBar').style.width = `${data.progress}%`;
                $('livePercent').textContent = `${Math.round(data.progress)}%`;
                const phase = { live_waiting: 'live_waiting', live_note: 'live_note', live_listening: 'conv_status_listening', live_loading: 'conv_status_listening' }[data.phase];
                i18n.set($('liveFinishState'), data.queued ? 'status_queued' : phase || 'live_sound');
            } while (data.status === 'processing');
            if (data.status === 'cancelled') throw new JobCancelled();
            if (data.status !== 'completed') throw new AppError({ key: OmniSteps.known(data.error?.code) ? data.error.code : 'err_live_failed', vars: data.error?.details });
            state.id = null;
            location.href = `/chat?library=${encodeURIComponent(data.result.library_id)}&tab=${data.result.note_id ? 'note' : 'talk'}${data.result.problem ? `&problem=${encodeURIComponent(data.result.problem)}&model=${encodeURIComponent(data.result.model)}` : ''}`;
        } catch (error) {
            state.id = null;
            Toast.error(error.message);
            busy('live-idle');
            unfinished();
        } finally {
            state.job = null;
        }
    }

    async function unfinished() {
        const { items } = await OmniApi.request('/api/live').catch(() => ({ items: [] }));
        const wanted = items.filter(item => item.seconds >= 2);
        items.filter(item => item.seconds < 2 && Date.now() / 1000 - item.created_at > 3600).forEach(item => OmniApi.request(url(item.id), { method: 'DELETE' }).catch(() => null));
        $('liveOld').innerHTML = wanted.map(item => `
            <li class="steps-file"><span class="steps-file-name">${escapeHtml(t('live_unfinished'))}: ${escapeHtml(new Date(item.created_at * 1000).toLocaleString(i18n.currentLang, { dateStyle: 'medium', timeStyle: 'short' }))}</span>
            <span class="steps-file-about">${OmniSpeech.clock(item.seconds)}</span>
            <button type="button" class="btn btn-secondary btn-sm" data-finish="${escapeHtml(item.id)}">${escapeHtml(t('live_finish_old'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-delete="${escapeHtml(item.id)}">${escapeHtml(t('live_delete'))}</button></li>`).join('');
        $('liveOld').classList.toggle('hidden', !wanted.length);
    }

    $('liveStart').addEventListener('click', start);
    $('liveMark').addEventListener('click', mark);
    $('livePause').addEventListener('click', () => pause());
    $('liveEnd').addEventListener('click', end);
    $('liveStop').addEventListener('click', () => { if (state.job) OmniApi.cancel(state.job); });
    $('liveMarks').addEventListener('click', event => {
        const chip = event.target.closest('[data-mark]');
        if (!chip) return;
        state.marks.splice(Number(chip.dataset.mark), 1);
        saveMarks();
    });
    $('liveOld').addEventListener('click', async event => {
        const { finish: done, delete: gone } = event.target.dataset;
        if (done) return finish(done, '');
        if (!gone || !await OmniDialog.confirm(t('live_delete_ask'), { action: 'live_delete', danger: true })) return;
        await OmniApi.request(url(gone), { method: 'DELETE' }).catch(error => Toast.error(error.message));
        unfinished();
    });
    document.addEventListener('keydown', event => {
        if (event.key.toLowerCase() !== 'w' || event.ctrlKey || event.metaKey || event.altKey || event.repeat || ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName)) return;
        if (state.close) mark();
    });
    window.addEventListener('beforeunload', event => { if (state.close) event.preventDefault(); });
    document.addEventListener('toolchange', event => {
        const live = event.detail.id === 'live';
        $('livePanel').classList.toggle('hidden', !live);
        if (live) unfinished();
    });
    document.addEventListener('languagechange', () => {
        OmniSpeech.languageOptions($('liveLanguage'));
        unfinished();
    });
    OmniSpeech.languageOptions($('liveLanguage'));
    window.OmniLive = { busy: () => Boolean(state.close || state.job) };
})();
