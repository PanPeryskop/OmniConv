const $ = id => document.getElementById(id);
const { h, icon } = UI;
const POLL_MS = 450;
const HISTORY = 4;
const MAX_TURNS = 40;
const MAX_ITEMS = 10;
const MAX_MISSES = 5;
const NEAR_BOTTOM = 140;
const SAVE_MS = 400;
const KEEPALIVE_MS = 8 * 60 * 1000;
const SUGGESTIONS = ["askSummary", "askTerms", "askNumbers", "askSimple"];
const ITEM_ICONS = { page: "globe", selection: "text", file: "doc", video: "video", recording: "audio" };
const READERS = {
    needs_ocr: { path: "/ocr", phase: "ocr", json: { options: { ocr_engine: "rapid" } } },
    needs_speech: { path: "/speech", phase: "speech", json: {} }
};
const PLAYER_CHECKS = [0, 2500, 8000];
const PHASES = { loading: "askPhase_loading", search: "askPhase_search", answer: "askPhase_answer" };

const state = { items: [], turns: [], job: null, pinned: false, draft: "", listen: null };
let windowId = null;
let current = null;
let stopping = false;
let tabChecks = 0;
let saveTimer = null;
let player = null;
let playerTimers = [];
let listening = null;

class Stopped extends Error {}

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const storeKey = () => `chat:${windowId}`;
const requestKey = () => `chat-request:${windowId}`;
const busy = () => Boolean(state.job);
const isPending = turn => turn.status === "pending";
const sameItem = (a, b) => a.kind === b.kind && SOURCES.sameAddress(a.url, b.url) && a.text === b.text;
const included = item => state.items.some(other => sameItem(other, item));
const covered = item => included(item) || state.items.some(other => other.kind === "recording" && SOURCES.sameAddress(other.page || other.url, item.url));
const sourcePath = (item, rest = "") => `/api/anki/sources/${encodeURIComponent(item.file_id)}${rest}`;
const cancelJob = id => OC.api(`/api/cancel/${encodeURIComponent(id)}`, { method: "POST", timeout: 10000 }).catch(() => {});

function save() {
    clearTimeout(saveTimer);
    return browser.storage.session.set({ [storeKey()]: state }).catch(() => {});
}

function saveSoon() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, SAVE_MS);
}

function itemMeta(item) {
    const kind = OC.t(`askKind_${item.kind}`);
    if (!item.chars) return kind;
    return `${kind} · ${item.pages ? OC.t("lblPages", [String(item.pages)]) : OC.t("lblChars", [OC.formatNumber(item.chars)])}`;
}

function itemRow(item) {
    const removable = !busy() && (state.items.length > 1 || state.pinned);
    return h("div", { class: "subject-item" },
        h("span", { class: "subject-icon" }, icon(ITEM_ICONS[item.kind], 15)),
        h("span", { class: "subject-text" }, h("span", { class: "subject-title", title: item.title, text: item.title }), h("small", { text: itemMeta(item) })),
        removable ? h("button", { type: "button", class: "icon-btn", title: OC.t("actRemove"), onclick: () => removeItem(item) }, icon("x", 14)) : null);
}

function removeItem(item) {
    state.items = state.items.filter(other => !sameItem(other, item));
    if (!state.items.length && !state.turns.length) state.pinned = false;
    followTab();
    render();
    save();
}

function renderSend() {
    $("question").disabled = !state.items.length;
    $("send").disabled = busy() || !state.items.length || !$("question").value.trim();
}

function render() {
    const hasItems = state.items.length > 0;
    $("subject").hidden = !hasItems;
    $("items").replaceChildren(...state.items.map(itemRow));
    $("nothing").hidden = hasItems || state.turns.length > 0;
    $("welcome").hidden = !hasItems || state.turns.length > 0;
    $("newChat").hidden = !state.turns.length || busy();
    for (const id of ["makeCards", "openInApp", "pickTabs"]) $(id).disabled = busy();
    renderFilm();
    $("otherTab").hidden = busy() || !state.pinned || !current || covered(current) || state.items.length >= MAX_ITEMS;
    if (current) $("otherTitle").textContent = current.title;
    $("send").hidden = busy();
    $("stop").hidden = !busy();
    $("stop").disabled = stopping;
    renderSend();
}

