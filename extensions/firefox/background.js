const JOBS_KEY = "jobs";
const MAX_FINISHED = 60;
const POLL_MS = 1500;
const POLL_ALARM = "omniconv-poll";
const MAX_MISSES = 20;
const SNIP_SCALE = 2;
const AWAKE_MS = 5000;
const NOTICE_ICON = browser.runtime.getURL(browser.runtime.getManifest().icons["128"]);

let writeChain = Promise.resolve();
let langReady = OC.loadLanguage();
let pollTimer = null;
const snips = new Map();
let polling = false;
let working = 0;
let awakeTimer = null;

function keepAwake(work) {
    return async (...args) => {
        working++;
        awakeTimer = awakeTimer || setInterval(() => browser.runtime.getPlatformInfo(), AWAKE_MS);
        try {
            return await work(...args);
        } finally {
            if (!--working) {
                clearInterval(awakeTimer);
                awakeTimer = null;
            }
        }
    };
}

async function readJobs() {
    const { jobs } = await browser.storage.local.get(JOBS_KEY);
    return jobs || [];
}

function trimJobs(jobs) {
    let finished = 0;
    return jobs.filter(j => OC.isActive(j) || finished++ < MAX_FINISHED);
}

function mutateJobs(fn) {
    const next = writeChain.then(async () => {
        const jobs = await readJobs();
        const result = fn(jobs);
        await browser.storage.local.set({ [JOBS_KEY]: trimJobs(jobs) });
        return result;
    });
    writeChain = next.catch(() => {});
    return next;
}

async function getJob(id) {
    return (await readJobs()).find(j => j.id === id) || null;
}

async function addJob(job) {
    const now = Date.now();
    const full = { id: OC.uid(), status: "starting", progress: 0, createdAt: now, updatedAt: now, ...job };
    await mutateJobs(jobs => { jobs.unshift(full); });
    refreshBadge();
    return full;
}

async function patchJob(id, patch) {
    const job = await mutateJobs(jobs => {
        const j = jobs.find(x => x.id === id);
        if (!j) return null;
        Object.assign(j, patch, { updatedAt: Date.now() });
        return { ...j };
    });
    refreshBadge();
    return job;
}

async function transitionJob(id, from, patch) {
    const job = await mutateJobs(jobs => {
        const j = jobs.find(x => x.id === id);
        if (!j || !from.includes(j.status)) return null;
        Object.assign(j, patch, { updatedAt: Date.now() });
        return { ...j };
    });
    if (job) refreshBadge();
    return job;
}

async function refreshBadge() {
    try {
        const jobs = await readJobs();
        const active = jobs.filter(OC.isActive);
        const { unseenError } = await browser.storage.local.get("unseenError");
        let text = "";
        let color = "#1c1c1e";
        if (active.length === 1 && active[0].status === "processing" && active[0].progress > 0) {
            text = `${Math.floor(active[0].progress)}%`;
        } else if (active.length) {
            text = String(active.length);
        } else if (unseenError) {
            text = "!";
            color = "#ff453a";
        }
        await browser.action.setBadgeBackgroundColor({ color });
        if (browser.action.setBadgeTextColor) await browser.action.setBadgeTextColor({ color: "#ffffff" });
        await browser.action.setBadgeText({ text });
    } catch {
        return;
    }
}

async function notify(id, title, message) {
    const settings = await OC.getSettings();
    if (!settings.notifications) return;
    try {
        await browser.notifications.create(`oc:${id}`, { type: "basic", iconUrl: NOTICE_ICON, title, message: message || "" });
    } catch {
        return;
    }
}

function notifyStart(job) {
    notify(job.id, OC.t("ntfStartTitle"), [job.title, job.formatLabel].filter(Boolean).join(" · "));
}

async function failJob(id, error) {
    if (error && error.userCancelled) {
        await patchJob(id, { status: "cancelled", statusText: "", error: null });
        return;
    }
    const message = (error && error.message) || String(error || OC.t("errUnknown"));
    const job = await patchJob(id, {
        status: "error",
        error: message,
        retryable: !(error && error.retryable === false),
        saveFailed: !!(error && error.saveFailed),
        statusText: ""
    });
    await browser.storage.local.set({ unseenError: true });
    refreshBadge();
    if (job) notify(id, OC.t("ntfErrorTitle"), `${job.title}\n${message}`);
}

function sharePointFormat(formatId) {
    if (formatId === "file" || formatId === "audio" || formatId === "auto") return formatId;
    return formatId === "bestaudio/best" ? "audio" : "auto";
}

async function startMedia({ url, formatId, formatLabel, isPlaylist, title, thumbnail, source, storeId, withCookies }) {
    const sharepoint = OC.isSharePoint(url);
    if (sharepoint) {
        formatId = sharePointFormat(formatId);
        isPlaylist = false;
        if (formatId === "auto") formatLabel = OC.t("fmtBest");
    }
    const job = await addJob({
        kind: "media",
        provider: sharepoint ? "sharepoint" : "youtube",
        title: title || url,
        titleIsUrl: !title,
        url,
        thumbnail: thumbnail || null,
        formatLabel,
        isPlaylist: !!isPlaylist,
        statusText: OC.t("stStarting"),
        payload: { url, formatId, isPlaylist: !!isPlaylist, storeId: storeId || null, withCookies: sharepoint || !!withCookies }
    });
    if (source !== "popup") notifyStart(job);
    runMedia(job.id);
    return job;
}

