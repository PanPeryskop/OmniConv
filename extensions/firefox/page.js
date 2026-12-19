const PAGE = (() => {
    function readArticle() {
        const MAX_CHARS = 900000;
        const MIN_BLOCK = 25;
        const MAIN_SHARE = 0.7;
        const JUNK_SHARE = 0.25;
        const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "CANVAS", "IFRAME", "NAV", "FOOTER", "ASIDE", "BUTTON", "SELECT", "TEXTAREA", "INPUT", "DIALOG", "VIDEO", "AUDIO", "OBJECT", "EMBED", "MAP"]);
        const BLOCKS = new Set(["P", "DIV", "SECTION", "ARTICLE", "MAIN", "HEADER", "FIGURE", "FIGCAPTION", "DETAILS", "SUMMARY", "FORM", "FIELDSET", "ADDRESS", "DL", "DT", "DD", "CENTER", "HR", "TBODY", "THEAD", "TR", "TD", "TH"]);
        const JUNK = /(^|[-_ ])(comments?|sidebar|related|recommend\w*|share|sharing|social|promo|advert\w*|ads?|cookies?|consent|newsletter|breadcrumbs?|pagination|pager|menu|toolbar|navbox|catlinks|mw-editsection|noprint|skip-link|toc|references|reflist|bibliography)([-_ ]|$)/i;
        const ROLES = new Set(["navigation", "banner", "contentinfo", "complementary", "search", "dialog", "alertdialog", "menu", "toolbar"]);

        const flat = text => text.replace(/\s+/g, " ");
        const sizeOf = element => flat(element.textContent || "").trim().length;
        const escaped = text => text.replace(/[\\`*_[\]]/g, "\\$&").replace(/&/g, "&amp;").replace(/</g, "&lt;");

        function hidden(element) {
            if (SKIP.has(element.tagName) || element.hidden || element.getAttribute("aria-hidden") === "true") return true;
            if (ROLES.has(element.getAttribute("role"))) return true;
            return Boolean(element.checkVisibility) && !element.checkVisibility() && getComputedStyle(element).display !== "contents";
        }

        function textBlocks() {
            const found = [];
            for (const element of document.body.querySelectorAll("p, li, pre, blockquote, td, dd, h2, h3")) {
                if (element.closest("nav, footer, aside, [role=navigation], [role=contentinfo], [role=complementary]")) continue;
                const links = [...element.querySelectorAll("a")].reduce((sum, link) => sum + sizeOf(link), 0);
                const size = sizeOf(element) - links * 1.5;
                if (size >= MIN_BLOCK) found.push({ element, size });
            }
            return found;
        }

        function mainPart() {
            let root = document.body;
            let blocks = textBlocks();
            const total = blocks.reduce((sum, block) => sum + block.size, 0);
            if (total < 200) return root;
            for (;;) {
                const next = [...root.children].find(child => {
                    const share = blocks.reduce((sum, block) => sum + (child.contains(block.element) ? block.size : 0), 0);
                    return share >= total * MAIN_SHARE;
                });
                if (!next || ["P", "LI", "TABLE", "TBODY", "UL", "OL", "PRE", "BLOCKQUOTE"].includes(next.tagName)) return root;
                root = next;
                blocks = blocks.filter(block => root.contains(block.element));
            }
        }

        function mathOf(element) {
            const tex = element.querySelector('annotation[encoding="application/x-tex"]');
            const source = tex ? tex.textContent : element.getAttribute("alttext") || "";
            return escaped(source.trim() ? `\\(${flat(source).trim()}\\)` : flat((element.querySelector("math") || element).textContent));
        }

        const isMath = element => element.matches("math, .katex, mjx-container, .mwe-math-element, .MathJax");
        const root = mainPart();
        const rootSize = Math.max(1, sizeOf(root));

        function skipped(element) {
            if (hidden(element)) return true;
            const names = `${element.id} ${typeof element.className === "string" ? element.className : ""}`;
            return JUNK.test(names) && sizeOf(element) < rootSize * JUNK_SHARE;
        }

        function inline(node) {
            if (node.nodeType === Node.TEXT_NODE) return escaped(flat(node.nodeValue));
            if (node.nodeType !== Node.ELEMENT_NODE) return "";
            if (isMath(node)) return mathOf(node);
            if (skipped(node) || node.tagName.toLowerCase() === "svg") return "";
            if (node.tagName === "BR") return "  \n";
            if (node.tagName === "IMG") return "";
            if (node.tagName === "SUP" && /^\s*\[?[\d\w]{1,3}\]?\s*$/.test(node.textContent) && node.querySelector("a")) return "";
            if (node.tagName === "CODE" || node.tagName === "KBD") return `\`${flat(node.textContent).replace(/`/g, "'").trim()}\``;
            const text = [...node.childNodes].map(inline).join("");
            if ((node.tagName === "STRONG" || node.tagName === "B") && text.trim() && !text.includes("**")) {
                return text.replace(/^(\s*)([\s\S]*?)(\s*)$/, "$1**$2**$3");
            }
            return text;
        }

        const tidy = text => text.replace(/[ \t]*\n[ \t]*/g, "\n").replace(/[ \t]{2,}/g, " ").trim();
        const lineStart = text => text.replace(/^(#{1,6}|[-+>])(\s)/gm, "\\$1$2").replace(/^(\d+)([.)])(\s)/gm, "$1\\$2$3");

        const out = [];
        let length = 0;

        function push(text) {
            if (!text || length > MAX_CHARS) return;
            out.push(text);
            length += text.length;
        }

        function table(element) {
            const rows = [...element.rows].filter(row => !hidden(row)).map(row => [...row.cells].map(cell => tidy(inline(cell)).replace(/\n/g, " ").replace(/\|/g, "/")));
            const width = Math.max(0, ...rows.map(row => row.length));
            if (element.querySelector("table") || rows.length < 2 || width < 2) return false;
            const line = cells => `| ${Array.from({ length: width }, (_, index) => cells[index] || " ").join(" | ")} |`;
            const caption = element.caption ? tidy(inline(element.caption)) : "";
            push([caption && `${lineStart(caption)}\n`, line(rows[0]), line(Array(width).fill("---")), ...rows.slice(1).map(line)].filter(Boolean).join("\n"));
            return true;
        }

        function list(element, depth) {
            const ordered = element.tagName === "OL";
            const lines = [];
            let number = 1;
            for (const item of element.children) {
                if (item.tagName !== "LI" || skipped(item)) continue;
                const nested = [...item.querySelectorAll("ul, ol")].filter(part => part.parentElement.closest("ul, ol, li") === item || part.parentElement.closest("li") === item);
                const own = tidy([...item.childNodes].map(node => (node.nodeType === Node.ELEMENT_NODE && (nested.includes(node) || nested.some(part => node.contains(part))) ? "" : inline(node))).join("")).replace(/\n+/g, " ");
                if (own) lines.push(`${"    ".repeat(depth)}${ordered ? `${number++}.` : "-"} ${own}`);
                for (const part of nested) lines.push(...list(part, own ? depth + 1 : depth));
            }
            return lines;
        }

        function walk(element) {
            let run = "";
            const flush = () => {
                push(lineStart(tidy(run)));
                run = "";
            };
            for (const node of element.childNodes) {
                const block = node.nodeType === Node.ELEMENT_NODE && !isMath(node) && node.tagName;
                if (!block) {
                    run += inline(node);
                    continue;
                }
                if (skipped(node)) continue;
                const shadow = node.textContent.trim() ? null : node.openOrClosedShadowRoot || node.shadowRoot;
                if (shadow) {
                    flush();
                    walk(shadow);
                } else if (/^H[1-6]$/.test(block)) {
                    flush();
                    const title = tidy(inline(node)).replace(/\n+/g, " ").replace(/\*\*/g, "");
                    if (title) push(`${"#".repeat(Number(block[1]))} ${title}`);
                } else if (block === "UL" || block === "OL") {
                    flush();
                    push(list(node, 0).join("\n"));
                } else if (block === "PRE") {
                    flush();
                    const code = node.innerText.replace(/\s+$/, "");
                    if (code.trim()) push(`\`\`\`\n${code.replace(/```/g, "'''")}\n\`\`\``);
                } else if (block === "BLOCKQUOTE") {
                    flush();
                    const start = out.length;
                    walk(node);
                    out.splice(start, out.length, ...[out.slice(start).join("\n\n").replace(/^/gm, "> ")].filter(text => text.trim().length > 1));
                } else if (block === "TABLE") {
                    flush();
                    if (!table(node)) walk(node);
                } else if (BLOCKS.has(block) || node.querySelector("p, div, ul, ol, table, h1, h2, h3, h4, pre, blockquote, section, article")) {
                    flush();
                    walk(node);
                } else {
                    run += inline(node);
                }
            }
            flush();
        }

        const selection = String(getSelection() || "").trim();
        const title = flat(document.title || "").trim();
        if (!document.body) return { title, selection: "", markdown: "", chars: 0, url: location.href };
        walk(root);
        let markdown = out.filter(Boolean).join("\n\n").replace(/\n{3,}/g, "\n\n").slice(0, MAX_CHARS);
        const heading = document.querySelector("h1");
        const name = heading && sizeOf(heading) ? flat(heading.textContent).trim() : title;
        if (!/^# /m.test(markdown) && name) markdown = `# ${escaped(name)}\n\n${markdown}`;
        return { title, selection, markdown, chars: markdown.replace(/\s+/g, " ").length, url: location.href };
    }

    function listFiles() {
        const TYPES = /\.(pdf|docx?|pptx?|xlsx?|odt|odp|epub|txt|md|markdown|csv|zip|mp3|m4a|wav|mp4)$/i;
        const found = new Map();
        for (const link of document.querySelectorAll("a[href]")) {
            let url;
            try {
                url = new URL(link.href);
            } catch {
                continue;
            }
            if (!/^https?:$/.test(url.protocol)) continue;
            url.hash = "";
            const moodle = /\/mod\/resource\/view\.php$/.test(url.pathname);
            let path = url.pathname;
            try {
                path = decodeURIComponent(path);
            } catch {
                path = url.pathname;
            }
            const values = [];
            url.searchParams.forEach(value => values.push(value));
            const match = TYPES.exec(path) || values.map(value => TYPES.exec(value)).find(Boolean);
            if (!match && !moodle) continue;
            if (moodle) url.searchParams.set("redirect", "1");
            if (found.has(url.href)) continue;
            const clone = link.cloneNode(true);
            clone.querySelectorAll(".accesshide, script, style").forEach(part => part.remove());
            const text = clone.textContent.replace(/\s+/g, " ").trim();
            const file = path.split("/").pop();
            found.set(url.href, { url: url.href, ext: match ? match[1].toLowerCase() : "", name: (text.length > 3 ? text : file || text).slice(0, 160) });
        }
        return [...found.values()].slice(0, 200);
    }

    function findMedia() {
        const player = /youtu|vimeo|dailymotion|player|embed|video|stream|audio|soundcloud|spotify/i;
        return Boolean(document.querySelector("video, audio, meta[property^='og:video'], meta[property^='og:audio'], meta[name='twitter:player']"))
            || [...document.querySelectorAll("iframe")].some(frame => player.test(frame.src));
    }

    function showQuote(quote) {
        const NAME = "omniconv-quote";
        const SHOW_MS = 12000;
        const plain = text => text.normalize("NFKC").toLowerCase();
        const letter = /[\p{L}\p{N}]/u;
        const places = [];
        let text = "";
        const isNote = mark => Boolean(mark) && mark.querySelector("a") && /^\s*\[?\w{1,3}\]?\s*$/.test(mark.textContent);
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
            acceptNode({ parentElement: box }) {
                const readable = box && !box.closest("script, style, noscript, textarea, template") && !isNote(box.closest("sup"));
                return readable ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
            }
        });
        while (walker.nextNode()) {
            const node = walker.currentNode;
            if (node.parentElement.checkVisibility && !node.parentElement.checkVisibility()) continue;
            for (let index = 0; index < node.nodeValue.length; index++) {
                for (const char of plain(node.nodeValue[index])) {
                    if (!letter.test(char)) continue;
                    text += char;
                    places.push([node, index]);
                }
            }
        }
        const wanted = [...plain(quote)].filter(char => letter.test(char)).join("");
        let size = wanted.length;
        let start = size ? text.indexOf(wanted) : -1;
        for (const part of [80, 40, 24]) {
            if (start >= 0 || wanted.length <= part) continue;
            size = part;
            start = text.indexOf(wanted.slice(0, part));
        }
        if (start < 0) return false;
        const range = document.createRange();
        range.setStart(places[start][0], places[start][1]);
        range.setEnd(places[start + size - 1][0], places[start + size - 1][1] + 1);
        places[start][0].parentElement.scrollIntoView({ behavior: "smooth", block: "center" });
        try {
            CSS.highlights.set(NAME, new Highlight(range));
            setTimeout(() => CSS.highlights.delete(NAME), SHOW_MS);
        } catch {
            const selection = getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
        }
        return true;
    }

    function seekVideo(seconds) {
        const video = [...document.querySelectorAll("video")].sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
        if (!video) return false;
        video.currentTime = Math.max(0, seconds - 1);
        video.play().catch(() => {});
        video.scrollIntoView({ behavior: "smooth", block: "center" });
        return true;
    }

    function pickArea(hint) {
        const ID = "omniconv-area";
        const MIN_SIDE = 8;
        document.getElementById(ID)?.remove();
        const host = document.createElement("div");
        host.id = ID;
        host.style.cssText = "all:initial;position:fixed;inset:0;z-index:2147483647;cursor:crosshair;touch-action:none;background:rgba(0,0,0,.25)";
        const root = host.attachShadow({ mode: "closed" });
        const box = document.createElement("div");
        box.style.cssText = "position:fixed;display:none;border:2px solid #fff;outline:1px solid rgba(0,0,0,.7);box-sizing:border-box;background:rgba(255,255,255,.18);pointer-events:none";
        const label = document.createElement("div");
        label.textContent = hint;
        label.style.cssText = "position:fixed;left:50%;top:18px;transform:translateX(-50%);background:#000;color:#fff;font:500 13px/1.4 system-ui,sans-serif;padding:9px 16px;border-radius:999px;pointer-events:none;box-shadow:0 8px 24px rgba(0,0,0,.4)";
        root.append(box, label);
        let from = null;

        const rectTo = event => ({
            x: Math.min(from.x, event.clientX), y: Math.min(from.y, event.clientY),
            width: Math.abs(from.x - event.clientX), height: Math.abs(from.y - event.clientY)
        });

        function finish(rect) {
            removeEventListener("keydown", onKey, true);
            host.remove();
            if (!rect || rect.width < MIN_SIDE || rect.height < MIN_SIDE) return;
            const area = { x: rect.x + scrollX, y: rect.y + scrollY, width: rect.width, height: rect.height };
            requestAnimationFrame(() => requestAnimationFrame(() => {
                browser.runtime.sendMessage({ type: "area-picked", area, title: document.title });
            }));
        }

        function onKey(event) {
            if (event.key !== "Escape") return;
            event.preventDefault();
            event.stopPropagation();
            finish(null);
        }

        host.addEventListener("pointerdown", event => {
            event.preventDefault();
            from = { x: event.clientX, y: event.clientY };
            host.setPointerCapture(event.pointerId);
            label.remove();
        });
        host.addEventListener("pointermove", event => {
            if (!from) return;
            const rect = rectTo(event);
            Object.assign(box.style, { display: "block", left: `${rect.x}px`, top: `${rect.y}px`, width: `${rect.width}px`, height: `${rect.height}px` });
        });
        host.addEventListener("pointerup", event => finish(from && rectTo(event)));
        host.addEventListener("pointercancel", () => finish(null));
        addEventListener("keydown", onKey, true);
        document.documentElement.append(host);
        return true;
    }

    async function run(tabId, func, args = [], options = {}) {
        const results = await browser.scripting.executeScript({ target: { tabId, ...options }, func, args });
        const found = results.filter(item => item.result != null).map(item => item.result);
        const failed = results.find(item => item.error);
        if (!found.length && failed) throw new Error(failed.error.message || String(failed.error));
        return found;
    }

    async function article(tabId) {
        const frames = (await run(tabId, readArticle, [], { allFrames: true }).catch(() => run(tabId, readArticle)));
        const main = frames[0];
        if (!main) return null;
        const longest = frames.reduce((best, frame) => (frame.chars > best.chars ? frame : best), main);
        const text = main.chars < 600 && longest.chars > main.chars * 2 ? longest : main;
        const selection = frames.map(frame => frame.selection).find(Boolean) || "";
        return { ...text, title: main.title || text.title, url: main.url, selection };
    }

    async function files(tabId) {
        const found = (await run(tabId, listFiles, [], { allFrames: true }).catch(() => run(tabId, listFiles))).flat();
        return [...new Map(found.map(file => [file.url, file])).values()];
    }

    async function selection(tabId) {
        const read = () => String(getSelection() || "").trim();
        return (await run(tabId, read, [], { allFrames: true }).catch(() => run(tabId, read))).find(Boolean) || "";
    }

    async function quote(tabId, text) {
        const css = "::highlight(omniconv-quote) { background-color: #ffd60a; color: #000; }";
        const show = async options => {
            await browser.scripting.insertCSS({ target: { tabId, ...options }, css });
            return run(tabId, showQuote, [text], options);
        };
        return (await show({ allFrames: true }).catch(() => show({}))).some(Boolean);
    }

    const first = async promise => (await promise)[0];

    return {
        article, files, selection,
        hasMedia: tabId => first(run(tabId, findMedia)),
        showQuote: quote,
        seekVideo: (tabId, seconds) => first(run(tabId, seekVideo, [seconds])),
        pickArea: (tabId, hint) => first(run(tabId, pickArea, [hint]))
    };
})();
