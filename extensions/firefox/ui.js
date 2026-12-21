const UI = (() => {
    const NS = "http://www.w3.org/2000/svg";

    const ICONS = {
        download: [["path", {d: "M12 15V3"}], ["path", {d: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"}], ["path", {d: "m7 10 5 5 5-5"}]],
        music: [["path", {d: "M21 16V3a1 1 0 0 0-1.28-.96l-10 2.917a1 1 0 0 0-.72.96V19"}], ["circle", {cx: 18, cy: 16, r: 3}], ["circle", {cx: 6, cy: 19, r: 3}]],
        film: [["path", {d: "m12.296 3.464 3.02 3.956"}], ["path", {d: "M20.2 6 3 11l-.9-2.4c-.3-1.1.3-2.2 1.3-2.5l13.5-4c1.1-.3 2.2.3 2.5 1.3z"}], ["path", {d: "M3 11h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"}], ["path", {d: "m6.18 5.276 3.1 3.899"}]],
        sliders: [["path", {d: "M10 5H3"}], ["path", {d: "M12 19H3"}], ["path", {d: "M14 3v4"}], ["path", {d: "M16 17v4"}], ["path", {d: "M21 12h-9"}], ["path", {d: "M21 19h-5"}], ["path", {d: "M21 5h-7"}], ["path", {d: "M8 10v4"}], ["path", {d: "M8 12H3"}]],
        external: [["path", {d: "M15 3h6v6"}], ["path", {d: "M10 14 21 3"}], ["path", {d: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"}]],
        x: [["path", {d: "M18 6 6 18"}], ["path", {d: "m6 6 12 12"}]],
        retry: [["path", {d: "M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"}], ["path", {d: "M21 3v5h-5"}]],
        folder: [["path", {d: "m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"}]],
        play: [["path", {d: "M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z"}]],
        trash: [["path", {d: "M10 11v6"}], ["path", {d: "M14 11v6"}], ["path", {d: "M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"}], ["path", {d: "M3 6h18"}], ["path", {d: "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"}]],
        copy: [["rect", {width: 14, height: 14, x: 8, y: 8, rx: 2, ry: 2}], ["path", {d: "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"}]],
        file: [["path", {d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"}], ["path", {d: "M14 2v5a1 1 0 0 0 1 1h5"}]],
        doc: [["path", {d: "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"}], ["path", {d: "M14 2v5a1 1 0 0 0 1 1h5"}], ["path", {d: "M10 9H8"}], ["path", {d: "M16 13H8"}], ["path", {d: "M16 17H8"}]],
        image: [["rect", {width: 18, height: 18, x: 3, y: 3, rx: 2, ry: 2}], ["circle", {cx: 9, cy: 9, r: 2}], ["path", {d: "m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"}]],
        text: [["path", {d: "M3 7V5a2 2 0 0 1 2-2h2"}], ["path", {d: "M17 3h2a2 2 0 0 1 2 2v2"}], ["path", {d: "M21 17v2a2 2 0 0 1-2 2h-2"}], ["path", {d: "M7 21H5a2 2 0 0 1-2-2v-2"}], ["path", {d: "M7 8h8"}], ["path", {d: "M7 12h10"}], ["path", {d: "M7 16h6"}]],
        list: [["path", {d: "M21 5H3"}], ["path", {d: "M10 12H3"}], ["path", {d: "M10 19H3"}], ["path", {d: "M15 12.003a1 1 0 0 1 1.517-.859l4.997 2.997a1 1 0 0 1 0 1.718l-4.997 2.997a1 1 0 0 1-1.517-.86z"}]],
        queue: [["path", {d: "M13 5h8"}], ["path", {d: "M13 12h8"}], ["path", {d: "M13 19h8"}], ["path", {d: "m3 17 2 2 4-4"}], ["path", {d: "m3 7 2 2 4-4"}]],
        zap: [["path", {d: "M15.914 4a1.5 1.5 0 00-2.474-1.561l-9 9A1.5 1.5 0 005.5 14h4.002a.5.5 0 01.471.666L8.086 20a1.5 1.5 0 002.475 1.56l9-9A1.5 1.5 0 0018.5 10h-3.997a.5.5 0 01-.472-.667z"}]],
        alert: [["circle", {cx: 12, cy: 12, r: 10}], ["line", {x1: 12,x2: 12,y1: 8,y2: 12}], ["line", {x1: 12,x2: 12.01,y1: 16,y2: 16}]],
        check: [["path", {d: "M20 6 9 17l-5-5"}]],
        inbox: [["polyline", {points: "22 12 16 12 14 15 10 15 8 12 2 12"}], ["path", {d: "M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"}]],
        power: [["path", {d: "M12 2v10"}], ["path", {d: "M18.4 6.6a9 9 0 1 1-12.77.04"}]],
        globe: [["circle", {cx: 12, cy: 12, r: 10}], ["path", {d: "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"}], ["path", {d: "M2 12h20"}]],
        keyboard: [["path", {d: "M10 8h.01"}], ["path", {d: "M12 12h.01"}], ["path", {d: "M14 8h.01"}], ["path", {d: "M16 12h.01"}], ["path", {d: "M18 8h.01"}], ["path", {d: "M6 8h.01"}], ["path", {d: "M7 16h10"}], ["path", {d: "M8 12h.01"}], ["rect", {width: 20, height: 16, x: 2, y: 4, rx: 2}]],
        offline: [["path", {d: "M12 20h.01"}], ["path", {d: "M8.5 16.429a5 5 0 0 1 7 0"}], ["path", {d: "M5 12.859a10 10 0 0 1 5.17-2.69"}], ["path", {d: "M19 12.859a10 10 0 0 0-2.007-1.523"}], ["path", {d: "M2 8.82a15 15 0 0 1 4.177-2.643"}], ["path", {d: "M22 8.82a15 15 0 0 0-11.288-3.764"}], ["path", {d: "m2 2 20 20"}]],
        sparkles: [["path", {d: "M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594z"}], ["path", {d: "M20 2v4"}], ["path", {d: "M22 4h-4"}], ["circle", {cx: 4, cy: 20, r: 2}]],
        audio: [["path", {d: "M2 10v3"}], ["path", {d: "M6 6v11"}], ["path", {d: "M10 3v18"}], ["path", {d: "M14 8v7"}], ["path", {d: "M18 5v13"}], ["path", {d: "M22 10v3"}]],
        video: [["path", {d: "m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5"}], ["rect", {x: 2, y: 6, width: 14, height: 12, rx: 2}]],
        loader: [["path", {d: "M21 12a9 9 0 1 1-6.219-8.56"}]],
        convert: [["path", {d: "m2 9 3-3 3 3"}], ["path", {d: "M13 18H7a2 2 0 0 1-2-2V6"}], ["path", {d: "m22 15-3 3-3-3"}], ["path", {d: "M11 6h6a2 2 0 0 1 2 2v10"}]],
        home: [["path", {d: "M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"}]],
        web: [["path", {d: "M22.54 6.42a2.78 2.78 0 0 0-1.94-2C18.88 4 12 4 12 4s-6.88 0-8.6.46a2.78 2.78 0 0 0-1.94 2A29 29 0 0 0 1 11.75a29 29 0 0 0 .46 5.33A2.78 2.78 0 0 0 3.4 19c1.72.46 8.6.46 8.6.46s6.88 0 8.6-.46a2.78 2.78 0 0 0 1.94-2 29 29 0 0 0 .46-5.33 29 29 0 0 0-.46-5.33z"}], ["polygon", {points: "9.75 15.02 15.5 11.75 9.75 8.48 9.75 15.02"}]],
        cloud: [["path", {d: "M7 18a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 8.5a4 4 0 0 1-.5 7.97"}], ["path", {d: "M12 11v9M8.5 16.5 12 20l3.5-3.5"}]],
        grid: [["rect", {x: 3, y: 3, width: 7, height: 7, rx: 1}], ["rect", {x: 14, y: 3, width: 7, height: 7, rx: 1}], ["rect", {x: 14, y: 14, width: 7, height: 7, rx: 1}], ["rect", {x: 3, y: 14, width: 7, height: 7, rx: 1}]],
        shrink: [["polyline", {points: "4 14 10 14 10 20"}], ["polyline", {points: "20 10 14 10 14 4"}], ["line", {x1: 14, y1: 10, x2: 21, y2: 3}], ["line", {x1: 3, y1: 21, x2: 10, y2: 14}]],
        pdf: [["path", {d: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"}], ["path", {d: "M14 2v6h6"}], ["path", {d: "M9 15h6M12 12v6"}]],
        cards: [["rect", {x: 3, y: 7, width: 14, height: 14, rx: 2}], ["path", {d: "M7 3h12a2 2 0 0 1 2 2v12"}]],
        info: [["circle", {cx: 12, cy: 12, r: 10}], ["path", {d: "M12 16v-4M12 8h.01"}]],
        stats: [["rect", {x: 3, y: 3, width: 7, height: 9}], ["rect", {x: 14, y: 3, width: 7, height: 5}], ["rect", {x: 14, y: 12, width: 7, height: 9}], ["rect", {x: 3, y: 16, width: 7, height: 5}]],
        chat: [["path", {d: "M7.9 20A9 9 0 1 0 4 16.1L2 22Z"}]],
        send: [["path", {d: "m5 12 7-7 7 7"}], ["path", {d: "M12 19V5"}]],
        stop: [["rect", {width: 12, height: 12, x: 6, y: 6, rx: 1.5}]],
        plus: [["path", {d: "M5 12h14"}], ["path", {d: "M12 5v14"}]],
        compose: [["path", {d: "M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"}], ["path", {d: "M18.4 2.6a2.1 2.1 0 1 1 3 3L12 15l-4 1 1-4Z"}]],
        scan: [["path", {d: "M3 7V5a2 2 0 0 1 2-2h2"}], ["path", {d: "M17 3h2a2 2 0 0 1 2 2v2"}], ["path", {d: "M21 17v2a2 2 0 0 1-2 2h-2"}], ["path", {d: "M7 21H5a2 2 0 0 1-2-2v-2"}], ["path", {d: "M8 9h8"}], ["path", {d: "M12 9v7"}]],
        chevron: [["path", {d: "m9 18 6-6-6-6"}]],
        server: [["rect", {width: 20, height: 8, x: 2, y: 2, rx: 2, ry: 2}], ["rect", {width: 20, height: 8, x: 2, y: 14, rx: 2, ry: 2}], ["line", {x1: 6,x2: 6.01,y1: 6,y2: 6}], ["line", {x1: 6,x2: 6.01,y1: 18,y2: 18}]]
    };

    function icon(name, size = 16) {
        const svg = document.createElementNS(NS, "svg");
        const attrs = {
            viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor",
            "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"
        };
        for (const [k, v] of Object.entries(attrs)) svg.setAttribute(k, v);
        for (const [tag, props] of ICONS[name] || []) {
            const node = document.createElementNS(NS, tag);
            for (const [k, v] of Object.entries(props)) node.setAttribute(k, v);
            svg.appendChild(node);
        }
        return svg;
    }

    function renderIcons(root = document) {
        root.querySelectorAll("[data-icon]").forEach(el => {
            el.replaceChildren(icon(el.dataset.icon, +el.dataset.size || 16));
        });
    }

    function h(tag, props = {}, ...children) {
        const el = document.createElement(tag);
        for (const [k, v] of Object.entries(props)) {
            if (v == null || v === false) continue;
            if (k === "checked") {
                el.checked = v;
                continue;
            }
            if (k === "class") el.className = v;
            else if (k === "text") el.textContent = v;
            else if (k === "dataset") Object.assign(el.dataset, v);
            else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
            else el.setAttribute(k, v === true ? "" : v);
        }
        for (const child of children.flat()) {
            if (child != null && child !== false) el.append(child);
        }
        return el;
    }

    let toastTimer = null;

    function toast(message, kind = "") {
        let el = document.getElementById("toast");
        if (!el) {
            el = h("div", { id: "toast", class: "toast", role: "status" });
            document.body.appendChild(el);
        }
        el.textContent = message;
        el.className = `toast show ${kind}`;
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => { el.className = `toast ${kind}`; }, 2200);
    }

    function showServerState(pill, problem) {
        pill.hidden = !problem;
        if (!problem) return;
        pill.title = problem.message;
        pill.querySelector("span:last-child").textContent = OC.t(problem.denied ? "deniedTitle" : "statusOffline");
    }

    return { icon, renderIcons, h, toast, showServerState };
})();
