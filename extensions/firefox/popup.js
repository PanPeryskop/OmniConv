const $ = id => document.getElementById(id);
const { h, icon } = UI;
const INFO_TTL = 10 * 60 * 1000;
const MAX_FILES = 20;

const state = {
    tab: { url: "", title: "" },
    url: "",
    settings: null,
    view: null,
    yt: null,
    sp: false,
    withCookies: false,
    ytMode: "video",
    info: null,
    chips: [],
    selected: null,
    userPicked: false,
    loadToken: 0,
    mediaLoaded: false,
    fileType: null,
    fileName: "",
    fileExt: "",
    targets: [],
    target: null,
    toolsLoaded: false,
    item: null,
    files: [],
    chosen: new Set(),
    highlight: null
};

function send(type, extra = {}) {
    return browser.runtime.sendMessage({ type, ...extra });
}

function hostOf(url) {
    try {
        return new URL(url).hostname.replace(/^www\./, "");
    } catch {
        return "";
    }
}

function ytThumb(url) {
    const m = /[?&]v=([\w-]{6,})/.exec(url || "");
    return m ? `https://i.ytimg.com/vi/${m[1]}/hqdefault.jpg` : null;
}

function setTab(name) {
    state.view = name;
    document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
    for (const v of ["media", "file", "tools", "queue"]) $(`view-${v}`).hidden = v !== name;
    if (name === "media" && !state.mediaLoaded) {
        state.mediaLoaded = true;
        setupMedia();
    }
    if (name === "tools" && !state.toolsLoaded) {
        state.toolsLoaded = true;
        setupTools();
    }
}

async function checkServer() {
    state.problem = await OC.ping();
    UI.showServerState($("offlinePill"), state.problem);
    return !state.problem;
}

function currentMediaUrl() {
    if (state.yt) return state.ytMode === "playlist" ? state.yt.playlist : state.yt.video || state.url;
    return state.url;
}

function isPlaylistMode() {
    return state.info ? !!state.info.is_playlist : state.ytMode === "playlist";
}

function presetChips() {
    const keys = ["best", "1080", "720", "480", "audio"];
    const pref = state.settings.defaultQuality;
    if (/^\d+$/.test(pref) && !keys.includes(pref)) keys.splice(1, 0, pref);
    return keys.map(key => {
        const f = OC.presetFormat(key);
        const audio = key === "audio";
        const best = key === "best";
        return {
            label: f.formatLabel,
            formatId: f.formatId,
            audio,
            best,
            height: +key || 0
        };
    });
}

function serverChips(formats) {
    const seen = new Set();
    const out = [];
    for (const f of formats) {
        const label = OC.serverFormatLabel(f);
        if (seen.has(label)) continue;
        seen.add(label);
        const audio = f.format_id === "bestaudio/best";
        const best = f.format_id === "bestvideo+bestaudio/best" || f.format_id === "best";
        const sub = audio || best ? "" : [OC.formatBytes(f.filesize), (f.ext || "").toUpperCase()].filter(Boolean).join(" · ");
        out.push({ label, formatId: f.format_id || "best", sub, audio, best, height: OC.labelHeight(label) });
    }
    if (!out.some(c => c.audio)) out.push(presetChips().find(c => c.audio));
    return out;
}

function pickChip(chips) {
    if (state.userPicked && state.selected) {
        const same = chips.find(c => c.label === state.selected.label);
        if (same) return same;
    }
    const pref = state.settings.defaultQuality;
    if (pref === "audio") return chips.find(c => c.audio) || chips[0];
    if (/^\d+$/.test(pref)) {
        const fit = chips.filter(c => c.height && c.height <= +pref).sort((a, b) => b.height - a.height)[0];
        if (fit) return fit;
    }
    return chips.find(c => c.best) || chips[0];
}

