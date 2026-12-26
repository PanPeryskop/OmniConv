const AnkiMath = (() => {
    const FORMULA = String.raw`\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\]|\$\$[\s\S]+?\$\$|\$(?=[^\s$])[^$\n]*?[^\s$\\]\$(?!\d)|\$[^\s$]\$(?!\d)`;
    const PIECE = new RegExp('`[^`\\n]+`|' + FORMULA, 'g');
    const READY = /\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\]/;
    const GAP = /\{\{c(\d+)::([\s\S]+?)(?:::([^{}]*?))?\}\}/g;
    const GAP_START = /\{\{c\d+::/g;
    const escapeHtml = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    let loading = null;

    function load() {
        loading ||= new Promise((resolve, reject) => {
            window.MathJax = {
                tex: { inlineMath: [['\\(', '\\)']], displayMath: [['\\[', '\\]']] },
                svg: { mtextInheritFont: true },
                options: { enableMenu: false, ignoreHtmlClass: 'no-math' },
                startup: { typeset: false }
            };
            const script = document.createElement('script');
            script.src = document.querySelector('[data-mathjax]').dataset.mathjax;
            script.onload = () => MathJax.startup.promise.then(resolve);
            script.onerror = reject;
            document.head.appendChild(script);
        });
        return loading;
    }

    async function paint(element) {
        if (!READY.test(element.textContent)) return;
        try {
            await load();
            MathJax.typesetClear([element]);
            await MathJax.typesetPromise([element]);
        } catch (e) {}
    }

    function mathjax(formula, flat = false) {
        const size = formula.startsWith('\\') || formula.startsWith('$$') ? 2 : 1;
        const inner = formula.slice(size, -size).replace(/\s*\n\s*/g, ' ');
        const wide = !flat && (formula.startsWith('$$') || formula.startsWith('\\['));
        return wide ? `\\[${inner}\\]` : `\\(${inner}\\)`;
    }

    const withMathjax = text => text.replace(PIECE, piece => (piece.startsWith('`') ? piece : mathjax(piece)));

    function gapEnd(text, at) {
        for (let depth = 0; at < text.length; at += 1) {
            if (text[at] === '{') depth += 1;
            else if (text[at] === '}' && depth) depth -= 1;
            else if (text.startsWith('}}', at)) return at;
        }
        return -1;
    }

    function safeGaps(text) {
        let done = '';
        let at = 0;
        for (const { 0: start, index } of text.matchAll(GAP_START)) {
            if (index < at) continue;
            const from = index + start.length;
            const end = gapEnd(text, from);
            const inner = end > from ? text.slice(from, end) : '';
            if (!inner || inner.search(GAP_START) >= 0) continue;
            const spaced = inner.replace(/\}(?=\})/g, '} ');
            done += `${text.slice(at, from)}${spaced}${spaced.endsWith('}') ? ' ' : ''}}}`;
            at = end + 2;
        }
        return done + text.slice(at);
    }

    const gaps = text => [...safeGaps(text).matchAll(GAP)].map(([, number, hidden, hint]) => ({ number: Number(number), hidden, hint }));
    const withoutGaps = text => safeGaps(text).replace(GAP, '$2');

    function html(text, { flat = false, asked = null } = {}) {
        const kept = [];
        const inFormula = (_, number, hidden, hint) => {
            if (asked && asked.number !== Number(number)) return hidden;
            return asked && !asked.answer ? `\\boxed{${hint ? `\\text{${hint}}` : '\\ldots'}}` : `\\boxed{${hidden}}`;
        };
        const inText = (_, number, hidden, hint) => {
            if (asked && asked.number !== Number(number)) return hidden;
            return `<mark>${asked && !asked.answer ? `[${hint || '...'}]` : hidden}</mark>`;
        };
        const keep = piece => {
            const shown = piece.startsWith('`') ? `<code>${escapeHtml(piece.slice(1, -1))}</code>` : escapeHtml(mathjax(piece, flat).replace(GAP, inFormula));
            return `\0${kept.push(shown) - 1}\0`;
        };
        return escapeHtml(safeGaps(String(text || '').replace(/\0/g, '')).replace(PIECE, keep))
            .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, '<b>$1</b>')
            .replace(/(^|[^\p{L}\p{N}_*])\*([^\s*](?:[^*\n]*[^\s*])?)\*(?![\p{L}\p{N}_*])/gu, '$1<i>$2</i>')
            .replace(GAP, inText)
            .replace(/\0(\d+)\0/g, (_, index) => kept[index]);
    }

    return { paint, html, gaps, withoutGaps, withMathjax };
})();
