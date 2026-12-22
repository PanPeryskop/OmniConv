const SOURCES = (() => {
    const MIN_CHARS = 40;
    const UPLOAD_TIMEOUT = 600000;
    const HTML = /^(text\/html|application\/xhtml)/i;

    const sameAddress = (a, b) => String(a || "").split("#")[0] === String(b || "").split("#")[0];

    function cleanTitle(title, url) {
        const text = String(title || "").replace(/^\(\d+\)\s*/, "");
        return (OC.youtubeParts(url) ? text.replace(/\s+-\s+YouTube$/, "") : text).trim();
    }

    function describe(tab) {
        if (!tab || !OC.isWebUrl(tab.url)) return null;
        const base = { tabId: tab.id, url: tab.url, title: cleanTitle(tab.title, tab.url) || tab.url, storeId: tab.cookieStoreId || tab.storeId || null };
        const parts = OC.youtubeParts(tab.url);
        if (parts && parts.video) return { ...base, kind: "video", url: parts.video };
        const name = OC.filenameFromUrl(tab.url);
        if (OC.isReadable(OC.extOf(name))) return { ...base, kind: OC.isRecording(OC.extOf(name)) ? "recording" : "file", title: name };
        return { ...base, kind: "page" };
    }

    const fromLink = (url, title) => ({ kind: "file", url, title: title || OC.filenameFromUrl(url) || url });
    const fromPlayer = (item, address) => ({ kind: "recording", tabId: item.tabId, url: address, page: item.url, title: item.title });
    const fromSelection = (tab, text) => ({ kind: "selection", tabId: tab.id, url: tab.url, title: cleanTitle(tab.title, tab.url) || tab.url, text });

    function quoteLink(url, text) {
        const words = encodeURIComponent(text.trim().split(/\s+/).slice(0, 8).join(" ")).replace(/-/g, "%2D");
        return `${String(url).split("#")[0]}#:~:text=${words}`;
    }

    async function fetchFile(url) {
        let res = null;
        try {
            res = await fetch(url, { credentials: "include" });
        } catch {
            res = null;
        }
        if (!res || !res.ok) throw new OC.ApiError(OC.t("errFetchSource"), { retryable: true });
        const blob = await res.blob();
        return { blob, name: OC.filenameFor(res.url || url, res.headers.get("content-disposition"), blob.type), html: HTML.test(blob.type) };
    }

    function textFile(title, text) {
        const base = OC.sanitizeFilename(title || OC.t("lblPage")).slice(0, 120).trim();
        return { blob: new Blob([text], { type: "text/markdown;charset=utf-8" }), name: `${base || "page"}.md` };
    }

    async function readPage(item) {
        const tab = await browser.tabs.get(item.tabId).catch(() => null);
        if (!tab || !sameAddress(tab.url, item.url)) throw new OC.ApiError(OC.t("errPageGone"), { retryable: false });
        const page = await PAGE.article(item.tabId).catch(() => null);
        if (page && page.chars >= MIN_CHARS) return textFile(item.title || page.title, page.markdown);
        const file = page ? null : await fetchFile(item.url).catch(() => null);
        if (file && !file.html && OC.CARD_EXT.has(OC.extOf(file.name))) return file;
        throw new OC.ApiError(OC.t("errNoText"), { retryable: false });
    }

    async function fileOf(item) {
        if (item.kind === "page") return readPage(item);
        if (item.text) return textFile(item.title, item.text);
        if (item.heard) throw new OC.ApiError(OC.t("errJobLost"), { retryable: false });
        const file = await fetchFile(item.url);
        if (file.html || !OC.isReadable(OC.extOf(file.name))) throw new OC.ApiError(OC.t("errCardsFormat"), { retryable: false });
        return file;
    }

    async function readCaptions(item, withLogin = false) {
        const cookies = withLogin ? await OC.loginCookies(item.url, item.storeId) : null;
        const json = cookies ? { url: item.url, cookies } : { url: item.url };
        try {
            return (await OC.api("/api/youtube/captions", { method: "POST", json, timeout: 180000 })).data;
        } catch (e) {
            if (!withLogin && OC.LOGIN_ERRORS.includes(e.category) && (await OC.getSettings()).browserCookies && await OC.hasLoginAccess()) return readCaptions(item, true);
            throw e.category ? new OC.ApiError(OC.mediaErrorText(e.category, e.message), { category: e.category, retryable: e.retryable }) : e;
        }
    }

    async function send(path, { blob, name }) {
        const body = new FormData();
        body.append("file", blob, name);
        return (await OC.api(path, { method: "POST", body, timeout: UPLOAD_TIMEOUT })).data;
    }

    async function upload(item) {
        return item.kind === "video" ? readCaptions(item) : send("/api/anki/sources", await fileOf(item));
    }

    return { describe, fromLink, fromPlayer, fromSelection, quoteLink, sameAddress, fetchFile, fileOf, send, upload };
})();