function renderChips() {
    $("formatChips").replaceChildren(...state.chips.map(c => h("button", {
        type: "button",
        class: `chip${c === state.selected ? " selected" : ""}`,
        title: c.formatId,
        onclick: () => {
            state.selected = c;
            state.userPicked = true;
            renderChips();
        }
    },
    h("span", { class: "chip-label" }, c.audio ? icon("music", 13) : c.best ? icon("zap", 13) : null, c.label),
    c.sub ? h("span", { class: "chip-sub", text: c.sub }) : null)));
    updateDownloadLabel();
}

function updateDownloadLabel() {
    const label = state.selected ? state.selected.label : "";
    $("downloadLabel").textContent = OC.t(isPlaylistMode() ? "btnDownloadPlaylist" : "btnDownload", [label]);
}

function setThumb(src) {
    const img = $("thumbImg");
    const fallback = () => {
        img.hidden = true;
        $("noThumb").hidden = false;
    };
    if (!src) return fallback();
    img.onerror = fallback;
    img.hidden = false;
    $("noThumb").hidden = true;
    if (img.getAttribute("src") !== src) img.src = src;
}

function showOffline(problem) {
    $("mediaMain").hidden = true;
    $("mediaEmpty").hidden = true;
    $("mediaOffline").hidden = false;
    $("offlineTitle").textContent = OC.t(problem.denied ? "deniedTitle" : "offlineTitle");
    $("offlineUrl").textContent = problem.denied ? problem.message : OC.normalizeServer(state.settings.serverUrl);
}

function askBeforeChecking() {
    $("mediaMain").hidden = true;
    $("mediaOffline").hidden = true;
    $("mediaAsk").hidden = false;
    $("askHost").textContent = hostOf(state.url);
}

function setupMedia() {
    if (!OC.isWebUrl(state.url)) {
        $("mediaEmpty").hidden = false;
        return;
    }
    state.sp = OC.isSharePoint(state.url);
    state.yt = state.sp ? null : OC.youtubeParts(state.url);
    const both = state.yt && state.yt.video && state.yt.playlist;
    if (state.yt && !state.yt.video && state.yt.playlist) state.ytMode = "playlist";
    $("ytSwitch").hidden = !both;
    syncSwitch();
    if (state.sp || state.yt || OC.isMediaSite(state.url)) loadInfo(false);
    else askBeforeChecking();
}

function syncSwitch() {
    document.querySelectorAll("#ytSwitch button").forEach(b => b.classList.toggle("active", b.dataset.mode === state.ytMode));
}

async function loadInfo(force) {
    const url = currentMediaUrl();
    const token = ++state.loadToken;
    const playlist = state.ytMode === "playlist";
    const provisionalThumb = playlist ? null : ytThumb(url);
    const knownTitle = !playlist && state.tab.title ? state.tab.title : "";

    state.info = null;
    $("mediaOffline").hidden = true;
    $("mediaEmpty").hidden = true;
    $("mediaAsk").hidden = true;
    $("mediaMain").hidden = false;
    $("infoError").hidden = true;
    $("infoOpenApp").hidden = true;
    $("infoLogin").hidden = true;
    $("playlistBox").hidden = true;
    $("durationBadge").hidden = true;
    $("platformBadge").hidden = true;
    $("mediaCard").className = ["card", "loading", provisionalThumb && "has-thumb", knownTitle && "title-known"].filter(Boolean).join(" ");
    setThumb(provisionalThumb);
    $("mediaTitle").textContent = knownTitle || " ";
    $("mediaSub").textContent = " ";

    state.chips = state.sp ? sharePointChips(null) : presetChips();
    state.selected = pickChip(state.chips);
    renderChips();

    try {
        const route = state.sp ? "sharepoint" : "youtube";
        let info = force ? null : await OC.cacheGet(`info:${url}`, INFO_TTL);
        if (!info) {
            const cookies = state.sp || state.withCookies ? await OC.loginCookies(url, state.tab.storeId) : null;
            const json = cookies ? { url, cookies } : { url };
            info = await OC.api(`/api/${route}/info`, { method: "POST", json, timeout: 120000 });
            OC.cacheSet(`info:${url}`, info).catch(() => {});
        }
        if (token !== state.loadToken) return;
        state.info = info;
        if (state.sp) renderSharePointInfo(info, url);
        else renderInfo(info, url);
    } catch (e) {
        if (token !== state.loadToken) return;
        const nothingHere = !e.offline && !e.denied && !state.sp && !state.yt && !e.platform && (OC.NO_MEDIA_ERRORS.includes(e.category) || !(await pageHasMedia()));
        if (token !== state.loadToken) return;
        if (nothingHere) {
            $("mediaMain").hidden = true;
            $("mediaEmpty").hidden = false;
            return;
        }
        if (!state.sp && !state.withCookies && OC.LOGIN_ERRORS.includes(e.category) && state.settings.browserCookies && await OC.hasLoginAccess()) {
            state.withCookies = true;
            return loadInfo(true);
        }
        $("mediaCard").className = "card";
        if (!provisionalThumb) setThumb(null);
        if (e.offline || e.denied) return showOffline(e);
        $("mediaTitle").textContent = knownTitle || state.tab.title || url;
        $("mediaSub").textContent = hostOf(url);
        $("infoErrorText").textContent = state.sp && e.category === "auth" ? OC.t("errSharePointAuth") : OC.mediaErrorText(e.category, e.message);
        $("infoOpenApp").hidden = !state.sp;
        $("infoLogin").hidden = !(OC.LOGIN_ERRORS.includes(e.category) && OC.isPrivateChannel(state.settings.serverUrl) && !await OC.hasLoginAccess());
        $("infoError").hidden = false;
    }
}