const runMedia = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    const { url, formatId, isPlaylist, storeId, withCookies } = job.payload;
    try {
        const cookies = withCookies ? await OC.loginCookies(url, storeId) : null;
        const extra = cookies ? { cookies } : {};
        const data = job.provider === "sharepoint"
            ? await OC.api("/api/sharepoint/download", {
                method: "POST",
                json: { url, mode: formatId, title: job.titleIsUrl ? "" : job.title, ...extra }
            })
            : await OC.api("/api/youtube/download", {
                method: "POST",
                json: { url, format_id: formatId, is_playlist: isPlaylist, ...extra }
            });
        const next = await transitionJob(id, ["starting"], { status: "processing", serverJobId: data.job_id, statusText: OC.t("stQueued"), misses: 0 });
        if (!next) return cancelOnServer(job, data.job_id);
        schedulePoll(0);
    } catch (e) {
        const current = await getJob(id);
        if (current && current.status === "starting") await failJob(id, e);
    }
});

async function startConvert({ sourceUrl, item, snip, target, kind, title, source }) {
    const ocr = kind === "ocr";
    const job = await addJob({
        kind: ocr ? "ocr" : "convert",
        title: title || (item && item.title) || OC.filenameFromUrl(sourceUrl) || OC.t("lblFile"),
        url: sourceUrl || (item && item.url) || null,
        thumbnail: null,
        formatLabel: ocr ? OC.t("fmtOcrText") : OC.targetLabel(target),
        statusText: OC.t("stUploading"),
        payload: { sourceUrl: sourceUrl || null, item: item || null, snip: Boolean(snip), target: ocr ? null : String(target).toLowerCase() }
    });
    if (snip) snips.set(job.id, snip);
    if (source !== "popup" && !snip) notifyStart(job);
    runConvert(job.id);
    return job;
}

async function uploadFromUrl(sourceUrl) {
    let file;
    try {
        file = await SOURCES.fetchFile(sourceUrl);
    } catch (e) {
        if (!OC.isWebUrl(sourceUrl)) throw e;
        return (await OC.api("/api/upload-url", { method: "POST", json: { url: sourceUrl }, timeout: 600000 })).data;
    }
    return SOURCES.send("/api/upload", file);
}

async function uploadForJob(job) {
    const { sourceUrl, item, snip } = job.payload;
    if (item) return SOURCES.send("/api/upload", await SOURCES.fileOf(item));
    if (!snip) return uploadFromUrl(sourceUrl);
    const blob = snips.get(job.id);
    if (!blob) throw new OC.ApiError(OC.t("errSnipLost"), { retryable: false });
    return SOURCES.send("/api/upload", { blob, name: "fragment.png" });
}

async function startCompress({ sourceUrl, level, title, source }) {
    const job = await addJob({
        kind: "compress",
        title: title || OC.filenameFromUrl(sourceUrl) || OC.t("lblFile"),
        url: sourceUrl,
        thumbnail: null,
        formatLabel: OC.t(`lvl_${level}`),
        statusText: OC.t("stUploading"),
        payload: { sourceUrl, level }
    });
    if (source !== "popup") notifyStart(job);
    runCompress(job.id);
    return job;
}

const runCompress = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    const { sourceUrl, level } = job.payload;
    const preset = OC.COMPRESS_LEVELS[level] || OC.COMPRESS_LEVELS.strong;
    try {
        const uploaded = await uploadFromUrl(sourceUrl);
        if (uploaded.filename) await patchJob(id, { title: uploaded.filename });
        const sizeMb = (uploaded.size || 0) / 1048576;
        const json = { file_id: uploaded.file_id, mode: preset.pdf, target_size_mb: Math.max(0.05, +(sizeMb * preset.factor).toFixed(2)) };
        const res = await OC.api("/api/compress", { method: "POST", json });
        const next = await transitionJob(id, ["starting"], {
            status: "processing",
            serverJobId: res.data.job_id,
            inputSize: uploaded.size || null,
            statusText: OC.t("stCompressing"),
            misses: 0
        });
        if (!next) return cancelOnServer(job, res.data.job_id);
        schedulePoll(0);
    } catch (e) {
        const current = await getJob(id);
        if (current && current.status === "starting") await failJob(id, e);
    }
});

const HANDOFF_PAGES = { pdf: "/pdf", anki: "/anki", chat: "/chat" };
const HANDOFF_LABELS = { pdf: "pagePdf", anki: "pageAnki", chat: "pageChat" };

async function startHandoff({ items, target, tool, source }) {
    const job = await addJob({
        kind: "handoff",
        title: items.length > 1 ? OC.t("lblFiles", [String(items.length)]) : items[0].title,
        url: items[0].url || null,
        thumbnail: null,
        formatLabel: OC.t(HANDOFF_LABELS[target]),
        statusText: OC.t("stUploading"),
        payload: { items, target, tool: tool || null }
    });
    if (source !== "popup") notifyStart(job);
    runHandoff(job.id);
    return job;
}

