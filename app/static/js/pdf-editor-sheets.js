const PdfEditorSheets = host => {
    const {
        AI_MODES, INK, LANGUAGES, PATTERN_KINDS, RESULTS_SHOWN, SANITIZE_DEFAULTS, SANITIZE_KEYS, chip,
        clamp, closeSheet, compact, coreTask, decideCovers, errorText, icon, menuItems,
        pct, postJson, pushOp, pushOps, reOcr, renderContext, renderSheet, round,
        sanitizeOp, scanCandidate, setTool, signAndSave, swatches, togglePanel, toggleSheet, uploadImage
    } = host;

    function defaultLanguage() {
        const lang = (i18n.currentLang || 'en').slice(0, 2);
        return lang === 'en' ? 'pl' : 'en';
    }

    function languageName(code, locale) {
        try {
            return new Intl.DisplayNames([locale], { type: 'language' }).of(code);
        } catch (err) {
            return code;
        }
    }

    function languageSelect(action) {
        return `<select class="pe-select pe-lang" data-${action}="language" aria-label="${escapeHtml(t('pe_ai_translate'))}">${LANGUAGES.map(code =>
            `<option value="${code}" ${code === host.s.ai.language ? 'selected' : ''}>${escapeHtml(languageName(code, i18n.currentLang))}</option>`).join('')}</select>`;
    }

    async function checkAi() {
        const session = host.s;
        const res = await fetch('/api/pdf/edit/ai/status').then(r => r.json()).catch(() => ({}));
        if (host.s !== session) return;
        host.s.ai.status = res.data?.status || 'llm_offline';
        renderSheet();
    }

    function aiNotice() {
        if (host.s.ai.status === null || host.s.ai.status === 'ok') return '';
        return `<p class="pe-muted">${escapeHtml(t(`err_ai_${host.s.ai.status}`))}</p>`;
    }

    function aiSheet() {
        const a = host.s.ai;
        const disabled = a.busy || a.status !== 'ok' ? 'disabled' : '';
        const modes = AI_MODES.map(mode => `<button type="button" class="pe-chip" data-ai="${mode}" ${disabled}>${escapeHtml(t(`pe_ai_${mode}`))}</button>`).join('');
        const result = a.busy ? `<p class="pe-muted">${escapeHtml(t('pe_ai_working'))}</p>` : a.result !== null ? `
            <textarea data-ai="result">${escapeHtml(a.result)}</textarea>
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-ai="apply">${escapeHtml(t('pe_ai_apply'))}</button></div>` : '';
        return `${sheetHead('pe_ai_title')}${aiNotice()}
            <div class="pe-sheet-row">${modes}</div>
            <div class="pe-sheet-row"><span class="pe-muted">${escapeHtml(t('pe_ai_translate'))}</span>${languageSelect('ai')}<button type="button" class="pe-chip" data-ai="translate" ${disabled}>${icon('sparkles')}</button></div>
            ${result}`;
    }

    function pageNumber(id) {
        return host.s.order.indexOf(id) + 1;
    }

    function translateSheet() {
        const run = host.s.translation;
        const disabled = run || host.s.ai.status !== 'ok' ? 'disabled' : '';
        const single = host.s.translateScope === 'page';
        const scopes = [['page', t('pe_translate_page', { page: pageNumber(host.s.current) })], ['document', t('pe_translate_all')]].map(([value, label]) =>
            `<button type="button" class="pe-chip ${host.s.translateScope === value ? 'active' : ''}" data-act="translate-scope" data-value="${value}" aria-pressed="${host.s.translateScope === value}" ${run ? 'disabled' : ''}>${escapeHtml(label)}</button>`).join('');
        const progress = run ? `<p>${escapeHtml(run.total === 1 ? t('pe_translate_progress_page', { page: run.page }) : t('pe_translate_progress', { page: run.done + 1, total: run.total }))}</p>
            <div class="pe-progress"><span style="width:${Math.round(run.done / run.total * 100)}%"></span></div>
            <div class="pe-sheet-row"><button type="button" class="btn btn-ghost btn-small" data-translate="stop">${escapeHtml(t('pe_stop'))}</button></div>` : '';
        return `${sheetHead('pe_translate_title')}${aiNotice()}
            <div class="pe-sheet-row pe-segment" role="group" aria-label="${escapeHtml(t('pe_translate_scope'))}">${scopes}</div>
            <div class="pe-sheet-row">${languageSelect('translate')}<button type="button" class="btn btn-primary btn-small" data-translate="run" ${disabled}>${escapeHtml(t(single ? 'pe_translate_run_page' : 'pe_translate_run'))}</button></div>
            ${progress}`;
    }

    async function runAi(mode) {
        const ed = host.s.editor;
        if (!ed || host.s.ai.busy) return;
        const runs = host.serialize(ed);
        const session = host.s;
        host.s.ai.busy = true;
        renderSheet();
        const task = coreTask('ai', null);
        const { body } = await postJson('/api/pdf/edit/ai', { file_id: host.s.fileId, mode, runs, language: languageName(host.s.ai.language, 'en') }).catch(() => ({ body: {} }));
        task.end(body.success ? 'done' : 'failed');
        if (host.s !== session) return;
        host.s.ai.busy = false;
        if (body.success && host.s.editor === ed) Object.assign(host.s.ai, { result: body.data.text, runs: body.data.runs });
        else if (!body.success) Toast.error(errorText(body, 'err_ai_failed'));
        renderSheet();
    }

    async function applyAi() {
        const ed = host.s.editor;
        const text = host.els.sheet.querySelector('[data-ai="result"]')?.value ?? host.s.ai.result;
        if (!ed || text === null) return;
        let runs = host.s.ai.runs || [];
        if (text !== host.s.ai.result) {
            const { body } = await postJson('/api/pdf/edit/restyle', { runs, text });
            if (host.s?.editor !== ed) return;
            if (!body.success) return Toast.error(errorText(body, 'err_connection'));
            runs = body.data.runs;
        }
        const names = new Map((ed.block?.lines || []).flatMap(line => line.spans).map(span => [span.f, span.n]));
        ed.box.innerHTML = runs.map(run => run.t.split('\n').map(part => (part ? host.spanHtml({ ...run, n: names.get(run.f) }, part) : '')).join('<br>')).join('');
        closeSheet();
        ed.box.focus({ preventScroll: true });
    }

    async function translateDocument() {
        if (host.s.translation) return;
        host.finishText(true);
        const session = host.s;
        const language = languageName(host.s.ai.language, 'en');
        const pages = host.s.translateScope === 'page' ? [host.s.current] : host.s.order.slice();
        const page = pages.length === 1 ? pageNumber(pages[0]) : null;
        const run = host.s.translation = {
            done: 0, total: pages.length, stopped: false, page,
            stop() {
                run.stopped = true;
                task.stop();
            }
        };
        const task = coreTask('translate', pages.length, () => run.stop(), { pages, page });
        const seen = new Map();
        const result = [];
        let failed = false;
        renderSheet();
        for (const id of pages) {
            if (run.stopped || host.s !== session) break;
            seen.set(id, host.s.pages[id].rev);
            const { body } = await postJson('/api/pdf/edit/translate', { file_id: host.s.fileId, ops: host.s.ops, page: id, language }).catch(() => ({ body: {} }));
            if (host.s !== session) return task.end('cancelled');
            if (!body.success && run.stopped) break;
            if (!body.success) {
                Toast.error(errorText(body, 'err_ai_failed'));
                failed = true;
                break;
            }
            result.push(...body.data.ops);
            run.done++;
            task.step(run.done);
            if (host.s.sheet === 'translate') renderSheet();
        }
        if (host.s !== session) return task.end('cancelled');
        task.end(failed ? 'failed' : run.stopped ? 'cancelled' : 'done');
        host.s.translation = null;
        const ready = result.filter(op => host.s.pages[op.page].rev === seen.get(op.page));
        const changed = [...new Set(result.filter(op => !ready.includes(op)).map(op => op.page))];
        if (ready.length) {
            pushOps(ready);
            Toast.success(page ? t('pe_translate_done_page', { page }) : t('pe_translate_done'));
        }
        if (changed.length) Toast.info(t('pe_translate_skipped', { pages: changed.map(pageNumber).join(', ') }));
        if (host.s.sheet === 'translate') closeSheet();
    }

    function menuSheet() {
        const item = (action, iconSvg, key) => `<button type="button" class="pe-menu-item" data-menu="${action}">${iconSvg}<span>${escapeHtml(t(key))}</span></button>`;
        return `<div class="pe-grabber" data-grab></div><div class="pe-menu" data-grab>
            ${item('pages', host.els.pagesBtn.innerHTML, 'pe_pages')}
            ${item('translate', host.els.translateBtn.innerHTML, 'pe_translate')}
            ${scanCandidate(host.s.pages[host.s.current]) ? item('reocr', icon('rescan'), 'pe_reocr') : ''}
            ${menuItems.map(entry => item(`ext:${entry.id}`, entry.icon, entry.labelKey)).join('')}
        </div>`;
    }

    function signSheet() {
        const g = host.s.sign;
        const tabs = ['draw', 'type', 'image'].map(tab => chip('sig-tab', escapeHtml(t(`pe_sig_${tab}`)), { value: tab, active: g.tab === tab })).join('');
        const colors = swatches('sig-color', [INK[0], INK[4]], g.color);
        let body = '';
        if (g.tab === 'draw') {
            body = `<canvas class="pe-sigpad" aria-label="${escapeHtml(t('pe_sig_draw'))}"></canvas>
                <div class="pe-sheet-row">${colors}<button type="button" class="btn btn-ghost btn-small" data-sign="clear">${escapeHtml(t('pe_sig_clear'))}</button></div>`;
        } else if (g.tab === 'type') {
            body = `<input type="search" data-sign="name" value="${escapeHtml(g.name)}" placeholder="${escapeHtml(t('pe_sig_name'))}" aria-label="${escapeHtml(t('pe_sig_name'))}">
                <div class="pe-sig-fonts">${PdfSign.FONTS.map((font, i) => `<button type="button" class="pe-sig-font ${g.font === i ? 'active' : ''}" data-sign="font" data-index="${i}" style="font-family:${escapeHtml(font)};color:${g.color}">${escapeHtml(g.name || t('pe_sig_name'))}</button>`).join('')}</div>
                <div class="pe-sheet-row">${colors}</div>`;
        } else {
            body = `<div class="pe-sig-preview">${g.image ? `<img src="${escapeHtml(g.image)}" alt="">` : ''}</div>
                <div class="pe-sheet-row"><label class="btn btn-ghost btn-small">${escapeHtml(t('pe_sig_choose'))}<input type="file" data-sign="file" accept="image/png,image/jpeg,image/webp" hidden></label></div>`;
        }
        const saved = PdfSign.list();
        const list = saved.length ? `<div class="pe-muted">${escapeHtml(t('pe_sig_saved'))}</div><div class="pe-sig-saved">${saved.map(item => `
            <div class="pe-sig-item"><img src="${escapeHtml(item.url)}" alt=""><button type="button" data-sign="remove" data-id="${escapeHtml(item.id)}" aria-label="${escapeHtml(t('pe_sig_remove'))}" title="${escapeHtml(t('pe_sig_remove'))}">${icon('close')}</button></div>`).join('')}</div>` : '';
        return `${sheetHead('pe_new_signature')}
            <div class="pe-tabs">${tabs}</div>
            ${body}
            <label><input type="checkbox" data-sign="keep" ${g.keep ? 'checked' : ''}>${escapeHtml(t('pe_sig_keep'))}</label>
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-sign="use">${escapeHtml(t('pe_sig_use'))}</button></div>
            ${list}`;
    }

    function signatureResult() {
        const g = host.s.sign;
        if (g.tab === 'draw') return g.pad?.result() || null;
        if (g.tab === 'type') return g.name.trim() ? PdfSign.typed(g.name.trim(), PdfSign.FONTS[g.font], g.color) : null;
        return g.image;
    }

    function choosePlacement(key) {
        if (host.s.place?.key === key) {
            host.s.place = null;
            return;
        }
        if (key.startsWith('sig:')) {
            const item = PdfSign.list().find(x => `sig:${x.id}` === key);
            host.s.place = item ? { key, url: item.url } : null;
        } else {
            host.s.place = { key };
        }
    }

    async function placeItem(page, p, e) {
        const place = host.s.place;
        if (place.key === 'check' || place.key === 'cross') {
            const [x, y] = p;
            const points = place.key === 'check'
                ? [[[x - 6, y], [x - 2, y + 4.5], [x + 7, y - 6]]]
                : [[[x - 5, y - 5], [x + 5, y + 5]], [[x + 5, y - 5], [x - 5, y + 5]]];
            pushOp({ type: 'annot', page: page.i, kind: 'ink', points, color: INK[0], width: 1.6 });
            return;
        }
        if (place.key === 'date') {
            host.beginText(page, null, e);
            host.s.editor.box.textContent = new Date().toLocaleDateString(i18n.currentLang);
            host.finishText(true);
            return;
        }
        const session = host.s;
        try {
            const [file, [w, h]] = await Promise.all([PdfSign.toFile(place.url), PdfSign.size(place.url)]);
            const fileId = await uploadImage(file);
            if (host.s !== session) return;
            const width = Math.min(160, page.w * 0.4);
            const height = width * h / w;
            const x0 = clamp(p[0] - width / 2, 0, page.w - width);
            const y0 = clamp(p[1] - height / 2, 0, page.h - height);
            const rect = [x0, y0, x0 + width, y0 + height].map(round);
            host.s.reselect = { page: page.i, items: [{ kind: 'image', rect }] };
            pushOp({ type: 'image', page: page.i, rect, file_id: fileId });
            setTool('edit');
        } catch (err) {
            Toast.error(err.message || t('err_upload_failed'));
        }
    }

    async function onSignAction(action, target) {
        const g = host.s.sign;
        if (action === 'clear') return g.pad?.clear();
        if (action === 'font') {
            g.font = Number(target.dataset.index);
            return renderSheet();
        }
        if (action === 'remove') {
            PdfSign.remove(target.dataset.id);
            if (host.s.place?.key === `sig:${target.dataset.id}`) host.s.place = null;
            renderSheet();
            return renderContext();
        }
        if (action !== 'use') return;
        const url = signatureResult();
        if (!url) return Toast.info(t('pe_sig_missing'));
        const item = g.keep ? PdfSign.add(url) : null;
        host.s.place = { key: item ? `sig:${item.id}` : 'sig:once', url };
        g.image = null;
        closeSheet();
    }

    function sheetHead(key) {
        return `<div class="pe-grabber" data-grab></div><div class="pe-sheet-head" data-grab><span>${escapeHtml(t(key))}</span><button type="button" class="pe-icon-btn" data-sheet="close" aria-label="${escapeHtml(t('close'))}" title="${escapeHtml(t('close'))}">${icon('close')}</button></div>`;
    }

    function findSheet() {
        const f = host.s.find;
        const chips = PATTERN_KINDS.map(kind => chip('find-kind', escapeHtml(t(`pe_pat_${kind}`)), { value: kind, active: f.kinds.has(kind) })).join('');
        let results = '';
        if (f.busy) {
            results = `<p class="pe-muted">${escapeHtml(t('pe_searching'))}</p>`;
        } else if (f.matches && !f.matches.length) {
            results = `<p class="pe-muted">${escapeHtml(t('pe_no_matches'))}</p>`;
        } else if (f.matches) {
            const chosen = f.matches.length - f.off.size;
            const pages = new Set(f.matches.map(m => m.page)).size;
            results = `<div class="pe-sheet-row"><strong>${escapeHtml(t('pe_matches', { count: f.matches.length }))}</strong><span class="pe-muted">${escapeHtml(t('pe_page_count', { count: pages }))}</span></div>
                <div class="pe-results">${f.matches.slice(0, RESULTS_SHOWN).map((m, i) => `
                    <div class="pe-result">
                        <input type="checkbox" data-find="pick" data-index="${i}" ${f.off.has(i) ? '' : 'checked'} aria-label="${escapeHtml(m.text)}">
                        <span class="pe-result-kind">${escapeHtml(t(`pe_pat_${m.kind}`))}</span>
                        <span class="pe-result-text" title="${escapeHtml(m.text)}">${escapeHtml(m.text)}</span>
                        <button type="button" data-find="go" data-index="${i}">${escapeHtml(t('pe_page_short', { page: host.s.order.indexOf(m.page) + 1 }))}</button>
                    </div>`).join('')}</div>
                ${f.truncated || f.matches.length > RESULTS_SHOWN ? `<p class="pe-muted">${escapeHtml(t('pe_truncated'))}</p>` : ''}
                <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-find="redact" ${chosen ? '' : 'disabled'}>${escapeHtml(t('pe_redact_selected', { count: chosen }))}</button></div>`;
        }
        return `${sheetHead('pe_find_redact')}
            <div class="pe-sheet-row">
                <input type="search" data-find="query" value="${escapeHtml(f.query)}" placeholder="${escapeHtml(t('pe_find_placeholder'))}" aria-label="${escapeHtml(t('pe_find_placeholder'))}">
                <button type="button" class="btn btn-ghost btn-small" data-find="run">${escapeHtml(t('pe_find'))}</button>
            </div>
            <div class="pe-sheet-row"><label><input type="checkbox" data-find="whole" ${f.whole ? 'checked' : ''}>${escapeHtml(t('pe_whole_word'))}</label></div>
            <div class="pe-muted">${escapeHtml(t('pe_patterns'))}</div>
            <div class="pe-sheet-row">${chips}</div>
            ${results}`;
    }

    function sanitizeSheet() {
        const current = sanitizeOp()?.options;
        const checked = key => current ? !!current[key] : SANITIZE_DEFAULTS.includes(key);
        return `${sheetHead('pe_sanitize_title')}
            ${SANITIZE_KEYS.map(key => `<label><input type="checkbox" data-clean="${key}" ${checked(key) ? 'checked' : ''}>${escapeHtml(t(`pe_s_${key}`))}</label>`).join('')}
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-clean-apply>${escapeHtml(t('pe_apply'))}</button></div>`;
    }

    async function runSearch() {
        const f = host.s.find;
        const input = host.els.sheet.querySelector('[data-find="query"]');
        if (input) f.query = input.value;
        if (!f.query.trim() && !f.kinds.size) return;
        const session = host.s;
        const version = f.version;
        f.busy = true;
        renderSheet();
        const task = coreTask('search', null);
        const { body } = await postJson('/api/pdf/edit/search', {
            file_id: host.s.fileId, ops: host.s.ops, query: f.query, patterns: [...f.kinds], whole_word: f.whole
        }).catch(() => ({ body: {} }));
        const cancelled = body.error?.code === 'err_cancelled';
        task.end(body.success ? 'done' : cancelled ? 'cancelled' : 'failed');
        if (host.s !== session) return;
        f.busy = false;
        if (version !== f.version) return runSearch();
        if (!body.success) {
            f.matches = null;
            if (!cancelled) Toast.error(errorText(body, 'err_connection'));
        } else {
            f.matches = body.data.matches;
            f.truncated = body.data.truncated;
            f.off = new Set();
        }
        renderSheet();
        host.s.pages.forEach(renderHits);
    }

    function renderHits(page) {
        if (!page?.layer) return;
        page.layer.querySelectorAll('.pe-hit').forEach(el => el.remove());
        const matches = host.s.find.matches || [];
        const html = matches.flatMap((m, i) => m.page !== page.i ? [] : m.rects.map(rect =>
            `<div class="pe-hit ${host.s.find.off.has(i) ? 'off' : ''}" data-hit="${i}" style="${pct(page, rect)}"></div>`)).join('');
        if (html) page.layer.insertAdjacentHTML('beforeend', html);
    }

    function redactMatches() {
        const f = host.s.find;
        const byPage = new Map();
        f.matches.forEach((m, i) => {
            if (f.off.has(i)) return;
            if (!byPage.has(m.page)) byPage.set(m.page, []);
            byPage.get(m.page).push(...m.rects);
        });
        if (!byPage.size) return;
        pushOps([...byPage].map(([page, rects]) => ({ type: 'redact', page, rects })));
        closeSheet();
    }

    function onSheetGrab(e) {
        if (!compact() || !e.target.closest('[data-grab]') || e.target.closest('button, input, select')) return;
        const sheet = host.els.sheet;
        const startY = e.clientY;
        let dy = 0;
        sheet.setPointerCapture(e.pointerId);
        sheet.style.transition = 'none';
        const move = ev => {
            dy = Math.max(0, ev.clientY - startY);
            sheet.style.transform = `translateY(${dy}px)`;
        };
        const end = () => {
            sheet.removeEventListener('pointermove', move);
            sheet.removeEventListener('pointerup', end);
            sheet.removeEventListener('pointercancel', end);
            sheet.style.transition = '';
            if (dy > 90) closeSheet();
            else sheet.style.transform = '';
        };
        sheet.addEventListener('pointermove', move);
        sheet.addEventListener('pointerup', end);
        sheet.addEventListener('pointercancel', end);
    }

    function onSheetClick(e) {
        if (!host.s) return;
        if (e.target.closest('[data-sheet="close"]')) return closeSheet();
        const scope = e.target.closest('[data-act="translate-scope"]');
        if (scope && !host.s.translation) {
            host.s.translateScope = scope.dataset.value;
            return renderSheet();
        }
        const tab = e.target.closest('[data-act="sig-tab"]');
        if (tab) {
            host.s.sign.tab = tab.dataset.value;
            return renderSheet();
        }
        const color = e.target.closest('[data-act="sig-color"]');
        if (color) {
            host.s.sign.color = color.dataset.value;
            if (host.s.sign.tab === 'type') renderSheet();
            else host.els.sheet.querySelectorAll('[data-act="sig-color"]').forEach(el => el.classList.toggle('active', el === color));
            return;
        }
        const menu = e.target.closest('[data-menu]')?.dataset.menu;
        if (menu) {
            closeSheet();
            if (menu.startsWith('ext:')) return menuItems.find(entry => `ext:${entry.id}` === menu)?.run();
            if (menu === 'reocr') return reOcr(host.s.current);
            return menu === 'pages' ? togglePanel(true) : toggleSheet('translate');
        }
        const coverButton = e.target.closest('button[data-cover]');
        if (coverButton) return decideCovers(coverButton.dataset.cover === 'erase');
        const certButton = e.target.closest('button[data-cert="sign"]');
        if (certButton) return signAndSave(certButton);
        const aiAction = e.target.closest('button[data-ai]')?.dataset.ai;
        if (aiAction === 'apply') return applyAi();
        if (aiAction) return runAi(aiAction);
        const translateAction = e.target.closest('button[data-translate]')?.dataset.translate;
        if (translateAction === 'run') return translateDocument();
        if (translateAction === 'stop' && host.s.translation) {
            host.s.translation.stop();
            return;
        }
        const signAction = e.target.closest('[data-sign]');
        if (signAction && e.type === 'click' && signAction.tagName === 'BUTTON') return onSignAction(signAction.dataset.sign, signAction);
        if (e.target.closest('[data-clean-apply]')) {
            const options = {};
            host.els.sheet.querySelectorAll('[data-clean]').forEach(box => { options[box.dataset.clean] = box.checked; });
            pushOp({ type: 'sanitize', page: -1, options });
            closeSheet();
            if (SANITIZE_KEYS.some(key => options[key])) Toast.info(t('pe_sanitize_on'));
            return;
        }
        const kindChip = e.target.closest('[data-act="find-kind"]');
        if (kindChip) {
            const kinds = host.s.find.kinds;
            const kind = kindChip.dataset.value;
            kinds.has(kind) ? kinds.delete(kind) : kinds.add(kind);
            host.s.find.query = host.els.sheet.querySelector('[data-find="query"]')?.value || '';
            kindChip.classList.toggle('active', kinds.has(kind));
            return;
        }
        const action = e.target.closest('[data-find]')?.dataset.find;
        if (action === 'run') runSearch();
        else if (action === 'redact') redactMatches();
        else if (action === 'go') {
            const match = host.s.find.matches[Number(e.target.closest('[data-index]').dataset.index)];
            const page = host.s.pages[match.page];
            page.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            setTimeout(() => page.layer.querySelectorAll(`[data-hit="${host.s.find.matches.indexOf(match)}"]`).forEach(el => {
                el.classList.remove('flash');
                void el.offsetWidth;
                el.classList.add('flash');
            }), 350);
        }
    }

    function onSheetChange(e) {
        if (!host.s) return;
        if (e.target.dataset.sign === 'keep') host.s.sign.keep = e.target.checked;
        if (e.target.dataset.ai === 'language' || e.target.dataset.translate === 'language') host.s.ai.language = e.target.value;
        if (e.target.dataset.sign === 'file' && e.target.files[0]) {
            PdfSign.cleanImage(e.target.files[0]).then(url => {
                if (!host.s) return;
                host.s.sign.image = url;
                renderSheet();
            }).catch(() => Toast.error(t('err_upload_failed')));
        }
        const action = e.target.dataset.find;
        if (action === 'whole') host.s.find.whole = e.target.checked;
        if (action === 'pick') {
            const index = Number(e.target.dataset.index);
            e.target.checked ? host.s.find.off.delete(index) : host.s.find.off.add(index);
            host.s.pages.forEach(renderHits);
            const chosen = host.s.find.matches.length - host.s.find.off.size;
            const button = host.els.sheet.querySelector('[data-find="redact"]');
            button.textContent = t('pe_redact_selected', { count: chosen });
            button.disabled = !chosen;
        }
    }

    return {
        aiSheet, checkAi, choosePlacement, defaultLanguage, findSheet, menuSheet, onSheetChange, onSheetClick,
        onSheetGrab, pageNumber, placeItem, renderHits, runSearch, sanitizeSheet, sheetHead, signSheet,
        translateSheet
    };
};
