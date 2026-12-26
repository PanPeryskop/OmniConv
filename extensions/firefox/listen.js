const LISTEN = ({ state, save, render, follow, finished }) => {
    const $ = id => document.getElementById(id);
    const BYTES = 32000;
    const TICK_MS = 1000;
    const QUIET_MS = 6000;
    const ASK_MS = 1500;
    const CALL_QUIET_MS = 20000;
    const MAX_FAILURES = 30;
    const MAX_PIECE = 960000;
    const MAX_LINES = 3;
    const JUMP = 1.5;
    const CONFIRM_MS = 4000;

    let close = null;
    let waiting = [];
    let timer = null;
    let sending = false;
    let failures = 0;
    let cues = [];
    let draft = "";
    let heardAt = 0;
    let silent = false;
    let starting = false;
    let confirmTimer = null;
    let asked = null;
    let askTimer = null;

    const path = rest => `/api/live/${encodeURIComponent(state.listen.id)}${rest}`;
    const isOn = () => Boolean(close);
    const videoTime = (anchors, seconds) => {
        const [heard, at, rate] = anchors.filter(anchor => anchor[0] <= seconds).pop() || anchors[0] || [0, 0, 1];
        return Math.max(0, at + (seconds - heard) * rate);
    };

    function hint() {
        if (state.listen.error) return state.listen.error;
        const { call, job, noVoice } = state.listen;
        if (!isOn()) return job ? "" : OC.t(call ? "callStopped" : "lisStopped");
        if (call && noVoice) return OC.t("callNoVoice");
        if (Date.now() - heardAt < (call ? CALL_QUIET_MS : QUIET_MS)) return "";
        if (call) return OC.t("callQuiet");
        return OC.t(silent ? "lisSilent" : "lisWaiting");
    }

    function stateLine() {
        const { call, job, progress, seconds, note } = state.listen;
        if (job) return OC.t(note ? "callWriting" : "lisSaving", [String(Math.round(progress || 0))]);
        return OC.t(isOn() ? (call ? "callOn" : "lisOn") : call ? "callHeard" : "lisHeard", [OC.formatDuration(seconds) || "0:00"]);
    }

    function paint() {
        const { listen } = state;
        $("callAsk").hidden = !asked || Boolean(listen);
        $("callJoin").hidden = !asked || Boolean(asked.player);
        $("callStart").disabled = !asked || !asked.player;
        $("listen").hidden = !listen;
        if (!listen) return;
        const text = hint();
        $("listenPulse").hidden = !isOn() && !listen.job;
        $("listenState").textContent = stateLine();
        $("listenText").textContent = [...cues.slice(-MAX_LINES).map(cue => cue.text), draft].join(" ").trim();
        $("listenHint").textContent = text;
        $("listenHint").hidden = !text;
        $("listenDone").hidden = Boolean(listen.job);
        $("listenDone").disabled = !listen.seconds;
        $("listenDone").textContent = OC.t(listen.call ? "callDone" : "lisDone");
        $("listenResume").hidden = !listen.call || isOn() || Boolean(listen.job);
        $("listenVoice").hidden = !listen.call || !isOn();
        $("listenVoice").textContent = OC.t(listen.voice ? "callVoiceOff" : "callVoiceOn");
        $("listenVoice").setAttribute("aria-pressed", String(Boolean(listen.voice)));
    }

    function hear(message) {
        if (message.ended) return finish();
        if (!state.listen || state.listen.job) return;
        if (message.over) return;
        if (message.noVoice) {
            Object.assign(state.listen, { voice: false, noVoice: true });
            return paint();
        }
        const bytes = Uint8Array.from(atob(message.sound), char => char.charCodeAt(0));
        const { anchors, call, mine } = state.listen;
        const begin = state.listen.seconds;
        if (call && message.mine) {
            const end = begin + bytes.length / BYTES;
            const before = mine[mine.length - 1];
            if (before && begin - before[1] < 0.01) before[1] = end;
            else mine.push([begin, end]);
        }
        const at = message.at - bytes.length / BYTES * message.rate;
        const last = anchors[anchors.length - 1];
        if (!call && (!last || last[2] !== message.rate || Math.abs(videoTime(anchors, begin) - at) > JUMP)) anchors.push([begin, at, message.rate]);
        state.listen.seconds = begin + bytes.length / BYTES;
        silent = !message.loud;
        if (message.loud) heardAt = Date.now();
        waiting.push(bytes);
    }

    async function flush() {
        while (waiting.length && state.listen) {
            const whole = new Uint8Array(await new Blob(waiting).arrayBuffer());
            const count = waiting.length;
            const piece = whole.subarray(0, MAX_PIECE);
            const { have } = (await OC.api(path(`/sound?at=${state.listen.sent}`), { method: "POST", body: piece, timeout: 20000 })).data;
            const taken = have - state.listen.sent;
            if (taken <= 0) return;
            waiting = [whole.subarray(taken), ...waiting.slice(count)].filter(part => part.length);
            state.listen.sent = have;
        }
    }

    async function tick() {
        if (sending || !state.listen) return;
        sending = true;
        try {
            await flush();
            const { data } = await OC.api(path(`?since=${cues.length}`), { timeout: 10000 });
            cues = [...cues, ...data.cues];
            draft = data.draft || "";
            failures = 0;
        } catch (error) {
            failures += 1;
            if (error.status || failures > MAX_FAILURES) stop(error.message);
        } finally {
            sending = false;
        }
        paint();
        save();
    }

    function stop(error = null) {
        if (close) close();
        close = null;
        clearInterval(timer);
        if (state.listen) state.listen.error = error;
        paint();
        render();
    }

    function open(player) {
        const { call, tabId, voice } = state.listen;
        return PLAYER.listen(tabId, player.frameId, hear, () => stop(), call ? "call" : "listen", call ? [voice] : []);
    }

    function ask(item, player) {
        if (state.listen || starting) return;
        asked = { item, player };
        $("callVoice").checked = true;
        paint();
        $(player ? "callStart" : "callCancel").focus();
        clearTimeout(askTimer);
        askTimer = setTimeout(lookForCall, ASK_MS);
    }

    async function lookForCall() {
        const turn = asked;
        if (!turn) return;
        const found = await PLAYER.find(turn.item.tabId);
        if (asked !== turn) return;
        turn.player = found && found.call ? found : null;
        paint();
        askTimer = setTimeout(lookForCall, ASK_MS);
    }

    function leave() {
        clearTimeout(askTimer);
        asked = null;
        paint();
        render();
    }

    async function startCall() {
        if (!asked || !asked.player) return;
        const { item, player } = asked;
        const voice = $("callVoice").checked;
        clearTimeout(askTimer);
        asked = null;
        await start(item, player, { call: true, voice, mine: [] });
    }

    async function resume() {
        const { listen } = state;
        if (starting || isOn() || !listen || listen.job) return;
        starting = true;
        try {
            const player = await PLAYER.find(listen.tabId);
            if (!player || !player.call) return UI.toast(OC.t("callGone"), "error");
            waiting = [];
            Object.assign(listen, { seconds: listen.sent / BYTES, frameId: player.frameId, error: null });
            heardAt = Date.now();
            failures = 0;
            close = await open(player);
            timer = setInterval(tick, TICK_MS);
        } catch {
            UI.toast(OC.t("callGone"), "error");
        } finally {
            starting = false;
        }
        paint();
        render();
    }

    async function switchVoice() {
        const { listen } = state;
        const on = !listen.voice;
        Object.assign(listen, { voice: on, noVoice: false });
        paint();
        const done = await PLAYER.voice(listen.tabId, listen.frameId, on).catch(() => null);
        if (!done && state.listen === listen) Object.assign(listen, { voice: false, noVoice: on });
        paint();
        save();
    }

    async function start(item, player, call = {}) {
        if (state.listen || starting) return;
        starting = true;
        waiting = [];
        cues = [];
        draft = "";
        failures = 0;
        silent = false;
        heardAt = Date.now();
        try {
            const { id } = (await OC.api("/api/live", { method: "POST", json: {} })).data;
            state.listen = { id, title: item.title, url: item.url, tabId: item.tabId, anchors: [], sent: 0, seconds: 0, job: null, error: null, frameId: player.frameId, ...call };
            close = await open(player);
            timer = setInterval(tick, TICK_MS);
        } catch (error) {
            if (state.listen) OC.api(path(""), { method: "DELETE" }).catch(() => {});
            state.listen = null;
            UI.toast(error instanceof OC.ApiError ? error.message : OC.t(call.call ? "callGone" : "lisBlocked"), "error");
        } finally {
            starting = false;
        }
        paint();
        render();
        save();
    }

    const callTitle = ({ title }) => `${title.slice(0, 80)} ${new Date().toLocaleDateString("sv")}`;

    async function finish() {
        const { listen } = state;
        if (!listen || listen.job) return;
        stop();
        listen.job = "saving";
        paint();
        try {
            while (sending) await new Promise(done => setTimeout(done, 100));
            await flush();
            listen.job = (await OC.api(path("/finish"), { method: "POST", json: listen.call ? { title: callTitle(listen), about: "meeting", mine: listen.mine, ui_language: OC.language() } : { title: listen.title, note: false }, timeout: 60000 })).data.job_id;
            save();
            await wait();
        } catch (error) {
            failed(error);
        }
    }

    async function wait() {
        const { listen } = state;
        const result = await follow(listen.job, data => {
            listen.progress = data.progress;
            listen.note = data.phase === "live_note";
            paint();
        });
        const source = (await OC.api(`/api/anki/sources/${encodeURIComponent(result.file_id)}?cues=1`)).data;
        state.listen = null;
        cues = [];
        draft = "";
        finished({ kind: "recording", heard: true, ...(listen.call ? { library: result.library_id, note: result.note_id, problem: result.problem, model: result.model } : {}), tabId: listen.tabId, url: listen.url, title: listen.title, anchors: listen.call ? null : listen.anchors, file_id: source.file_id, chars: source.chars, pages: null, status: source.status, cues: source.cues || null });
        paint();
    }

    function failed(error) {
        if (!state.listen) return;
        state.listen.job = null;
        state.listen.error = error.message || OC.t("errUnknown");
        paint();
        save();
    }

    async function drop() {
        if (!confirmTimer && state.listen.seconds > 10) {
            $("listenDrop").textContent = OC.t("lisDropSure");
            confirmTimer = setTimeout(askAgain, CONFIRM_MS);
            return;
        }
        askAgain();
        const { job } = state.listen;
        stop();
        if (job && job !== "saving") OC.api(`/api/cancel/${encodeURIComponent(job)}`, { method: "POST" }).catch(() => {});
        OC.api(path(""), { method: "DELETE" }).catch(() => {});
        state.listen = null;
        paint();
        render();
        save();
    }

    function askAgain() {
        clearTimeout(confirmTimer);
        confirmTimer = null;
        $("listenDrop").textContent = OC.t("lisDrop");
    }

    function restore() {
        if (state.listen && state.listen.job === "saving") state.listen.job = null;
        if (state.listen && state.listen.job) wait().catch(failed);
        paint();
    }

    function bind() {
        $("listenDone").addEventListener("click", finish);
        $("listenDrop").addEventListener("click", drop);
        $("listenResume").addEventListener("click", resume);
        $("listenVoice").addEventListener("click", switchVoice);
        $("callStart").addEventListener("click", startCall);
        $("callCancel").addEventListener("click", leave);
        askAgain();
    }

    return { start, ask, restore, bind, videoTime, isStarting: () => starting };
};