async function pageHasMedia() {
    return (await PAGE.hasMedia(state.tab.id).catch(() => true)) !== false;
}

function sharePointChips(info) {
    if (info && info.kind === "file") return [{ label: OC.t("fmtFile"), formatId: "file", best: true }];
    const chips = [{ label: OC.t("fmtBest"), formatId: "auto", best: true }];
    if (!info || info.has_audio !== false) chips.push({ label: OC.t("fmtAudio"), formatId: "audio", audio: true });
    return chips;
}

function renderSharePointInfo(info, url) {
    $("mediaCard").className = "card";
    setThumb(info.thumbnail || null);
    $("mediaTitle").textContent = info.title || info.filename || state.tab.title || url;
    $("mediaSub").textContent = [info.uploader, info.kind === "file" ? OC.formatBytes(info.size) : null].filter(Boolean).join(" · ") || hostOf(url);
    const duration = OC.formatDuration(info.duration);
    $("durationBadge").hidden = !duration;
    $("durationBadge").textContent = duration;
    $("platformBadge").hidden = false;
    $("platformBadge").textContent = "SharePoint";
    state.chips = sharePointChips(info);
    state.selected = pickChip(state.chips);
    renderChips();
}

function renderInfo(info, url) {
    $("mediaCard").className = "card";
    setThumb(info.thumbnail || ytThumb(url));
    $("mediaTitle").textContent = info.title || state.tab.title || url;
    const count = info.playlist_count || (info.entries || []).length;
    $("mediaSub").textContent = [info.uploader, info.is_playlist ? OC.t("lblItems", [String(count)]) : null]
        .filter(Boolean).join(" · ") || hostOf(url);

    const duration = OC.formatDuration(info.duration);
    $("durationBadge").hidden = !duration;
    $("durationBadge").textContent = duration;
    const platform = info.platform && info.platform !== "other" ? info.platform : "";
    $("platformBadge").hidden = !platform;
    $("platformBadge").textContent = platform;

    if (info.is_playlist) {
        const entries = (info.entries || []).slice(0, 100);
        $("plHead").textContent = OC.t("lblPlaylistItems", [String(count)]);
        $("plList").replaceChildren(...entries.map(e => h("li", {},
            h("span", { text: e.title || e.id || "-" }),
            e.duration ? ` · ${OC.formatDuration(e.duration)}` : null)));
        $("playlistBox").hidden = entries.length === 0;
        state.chips = presetChips();
    } else {
        state.chips = info.formats && info.formats.length ? serverChips(info.formats) : presetChips();
    }
    state.selected = pickChip(state.chips);
    renderChips();
}

