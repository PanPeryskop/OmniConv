const OC = (() => {
    const IS_FIREFOX = Boolean(browser.sidebarAction);
    const SHORT_TEXT = 12;
    const CLIP_LIMIT = 1200;

    const DEFAULTS = {
        serverUrl: "http://127.0.0.1:5000",
        accessCode: "",
        defaultQuality: "best",
        saveAs: false,
        subfolder: "OmniConv",
        smartRename: false,
        notifications: true,
        browserCookies: true,
        theme: "dark",
        language: "auto",
        ocrLang: (browser.i18n.getUILanguage() || "en").toLowerCase().startsWith("pl") ? "pl" : "en"
    };

    const QUALITY_PRESETS = ["best", "2160", "1440", "1080", "720", "480", "audio"];

    const TYPE_BY_EXT = {
        mp3: "audio", wav: "audio", ogg: "audio", flac: "audio", m4a: "audio", aac: "audio", ac3: "audio",
        alac: "audio", dts: "audio", eac3: "audio", tta: "audio", wv: "audio", aiff: "audio", ape: "audio",
        wma: "audio", opus: "audio",
        mp4: "video", avi: "video", mkv: "video", mov: "video", wmv: "video", flv: "video", webm: "video",
        "3gp": "video", mpeg: "video", mpg: "video", m4v: "video", ts: "video", mts: "video", vob: "video",
        jpg: "image", jpeg: "image", png: "image", gif: "image", bmp: "image", tiff: "image", tif: "image",
        webp: "image", ico: "image", heic: "image", heif: "image",
        pdf: "document", md: "document", markdown: "document",
        docx: "document", doc: "document", pptx: "document", ppt: "document", epub: "document"
    };

    const MEDIA_SITES = /(^|\.)(youtube\.com|youtu\.be|tiktok\.com|instagram\.com|facebook\.com|fb\.watch|twitter\.com|x\.com|vimeo\.com|twitch\.tv|soundcloud\.com|spotify\.com|reddit\.com|dailymotion\.com)$/;

    const TARGETS = {
        image: ["png", "jpg", "webp", "ico", "ocr-pdf", "ocr-docx", "ocr-txt"],
        document: ["docx", "txt", "md", "html", "pdf", "epub", "xlsx", "images", "ocr-pdf"],
        audio: ["mp3", "wav", "flac", "ogg", "m4a"],
        video: ["mp4", "webm", "mkv", "gif", "mp3", "wav"]
    };

    const TEXT_TARGETS = ["pdf", "docx", "txt", "md", "html", "epub"];
    const SLIDE_TARGETS = ["pdf", "docx", "txt", "md", "html"];
    const EXT_TARGETS = { md: TEXT_TARGETS, markdown: TEXT_TARGETS, docx: TEXT_TARGETS, doc: TEXT_TARGETS, pptx: SLIDE_TARGETS, ppt: SLIDE_TARGETS, epub: SLIDE_TARGETS };

    const LINK_TARGETS = ["mp3", "mp4", "png", "jpg", "webp", "docx", "txt", "md"];

    const PAGE_TARGETS = ["pdf", "docx", "epub", "md"];

    const CARD_EXT = new Set(["pdf", "docx", "doc", "pptx", "ppt", "epub", "txt", "md", "markdown", "jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff"]);

    const COMPRESS_LEVELS = {
        light: { factor: 0.7, pdf: "balanced" },
        strong: { factor: 0.45, pdf: "strong" },
        max: { factor: 0.25, pdf: "extreme" }
    };

    const APP_PAGES = [
        { path: "/", key: "pageConvert", icon: "home" },
        { path: "/youtube", key: "pageMedia", icon: "web" },
        { path: "/sharepoint", key: "pageSharepoint", icon: "cloud" },
        { path: "/compress", key: "pageCompress", icon: "shrink" },
        { path: "/pdf", key: "pagePdf", icon: "pdf" },
        { path: "/chat", key: "pageChat", icon: "chat" },
        { path: "/anki", key: "pageAnki", icon: "cards" },
        { path: "/about", key: "pageFormats", icon: "info" },
        { path: "/jobs", key: "pageJobs", icon: "stats" }
    ];

    const MIME_EXT = {
        "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp", "image/gif": "gif",
        "image/bmp": "bmp", "image/tiff": "tiff", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico",
        "image/heic": "heic", "image/heif": "heif", "application/pdf": "pdf", "text/markdown": "md",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx", "application/msword": "doc",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
        "application/vnd.ms-powerpoint": "ppt", "application/epub+zip": "epub",
        "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav",
        "audio/ogg": "ogg", "audio/flac": "flac", "audio/x-flac": "flac", "audio/mp4": "m4a", "audio/x-m4a": "m4a",
        "audio/aac": "aac", "audio/opus": "opus", "video/mp4": "mp4", "video/webm": "webm",
        "video/quicktime": "mov", "video/x-matroska": "mkv", "video/x-msvideo": "avi", "video/mpeg": "mpeg"
    };

    const ACTIVE_STATES = new Set(["starting", "processing", "saving"]);

    const LOGIN_ERRORS = ["auth", "age_restricted"];
    const NO_MEDIA_ERRORS = ["unsupported", "invalid_url"];
    const MEDIA_ERRORS = {
        auth: "errMediaAuth",
        age_restricted: "errMediaAge",
        private: "errMediaPrivate",
        geo_blocked: "errMediaRegion",
        rate_limited: "errMediaBusy",
        network: "errMediaNetwork",
        not_found: "errMediaMissing",
        format_error: "errMediaFormat",
        disk_full: "errMediaDisk",
        no_captions: "errNoCaptions",
        unsupported: "errNoUrl",
        invalid_url: "errNoUrl"
    };

    const CODE_ERRORS = {
        err_access_code: "errAccessCode",
        err_access_lan_off: "errAccessOff",
        err_access_extension: "errAccessExtension",
        err_anki_llm_offline: "errModelOffline",
        err_anki_model_missing: "errModelMissing",
        err_anki_no_material: "errNoText",
        err_anki_needs_ocr: "errNoText",
        err_anki_empty: "errNoText",
        err_anki_format: "errCardsFormat",
        err_anki_damaged: "errDamaged",
        err_pdf_damaged: "errDamaged",
        err_office_damaged: "errDamaged",
        err_office_unsafe: "errDamaged",
        err_file_empty: "errEmptyFile",
        err_document_empty: "errEmptyFile",
        err_archive_empty: "errEmptyFile",
        err_document_too_large: "errTooLarge",
        err_too_large: "errTooLarge",
        err_pdf_password: "errPassword",
        err_office_password: "errPassword",
        err_book_locked: "errPassword",
        err_office_missing: "errOfficeMissing",
        err_office_timeout: "errTimeout",
        err_pdf_no_text: "errScan",
        err_pdf_no_images: "errNoImages",
        err_pdf_no_tables: "errNoTables",
        err_ocr_no_text: "errOcrEmpty",
        err_ocr_llm_offline: "errModelOffline",
        err_ocr_llm_model_missing: "errModelMissing",
        err_no_audio: "errNoAudio",
        err_speech_no_audio: "errNoAudio",
        err_speech_none: "errNoSpeech",
        err_speech_model_missing: "errSpeechModel",
        err_speech_failed: "errSpeechFailed",
        err_live_failed: "errSpeechFailed",
        err_live_short: "errLiveShort",
        err_live_too_long: "errLiveLong",
        err_live_missing: "errJobLost",
        err_anki_clip_short: "errShortSelection",
        err_anki_no_cards: "errNoCard",
        err_anki_failed: "errNoCard",
        err_url_forbidden: "errAddress",
        err_url_host: "errAddress",
        err_url_failed: "errFetchSource",
        err_compress_failed: "errCompressFailed",
        err_conversion_failed: "errConvertFailed",
        unsupported_format: "errUnsupported",
        err_file_missing: "errJobLost",
        err_job_gone: "errJobLost",
        err_generic: "errUnknown",
        err_chat_failed: "errChatFailed",
        err_ocr_failed: "errOcrFailed"
    };

    class ApiError extends Error {
        constructor(message, extra = {}) {
            super(message);
            Object.assign(this, extra);
        }
    }

    const LANGUAGES = ["en", "pl", "de", "es"];
    let messages = null;
    let locale = browser.i18n.getUILanguage() || "en";

    async function loadLanguage(settings) {
        const lang = (settings || await getSettings()).language;
        messages = null;
        locale = LANGUAGES.includes(lang) ? lang : browser.i18n.getUILanguage() || "en";
        if (!LANGUAGES.includes(lang)) return;
        try {
            const res = await fetch(browser.runtime.getURL(`_locales/${lang}/messages.json`));
            messages = await res.json();
        } catch {
            messages = null;
        }
    }

    function t(key, subs) {
        const entry = messages && messages[key];
        if (entry) {
            const list = subs == null ? [] : [].concat(subs);
            return entry.message.replace(/\$(\d)/g, (m, n) => (list[n - 1] != null ? String(list[n - 1]) : ""));
        }
        return browser.i18n.getMessage(key, subs) || key;
    }

    const formatNumber = value => Number(value).toLocaleString(locale);

    function localize(root = document) {
        root.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
        root.querySelectorAll("[data-i18n-title]").forEach(el => { el.title = t(el.dataset.i18nTitle); });
        root.querySelectorAll("[data-i18n-placeholder]").forEach(el => { el.placeholder = t(el.dataset.i18nPlaceholder); });
    }

    function applyTheme(settings) {
        const pick = settings && settings.theme;
        const dark = pick === "system" ? matchMedia("(prefers-color-scheme: dark)").matches : pick !== "light";
        document.documentElement.dataset.theme = dark ? "dark" : "light";
    }

    async function managedSettings() {
        try {
            const managed = await browser.storage.managed.get("serverUrl");
            return managed && typeof managed.serverUrl === "string" && managed.serverUrl.trim()
                ? { serverUrl: normalizeServer(managed.serverUrl), serverManaged: true }
                : {};
        } catch {
            return {};
        }
    }

    async function getSettings() {
        const { settings } = await browser.storage.local.get("settings");
        return { ...DEFAULTS, ...(settings || {}), ...(await managedSettings()) };
    }

    async function saveSettings(patch) {
        const { settings } = await browser.storage.local.get("settings");
        const next = { ...DEFAULTS, ...(settings || {}), ...patch };
        await browser.storage.local.set({ settings: next });
        return { ...next, ...(await managedSettings()) };
    }

    function normalizeServer(url) {
        let value = (url || DEFAULTS.serverUrl).trim().replace(/\/+$/, "");
        if (!/^https?:\/\//i.test(value)) value = `http://${value}`;
        return value;
    }

    function codeError(error, extra = {}) {
        const { code, message } = error || {};
        return new ApiError(CODE_ERRORS[code] ? t(CODE_ERRORS[code]) : message || t("errUnknown"), { code, ...extra });
    }

    async function api(path, { method = "GET", json, body, timeout = 30000, server } = {}) {
        const settings = await getSettings();
        const base = normalizeServer(server || settings.serverUrl);
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), timeout);
        const init = { method, signal: ctrl.signal, credentials: "include", headers: accessHeaders(settings) };
        if (json !== undefined) {
            init.headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(json);
        } else if (body) {
            init.body = body;
        }
        let res;
        try {
            res = await fetch(base + path, init);
        } catch (e) {
            const timedOut = e.name === "AbortError";
            throw new ApiError(timedOut ? t("errTimeout") : t("errOffline", [base]), { offline: !timedOut, retryable: true });
        } finally {
            clearTimeout(timer);
        }
        let data = null;
        try {
            data = await res.json();
        } catch {
            data = null;
        }
        if (!res.ok || (data && data.success === false)) {
            const err = data && data.error;
            const code = err && err.code;
            const message = (typeof err === "string" ? err : err && err.message) || `HTTP ${res.status}`;
            throw codeError({ code, message }, {
                denied: String(code || "").startsWith("err_access_"),
                status: res.status,
                retryable: !(data && data.retry_possible === false),
                category: data && data.category,
                platform: data && data.platform
            });
        }
        return data;
    }

    function accessHeaders(settings) {
        return settings.accessCode ? { "X-OmniConv-Code": settings.accessCode } : {};
    }

    async function ping(server) {
        try {
            await api("/api/capabilities", { timeout: 3000, server });
        } catch (error) {
            return error;
        }
        return api("/api/access", { method: "POST", timeout: 3000, server }).then(() => null, error => (error.denied ? error : null));
    }

    function isPrivateChannel(server) {
        try {
            const url = new URL(normalizeServer(server));
            return url.protocol === "https:" || /^(localhost|127(\.\d{1,3}){3}|\[::1\])$/i.test(url.hostname);
        } catch {
            return false;
        }
    }

    function presetFormat(preset) {
        if (preset === "audio") return { formatId: "bestaudio/best", formatLabel: t("fmtAudio") };
        if (/^\d+$/.test(String(preset))) return { formatId: `bestvideo[height<=${preset}]`, formatLabel: `${preset}p` };
        return { formatId: "bestvideo+bestaudio/best", formatLabel: t("fmtBest") };
    }

    function serverFormatLabel(f) {
        if (f.format_id === "bestaudio/best") return t("fmtAudio");
        if (f.format_id === "bestvideo+bestaudio/best" || f.format_id === "best") return t("fmtBest");
        const note = /(\d{3,4}p\d*)/.exec(f.note || "");
        if (note) return note[1];
        const res = /(\d+)x(\d+)/.exec(f.resolution || "");
        if (res) return `${Math.min(+res[1], +res[2])}p`;
        return f.resolution || f.note || (f.ext || "?").toUpperCase();
    }

    function labelHeight(label) {
        const m = /^(\d{3,4})p/.exec(label || "");
        return m ? +m[1] : 0;
    }

    function youtubeParts(url) {
        try {
            const u = new URL(url);
            const host = u.hostname.replace(/^(www|m|music)\./, "");
            if (host === "youtube.com" && u.pathname === "/watch") {
                const v = u.searchParams.get("v");
                const list = u.searchParams.get("list");
                return {
                    video: v ? `https://www.youtube.com/watch?v=${v}` : null,
                    playlist: list ? `https://www.youtube.com/playlist?list=${list}` : null
                };
            }
            if (host === "youtu.be") {
                const v = u.pathname.slice(1);
                const list = u.searchParams.get("list");
                return {
                    video: v ? `https://www.youtube.com/watch?v=${v}` : null,
                    playlist: list ? `https://www.youtube.com/playlist?list=${list}` : null
                };
            }
        } catch {
            return null;
        }
        return null;
    }

    function cookieLine(c) {
        const domain = c.hostOnly || c.domain.startsWith(".") ? c.domain : `.${c.domain}`;
        return [
            (c.httpOnly ? "#HttpOnly_" : "") + domain,
            c.hostOnly ? "FALSE" : "TRUE",
            c.path || "/",
            c.secure ? "TRUE" : "FALSE",
            c.session || !c.expirationDate ? 0 : Math.floor(c.expirationDate),
            c.name,
            c.value
        ].join("\t");
    }

    async function cookieText(url, storeId) {
        const query = storeId ? { url, storeId } : { url };
        let cookies;
        try {
            cookies = await browser.cookies.getAll(query);
        } catch {
            cookies = await browser.cookies.getAll({ ...query, firstPartyDomain: null });
        }
        return cookies.filter(c => c.name && !/[\t\r\n]/.test(c.name + c.value)).map(cookieLine).join("\n");
    }

    const LOGIN_ACCESS = { permissions: ["cookies"] };
    const hasLoginAccess = () => browser.permissions.contains(LOGIN_ACCESS);
    const askLoginAccess = () => browser.permissions.request(LOGIN_ACCESS);
    const dropLoginAccess = () => browser.permissions.remove(LOGIN_ACCESS);

    async function loginCookies(url, storeId) {
        const settings = await getSettings();
        if (!settings.browserCookies || !isPrivateChannel(settings.serverUrl) || !await hasLoginAccess()) return null;
        try {
            return (await cookieText(url, storeId)) || null;
        } catch {
            return null;
        }
    }

    const openPanel = windowId => (IS_FIREFOX ? browser.sidebarAction.open() : browser.sidePanel.open({ windowId }));

    function isSharePoint(url) {
        try {
            const host = new URL(url).hostname.toLowerCase();
            return /(^|\.)sharepoint\.(com|de)$/.test(host) || host.endsWith(".svc.ms");
        } catch {
            return false;
        }
    }

    function isMediaSite(url) {
        try {
            return MEDIA_SITES.test(new URL(url).hostname.toLowerCase());
        } catch {
            return false;
        }
    }

    const CALL_PAGE = /^https:\/\/(meet\.google\.com\/[a-z]{3}-|teams\.(microsoft\.com|live\.com|cloud\.microsoft)\/)/;
    const isCallPage = url => CALL_PAGE.test(url || "");
    const callRequest = windowId => `call-request:${windowId}`;

    function singleVideoUrl(url) {
        const parts = youtubeParts(url);
        return (parts && parts.video) || url;
    }

    function isWebUrl(url) {
        return typeof url === "string" && /^https?:\/\//i.test(url);
    }

    function filenameFromUrl(url) {
        try {
            const u = new URL(url);
            if (!/^https?:$/.test(u.protocol)) return "";
            const seg = u.pathname.split("/").filter(Boolean).pop() || "";
            return decodeURIComponent(seg);
        } catch {
            return "";
        }
    }

    function extOf(name) {
        const m = /\.([a-z0-9]+)$/i.exec(name || "");
        return m ? m[1].toLowerCase() : "";
    }

    function fileTypeForUrl(url) {
        return TYPE_BY_EXT[extOf(filenameFromUrl(url))] || null;
    }

    function sanitizeFilename(name) {
        let clean = String(name || "")
            .replace(/[\\/:*?"<>|\u0000-\u001f]+/g, "")
            .replace(/\s+/g, " ")
            .trim()
            .replace(/[. ]+$/, "");
        if (clean.length > 180) {
            const ext = extOf(clean);
            clean = clean.slice(0, 170 - ext.length).trim() + (ext ? `.${ext}` : "");
        }
        return clean || "download";
    }

    function sanitizeFolder(path) {
        return String(path || "")
            .split(/[\\/]+/)
            .map(seg => seg.replace(/[:*?"<>|\u0000-\u001f]+/g, "").trim().replace(/[. ]+$/, ""))
            .filter(seg => seg && seg !== "." && seg !== "..")
            .join("/");
    }

    function filenameFor(url, disposition, mime) {
        let name = "";
        if (disposition) {
            const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(disposition);
            const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(disposition);
            try {
                name = star ? decodeURIComponent(star[1].trim().replace(/^"|"$/g, "")) : plain ? plain[1].trim() : "";
            } catch {
                name = plain ? plain[1].trim() : "";
            }
        }
        if (!name) name = filenameFromUrl(url);
        name = sanitizeFilename(name || "file");
        const ext = extOf(name);
        const mimeExt = MIME_EXT[String(mime || "").split(";")[0].trim().toLowerCase()];
        if ((!ext || !TYPE_BY_EXT[ext]) && mimeExt) {
            name = `${name.replace(/\.[^.]*$/, "") || "file"}.${mimeExt}`;
        }
        return name;
    }

    const isRecording = ext => ["audio", "video"].includes(TYPE_BY_EXT[ext]);
    const isReadable = ext => CARD_EXT.has(ext) || isRecording(ext);

    function targetsFor(ext) {
        const same = { jpeg: "jpg", markdown: "md", doc: "docx" }[ext] || ext;
        return (EXT_TARGETS[ext] || TARGETS[TYPE_BY_EXT[ext]] || []).filter(format => format !== same);
    }

    function targetLabel(fmt) {
        const f = String(fmt || "").toLowerCase();
        if (f.startsWith("ocr-")) return `${f.slice(4).toUpperCase()} (OCR)`;
        if (f === "pdf_ocr") return "PDF (OCR)";
        if (f === "images") return t("fmtImages");
        return f.toUpperCase();
    }

    function formatBytes(bytes) {
        if (!bytes || bytes <= 0) return "";
        const units = ["B", "KB", "MB", "GB", "TB"];
        let i = 0;
        let n = bytes;
        while (n >= 1024 && i < units.length - 1) {
            n /= 1024;
            i++;
        }
        return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
    }

    function formatDuration(sec) {
        if (sec == null || !isFinite(sec) || sec < 0) return "";
        const s = Math.round(sec);
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        const r = String(s % 60).padStart(2, "0");
        return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
    }

    function uid() {
        return crypto.randomUUID();
    }

    function isActive(job) {
        return ACTIVE_STATES.has(job.status);
    }

    function cacheStore() {
        return browser.storage.session || browser.storage.local;
    }

    async function cacheGet(key, ttlMs) {
        const k = `cache:${key}`;
        const entry = (await cacheStore().get(k))[k];
        return entry && Date.now() - entry.at < ttlMs ? entry.value : null;
    }

    async function cacheSet(key, value) {
        await cacheStore().set({ [`cache:${key}`]: { at: Date.now(), value } });
    }

    const language = () => LANGUAGES.find(lang => locale.toLowerCase().startsWith(lang)) || "en";
    const appUrl = async path => normalizeServer((await getSettings()).serverUrl) + path;

    function mediaErrorText(category, message) {
        return MEDIA_ERRORS[category] ? t(MEDIA_ERRORS[category]) : message || t("errUnknown");
    }

    return {
        DEFAULTS, IS_FIREFOX, SHORT_TEXT, CLIP_LIMIT, openPanel, QUALITY_PRESETS, TYPE_BY_EXT, TARGETS, LINK_TARGETS, CARD_EXT, isRecording, isReadable, targetsFor, COMPRESS_LEVELS, PAGE_TARGETS, APP_PAGES, codeError, isMediaSite, isCallPage, callRequest,
        ACTIVE_STATES, LOGIN_ERRORS, NO_MEDIA_ERRORS, mediaErrorText, loginCookies, hasLoginAccess, askLoginAccess, dropLoginAccess, accessHeaders, isPrivateChannel, LANGUAGES, ApiError, t, loadLanguage, localize, applyTheme, getSettings, saveSettings, normalizeServer, api, ping,
        presetFormat, serverFormatLabel, labelHeight, youtubeParts, singleVideoUrl, isSharePoint, isWebUrl,
        filenameFromUrl, extOf, fileTypeForUrl, sanitizeFilename, sanitizeFolder, filenameFor,
        language, appUrl, targetLabel, formatNumber, formatBytes, formatDuration, uid, isActive, cacheGet, cacheSet
    };
})();
