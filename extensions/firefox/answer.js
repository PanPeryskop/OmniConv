const ANSWER = (() => {
    const { h } = UI;
    const SYMBOLS = {
        alpha: "α", beta: "β", gamma: "γ", delta: "δ", Delta: "Δ", epsilon: "ε", varepsilon: "ε", eta: "η", theta: "θ", lambda: "λ", mu: "μ", nu: "ν",
        pi: "π", rho: "ρ", sigma: "σ", Sigma: "Σ", tau: "τ", phi: "φ", varphi: "φ", omega: "ω", Omega: "Ω", times: "×", cdot: "·", pm: "±", div: "÷",
        le: "≤", leq: "≤", ge: "≥", geq: "≥", neq: "≠", approx: "≈", sim: "∼", infty: "∞", to: "→", rightarrow: "→", longrightarrow: "→", Rightarrow: "⇒",
        leftarrow: "←", rightleftharpoons: "⇌", leftrightarrow: "↔", sum: "∑", int: "∫", sqrt: "√", partial: "∂", circ: "°", degree: "°", in: "∈", quad: " ", ldots: "…", dots: "…"
    };

    function braced(text, start) {
        if (text[start] !== "{") {
            const command = /^\\[a-zA-Z]+/.exec(text.slice(start));
            return [command ? command[0] : text[start] || "", start + (command ? command[0].length : 1)];
        }
        let depth = 0;
        for (let index = start; index < text.length; index++) {
            depth += (text[index] === "{") - (text[index] === "}");
            if (!depth) return [text.slice(start + 1, index), index + 1];
        }
        return [text.slice(start + 1), text.length];
    }

    function formula(text) {
        const nodes = [];
        let index = 0;
        while (index < text.length) {
            const char = text[index];
            const name = char === "\\" && (/^\\([a-zA-Z]+)/.exec(text.slice(index)) || [])[1];
            if (char === "_" || char === "^") {
                const [inner, next] = braced(text, index + 1);
                nodes.push(h(char === "_" ? "sub" : "sup", {}, formula(inner)));
                index = next;
            } else if (name && /^[dt]?frac$/.test(name)) {
                const [top, middle] = braced(text, index + name.length + 1);
                const [bottom, next] = braced(text, middle);
                nodes.push("(", ...formula(top), ")/(", ...formula(bottom), ")");
                index = next;
            } else if (name) {
                if (SYMBOLS[name]) nodes.push(SYMBOLS[name]);
                index += name.length + 1 + (text[index + name.length + 1] === " ");
            } else if (char === "\\") {
                nodes.push(/[,;:! ]/.test(text[index + 1] || "") ? " " : text[index + 1] || "");
                index += 2;
            } else {
                if (!"{}$".includes(char)) nodes.push(char);
                index++;
            }
        }
        return nodes;
    }

    function marked(text) {
        return text.split(/(\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\]|`[^`\n]+`)/).map(part => {
            if (/^\\[([]/.test(part)) return h("span", { class: "formula" }, formula(part.slice(2, -2).trim()));
            if (/^`[^`]+`$/.test(part)) return h("code", { text: part.slice(1, -1) });
            return part.replace(/\*\*/g, "");
        });
    }

    function inline(text) {
        return text.split(/(\*\*(?=\S)[\s\S]+?\*\*)/).flatMap(part => (/^\*\*[\s\S]+\*\*$/.test(part) ? [h("strong", {}, marked(part.slice(2, -2)))] : marked(part)));
    }

    function render(text) {
        const parts = [];
        const linesOf = kind => {
            if (!parts.length || parts[parts.length - 1].kind !== kind) parts.push({ kind, lines: [] });
            return parts[parts.length - 1].lines;
        };
        for (const line of String(text || "").split("\n")) {
            const nested = /^(\s{2,}|\t)/.test(line);
            const bullet = /^\s*[-*•]\s+(.+)$/.exec(line);
            const numbered = /^\s*(\d+)[.)]\s+(.+)$/.exec(line);
            const heading = /^\s*#{1,6}\s+(.+)$/.exec(line);
            const last = parts[parts.length - 1];
            if (bullet) (nested && last && last.kind === "ol" ? last.lines : linesOf("ul")).push({ text: bullet[1], nested });
            else if (numbered) linesOf("ol").push({ text: numbered[2], nested, number: Number(numbered[1]) });
            else if (line.trim()) parts.push({ kind: heading ? "h3" : "p", lines: [{ text: heading ? heading[1] : line.trim() }] });
        }
        const itemOf = (line, index, lines) => {
            const counted = lines.slice(0, index).filter(other => !other.nested).length;
            return h("li", { class: line.nested ? "nested" : null, value: !line.nested && lines[0].number ? lines[0].number + counted : null }, inline(line.text));
        };
        return parts.map(({ kind, lines }) => (kind === "ul" || kind === "ol"
            ? h(kind, {}, lines.map(itemOf))
            : h(kind, {}, inline(lines[0].text))));
    }

    return { render };
})();