const isCall = found => Boolean(found && found.call) || Boolean(current && OC.isCallPage(current.url));

function renderFilm() {
    const shown = Boolean((player || isCall(player)) && current && !state.listen && !busy() && ["page", "video"].includes(current.kind) && included(current));
    $("useFilm").hidden = !shown;
    if (shown) $("useFilmLabel").textContent = OC.t(isCall(player) ? "callOffer" : player.address ? "lisUseFile" : "lisStart");
}

async function checkPlayer() {
    const asked = current;
    const found = asked && ["page", "video"].includes(asked.kind) ? await PLAYER.find(asked.tabId) : null;
    if (asked !== current) return;
    player = found;
    renderFilm();
}

function watchPlayer() {
    playerTimers.forEach(clearTimeout);
    player = null;
    playerTimers = PLAYER_CHECKS.map(delay => setTimeout(checkPlayer, delay));
}

function swapItem(old, item) {
    const others = state.items.filter(other => !sameItem(other, old) && !sameItem(other, item));
    state.items = [...others, item].slice(-MAX_ITEMS);
    state.pinned = true;
    render();
    save();
}

async function useFilm() {
    const item = current;
    if (!item || busy() || state.listen) return;
    const found = await PLAYER.find(item.tabId);
    if (isCall(found)) return listening.ask(item, found && found.call ? found : null);
    if (!found) return UI.toast(OC.t("lisNoFilm"), "error");
    if (found.address) swapItem(item, SOURCES.fromPlayer(item, found.address));
    else await listening.start(item, found);
}

async function openNote({ library, note, problem, model }) {
    const failed = problem ? { problem, model: model || "" } : {};
    const query = new URLSearchParams({ library, tab: note ? "note" : "talk", ...failed });
    await browser.tabs.create({ url: await OC.appUrl(`/chat?${query}`), windowId });
}

function useHeard(item) {
    if (item.library) openNote(item);
    const old = state.items.find(other => SOURCES.sameAddress(other.url, item.url) && other.kind !== "selection");
    if (busy()) return UI.toast(OC.t("lisSavedInApp"));
    swapItem(old || item, item);
    $("question").focus();
}

function quoteTime(item, quote) {
    const heard = cueTime(item, quote) ?? quote.time ?? null;
    return heard != null && item && item.anchors ? listening.videoTime(item.anchors, heard) : heard;
}

function cueTime(item, quote) {
    if (!item || !item.cues) return null;
    const letters = text => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
    const wanted = letters(quote.quote).slice(0, 60);
    let text = "";
    const starts = item.cues.map(([seconds, line]) => {
        const start = [text.length, seconds];
        text += letters(line);
        return start;
    });
    const at = wanted ? text.indexOf(wanted) : -1;
    return at < 0 ? null : starts.filter(([start]) => start <= at).pop()[1];
}

const itemOf = quote => state.items.find(item => item.file_id === quote.file_id) || null;

function placeOf(quote) {
    const item = itemOf(quote);
    const seconds = quoteTime(item, quote);
    const parts = [seconds == null ? null : OC.formatDuration(seconds), quote.page && OC.t("askPage", [String(quote.page)]), quote.chapter].filter(Boolean);
    if (state.items.length > 1 || !parts.length) parts.unshift(item ? item.title : quote.file);
    return parts.join(" · ");
}

function noteOf(turn) {
    const read = [String(turn.read), String(turn.total)];
    if (!turn.found) return turn.whole ? null : OC.t("askNoteMissing", read);
    if (turn.overview) return turn.whole || turn.read >= turn.total ? null : OC.t("askNoteSampled", read);
    return turn.verified ? null : OC.t("askNoteUnverified");
}