async function uploadItems(job) {
    const { target, sourceUrl, text } = job.payload;
    const items = job.payload.items || [{ kind: text ? "selection" : "file", url: sourceUrl, text, title: job.title }];
    const uploaded = [];
    let failure = null;
    for (const [index, item] of items.entries()) {
        if (items.length > 1) await patchJob(job.id, { statusText: OC.t("stUploadingOf", [String(index + 1), String(items.length)]) });
        try {
            uploaded.push(item.file_id ? item : target === "pdf" ? await uploadFromUrl(item.url) : await SOURCES.upload(item));
        } catch (e) {
            failure = e;
        }
        const current = await getJob(job.id);
        if (!current || current.status !== "starting") return null;
    }
    if (!uploaded.length) throw failure;
    return { ids: uploaded.map(file => file.file_id), missing: items.length - uploaded.length };
}

const runHandoff = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    const { target, tool } = job.payload;
    try {
        const uploaded = await uploadItems(job);
        if (!uploaded) return;
        const base = OC.normalizeServer((await OC.getSettings()).serverUrl);
        const done = await transitionJob(id, ["starting"], {
            status: "done",
            progress: 100,
            statusText: uploaded.missing ? OC.t("stOpenedPart", [String(uploaded.missing)]) : OC.t("stOpened")
        });
        const query = `file=${uploaded.ids.map(encodeURIComponent).join(",")}${tool ? `&tool=${encodeURIComponent(tool)}` : ""}`;
        if (done) await browser.tabs.create({ url: `${base}${HANDOFF_PAGES[target]}?${query}` });
    } catch (e) {
        const current = await getJob(id);
        if (current && current.status === "starting") await failJob(id, e);
    }
});

async function selectedText(tab, info) {
    return (await PAGE.selection(tab.id).catch(() => "")) || info.selectionText || "";
}

async function cardsFromPage(tab, info, selectionOnly) {
    const item = SOURCES.describe(tab);
    if (!item) return notifyError(OC.t("errNoText"));
    if (!selectionOnly) return startHandoff({ items: [item], target: "anki", source: "menu" });
    return cardsFromText(SOURCES.fromSelection(tab, (await selectedText(tab, info)).trim()), "menu");
}

function cardsFromText(item, source) {
    if (item.text.length < OC.SHORT_TEXT) return notifyError(OC.t("errShortSelection"));
    return item.text.length > OC.CLIP_LIMIT ? startHandoff({ items: [item], target: "anki", source }) : startClip(item);
}

async function startClip(item) {
    const job = await addJob({
        kind: "clip", title: item.text, url: item.url, thumbnail: null, formatLabel: OC.t("fmtCard"), statusText: OC.t("stMakingCard"),
        payload: { text: item.text, title: item.title, page_url: SOURCES.quoteLink(item.url, item.text) }
    });
    runClip(job.id);
    return job;
}

const runClip = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    try {
        const { data } = await OC.api("/api/anki/clips", { method: "POST", json: { ...job.payload, deck: OC.t("clipDeck") } });
        if (data.known) return finishClip(id, ["starting"], data);
        const next = await transitionJob(id, ["starting"], { status: "processing", serverJobId: data.job_id, misses: 0 });
        if (!next) return cancelOnServer(job, data.job_id);
        schedulePoll(0);
    } catch (e) {
        const current = await getJob(id);
        if (current && current.status === "starting") await failJob(id, e);
    }
});

async function finishClip(id, from, { cards, deck_id: deckId, known }) {
    const [first, ...others] = cards;
    const text = [first.back, ...others.map(card => `${card.front}\n${card.back}`)].join("\n\n");
    const statusText = known ? OC.t("stCardKnown") : OC.t("stCardSaved", [String(cards.length)]);
    const job = await transitionJob(id, from, { status: "done", progress: 100, title: first.front, text, deckId, statusText });
    if (job) notify(id, statusText, `${first.front}\n${first.back}`);
}

async function pollClip(job) {
    const { data } = await OC.api(`/api/anki/jobs/${encodeURIComponent(job.serverJobId)}`, { timeout: 10000 });
    if (data.status === "completed") return finishClip(job.id, ["processing"], data.result);
    if (data.status === "cancelled") return transitionJob(job.id, ["processing"], { status: "cancelled", statusText: "" });
    if (data.status !== "processing") return failJob(job.id, OC.codeError(data.error, { retryable: true }));
    return transitionJob(job.id, ["processing"], { misses: 0 });
}

async function saveArticle(tab, target, source) {
    const item = SOURCES.describe(tab);
    if (!item || item.kind === "file" || item.kind === "recording") return notifyError(OC.t("errNoText"));
    if (target !== "md") return startConvert({ item: { ...item, kind: "page", url: tab.url }, target, source });
    const job = await addJob({
        kind: "convert", title: item.title, url: tab.url, thumbnail: null, formatLabel: "MD", statusText: OC.t("stSaving"),
        payload: { item: { ...item, kind: "page", url: tab.url }, target }
    });
    runArticleSave(job.id);
    return job;
}

async function addressOf(blob) {
    if (URL.createObjectURL) return URL.createObjectURL(blob);
    const bytes = new Uint8Array(await blob.arrayBuffer());
    const text = Array.from({ length: Math.ceil(bytes.length / 30000) }, (_, index) => String.fromCharCode(...bytes.subarray(index * 30000, (index + 1) * 30000))).join("");
    return `data:${blob.type};base64,${btoa(text)}`;
}

