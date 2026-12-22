const LISTEN = ({ state, save, render, follow, finished }) => {
    const $ = id => document.getElementById(id);
    const BYTES = 32000;
    const TICK_MS = 1000;
    const QUIET_MS = 6000;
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

    const path = rest => `/api/live/${encodeURIComponent(state.listen.id)}${rest}`;
    const isOn = () => Boolean(close);
    const videoTime = (anchors, seconds) => {
        const [heard, at, rate] = anchors.filter(anchor => anchor[0] <= seconds).pop() || anchors[0] || [0, 0, 1];
        return Math.max(0, at + (seconds - heard) * rate);
    };

    function hint() {
        if (state.listen.error) return state.listen.error;
        if (!isOn()) return state.listen.job ? "" : OC.t("lisStopped");
        if (Date.now() - heardAt < QUIET_MS) return "";
        return OC.t(silent ? "lisSilent" : "lisWaiting");
    }

    function stateLine() {
        const { job, progress, seconds } = state.listen;
        if (job) return OC.t("lisSaving", [String(Math.round(progress || 0))]);
        return OC.t(isOn() ? "lisOn" : "lisHeard", [OC.formatDuration(seconds) || "0:00"]);
    }

    function paint() {
        const { listen } = state;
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
    }

    function hear(message) {
        if (message.ended) return finish();
        if (!state.listen || state.listen.job) return;
        const bytes = Uint8Array.from(atob(message.sound), char => char.charCodeAt(0));
        const { anchors } = state.listen;
        const begin = state.listen.seconds;
        const at = message.at - bytes.length / BYTES * message.rate;
        const last = anchors[anchors.length - 1];
        if (!last || last[2] !== message.rate || Math.abs(videoTime(anchors, begin) - at) > JUMP) anchors.push([begin, at, message.rate]);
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

    async function start(item, player) {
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
            state.listen = { id, title: item.title, url: item.url, tabId: item.tabId, anchors: [], sent: 0, seconds: 0, job: null, error: null };
            close = await PLAYER.listen(item.tabId, player.frameId, hear, () => stop());
            timer = setInterval(tick, TICK_MS);
        } catch (error) {
            if (state.listen) OC.api(path(""), { method: "DELETE" }).catch(() => {});
            state.listen = null;
            UI.toast(error instanceof OC.ApiError ? error.message : OC.t("lisBlocked"), "error");
        } finally {
            starting = false;
        }
        paint();
        render();
        save();
    }

    async function finish() {
        const { listen } = state;
        if (!listen || listen.job) return;
        stop();
        listen.job = "saving";
        paint();
        try {
            while (sending) await new Promise(done => setTimeout(done, 100));
            await flush();
            listen.job = (await OC.api(path("/finish"), { method: "POST", json: { title: listen.title, note: false }, timeout: 60000 })).data.job_id;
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
            paint();
        });
        const source = (await OC.api(`/api/anki/sources/${encodeURIComponent(result.file_id)}?cues=1`)).data;
        state.listen = null;
        cues = [];
        draft = "";
        finished({ kind: "recording", heard: true, tabId: listen.tabId, url: listen.url, title: listen.title, anchors: listen.anchors, file_id: source.file_id, chars: source.chars, pages: null, status: source.status, cues: source.cues || null });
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
        askAgain();
    }

    return { start, restore, bind, videoTime, isStarting: () => starting };
};