function stateText(turn) {
    const { phase, queued, progress, title, seen, total } = turn.progress || {};
    if (stopping) return OC.t("askStopping");
    if (queued) return OC.t("askQueued");
    if (phase === "read") return OC.t("askPhase_read", [title || ""]);
    if (phase === "ocr" || phase === "speech") return OC.t(`askPhase_${phase}`, [String(Math.round(progress || 0))]);
    if (phase === "notes") return OC.t("askPhase_notes", [String(Math.min((seen || 0) + 1, total || 1)), String(total || 1)]);
    return OC.t(PHASES[phase] || "askPhase_waiting");
}

function quoteButton(quote) {
    return h("button", { type: "button", class: "quote", title: OC.t("askShowQuote"), onclick: () => openQuote(quote) },
        h("q", { text: quote.quote }), h("small", { text: placeOf(quote) }));
}

function turnBody(turn, last) {
    const answer = h("div", { class: "answer" }, ANSWER.render(turn.answer));
    if (isPending(turn)) return [answer, h("p", { class: "turn-state" }, h("span", { class: "pulse" }), h("span", { text: stateText(turn) }))];
    const retry = last ? h("div", { class: "turn-actions" }, h("button", { type: "button", class: "pill", onclick: () => askAgain(turn) }, icon("retry", 13), OC.t("btnRetry"))) : null;
    if (turn.status === "failed") return [h("div", { class: "notice error" }, icon("alert", 15), h("span", { class: "grow", text: turn.error })), last && turn.category === "no_captions" ? listenOffer() : null, retry];
    if (turn.status === "stopped") return [answer, h("p", { class: "turn-note", text: OC.t("askStopped") }), retry];
    const note = noteOf(turn);
    return [
        answer,
        turn.quotes && turn.quotes.length ? h("div", { class: "quotes" }, turn.quotes.map(quoteButton)) : null,
        note ? h("p", { class: "turn-note", text: note }) : null,
        h("div", { class: "turn-actions" }, h("button", { type: "button", class: "pill", onclick: () => copyTurn(turn) }, icon("copy", 13), OC.t("askCopy")))
    ];
}

function listenOffer() {
    return h("div", { class: "turn-actions" }, h("button", { type: "button", class: "pill solid", onclick: useFilm }, icon("audio", 13), OC.t("lisStart")));
}

function turnElement(turn, index) {
    return h("article", { class: "turn", dataset: { turn: index } }, h("p", { class: "turn-question", text: turn.question }), turnBody(turn, index === state.turns.length - 1));
}

function renderThread() {
    $("thread").replaceChildren(...state.turns.map(turnElement));
}

function followBottom(change) {
    const box = $("scroller");
    const follow = box.scrollHeight - box.clientHeight - box.scrollTop < NEAR_BOTTOM;
    change();
    if (follow) box.scrollTop = box.scrollHeight;
}

function renderTurn(turn) {
    const index = state.turns.indexOf(turn);
    const old = $("thread").querySelector(`[data-turn="${index}"]`);
    if (old) followBottom(() => old.replaceWith(turnElement(turn, index)));
}

function followTab() {
    if (!state.pinned && !busy()) state.items = current ? [current] : [];
}

async function readTab() {
    const [tab] = await browser.tabs.query({ active: true, windowId });
    return SOURCES.describe(tab);
}

async function tabChanged() {
    const asked = ++tabChecks;
    const next = await readTab();
    if (asked !== tabChecks) return;
    if (current && next && sameItem(current, next) && current.title === next.title && current.tabId === next.tabId) return;
    current = next;
    watchPlayer();
    followTab();
    render();
}