const runArticleSave = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    let address = null;
    try {
        const { blob, name } = await SOURCES.fileOf(job.payload.item);
        const settings = await OC.getSettings();
        const folder = OC.sanitizeFolder(settings.subfolder);
        address = await addressOf(blob);
        if (!await transitionJob(id, ["starting"], { status: "saving", filename: name, statusText: OC.t("stSaving") })) return;
        await saveFile(id, { url: address, filename: folder ? `${folder}/${name}` : name, saveAs: !!settings.saveAs });
    } catch (e) {
        const current = await getJob(id);
        if (current && OC.isActive(current)) await failJob(id, e);
    } finally {
        if (address && URL.revokeObjectURL) setTimeout(() => URL.revokeObjectURL(address), 60000);
    }
});

async function startSnip(tab) {
    try {
        await PAGE.pickArea(tab.id, OC.t("snipHint"));
    } catch {
        notifyError(OC.t("errSnipBlocked"));
    }
}

async function pictureOf(tab, area, view) {
    const options = { format: "png", ...(OC.IS_FIREFOX ? { rect: area, scale: SNIP_SCALE } : {}) };
    const blob = await (await fetch(await browser.tabs.captureVisibleTab(tab.windowId, options))).blob();
    if (OC.IS_FIREFOX) return blob;
    const whole = await createImageBitmap(blob);
    const scale = whole.width / view.width;
    const size = [area.width, area.height].map(value => Math.max(1, Math.round(value * scale)));
    const canvas = new OffscreenCanvas(...size);
    canvas.getContext("2d").drawImage(whole, (area.x - view.x) * scale, (area.y - view.y) * scale, ...size, 0, 0, ...size);
    return canvas.convertToBlob({ type: "image/png" });
}

async function readSnip(tab, { area, view, title }) {
    try {
        const blob = await pictureOf(tab, area, view);
        return startConvert({ snip: blob, kind: "ocr", title: title || OC.t("lblPage"), source: "menu" });
    } catch {
        return notifyError(OC.t("errSnipBlocked"));
    }
}

function requestChat(tab, item) {
    return browser.storage.session.set({ [`chat-request:${tab.windowId}`]: item });
}

async function copyText(text) {
    if (!text) return false;
    try {
        if (globalThis.copyInChrome) await copyInChrome(text);
        else await navigator.clipboard.writeText(text);
        return true;
    } catch {
        return false;
    }
}

const runConvert = keepAwake(async id => {
    const job = await getJob(id);
    if (!job) return;
    const { target } = job.payload;
    if (target === "md" && job.payload.item) return runArticleSave(id);
    try {
        const uploaded = await uploadForJob(job);
        if (uploaded.filename && job.payload.sourceUrl) await patchJob(id, { title: uploaded.filename });

        if (job.kind === "ocr") {
            await patchJob(id, { statusText: OC.t("stOcr") });
            const settings = await OC.getSettings();
            const res = await OC.api("/api/ocr", {
                method: "POST",
                json: { file_id: uploaded.file_id, lang: settings.ocrLang },
                timeout: 600000
            });
            const text = ((res.data && res.data.text) || "").trim();
            snips.delete(id);
            if (!text) throw new OC.ApiError(OC.t("errOcrEmpty"), { retryable: false });
            const copied = await copyText(text);
            const done = await transitionJob(id, ["starting"], {
                status: "done",
                progress: 100,
                text,
                statusText: copied ? OC.t("stCopied") : OC.t("stOcrReady")
            });
            if (done) notify(id, OC.t("ntfOcrTitle"), copied ? OC.t("ntfOcrCopied") : text.slice(0, 140));
            return;
        }

        const formats = (uploaded.output_formats || []).map(f => String(f).toLowerCase());
        if (!formats.includes(target)) {
            throw new OC.ApiError(
                OC.t("errFormatUnavailable", [OC.targetLabel(target), formats.map(OC.targetLabel).join(", ") || "-"]),
                { retryable: false }
            );
        }
        const res = await OC.api("/api/convert", {
            method: "POST",
            json: { file_id: uploaded.file_id, output_format: target }
        });
        const next = await transitionJob(id, ["starting"], {
            status: "processing",
            serverJobId: res.data.job_id,
            statusText: OC.t("stConverting"),
            misses: 0
        });
        if (!next) return cancelOnServer(job, res.data.job_id);
        schedulePoll(0);
    } catch (e) {
        const current = await getJob(id);
        if (current && current.status === "starting") await failJob(id, e);
    }
});

function schedulePoll(delay = POLL_MS) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = setTimeout(pollOnce, delay);
}

async function pollOnce() {
    pollTimer = null;
    if (polling) return;
    polling = true;
    let pending = false;
    try {
        const jobs = (await readJobs()).filter(j => j.status === "processing" && j.serverJobId);
        pending = jobs.length > 0;
        if (pending) {
            browser.alarms.create(POLL_ALARM, { periodInMinutes: 0.5 });
            await Promise.all(jobs.map(pollJob));
        } else {
            browser.alarms.clear(POLL_ALARM);
        }
    } finally {
        polling = false;
    }
    if (pending) schedulePoll();
}

function mediaStatus(status) {
    if (status.status_text === "processing") return OC.t("stProcessing");
    if (status.status_text === "queued" || status.status === "pending") return OC.t("stQueued");
    return status.status_text || OC.t("stDownloading");
}