function flashButton(btn, labelEl, key, restore) {
    btn.classList.add("success");
    labelEl.textContent = OC.t(key);
    setTimeout(() => {
        btn.classList.remove("success");
        restore();
    }, 1100);
}

async function startDownload() {
    if (!state.selected) return;
    const btn = $("downloadBtn");
    btn.disabled = true;
    const url = currentMediaUrl();
    const info = state.info;
    const playlist = isPlaylistMode();
    try {
        const id = await send("start-media", {
            payload: {
                url,
                formatId: state.selected.formatId,
                formatLabel: state.selected.label,
                isPlaylist: playlist,
                title: (info && info.title) || (!playlist && state.tab.title) || null,
                thumbnail: (info && info.thumbnail) || ytThumb(url),
                storeId: state.tab.storeId,
                withCookies: state.withCookies
            }
        });
        state.highlight = id;
        flashButton(btn, $("downloadLabel"), "btnAdded", updateDownloadLabel);
        setTimeout(() => setTab("queue"), 500);
    } catch (e) {
        UI.toast((e && e.message) || OC.t("errUnknown"), "error");
    } finally {
        setTimeout(() => { btn.disabled = false; }, 700);
    }
}

function setupFile() {
    if (!OC.isWebUrl(state.url)) return;
    const name = OC.filenameFromUrl(state.url);
    const ext = OC.extOf(name);
    const type = OC.fileTypeForUrl(state.url) || (OC.CARD_EXT.has(ext) ? "document" : null);
    if (!type) return;
    state.fileType = type;
    state.fileName = name;
    state.fileExt = ext;
    document.querySelector('.tab[data-tab="file"]').hidden = false;
    const iconName = { image: "image", audio: "audio", video: "video", document: "doc" }[type] || "file";
    $("fileIcon").replaceChildren(icon(iconName, 22));
    $("fileName").textContent = state.fileName;
    $("fileType").textContent = `${OC.t(`type_${type}`)} · ${state.fileExt.toUpperCase()}`;
    state.targets = OC.targetsFor(ext);
    state.target = state.targets[0];
    $("convertBox").hidden = !state.targets.length;
    $("ocrBtn").hidden = type !== "image";
    if (state.targets.length) renderTargets();
    renderFileActions();
}

function actionRow(iconName, label, onclick, extra) {
    return h(extra ? "div" : "button", { type: extra ? null : "button", class: "action", onclick: extra ? null : onclick },
        h("span", { class: "action-icon" }, icon(iconName, 16)),
        h("span", { class: "action-label", text: label }),
        extra || h("span", { class: "action-go" }, icon("chevron", 14)));
}

function renderFileActions() {
    const ext = state.fileExt;
    const rows = [];
    if (OC.isReadable(ext)) rows.push(actionRow("chat", OC.t("actAskFile"), openSidebar));
    if (ext === "pdf") rows.push(actionRow("pdf", OC.t("actPdfTools"), () => handoff("pdf")));
    if (OC.isReadable(ext)) rows.push(actionRow("cards", OC.t("actCards"), () => handoff("anki")));
    if (["image", "audio", "video"].includes(state.fileType) || ext === "pdf") {
        const levels = h("span", { class: "levels" }, Object.keys(OC.COMPRESS_LEVELS).map(level => h("button", {
            type: "button",
            class: "level",
            text: OC.t(`lvl_${level}`),
            onclick: () => compress(level)
        })));
        rows.push(actionRow("shrink", OC.t("actCompress"), null, levels));
    }
    $("fileActions").replaceChildren(...rows);
    $("fileActions").hidden = !rows.length;
}

async function runAction(type, payload) {
    try {
        state.highlight = await send(type, { payload });
        setTab("queue");
    } catch (e) {
        UI.toast((e && e.message) || OC.t("errUnknown"), "error");
    }
}