async function renderTabs() {
    const tabs = (await browser.tabs.query({ windowId })).map(SOURCES.describe).filter(Boolean);
    const extra = state.items.filter(item => !tabs.some(tab => sameItem(tab, item)));
    $("tabList").replaceChildren(...[...extra, ...tabs].map(item => h("label", { class: "tab-row" },
        h("input", { type: "checkbox", checked: included(item), onchange: event => toggleItem(item, event.target) }),
        icon(ITEM_ICONS[item.kind], 14), h("span", { text: item.title, title: item.title }))));
}

function toggleItem(item, box) {
    if (box.checked && state.items.length >= MAX_ITEMS) {
        box.checked = false;
        return UI.toast(OC.t("askTooMany", [String(MAX_ITEMS)]), "error");
    }
    state.pinned = true;
    if (!box.checked) return removeItem(item);
    state.items.push(item);
    render();
    save();
}

function showTabs(open) {
    $("tabList").hidden = !open;
    $("pickTabs").setAttribute("aria-expanded", String(open));
    if (open) renderTabs();
}

async function followJob(jobId, onProgress) {
    let misses = 0;
    for (;;) {
        let data = null;
        try {
            data = (await OC.api(`/api/anki/jobs/${encodeURIComponent(jobId)}`, { timeout: 15000 })).data;
            misses = 0;
        } catch (e) {
            if (e.status || ++misses > MAX_MISSES) throw e;
            await wait(1000);
            continue;
        }
        if (data.status === "completed") return data.result;
        if (data.status === "cancelled") throw new Stopped();
        if (data.status !== "processing") throw OC.codeError(data.error);
        onProgress(data);
        await wait(POLL_MS);
    }
}

async function runJob(turn, path, json, onProgress) {
    if (stopping) throw new Stopped();
    const { job_id: jobId } = (await OC.api(path, { method: "POST", json, timeout: 60000 })).data;
    state.job = jobId;
    save();
    if (stopping) cancelJob(jobId);
    return followJob(jobId, data => {
        onProgress(data);
        renderTurn(turn);
        saveSoon();
    });
}

const showAnswer = turn => data => {
    turn.progress = { phase: data.phase, queued: data.queued, seen: data.parts_seen, total: data.parts_total };
    turn.answer = data.answer || "";
};

async function prepareItem(item, turn) {
    if (!item.file_id) {
        turn.progress = { phase: "read", title: item.title };
        renderTurn(turn);
        const { file_id, chars, pages, status, cues } = await SOURCES.upload(item);
        Object.assign(item, { file_id, chars, pages, status, cues: cues || null });
        render();
        save();
    }
    const reader = READERS[item.status];
    if (reader) {
        turn.reading = true;
        const result = await runJob(turn, sourcePath(item, reader.path), reader.json, data => {
            turn.progress = { phase: reader.phase, progress: data.progress, queued: data.queued };
        });
        state.job = "preparing";
        delete turn.reading;
        if (result.source) Object.assign(item, { chars: result.source.chars, status: result.source.status });
        if (item.kind === "recording") item.cues = (await OC.api(sourcePath(item, "?cues=1"))).data.cues || null;
        render();
    }
    if (stopping) throw new Stopped();
    if (READERS[item.status] || item.status === "empty") throw new OC.ApiError(OC.t("askNoText", [item.title]));
}

async function answerTurn(turn, retried = false) {
    const history = state.turns.filter(other => other.status === "done").slice(-HISTORY).map(({ question, answer }) => ({ question, answer }));
    try {
        for (const item of state.items) await prepareItem(item, turn);
        turn.progress = {};
        return await runJob(turn, "/api/chat/ask", { file_ids: state.items.map(item => item.file_id), question: turn.question, history }, showAnswer(turn));
    } catch (e) {
        if (e.code !== "err_file_missing" || retried) throw e;
        for (const item of state.items) delete item.file_id;
        return answerTurn(turn, true);
    }
}