async function pollJob(job) {
    try {
        if (job.kind === "clip") return await pollClip(job);
        if (job.kind === "media") {
            const route = job.provider === "sharepoint" ? "sharepoint" : "youtube";
            const s = await OC.api(`/api/${route}/status/${job.serverJobId}`, { timeout: 10000 });
            if (s.status === "error") {
                if (OC.LOGIN_ERRORS.includes(s.category) && !job.payload.withCookies && (await OC.getSettings()).browserCookies && await OC.hasLoginAccess()) {
                    return retryWithLogin(job);
                }
                return failJob(job.id, new OC.ApiError(OC.mediaErrorText(s.category, s.error), { retryable: s.retry_possible !== false }));
            }
            if (s.status === "cancelled") return transitionJob(job.id, ["processing"], { status: "cancelled", statusText: "" });
            if (s.status === "completed") return completeJob(job.id, s.filename);
            await transitionJob(job.id, ["processing"], {
                progress: s.progress || 0,
                speed: s.speed || null,
                eta: s.eta != null ? s.eta : null,
                statusText: mediaStatus(s),
                misses: 0
            });
            return;
        }
        const r = await OC.api(`/api/status/${job.serverJobId}`, { timeout: 10000 });
        const s = r.data || {};
        if (s.status === "failed") return failJob(job.id, OC.codeError({ code: s.error_code, message: s.error }, { retryable: true }));
        if (s.status === "cancelled") return transitionJob(job.id, ["processing"], { status: "cancelled", statusText: "" });
        if (s.status === "completed") {
            return completeJob(job.id, s.filename, { inputSize: s.input_size || null, outputSize: s.output_size || null });
        }
        await transitionJob(job.id, ["processing"], {
            progress: s.progress || 0,
            statusText: OC.t(job.kind === "compress" ? "stCompressing" : "stConverting"),
            misses: 0
        });
    } catch (e) {
        if (e.status === 404) return failJob(job.id, new OC.ApiError(OC.t("errJobLost"), { retryable: true }));
        const misses = (job.misses || 0) + 1;
        if (misses >= MAX_MISSES) return failJob(job.id, e);
        await transitionJob(job.id, ["processing"], { misses, statusText: OC.t("stReconnecting") });
    }
}

async function retryWithLogin(job) {
    const next = await transitionJob(job.id, ["processing"], {
        status: "starting",
        serverJobId: null,
        progress: 0,
        statusText: OC.t("stRetryLogin"),
        payload: { ...job.payload, withCookies: true }
    });
    if (next) runMedia(job.id);
}

const completeJob = keepAwake(async (id, serverFilename, extra = {}) => {
    const job = await transitionJob(id, ["processing"], {
        status: "saving",
        progress: 100,
        speed: null,
        eta: null,
        statusText: OC.t("stSaving"),
        ...extra
    });
    if (!job) return;
    const settings = await OC.getSettings();
    let name = serverFilename || "download";
    if (job.kind === "media" && job.provider !== "sharepoint" && settings.smartRename && !job.isPlaylist) {
        try {
            await patchJob(id, { statusText: OC.t("stRenaming") });
            const r = await OC.api(`/api/youtube/smart-rename/${job.serverJobId}`, { method: "POST", timeout: 60000 });
            if (r.new_name) name = r.new_name;
        } catch {
            name = serverFilename || name;
        }
    }
    const safe = OC.sanitizeFilename(name);
    const folder = OC.sanitizeFolder(settings.subfolder);
    const base = OC.normalizeServer(settings.serverUrl);
    const route = job.provider === "sharepoint" ? "sharepoint" : "youtube";
    const path = job.kind === "media" ? `/api/${route}/download-file/${job.serverJobId}` : `/api/jobs/${job.serverJobId}/download`;
    const patch = { filename: safe, statusText: OC.t("stSaving") };
    if (job.titleIsUrl) {
        patch.title = safe.replace(/\.[^.]+$/, "");
        patch.titleIsUrl = false;
    }
    await patchJob(id, patch);
    await saveFile(id, {
        url: base + path,
        headers: Object.entries(OC.accessHeaders(settings)).map(([name, value]) => ({ name, value })),
        filename: folder ? `${folder}/${safe}` : safe,
        saveAs: !!settings.saveAs
    });
});

async function saveFile(id, options) {
    try {
        const downloadId = await browser.downloads.download({ ...options, conflictAction: "uniquify" });
        await patchJob(id, { downloadId });
        const [item] = await browser.downloads.search({ id: downloadId });
        if (item && item.state === "complete") await finishDownload(id, item);
        if (item && item.state === "interrupted") await failDownload(id, item.error);
    } catch (e) {
        const cancelled = /cancel/i.test((e && e.message) || "");
        await failJob(id, new OC.ApiError((e && e.message) || OC.t("errSave"), { saveFailed: true, retryable: true, userCancelled: cancelled }));
    }
}

async function finishDownload(id, item) {
    const job = await transitionJob(id, ["saving"], {
        status: "done",
        statusText: "",
        outputSize: (item && (item.fileSize || item.totalBytes)) || null,
        localPath: (item && item.filename) || null
    });
    if (job) notify(id, OC.t("ntfDoneTitle"), job.filename || job.title);
}

async function failDownload(id, reason) {
    if (reason === "USER_CANCELED") {
        await transitionJob(id, ["saving"], { status: "cancelled", statusText: "" });
        return;
    }
    const job = await getJob(id);
    if (job && job.status === "saving") {
        await failJob(id, new OC.ApiError(OC.t("errDownloadInterrupted", [reason || "?"]), { saveFailed: true, retryable: true }));
    }
}

