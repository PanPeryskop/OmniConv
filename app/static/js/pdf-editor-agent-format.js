const PdfAgentFormat = host => {
    const { esc } = host;

    const DIFF_LIMIT = 250000;
    const drawn = new WeakMap();

    function inline(text) {
        return esc(text).split(/(`[^`\n]+`)/).map((part, i) => (i % 2 ? `<code>${part.slice(1, -1)}</code>` : part.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>'))).join('');
    }

    function markdown(text) {
        const blocks = [];
        let para = [];
        let list = null;
        const flush = () => {
            if (para.length) blocks.push(`<p>${para.map(inline).join('<br>')}</p>`);
            para = [];
        };
        const end = () => {
            if (list) blocks.push(`<${list.tag}>${list.items.map(item => `<li>${inline(item)}</li>`).join('')}</${list.tag}>`);
            list = null;
        };
        String(text || '').split('\n').forEach(line => {
            const m = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)$/);
            if (m) {
                flush();
                const tag = m[1] ? 'ul' : 'ol';
                if (list?.tag !== tag) {
                    end();
                    list = { tag, items: [] };
                }
                list.items.push(m[3]);
            } else if (!line.trim()) {
                flush();
                end();
            } else {
                end();
                para.push(line);
            }
        });
        flush();
        end();
        return blocks.join('');
    }

    function tokens(text) {
        return String(text || '').match(/\s+|[^\s]+/g) || [];
    }

    function diff(before, after) {
        const a = tokens(before);
        const b = tokens(after);
        if (a.length * b.length > DIFF_LIMIT) return [['del', String(before)], ['ins', String(after)]];
        const n = a.length;
        const m = b.length;
        const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
        for (let i = n - 1; i >= 0; i--) {
            for (let j = m - 1; j >= 0; j--) dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
        }
        const raw = [];
        let i = 0;
        let j = 0;
        while (i < n || j < m) {
            if (i < n && j < m && a[i] === b[j]) {
                raw.push(['eq', a[i]]);
                i++;
                j++;
            }
            else if (j >= m || (i < n && dp[i + 1][j] >= dp[i][j + 1])) raw.push(['del', a[i++]]);
            else raw.push(['ins', b[j++]]);
        }
        const parts = [];
        let del = '';
        let ins = '';
        const flush = () => {
            if (del) parts.push(['del', del]);
            if (ins) parts.push(['ins', ins]);
            del = '';
            ins = '';
        };
        raw.forEach(([type, text], k) => {
            const between = type === 'eq' && !text.trim() && (del || ins) && raw[k + 1] && raw[k + 1][0] !== 'eq';
            if (type === 'del' || between) del += text;
            if (type === 'ins' || between) ins += text;
            if (type === 'eq' && !between) {
                flush();
                const last = parts[parts.length - 1];
                if (last?.[0] === 'eq') last[1] += text;
                else parts.push(['eq', text]);
            }
        });
        flush();
        return parts;
    }

    function diffHtml(p) {
        if (!drawn.has(p)) drawn.set(p, proposalDiff(p));
        return drawn.get(p);
    }

    function proposalDiff(p) {
        if (p.kind === 'redact') return p.before ? `<span class="pa-redacted">${esc(p.before)}</span>` : '';
        if (p.before && p.after) return diff(p.before, p.after).map(([type, text]) => (type === 'eq' ? esc(text) : `<${type}>${esc(text)}</${type}>`)).join('');
        if (p.before) return `<del>${esc(p.before)}</del>`;
        if (p.after) return `<ins>${esc(p.after)}</ins>`;
        return '';
    }

    return { diffHtml, markdown };
};
