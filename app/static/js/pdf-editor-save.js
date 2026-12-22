const PdfEditorSave = host => {
    const {
        close, closeSheet, errorText, icon, pct, postJson, showBanner, toggleSheet, updateHistory, uploadImage
    } = host;

    let committedDigest = null;

    function keepAlive() {
        if (!host.s) return;
        postJson('/api/pdf/edit/keepalive', { file_id: host.s.fileId, images: PdfDrafts.imageIds(host.s.ops) }).catch(() => null);
    }

    function storeDraft() {
        if (!host.s?.digest || host.s.restoring) return;
        clearTimeout(host.s.draftTimer);
        const { digest, ops } = host.s;
        host.s.draftTimer = setTimeout(() => PdfDrafts.write(digest, ops), 300);
    }

    function offerDraft() {
        PdfDrafts.prune();
        const draft = PdfDrafts.read(host.s.digest);
        if (!draft) return;
        const time = new Date(draft.savedAt).toLocaleString(i18n.currentLang, { dateStyle: 'short', timeStyle: 'short' });
        showBanner({
            key: 'pe_draft_found', params: { time },
            actions: [
                { key: 'pe_restore', primary: true, run: () => restoreDraft(draft) },
                { key: 'pe_discard', run: () => PdfDrafts.remove(host.s.digest) }
            ]
        });
    }

    async function restoreDraft(draft) {
        const session = host.s;
        host.s.restoring = true;
        const uploads = new Map();
        let missing = 0;
        const ops = [];
        for (const op of draft.ops) {
            if (op.type !== 'image' || !op.file_id) {
                ops.push(op);
                continue;
            }
            if (!uploads.has(op.file_id)) uploads.set(op.file_id, reupload(op.file_id));
            const fileId = await uploads.get(op.file_id);
            if (fileId) ops.push({ ...op, file_id: fileId });
            else missing++;
        }
        if (host.s !== session) return;
        const last = Math.max(0, ...ops.map(op => op.g || 0));
        host.s.ops.forEach(op => { op.g += last; });
        host.s.restoring = false;
        host.s.ops = [...ops, ...host.s.ops];
        host.s.redo = [];
        host.s.group += last;
        host.applyStructure();
        host.contentPages(ops).forEach(host.touch);
        updateHistory();
        if (missing) Toast.warning(t('pe_restore_partial'));
    }

    async function reupload(fileId) {
        const blob = await PdfDrafts.getImage(fileId);
        if (!blob) return null;
        try {
            const id = await uploadImage(new File([blob], blob.name || 'image.png', { type: blob.type || 'image/png' }));
            await PdfDrafts.putImage(id, blob);
            return id;
        } catch (err) {
            return null;
        }
    }

    function digitalOp() {
        return [...host.s.ops].reverse().find(op => op.type === 'digital_sign') || null;
    }

    function renderDigital(page) {
        if (!page?.layer) return;
        page.layer.querySelectorAll('.pe-dsig').forEach(el => el.remove());
        const op = digitalOp();
        if (op?.page === page.i) page.layer.insertAdjacentHTML('beforeend', `<div class="pe-dsig" style="${pct(page, op.rect)}">${escapeHtml(t('pe_digital_sign'))}</div>`);
    }

    function save() {
        if (!host.s) return;
        host.finishText(true);
        if (undecidedCovers().length) return host.s.sheet === 'cover' || toggleSheet('cover');
        if (digitalOp() && host.s.order.includes(digitalOp().page)) return toggleSheet('certificate');
        commit();
    }

    function meets([ax0, ay0, ax1, ay1], [bx0, by0, bx1, by1]) {
        return ax0 < bx1 && bx0 < ax1 && ay0 < by1 && by0 < ay1;
    }

    function undecidedCovers() {
        return host.s.ops.filter(op => {
            if (op.type !== 'whiteout' || op.erase !== undefined || !host.s.order.includes(op.page)) return false;
            const data = host.s.pages[op.page]?.data;
            return !data || [...data.blocks.flatMap(block => block.lines), ...data.images].some(item => meets(op.rect, item.bbox));
        });
    }

    function coverSheet() {
        return `${host.sheetHead('pe_cover_title')}
            <p>${escapeHtml(t('pe_cover_text', { count: undecidedCovers().length }))}</p>
            <div class="pe-sheet-row">
                <button type="button" class="btn btn-primary btn-small" data-cover="erase">${escapeHtml(t('pe_cover_erase'))}</button>
                <button type="button" class="btn btn-ghost btn-small" data-cover="keep">${escapeHtml(t('pe_cover_keep'))}</button>
            </div>`;
    }

    function decideCovers(erase) {
        undecidedCovers().forEach(op => { op.erase = erase; });
        closeSheet();
        save();
    }

    function commit(extra) {
        const ops = host.s.ops.slice();
        const onSave = host.s.onSave;
        committedDigest = host.s.digest;
        if (!ops.length) return close(true);
        close(true);
        onSave?.(ops, extra);
    }

    function certificateSheet() {
        const op = digitalOp();
        return `${host.sheetHead('pe_cert_title')}
            <label>${escapeHtml(t('pe_cert_file'))}</label>
            <input type="file" data-cert="file" accept=".p12,.pfx,application/x-pkcs12">
            <input type="password" data-cert="password" autocomplete="off" placeholder="${escapeHtml(t('pe_cert_password'))}" aria-label="${escapeHtml(t('pe_cert_password'))}">
            <input type="text" data-cert="reason" value="${escapeHtml(op?.reason || '')}" placeholder="${escapeHtml(t('pe_cert_reason'))}" aria-label="${escapeHtml(t('pe_cert_reason'))}">
            <input type="text" data-cert="location" value="${escapeHtml(op?.location || '')}" placeholder="${escapeHtml(t('pe_cert_location'))}" aria-label="${escapeHtml(t('pe_cert_location'))}">
            <p class="pe-muted">${escapeHtml(t('pe_cert_note'))}</p>
            <div class="pe-sheet-row"><button type="button" class="btn btn-primary btn-small" data-cert="sign">${icon('shield')} ${escapeHtml(t('pe_cert_sign'))}</button></div>`;
    }

    async function signAndSave(button) {
        const file = host.els.sheet.querySelector('[data-cert="file"]').files[0];
        if (!file) return Toast.info(t('pe_cert_missing'));
        const form = new FormData();
        form.append('file', file);
        form.append('password', host.els.sheet.querySelector('[data-cert="password"]').value);
        button.disabled = true;
        const session = host.s;
        const body = await fetch('/api/pdf/edit/certificate', { method: 'POST', body: form }).then(r => r.json()).catch(() => ({}));
        if (host.s !== session) return;
        button.disabled = false;
        if (!body.success) return Toast.error(errorText(body, 'err_cert_invalid'));
        const op = digitalOp();
        if (!op) return closeSheet();
        op.reason = host.els.sheet.querySelector('[data-cert="reason"]').value.trim();
        op.location = host.els.sheet.querySelector('[data-cert="location"]').value.trim();
        closeSheet();
        commit({ cert_id: body.data.cert_id });
    }

    function committed() {
        if (committedDigest) PdfDrafts.remove(committedDigest);
        committedDigest = null;
    }

    return {
        certificateSheet, committed, coverSheet, decideCovers, keepAlive, offerDraft, renderDigital, save,
        signAndSave, storeDraft
    };
};