function handoff(target, items = [state.item], tool = null) {
    return runAction("start-handoff", { items, target, tool });
}

function openCall() {
    const asked = browser.storage.session.set({ [OC.callRequest(state.tab.windowId)]: true });
    Promise.allSettled([asked, OC.openPanel(state.tab.windowId)]).finally(() => window.close());
}

function openSidebar() {
    OC.openPanel(state.tab.windowId).catch(() => {}).finally(() => window.close());
}

function compress(level) {
    return runAction("start-compress", { sourceUrl: state.url, level, title: state.fileName });
}

async function saveArticle(target) {
    try {
        state.highlight = await send("save-article", { tabId: state.tab.id, target });
        setTab("queue");
    } catch (e) {
        UI.toast((e && e.message) || OC.t("errUnknown"), "error");
    }
}

async function snip() {
    await send("snip", { tabId: state.tab.id });
    window.close();
}

function renderPageActions(selection) {
    const { item } = state;
    const rows = [];
    if (item) {
        const ask = { video: "actAskVideo", file: "actAskFile", recording: "actAskFile" }[item.kind] || "actAskPage";
        const cards = { video: "actCardsVideo", file: "actCards", recording: "actCards" }[item.kind] || "actCardsPage";
        rows.push(actionRow("chat", OC.t(ask), openSidebar));
        rows.push(actionRow("cards", OC.t(cards), () => handoff("anki")));
        if (selection.trim().length >= OC.SHORT_TEXT) {
            rows.push(actionRow("cards", OC.t("actCardsSelection"), () => runAction("make-cards", { item: SOURCES.fromSelection(state.tab, selection.trim()) })));
        }
        rows.push(actionRow("scan", OC.t("actSnip"), snip));
    }
    $("pageActions").replaceChildren(...rows);
    $("pageActions").hidden = !rows.length;
}

function chosenFiles() {
    return state.files.filter(file => state.chosen.has(file.url));
}

function renderFilesActions() {
    const files = chosenFiles();
    const readable = files.filter(file => !file.ext || OC.isReadable(file.ext));
    const items = () => readable.map(file => SOURCES.fromLink(file.url, file.name));
    const enough = files.length > 0 && files.length <= MAX_FILES;
    const button = (name, key, enabled, onclick) => h("button", { type: "button", class: "pill", disabled: !enabled, onclick }, icon(name, 13), OC.t(key));
    const canRead = enough && readable.length === files.length;
    $("filesActions").replaceChildren(
        button("chat", "actAsk", canRead, () => handoff("chat", items())),
        button("cards", "actCardsShort", canRead, () => handoff("anki", items())),
        button("pdf", "actMerge", enough && files.length > 1 && files.every(file => !file.ext || file.ext === "pdf"), () => handoff("pdf", items(), "merge")),
        button("download", "actSaveFiles", files.length > 0, async () => {
            await send("save-files", { files });
            UI.toast(OC.t("toastSaving"));
        }));
}

function renderFiles() {
    const all = h("label", { class: "file-row all" },
        h("input", { type: "checkbox", checked: state.chosen.size === state.files.length, onchange: event => {
            state.chosen = new Set(event.target.checked ? state.files.map(file => file.url) : []);
            renderFiles();
        } }), h("span", { text: OC.t("lblAllFiles") }));
    $("filesList").replaceChildren(all, ...state.files.map(file => h("label", { class: "file-row" },
        h("input", { type: "checkbox", checked: state.chosen.has(file.url), onchange: event => {
            state.chosen[event.target.checked ? "add" : "delete"](file.url);
            renderFiles();
        } }), h("span", { text: file.name, title: file.name }), h("small", { text: file.ext.toUpperCase() }))));
    renderFilesActions();
}