browser.downloads.onChanged.addListener(async delta => {
    if (!delta.state) return;
    await langReady;
    const job = (await readJobs()).find(j => j.downloadId === delta.id);
    if (!job) return;
    if (delta.state.current === "complete") {
        const [item] = await browser.downloads.search({ id: delta.id });
        await finishDownload(job.id, item);
    } else if (delta.state.current === "interrupted") {
        const [item] = await browser.downloads.search({ id: delta.id });
        await failDownload(job.id, item && item.error);
    }
});

async function retryJob(id) {
    const job = await getJob(id);
    if (!job || OC.isActive(job)) return;
    if (job.saveFailed && job.serverJobId) {
        await patchJob(id, { status: "processing", error: null, saveFailed: false, statusText: OC.t("stSaving"), misses: 0 });
        schedulePoll(0);
        return;
    }
    await patchJob(id, {
        status: "starting",
        progress: 0,
        error: null,
        saveFailed: false,
        serverJobId: null,
        downloadId: null,
        speed: null,
        eta: null,
        statusText: job.kind === "media" ? OC.t("stStarting") : OC.t("stUploading")
    });
    const runners = { media: runMedia, compress: runCompress, handoff: runHandoff, clip: runClip };
    (runners[job.kind] || runConvert)(id);
}

function cancelOnServer(job, serverJobId) {
    const route = job.kind !== "media" ? "" : job.provider === "sharepoint" ? "/sharepoint" : "/youtube";
    return OC.api(`/api${route}/cancel/${serverJobId}`, { method: "POST", timeout: 5000 })
        .catch(error => console.warn("The server job could not be cancelled", error));
}

async function cancelJob(id) {
    const job = await getJob(id);
    if (!job || !OC.isActive(job)) return;
    if (job.status === "saving" && job.downloadId != null) {
        try {
            await browser.downloads.cancel(job.downloadId);
        } catch {
            job.downloadId = null;
        }
    }
    if (job.serverJobId && job.status === "processing") cancelOnServer(job, job.serverJobId);
    await patchJob(id, { status: "cancelled", statusText: "", speed: null, eta: null });
}

async function removeJob(id) {
    await mutateJobs(jobs => {
        const i = jobs.findIndex(j => j.id === id);
        if (i >= 0 && !OC.isActive(jobs[i])) jobs.splice(i, 1);
    });
    refreshBadge();
}

async function clearFinished() {
    await mutateJobs(jobs => {
        const keep = jobs.filter(OC.isActive);
        jobs.splice(0, jobs.length, ...keep);
    });
    await browser.storage.local.set({ unseenError: false });
    refreshBadge();
}

async function markSeen() {
    await browser.storage.local.set({ unseenError: false });
    refreshBadge();
}

async function saveFiles(files) {
    const settings = await OC.getSettings();
    const folder = OC.sanitizeFolder(settings.subfolder);
    for (const { url, name, ext } of files) {
        const known = OC.sanitizeFilename(OC.filenameFromUrl(url));
        const filename = ext && OC.extOf(known) === ext ? known : ext ? `${OC.sanitizeFilename(name.replace(new RegExp(`\\.${ext}$`, "i"), ""))}.${ext}` : null;
        const target = filename ? { filename: folder ? `${folder}/${filename}` : filename } : {};
        await browser.downloads.download({ url, ...target, conflictAction: "uniquify" }).catch(() => notifyError(`${OC.t("errSave")}\n${name}`));
    }
}

async function openApp(url, page) {
    const base = OC.normalizeServer((await OC.getSettings()).serverUrl);
    let target = `${base}${page || "/"}`;
    if (!page && OC.isWebUrl(url) && !url.startsWith(base)) {
        target = OC.isSharePoint(url)
            ? `${base}/sharepoint?url=${encodeURIComponent(url)}`
            : `${base}/youtube?url=${encodeURIComponent(OC.singleVideoUrl(url))}`;
    }
    await browser.tabs.create({ url: target });
}

async function notifyError(message) {
    await browser.notifications.create({ type: "basic", iconUrl: NOTICE_ICON, title: OC.t("ntfErrorTitle"), message }).catch(() => null);
}

function mediaUrlFromInfo(info) {
    return [info.linkUrl, info.srcUrl, info.pageUrl].find(OC.isWebUrl) || null;
}