async function finishTurn(turn, work) {
    try {
        Object.assign(turn, await work, { status: "done" });
    } catch (e) {
        turn.status = e instanceof Stopped || stopping ? "stopped" : "failed";
        turn.error = e.message || OC.t("errUnknown");
        turn.category = e.category || null;
    }
    delete turn.progress;
    delete turn.reading;
    state.job = null;
    stopping = false;
    followBottom(renderThread);
    render();
    save();
}

function ask(question) {
    if (busy() || !question || !state.items.length) return;
    showTabs(false);
    const turn = { question, answer: "", status: "pending" };
    state.pinned = true;
    state.turns = [...state.turns, turn].slice(-MAX_TURNS);
    state.job = "preparing";
    renderThread();
    render();
    $("scroller").scrollTop = $("scroller").scrollHeight;
    finishTurn(turn, answerTurn(turn));
}

function askAgain(turn) {
    if (busy() || !state.items.length) return;
    state.turns = state.turns.filter(other => other !== turn);
    ask(turn.question);
}

function submit() {
    const question = $("question").value.trim();
    if (busy() || !question || !state.items.length) return;
    $("question").value = state.draft = "";
    fitQuestion();
    ask(question);
}

async function copyTurn(turn) {
    const quotes = (turn.quotes || []).map(quote => `"${quote.quote}" (${placeOf(quote)})`);
    try {
        await navigator.clipboard.writeText([turn.answer.replace(/\*\*/g, ""), ...quotes].join("\n\n"));
        UI.toast(OC.t("toastCopied"));
    } catch {
        UI.toast(OC.t("errUnknown"), "error");
    }
}

async function tabOf(item) {
    const same = tab => Boolean(tab) && [item.url, item.page].filter(Boolean).some(url => SOURCES.sameAddress(tab.url, url) || OC.singleVideoUrl(tab.url) === OC.singleVideoUrl(url));
    const known = item.tabId == null ? null : await browser.tabs.get(item.tabId).catch(() => null);
    return same(known) ? known : (await browser.tabs.query({})).find(same) || null;
}

async function openQuote(quote) {
    const item = itemOf(quote);
    if (!item) return UI.toast(OC.t("askNoPlace"), "error");
    if (item.library) return openNote(item);
    const tab = await tabOf(item);
    const address = (item.page || item.url).split("#")[0];
    if (tab) await browser.tabs.update(tab.id, { active: true });
    if (item.kind === "video" || item.kind === "recording") {
        const seconds = quoteTime(item, quote) || 0;
        const shown = tab && await PLAYER.seek(tab.id, seconds).catch(() => false);
        if (!shown) await browser.tabs.create({ url: OC.youtubeParts(address) ? `${address}&t=${Math.floor(seconds)}s` : address, windowId });
        return;
    }
    if (quote.page || item.kind === "file") {
        const url = quote.page ? `${address}#page=${quote.page}` : address;
        if (!tab) await browser.tabs.create({ url, windowId });
        else if (quote.page) await browser.tabs.update(tab.id, { url });
        return;
    }
    if (!tab) {
        await browser.tabs.create({ url: SOURCES.quoteLink(address, quote.quote), windowId });
    } else if (!await PAGE.showQuote(tab.id, quote.quote).catch(() => false)) {
        UI.toast(OC.t("askNoPlace"), "error");
    }
}

async function handoff(target) {
    try {
        await browser.runtime.sendMessage({ type: "start-handoff", payload: { items: state.items.map(({ cues, ...item }) => item), target } });
        UI.toast(OC.t("askOpening"));
    } catch (e) {
        UI.toast(e.message || OC.t("errUnknown"), "error");
    }
}

function startOver(items = []) {
    Object.assign(state, { items, turns: [], job: null, pinned: items.length > 0 });
    followTab();
    renderThread();
    render();
    save();
    $("question").focus();
}

function fitQuestion() {
    const field = $("question");
    field.style.height = "auto";
    if (field.scrollHeight) field.style.height = `${Math.min(field.scrollHeight, 160)}px`;
}