async function setupFiles() {
    state.files = await PAGE.files(state.tab.id).catch(() => []);
    if (!state.files.length) return;
    $("filesLabel").textContent = OC.t("lblPageFiles", [String(state.files.length)]);
    $("filesBox").hidden = false;
    $("filesHead").addEventListener("click", () => {
        const open = $("filesBody").hidden;
        $("filesBody").hidden = !open;
        $("filesHead").setAttribute("aria-expanded", String(open));
    });
    renderFiles();
}

async function setupTools() {
    const base = OC.normalizeServer(state.settings.serverUrl);
    $("appPages").replaceChildren(...OC.APP_PAGES.map(page => h("button", {
        type: "button",
        class: "page",
        onclick: async () => {
            await browser.tabs.create({ url: base + page.path });
            window.close();
        }
    }, icon(page.icon, 16), h("span", { text: OC.t(page.key) }))));
    renderPageActions("");
    if (!state.item || state.tab.id == null) return;
    $("saveBox").hidden = state.item.kind !== "page";
    $("saveChips").replaceChildren(...OC.PAGE_TARGETS.map(target => h("button", { type: "button", class: "chip", onclick: () => saveArticle(target) },
        h("span", { class: "chip-label", text: OC.targetLabel(target) }))));
    setupFiles();
    const selection = await PAGE.selection(state.tab.id).catch(() => "");
    if (selection) renderPageActions(selection);
}

function renderTargets() {
    $("targetChips").replaceChildren(...state.targets.map(f => h("button", {
        type: "button",
        class: `chip${f === state.target ? " selected" : ""}`,
        onclick: () => {
            state.target = f;
            renderTargets();
        }
    },
    h("span", { class: "chip-label", text: OC.targetLabel(f) }))));
    $("convertLabel").textContent = OC.t("btnConvertTo", [OC.targetLabel(state.target)]);
}

async function startConvert(kind) {
    const btn = kind === "ocr" ? $("ocrBtn") : $("convertBtn");
    btn.disabled = true;
    try {
        const id = await send("start-convert", {
            payload: { sourceUrl: state.url, target: kind === "ocr" ? null : state.target, kind, title: state.fileName }
        });
        state.highlight = id;
        setTimeout(() => setTab("queue"), 250);
    } catch (e) {
        UI.toast((e && e.message) || OC.t("errUnknown"), "error");
    } finally {
        setTimeout(() => { btn.disabled = false; }, 700);
    }
}

function jobIcon(job) {
    if (job.kind === "ocr") return "text";
    if (job.kind === "convert") return "convert";
    if (job.kind === "compress") return "shrink";
    if (job.kind === "clip") return "cards";
    if (job.kind === "handoff") return { pdf: "pdf", chat: "chat" }[job.payload && job.payload.target] || "cards";
    if (job.isPlaylist) return "list";
    return job.formatLabel === OC.t("fmtAudio") ? "music" : "film";
}