async function setupMenus() {
    await browser.contextMenus.removeAll();
    const mk = props => browser.contextMenus.create(props);
    const media = ["link", "video", "audio", "page"];
    mk({ id: "dl-best", title: OC.t("menuDownloadBest"), contexts: media });
    mk({ id: "dl-audio", title: OC.t("menuDownloadAudio"), contexts: media });
    mk({ id: "dl-quality", title: OC.t("menuDownloadQuality"), contexts: media });
    for (const q of ["2160", "1440", "1080", "720", "480"]) {
        mk({ id: `dl-q-${q}`, parentId: "dl-quality", title: `${q}p`, contexts: media });
    }
    mk({ id: "sep-convert", type: "separator", contexts: ["image", "link"] });
    mk({ id: "img-convert", title: OC.t("menuConvertImage"), contexts: ["image"] });
    for (const f of OC.TARGETS.image) {
        mk({ id: `img-to-${f}`, parentId: "img-convert", title: OC.targetLabel(f), contexts: ["image"] });
    }
    mk({ id: "img-ocr", title: OC.t("menuOcr"), contexts: ["image"] });
    mk({ id: "img-compress", title: OC.t("menuCompressImage"), contexts: ["image"] });
    mk({ id: "link-convert", title: OC.t("menuConvertLink"), contexts: ["link"], ...(browser.contextMenus.onShown ? {} : { targetUrlPatterns: Object.keys(OC.TYPE_BY_EXT).flatMap(ext => [`*://*/*.${ext}`, `*://*/*.${ext}?*`]) }) });
    for (const f of OC.LINK_TARGETS) {
        mk({ id: `link-to-${f}`, parentId: "link-convert", title: OC.targetLabel(f), contexts: ["link"] });
    }
    mk({ id: "sep-ask", type: "separator", contexts: ["page", "link", "selection"] });
    mk({ id: "ask-selection", title: OC.t("menuAskSelection"), contexts: ["selection"] });
    mk({ id: "ask-page", title: OC.t("menuAskPage"), contexts: ["page"] });
    const pdf = ["*://*/*.pdf", "*://*/*.pdf?*", "*://*/*.PDF"];
    const cardFiles = [...pdf, "*://*/*.docx", "*://*/*.docx?*", "*://*/*.txt", "*://*/*.txt?*", "*://*/*.md"];
    mk({ id: "ask-link", title: OC.t("menuAskLink"), contexts: ["link"], targetUrlPatterns: cardFiles });
    mk({ id: "cards-selection", title: OC.t("menuCardsSelection"), contexts: ["selection"] });
    mk({ id: "cards-page", title: OC.t("menuCardsPage"), contexts: ["page"] });
    mk({ id: "pdf-page", title: OC.t("menuPdfTools"), contexts: ["page"], documentUrlPatterns: pdf });
    mk({ id: "cards-link", title: OC.t("menuCardsLink"), contexts: ["link"], targetUrlPatterns: cardFiles });
    mk({ id: "pdf-link", title: OC.t("menuPdfTools"), contexts: ["link"], targetUrlPatterns: pdf });
    mk({ id: "save-page", title: OC.t("menuSavePage"), contexts: ["page"] });
    for (const f of OC.PAGE_TARGETS) mk({ id: `save-as-${f}`, parentId: "save-page", title: OC.targetLabel(f), contexts: ["page"] });
    mk({ id: "snip-text", title: OC.t("menuSnip"), contexts: ["page", "image", "video"] });
    mk({ id: "sep-app", type: "separator", contexts: ["page", "link", "image", "video", "audio"] });
    mk({ id: "open-app", title: OC.t("menuOpenApp"), contexts: ["page", "link", "image", "video", "audio", "action"] });
    mk({ id: "open-queue", title: OC.t("menuOpenQueue"), contexts: ["action"] });
}

const LINK_FILE_TYPES = ["image", "document", "audio", "video"];

browser.contextMenus.onShown?.addListener(async (info, tab) => {
    const link = info.contexts.includes("link") ? OC.fileTypeForUrl(info.linkUrl || "") : null;
    const player = info.contexts.includes("video") || info.contexts.includes("audio");
    const media = player
        || (info.contexts.includes("link") ? !["image", "document"].includes(link) : OC.isMediaSite(info.pageUrl || (tab && tab.url) || ""));
    const convertible = LINK_FILE_TYPES.includes(link);
    const targets = convertible ? OC.targetsFor(OC.extOf(OC.filenameFromUrl(info.linkUrl))) : [];
    const changes = [
        ...["dl-best", "dl-audio", "dl-quality"].map(id => [id, media]),
        ["link-convert", convertible && OC.LINK_TARGETS.some(target => targets.includes(target))],
        ...OC.LINK_TARGETS.map(target => [`link-to-${target}`, targets.includes(target)]),
        ["sep-convert", media && (convertible || info.contexts.includes("image"))]
    ];
    await Promise.all(changes.map(([id, visible]) => browser.contextMenus.update(id, { visible }).catch(() => {})));
    browser.contextMenus.refresh();
});

browser.contextMenus.onClicked.addListener(async (info, tab) => {
    const id = String(info.menuItemId);
    if (id.startsWith("ask-")) OC.openPanel(tab.windowId).catch(() => {});
    await langReady;
    if (id === "ask-page") return requestChat(tab, SOURCES.describe(tab));
    if (id === "ask-link") return requestChat(tab, SOURCES.fromLink(info.linkUrl, OC.filenameFromUrl(info.linkUrl)));
    if (id === "ask-selection") return requestChat(tab, SOURCES.fromSelection(tab, await selectedText(tab, info)));
    if (id === "snip-text") return startSnip(tab);
    if (id.startsWith("save-as-")) return saveArticle(tab, id.slice(8), "menu");
    if (id === "open-app") return openApp(info.pageUrl || (tab && tab.url));
    if (id === "open-queue") return browser.action.openPopup().catch(() => {});
    if (id.startsWith("dl-")) {
        const raw = mediaUrlFromInfo(info);
        if (!raw) return notifyError(OC.t("errNoUrl"));
        const url = OC.singleVideoUrl(raw);
        const preset = id === "dl-best" ? (await OC.getSettings()).defaultQuality : id === "dl-audio" ? "audio" : id.slice(5);
        const fmt = OC.presetFormat(preset);
        const title = tab && OC.singleVideoUrl(tab.url) === url ? tab.title : null;
        return startMedia({ url, formatId: fmt.formatId, formatLabel: fmt.formatLabel, title, source: "menu", storeId: tab && tab.cookieStoreId });
    }
    if (id.startsWith("img-to-")) return startConvert({ sourceUrl: info.srcUrl, target: id.slice(7), source: "menu" });
    if (id === "img-ocr") return startConvert({ sourceUrl: info.srcUrl, kind: "ocr", source: "menu" });
    if (id === "img-compress") return startCompress({ sourceUrl: info.srcUrl, level: "strong", source: "menu" });
    if (id === "cards-selection" || id === "cards-page") return cardsFromPage(tab, info, id === "cards-selection");
    if (id === "cards-link") return startHandoff({ items: [SOURCES.fromLink(info.linkUrl)], target: "anki", source: "menu" });
    if (id === "pdf-link" || id === "pdf-page") {
        const sourceUrl = id === "pdf-link" ? info.linkUrl : info.pageUrl;
        return startHandoff({ items: [SOURCES.fromLink(sourceUrl)], target: "pdf", source: "menu" });
    }
    if (id.startsWith("link-to-")) return startConvert({ sourceUrl: info.linkUrl, target: id.slice(8), source: "menu" });
});

