const PdfAgentView = host => {
    const { bridge, currentSelection, errorText, esc, pageNumber, ready, SCOPES, SUGGESTIONS, tr } = host;

    const KIND_ICONS = { text: 'edit', style: 'bold', insert: 'text', delete: 'trash', annot: 'markup', redact: 'redact', page: 'rotate' };
    const PROVIDERS = { lmstudio: 'LM Studio', fake: 'Fake LM' };
    const GLYPHS = {
        send: '<path d="M5 12h13M13 6l6 6-6 6"/>',
        stop: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor"/>',
        chat: '<path d="M4 5h16v11H9l-5 4z"/><path d="M12 8v5M9.5 10.5h5"/>',
        eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
        down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
        minus: '<path d="M6 12h12"/>'
    };

    function glyph(name) {
        return `<svg viewBox="0 0 24 24" aria-hidden="true">${GLYPHS[name]}</svg>`;
    }

    function providerName() {
        return PROVIDERS[host.status?.provider] || host.status?.provider || '';
    }

    function modelLine() {
        if (!host.status || host.status === 'loading') return '<span class="pa-skeleton pa-skeleton-line" aria-hidden="true"></span>';
        const ok = host.status.status === 'ok';
        const text = ok ? [providerName(), host.status.model].filter(Boolean).join(' · ') : tr('pa_offline');
        return `<span class="pa-dot ${ok ? 'ok' : 'off'}" aria-hidden="true"></span><span class="pa-model-text">${esc(text)}</span>`;
    }

    function noticeHtml() {
        if (!host.status || host.status === 'loading') return '';
        if (host.status.status !== 'ok') {
            const reason = host.status.status === 'unavailable' ? tr('pa_status_unavailable') : errorText(`err_ai_${host.status.status}`, tr('pa_status_unavailable'));
            return `<div class="pa-notice off" role="status">${bridge.icon('warning')}<span>${esc(reason)}</span>
                <button type="button" class="pa-link" data-pa="retry">${esc(tr('pa_retry'))}</button></div>`;
        }
        return '';
    }

    function scopeLabel(kind) {
        return tr(`pa_scope_${kind}`);
    }

    function scopeNote() {
        const kind = host.chat.scope.kind;
        const session = bridge.session();
        if (kind === 'page' && session) return esc(tr('pa_scope_page_note', { page: pageNumber(session.current) ?? 1, total: session.order.length }));
        if (kind === 'document' && session) return esc(tr('pa_scope_document_note', { count: session.order.length }));
        if (kind === 'selection') {
            const sel = currentSelection();
            if (!sel) return `<span class="pa-warn">${esc(tr('pa_selection_none'))}</span>`;
            const text = sel.text.length > 80 ? `${sel.text.slice(0, 80)}…` : sel.text;
            return esc(tr('pa_selection_text', { text }));
        }
        return '';
    }

    function emptyHtml() {
        const disabled = ready() ? '' : 'disabled';
        return `<div class="pa-empty">
            <span class="pa-empty-mark">${bridge.icon('sparkles')}</span>
            <p class="pa-empty-title">${esc(tr('pa_empty_title'))}</p>
            <p class="pa-empty-text">${esc(tr('pa_empty_text'))}</p>
            <div class="pa-suggestions">${SUGGESTIONS.map(s => `<button type="button" class="pa-suggestion" data-pa="suggest" data-key="${s.key}" ${disabled}>${esc(tr(`pa_s_${s.key}`))}</button>`).join('')}</div>
        </div>`;
    }

    function toolLabel(name) {
        const key = `pa_tool_${name}`;
        const text = tr(key);
        return text === key ? name : text;
    }

    function titleOf(p) {
        const key = `pa_title_${p.kind}`;
        const text = tr(key);
        return text === key ? p.title : text;
    }

    function cardHtml(p) {
        const state = host.stateOf(p);
        const number = pageNumber(p.page);
        const deps = state === 'pending' ? host.openDependencies(p) : [];
        const after = state === 'pending' ? host.openDependents(p) : [];
        const by = p.by && host.chat.proposals[p.by];
        const kindIcon = KIND_ICONS[p.kind] || 'edit';
        const body = host.diffHtml(p);
        let foot = '';
        if (state === 'pending') {
            const rejectTitle = after.length ? tr('pa_rejects_with', { count: after.length }) : tr('pa_reject');
            foot = `<button type="button" class="pa-btn ghost" data-pa="show" data-id="${esc(p.id)}">${glyph('eye')}<span>${esc(tr('pa_show'))}</span></button>
                <button type="button" class="pa-btn" data-pa="reject" data-id="${esc(p.id)}" title="${esc(rejectTitle)}" aria-label="${esc(`${tr('pa_reject')}: ${titleOf(p)}`)}">${bridge.icon('cross')}<span>${esc(tr('pa_reject'))}</span></button>
                <button type="button" class="pa-btn primary" data-pa="apply" data-id="${esc(p.id)}" aria-label="${esc(`${tr('pa_apply')}: ${titleOf(p)}`)}">${bridge.icon('check')}<span>${esc(tr('pa_apply'))}</span></button>`;
        } else {
            const text = state === 'applied' ? tr('pa_applied') : state === 'stale' ? tr('pa_stale') : by ? tr('pa_rejected_with', { title: titleOf(by) }) : tr('pa_rejected');
            const extra = state === 'stale' ? `<button type="button" class="pa-btn ghost" data-pa="reject" data-id="${esc(p.id)}">${esc(tr('pa_dismiss'))}</button>` : '';
            foot = `<span class="pa-state">${state === 'applied' ? bridge.icon('check') : state === 'stale' ? bridge.icon('warning') : ''}<span>${esc(text)}</span></span>
                <button type="button" class="pa-btn ghost" data-pa="show" data-id="${esc(p.id)}">${glyph('eye')}<span>${esc(tr('pa_show'))}</span></button>${extra}`;
        }
        return `<article class="pa-card is-${state}" data-key="p:${esc(p.id)}" data-id="${esc(p.id)}" aria-label="${esc(titleOf(p))}">
            <header class="pa-card-head">
                <span class="pa-kind" title="${esc(tr(`pa_kind_${p.kind}`))}">${bridge.icon(kindIcon)}</span>
                <h3 class="pa-card-title" title="${esc(p.title)}">${esc(titleOf(p))}</h3>
                ${number ? `<span class="pa-page">${esc(tr('pe_page_short', { page: number }))}</span>` : ''}
            </header>
            ${p.reason ? `<p class="pa-reason">${esc(p.reason)}</p>` : ''}
            ${body ? `<div class="pa-diff">${body}</div>` : ''}
            ${layoutHtml(p)}
            ${termsHtml(p)}
            ${deps.length ? `<p class="pa-deps">${esc(tr('pa_applies_with', { count: deps.length }))}</p>` : ''}
            <div class="pa-card-foot">${foot}</div>
        </article>`;
    }

    function itemHtml(item) {
        const key = `data-key="${esc(item.key)}"`;
        if (item.type === 'user') {
            return `<div class="pa-msg user" ${key}><span class="pa-sr">${esc(tr('pa_you'))}:</span><div class="pa-bubble">${esc(item.text)}</div>
                <span class="pa-tag">${esc(scopeLabel(item.scope))}</span></div>`;
        }
        if (item.type === 'assistant') {
            return `<div class="pa-msg assistant${item.streaming ? ' streaming' : ''}" ${key} aria-busy="${item.streaming ? 'true' : 'false'}"><span class="pa-sr">${esc(tr('pe_agent'))}:</span><div class="pa-bubble pa-md">${host.markdown(item.text)}</div></div>`;
        }
        if (item.type === 'tool') {
            const mark = item.status === 'done' ? bridge.icon('check') : item.status === 'error' ? bridge.icon('cross') : item.status === 'stopped' ? glyph('minus') : '<span class="pa-spin" aria-hidden="true"></span>';
            const progress = item.status === 'progress' && item.total > 0;
            const count = progress ? `<span class="pa-tool-count">${esc(tr('pa_tool_progress', { done: item.done, total: item.total }))}</span>` : '';
            const note = item.status === 'done' && item.proposed && /^\d+ proposals?$/.test(item.summary) ? tr('pa_proposed', { count: item.proposed }) : item.summary;
            const summary = note && !progress ? `<span class="pa-tool-sum">${esc(note)}</span>` : '';
            const bar = progress ? `<span class="pa-tool-bar" style="width:${Math.round(Math.min(1, item.done / item.total) * 100)}%"></span>` : '';
            const state = ['start', 'progress'].includes(item.status) ? 'running' : esc(item.status);
            return `<div class="pa-tool ${state}" ${key} title="${esc(note || item.name)}"><span class="pa-tool-mark">${mark}</span><span class="pa-tool-name">${esc(toolLabel(item.name))}</span>${count}${summary}${bar}</div>`;
        }
        if (item.type === 'proposal') {
            const p = host.chat.proposals[item.id];
            return p ? cardHtml(p) : '';
        }
        if (item.type === 'error') {
            return `<div class="pa-error" ${key} role="alert">${bridge.icon('warning')}<span>${esc(errorText(item.code, item.message))}</span></div>`;
        }
        return `<p class="pa-note" ${key}>${esc(tr(item.textKey))}</p>`;
    }

    function typingHtml() {
        if (host.stream?.queued) return `<p class="pa-note" data-key="typing" role="status">${esc(tr('pa_queued'))}</p>`;
        return `<div class="pa-typing" data-key="typing" role="status"><span class="pa-sr">${esc(tr('pa_thinking'))}</span><span class="pa-skeleton"></span><span class="pa-skeleton short"></span></div>`;
    }

    function panelHtml() {
        const options = SCOPES.map(kind => `<option value="${kind}" ${host.chat.scope.kind === kind ? 'selected' : ''}>${esc(scopeLabel(kind))}</option>`).join('');
        return `<div class="pa" data-pa-root>
            <div class="pa-grab" data-pa-grab><span class="pa-grabber"></span></div>
            <header class="pa-head" data-pa-grab>
                <span class="pa-mark">${bridge.icon('sparkles')}</span>
                <div class="pa-heading">
                    <h2 class="pa-title" id="paTitle" tabindex="-1">${esc(tr('pe_agent'))}</h2>
                    <p class="pa-model" data-pa-model>${modelLine()}</p>
                </div>
                <button type="button" class="pe-icon-btn" data-pa="new" title="${esc(tr('pa_new_chat'))}" aria-label="${esc(tr('pa_new_chat'))}">${glyph('chat')}</button>
                <button type="button" class="pe-icon-btn" data-pa="close" title="${esc(tr('close'))}" aria-label="${esc(tr('close'))}">${bridge.icon('close')}</button>
            </header>
            <div class="pa-scope">
                <label class="pa-scope-label" for="paScope">${esc(tr('pa_scope'))}</label>
                <select class="pe-select pa-select" id="paScope" aria-label="${esc(tr('pa_scope'))}">${options}</select>
                <input type="text" class="pa-pages" data-pa-pages value="${esc(host.chat.scope.pages)}" placeholder="${esc(tr('pa_pages_placeholder'))}" aria-label="${esc(tr('pa_pages_label'))}" autocomplete="off" ${host.chat.scope.kind === 'pages' ? '' : 'hidden'}>
            </div>
            <p class="pa-scope-note" data-pa-note>${scopeNote()}</p>
            <div data-pa-notice>${noticeHtml()}</div>
            <div class="pa-body">
                <div class="pa-log" data-pa-log role="log" aria-live="polite" aria-relevant="additions" aria-labelledby="paTitle" tabindex="0"></div>
                <button type="button" class="pa-jump" data-pa="jump" hidden title="${esc(tr('pa_jump'))}" aria-label="${esc(tr('pa_jump'))}">${glyph('down')}</button>
            </div>
            <div class="pa-bulk" data-pa-bulk hidden></div>
            <form class="pa-compose" data-pa-compose>
                <textarea class="pa-input" rows="1" enterkeyhint="send" placeholder="${esc(tr('pa_input'))}" aria-label="${esc(tr('pa_input'))}"></textarea>
                <button type="submit" class="pa-send" data-pa-send></button>
            </form>
            <p class="pa-hint">${esc(tr('pa_hint'))}</p>
        </div>`;
    }

    function layoutHtml(p) {
        if (!p.layout) return '';
        const size = value => value.toLocaleString(i18n.currentLang, { maximumFractionDigits: 1 });
        const rows = p.layout.hits.map(hit => `<span>${esc(tr(`pe_hits_${hit.kind}`))}${hit.text ? ` <q>${esc(hit.text)}</q>` : ''}</span>`);
        if (p.layout.size) rows.unshift(`<span>${esc(tr('pa_letters', { before: size(p.layout.size[0]), after: size(p.layout.size[1]) }))}</span>`);
        return `<div class="pa-layout">${bridge.icon('warning')}<div>${rows.join('')}</div></div>`;
    }

    function termsHtml(p) {
        if (!p.terms?.length) return '';
        const rows = p.terms.map(([term, target]) => `<li><span>${esc(term)}</span><span class="pa-terms-arrow" aria-hidden="true">→</span><span>${esc(target)}</span></li>`).join('');
        return `<details class="pa-terms"><summary>${esc(tr('pa_terms', { count: p.terms.length }))}</summary><ul>${rows}</ul></details>`;
    }

    return {
        cardHtml, emptyHtml, glyph, itemHtml, modelLine, noticeHtml, panelHtml, scopeNote, titleOf, typingHtml
    };
};