function metaParts(job) {
    const parts = [];
    switch (job.status) {
        case "starting":
            parts.push(job.statusText || OC.t("stStarting"));
            break;
        case "processing":
            parts.push(job.statusText || OC.t("stProcessing"));
            if (job.progress > 0) parts.push(`${Math.floor(job.progress)}%`);
            if (job.speed) parts.push(`${OC.formatBytes(job.speed)}/s`);
            if (job.eta) parts.push(OC.t("lblEta", [OC.formatDuration(job.eta)]));
            break;
        case "saving":
            parts.push(job.statusText || OC.t("stSaving"));
            break;
        case "done":
            parts.push(["ocr", "handoff", "clip"].includes(job.kind) && job.statusText ? job.statusText : OC.t("stDone"));
            if (job.formatLabel) parts.push(job.formatLabel);
            if (job.kind === "compress" && job.inputSize && job.outputSize) {
                parts.push(`${OC.formatBytes(job.inputSize)} → ${OC.formatBytes(job.outputSize)}`);
            } else if (job.outputSize) {
                parts.push(OC.formatBytes(job.outputSize));
            }
            parts.push(new Date(job.updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
            break;
        case "error":
            parts.push(job.error || OC.t("errUnknown"));
            break;
        case "cancelled":
            parts.push(OC.t("stCancelled"));
            break;
        default:
            parts.push(job.status);
    }
    return parts;
}

function jobActions(job) {
    const b = (name, titleKey, fn, cls = "") => h("button", {
        type: "button",
        class: `icon-btn ${cls}`,
        title: OC.t(titleKey),
        onclick: fn
    }, icon(name, 15));
    const missing = () => UI.toast(OC.t("errFileMissing"), "error");
    const btns = [];
    if (OC.isActive(job)) {
        btns.push(b("x", "actCancel", () => send("cancel", { id: job.id }), "danger"));
    } else {
        if (job.status === "done" && job.downloadId != null) {
            btns.push(b("play", "actOpen", () => browser.downloads.open(job.downloadId).catch(missing)));
            btns.push(b("folder", "actShow", () => browser.downloads.show(job.downloadId).catch(missing)));
        }
        if (job.deckId) {
            btns.push(b("external", "actOpenDeck", async () => {
                await send("open-app", { page: `/anki?deck=${encodeURIComponent(job.deckId)}` });
                window.close();
            }));
        }
        if (job.kind === "ocr" && job.text) {
            btns.push(b("copy", "actCopy", async () => {
                try {
                    await navigator.clipboard.writeText(job.text);
                    UI.toast(OC.t("toastCopied"));
                } catch {
                    UI.toast(OC.t("errUnknown"), "error");
                }
            }));
        }
        if ((job.status === "error" && job.retryable !== false) || job.status === "cancelled") {
            btns.push(b("retry", "actRetry", () => send("retry", { id: job.id })));
        }
        btns.push(b("trash", "actRemove", () => send("remove", { id: job.id }), "danger"));
    }
    return h("div", { class: "job-actions" }, btns);
}

function jobItem(job) {
    const fallbackIcon = () => icon(jobIcon(job), 18);
    const thumb = h("div", { class: "job-thumb" }, job.thumbnail
        ? h("img", { src: job.thumbnail, alt: "", onerror: e => e.target.replaceWith(fallbackIcon()) })
        : fallbackIcon());
    const parts = metaParts(job);
    const meta = h("div", { class: "job-meta" }, parts.flatMap((p, i) => i === 0
        ? [h("span", { class: "state", text: p })]
        : [h("span", { class: "sep", text: "·" }), h("span", { text: p })]));
    const body = h("div", { class: "job-body" }, h("div", { class: "job-title", title: job.title, text: job.title || "-" }), meta);
    if (OC.isActive(job)) {
        const pct = Math.max(0, Math.min(100, job.progress || 0));
        const indeterminate = job.status !== "processing" || pct <= 0;
        const fill = h("span");
        fill.style.width = `${pct}%`;
        body.append(h("div", { class: `bar${indeterminate ? " indeterminate" : ""}` }, fill));
    }
    if (job.text) body.append(h("div", { class: "job-text", text: job.text }));
    return h("div", { class: `job ${job.status}`, dataset: { id: job.id, thumb: job.thumbnail || "" } }, thumb, body, jobActions(job));
}

function renderQueue(jobs) {
    const active = jobs.filter(OC.isActive).length;
    const finished = jobs.length - active;
    $("queueCount").hidden = !active;
    $("queueCount").textContent = String(active);
    $("queueHead").hidden = !finished;
    $("queueEmpty").hidden = jobs.length > 0;

    const list = $("queueList");
    const existing = new Map([...list.children].map(el => [el.dataset.id, el]));
    const seen = new Set();
    jobs.forEach((job, i) => {
        const sig = JSON.stringify([
            job.status, Math.floor(job.progress || 0), job.statusText, job.title, job.error,
            job.speed ? Math.round(job.speed / 51200) : 0, job.eta, job.downloadId, job.outputSize, !!job.text, job.retryable
        ]);
        let el = existing.get(job.id);
        if (!el || el.dataset.sig !== sig) {
            const fresh = jobItem(job);
            fresh.dataset.sig = sig;
            if (el) {
                if (el.dataset.thumb === fresh.dataset.thumb) fresh.querySelector(".job-thumb").replaceWith(el.querySelector(".job-thumb"));
                el.replaceWith(fresh);
            }
            el = fresh;
        }
        if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null);
        seen.add(job.id);
    });
    for (const [id, el] of existing) if (!seen.has(id)) el.remove();

    if (state.highlight) {
        const el = [...list.children].find(c => c.dataset.id === state.highlight);
        if (el) {
            el.classList.add("flash");
            el.scrollIntoView({ block: "nearest" });
            state.highlight = null;
        }
    }
}

function bind() {
    document.querySelectorAll(".tab").forEach(b => b.addEventListener("click", () => setTab(b.dataset.tab)));
    document.querySelectorAll("#ytSwitch button").forEach(b => b.addEventListener("click", () => {
        if (state.ytMode === b.dataset.mode) return;
        state.ytMode = b.dataset.mode;
        syncSwitch();
        loadInfo(false);
    }));
    $("offlinePill").addEventListener("click", async () => {
        const ok = await checkServer();
        if (ok && !$("mediaOffline").hidden) loadInfo(true);
    });
    $("infoOpenApp").addEventListener("click", async () => {
        await send("open-app", { url: currentMediaUrl() });
        window.close();
    });
    $("openApp").addEventListener("click", async () => {
        await send("open-app", { url: state.url });
        window.close();
    });
    const openSettings = () => {
        browser.runtime.openOptionsPage();
        window.close();
    };
    $("openSettings").addEventListener("click", openSettings);
    $("offlineSettings").addEventListener("click", openSettings);
    $("offlineRetry").addEventListener("click", async () => {
        const ok = await checkServer();
        if (ok) loadInfo(true);
        else UI.toast(state.problem.denied ? state.problem.message : OC.t("statusOffline"), "error");
    });
    $("infoRetry").addEventListener("click", () => loadInfo(true));
    $("infoLogin").addEventListener("click", async () => {
        if (!await OC.askLoginAccess()) return;
        state.settings = await OC.saveSettings({ browserCookies: true });
        state.withCookies = true;
        loadInfo(true);
    });
    $("checkPage").addEventListener("click", () => loadInfo(false));
    $("downloadBtn").addEventListener("click", startDownload);
    $("convertBtn").addEventListener("click", () => startConvert("convert"));
    $("ocrBtn").addEventListener("click", () => startConvert("ocr"));
    $("clearFinished").addEventListener("click", () => send("clear-finished"));
    browser.storage.onChanged.addListener((changes, area) => {
        if (area === "local" && changes.jobs) renderQueue(changes.jobs.newValue || []);
    });
}

async function init() {
    state.settings = await OC.getSettings();
    OC.applyTheme(state.settings);
    await OC.loadLanguage(state.settings);
    OC.localize();
    UI.renderIcons();
    bind();
    send("seen").catch(() => {});

    try {
        const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
        if (tab) state.tab = { id: tab.id, windowId: tab.windowId, url: tab.url || "", title: tab.title || "", storeId: tab.cookieStoreId || null };
    } catch {
        state.tab = { url: "", title: "" };
    }
    state.url = state.tab.url;
    $("recordCall").hidden = !OC.isCallPage(state.url);
    $("recordCall").addEventListener("click", openCall);
    state.item = SOURCES.describe({ ...state.tab, cookieStoreId: state.tab.storeId });

    const { jobs } = await browser.storage.local.get("jobs");
    renderQueue(jobs || []);
    checkServer();
    setupFile();

    if (state.fileType) setTab("file");
    else if (!OC.isWebUrl(state.url)) setTab((jobs || []).length ? "queue" : "tools");
    else setTab(OC.isSharePoint(state.url) || OC.isMediaSite(state.url) || await pageHasMedia() ? "media" : "tools");
}

document.addEventListener("DOMContentLoaded", init);