browser.commands.onCommand.addListener(async (command, tab) => {
    if (command === "open-panel") return OC.openPanel(tab.windowId);
    if (!["quick-download", "quick-audio", "snip-text", "quick-card"].includes(command)) return;
    await langReady;
    const active = tab || (await browser.tabs.query({ active: true, currentWindow: true }))[0];
    if (command === "snip-text") return active ? startSnip(active) : undefined;
    if (command === "quick-card") return active ? cardsFromPage(active, {}, true) : undefined;
    if (!active || !OC.isWebUrl(active.url)) return notifyError(OC.t("errNoUrl"));
    const settings = await OC.getSettings();
    const fmt = OC.presetFormat(command === "quick-audio" ? "audio" : settings.defaultQuality);
    startMedia({
        url: OC.singleVideoUrl(active.url),
        formatId: fmt.formatId,
        formatLabel: fmt.formatLabel,
        title: active.title,
        source: "command",
        storeId: active.cookieStoreId
    });
});

browser.notifications.onClicked.addListener(async notificationId => {
    if (!notificationId.startsWith("oc:")) return;
    browser.notifications.clear(notificationId);
    const job = await getJob(notificationId.slice(3));
    if (job && job.deckId) return openApp(null, `/anki?deck=${encodeURIComponent(job.deckId)}`);
    if (job && job.downloadId != null && job.status === "done") {
        browser.downloads.show(job.downloadId).catch(() => {});
    }
});

browser.alarms.onAlarm.addListener(alarm => {
    if (alarm.name === POLL_ALARM) langReady.then(() => schedulePoll(0));
});

browser.runtime.onMessage.addListener((msg, sender) => langReady.then(() => handleMessage(msg, sender)));

async function handleMessage(msg, sender) {
    if (msg && msg.type === "area-picked") return sender.tab ? readSnip(sender.tab, msg).then(() => null) : null;
    if (sender.tab && !String(sender.url).startsWith(browser.runtime.getURL(""))) return null;
    switch (msg && msg.type) {
        case "start-media": return startMedia({ ...msg.payload, source: "popup" }).then(j => j.id);
        case "start-convert": return startConvert({ ...msg.payload, source: "popup" }).then(j => j.id);
        case "start-compress": return startCompress({ ...msg.payload, source: "popup" }).then(j => j.id);
        case "start-handoff": return startHandoff({ ...msg.payload, source: "popup" }).then(j => j.id);
        case "make-cards": return cardsFromText(msg.payload.item, "popup").then(j => j && j.id);
        case "save-article": return saveArticle(await browser.tabs.get(msg.tabId), msg.target, "popup").then(j => j && j.id);
        case "snip": return startSnip(await browser.tabs.get(msg.tabId));
        case "save-files": return saveFiles(msg.files);
        case "retry": return retryJob(msg.id);
        case "cancel": return cancelJob(msg.id);
        case "remove": return removeJob(msg.id);
        case "clear-finished": return clearFinished();
        case "seen": return markSeen();
        case "open-app": return openApp(msg.url, msg.page);
        default: return undefined;
    }
}

browser.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !changes.settings) return;
    const before = (changes.settings.oldValue || {}).language;
    const after = (changes.settings.newValue || {}).language;
    if (before === after) return;
    langReady = OC.loadLanguage();
    langReady.then(setupMenus);
});

browser.runtime.onInstalled.addListener(async details => {
    await langReady;
    setupMenus();
    if (details.reason === "install") browser.runtime.openOptionsPage();
});

browser.runtime.onStartup.addListener(() => langReady.then(setupMenus));

async function recoverJobs() {
    await langReady;
    const jobs = await readJobs();
    for (const job of jobs) {
        if (job.status === "starting") {
            await failJob(job.id, new OC.ApiError(OC.t("errInterrupted"), { retryable: true }));
        } else if (job.status === "saving") {
            if (job.downloadId == null) {
                if (job.serverJobId) await patchJob(job.id, { status: "processing" });
                else await failJob(job.id, new OC.ApiError(OC.t("errInterrupted"), { retryable: true }));
                continue;
            }
            const [item] = await browser.downloads.search({ id: job.downloadId });
            if (!item) await failDownload(job.id, "MISSING");
            else if (item.state === "complete") await finishDownload(job.id, item);
            else if (item.state === "interrupted") await failDownload(job.id, item.error);
        }
    }
    refreshBadge();
    schedulePoll(0);
}

recoverJobs();