async function takeRequest() {
    const request = (await browser.storage.session.get(requestKey()))[requestKey()];
    if (!request) return;
    await browser.storage.session.remove(requestKey());
    if (busy()) return UI.toast(OC.t("askBusy"), "error");
    startOver([request]);
}

async function takeCall() {
    const key = OC.callRequest(windowId);
    if (!(await browser.storage.session.get(key))[key]) return;
    await browser.storage.session.remove(key);
    if (busy()) return UI.toast(OC.t("askBusy"), "error");
    await useFilm();
}

async function checkServer() {
    UI.showServerState($("offlinePill"), await OC.ping());
}

async function restore() {
    const saved = (await browser.storage.session.get(storeKey()))[storeKey()];
    if (!saved) return;
    Object.assign(state, saved);
    listening.restore();
    $("question").value = state.draft || "";
    const turn = state.turns.find(isPending);
    if (turn && state.job && state.job !== "preparing" && !turn.reading) {
        const show = showAnswer(turn);
        finishTurn(turn, followJob(state.job, data => {
            show(data);
            renderTurn(turn);
        }));
        return;
    }
    state.job = null;
    if (turn) turn.status = "stopped";
}

function keepSources() {
    state.items.filter(item => item.file_id).forEach(item => OC.api(sourcePath(item)).catch(() => {}));
}

function bind() {
    $("composer").addEventListener("submit", event => {
        event.preventDefault();
        submit();
    });
    $("question").addEventListener("input", () => {
        state.draft = $("question").value;
        fitQuestion();
        renderSend();
        saveSoon();
    });
    $("question").addEventListener("keydown", event => {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
        event.preventDefault();
        submit();
    });
    $("stop").addEventListener("click", () => {
        stopping = true;
        if (state.job !== "preparing") cancelJob(state.job);
        state.turns.filter(isPending).forEach(renderTurn);
        render();
    });
    $("suggestions").replaceChildren(...SUGGESTIONS.map(key => h("button", { type: "button", class: "pill", text: OC.t(key), onclick: () => ask(OC.t(key)) })));
    $("useFilm").addEventListener("click", useFilm);
    listening.bind();
    $("newChat").addEventListener("click", () => startOver());
    $("pickTabs").addEventListener("click", () => showTabs($("tabList").hidden));
    $("makeCards").addEventListener("click", () => handoff("anki"));
    $("openInApp").addEventListener("click", () => handoff("chat"));
    $("openSettings").addEventListener("click", () => browser.runtime.openOptionsPage());
    $("offlinePill").addEventListener("click", checkServer);
    $("otherTab").addEventListener("click", () => {
        state.items.push(current);
        render();
        save();
    });
    browser.tabs.onActivated.addListener(info => {
        if (info.windowId === windowId) tabChanged();
    });
    browser.tabs.onUpdated.addListener((id, changes, tab) => {
        if (tab.windowId === windowId && tab.active && (changes.url || changes.title)) tabChanged();
    });
    browser.storage.onChanged.addListener((changes, area) => {
        if (area === "session" && changes[requestKey()] && changes[requestKey()].newValue) takeRequest();
        if (area === "session" && changes[OC.callRequest(windowId)]?.newValue) takeCall();
        if (area === "local" && changes.settings) location.reload();
    });
    setInterval(keepSources, KEEPALIVE_MS);
}

async function init() {
    const settings = await OC.getSettings();
    OC.applyTheme(settings);
    await OC.loadLanguage(settings);
    OC.localize();
    UI.renderIcons();
    document.title = OC.t("askTitle");
    windowId = (await browser.windows.getCurrent()).id;
    listening = LISTEN({ state, save, render, follow: followJob, finished: useHeard });
    current = await readTab();
    watchPlayer();
    await restore();
    followTab();
    bind();
    renderThread();
    render();
    fitQuestion();
    $("scroller").scrollTop = $("scroller").scrollHeight;
    await takeRequest();
    await takeCall();
    checkServer();
}

document.addEventListener("DOMContentLoaded", init);
