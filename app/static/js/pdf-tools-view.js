const PdfToolView = host => {
    const {
        $, els, fetchInfo, file, formatSize, markExpired, mergeEntry, pageUrl, saveSession, showTools, state
    } = host;

    const ICONS = {
        edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
        compress: '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
        organize: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="9" rx="1"/><path d="M6.5 16v5M17.5 16v5M4 18.5l2.5 2.5L9 18.5M15 18.5l2.5 2.5 2.5-2.5"/>',
        split: '<path d="M6 3v18M18 3v18"/><path d="M10 12h4M12 9l-2 3 2 3M12 9l2 3-2 3"/>',
        merge: '<path d="M8 3v5a4 4 0 004 4 4 4 0 014 4v5"/><path d="M16 3v5a4 4 0 01-4 4"/><path d="M13 18l3 3 3-3"/>',
        convert: '<path d="M4 7h13l-3-3M20 17H7l3 3"/>',
        ocr: '<path d="M4 7V5a1 1 0 011-1h2M17 4h2a1 1 0 011 1v2M20 17v2a1 1 0 01-1 1h-2M7 20H5a1 1 0 01-1-1v-2"/><path d="M8 9h8M8 12h8M8 15h5"/>',
        protect: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 018 0v4"/>',
        hide: '<path d="M3 5h18M3 19h18"/><rect x="3" y="9" width="11" height="6" rx="1" fill="currentColor"/><path d="M17 12h4"/>',
        unlock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 017.5-2"/>',
        watermark: '<path d="M12 3s6 6.5 6 11a6 6 0 01-12 0c0-4.5 6-11 6-11z"/>',
        page_numbers: '<path d="M4 6h16M4 12h10M4 18h6"/><path d="M17 15h2v6M17 21h4"/>',
        metadata: '<path d="M20.6 13.4l-7.2 7.2a2 2 0 01-2.8 0L3 13V3h10l7.6 7.6a2 2 0 010 2.8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
        repair: '<path d="M14.7 6.3a4 4 0 00-5.4 5.1L3 17.7V21h3.3l6.3-6.3a4 4 0 005.1-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
        check: '<path d="M22 3 11 14"/><path d="M22 3l-7 18-4-7-7-4z"/>',
        flashcards: '<rect x="3" y="7" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 012 2v12"/>',
        extract_images: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>'
    };
    const GROUPS = [
        { key: 'pdf_group_edit', tools: ['watermark', 'page_numbers', 'hide', 'protect', 'unlock', 'metadata'] },
        { key: 'pdf_group_save', tools: ['ocr', 'extract_images', 'flashcards', 'repair', 'check'] }
    ];
    const COMMON_TOOLS = ['edit', 'organize', 'split', 'merge', 'compress', 'convert'];
    const STRIP_PAGES = 200;
    const NOTE_ICONS = {
        warn: '<path d="M12 3l9.5 16.5H2.5z"/><path d="M12 10v4M12 17h.01"/>',
        info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'
    };
    const CARD_FORMATS = /\.(pdf|docx|txt)$/i;

    function renderFile() {
        const info = file();
        if (!info) return;
        els.name.textContent = info.filename;
        i18n.set(els.meta, 'pdf_file_meta', { count: info.pages, size: formatSize(info.size) });
        els.downloadCurrent.href = `/api/files/${encodeURIComponent(info.file_id)}/download`;
        els.downloadCurrent.classList.toggle('hidden', state.current === 0);
        if (info.encrypted) {
            els.thumb.hidden = true;
            els.icon.hidden = false;
        } else {
            els.thumb.src = pageUrl(info.file_id, 0, 120);
            els.thumb.hidden = false;
            els.icon.hidden = true;
        }
        renderVersions();
        renderCardsShortcut();
        renderNotes();
        renderStrip();
        renderToolGroups();
        document.querySelectorAll('.page-picker').forEach(p => { p.classList.add('hidden'); p.innerHTML = ''; });
    }

    function renderCardsShortcut() {
        const result = state.lastResult;
        els.askCurrent.classList.toggle('hidden', !file());
        if (file()) {
            els.askCurrent.href = `/chat?file=${encodeURIComponent(file().file_id)}`;
            els.askCurrent.title = t('chat_ask_about', { name: file().filename });
        }
        els.cardsCurrent.classList.toggle('hidden', !result);
        if (!result) return;
        els.cardsCurrent.href = `/anki?job=${encodeURIComponent(result.job_id)}`;
        els.cardsCurrent.title = t('pdf_make_cards_from', { name: result.filename });
    }

    function offerCards(jobId, filename, locked) {
        const usable = !locked && CARD_FORMATS.test(filename);
        els.resultCards.classList.toggle('hidden', !usable);
        els.resultAsk.classList.toggle('hidden', !usable);
        if (!usable) return;
        state.lastResult = { job_id: jobId, filename };
        els.resultCards.href = `/anki?job=${encodeURIComponent(jobId)}`;
        els.resultAsk.href = `/chat?job=${encodeURIComponent(jobId)}`;
        renderCardsShortcut();
        saveSession();
    }

    function versionLabel(v) {
        return v.label === 'original' ? t('pdf_version_original') : t(`pdf_tool_${v.label}`);
    }

    function renderVersions() {
        const many = state.versions.length > 1;
        els.versionBar.classList.toggle('hidden', !many);
        if (!many) return;
        els.versionChips.innerHTML = state.versions.map((v, i) => `
            ${i ? '<span class="version-sep" aria-hidden="true">›</span>' : ''}
            <button type="button" class="version-chip ${i === state.current ? 'active' : ''} ${i > state.current ? 'ahead' : ''}" data-version="${i}" aria-current="${i === state.current}" title="${escapeHtml(v.filename)}">${escapeHtml(versionLabel(v))}</button>
        `).join('');
        els.versionUndo.disabled = state.current === 0;
    }

    async function switchVersion(index) {
        if (index === state.current || index < 0 || index >= state.versions.length) return;
        try {
            const info = await fetchInfo(state.versions[index].file_id);
            state.versions[index] = { ...info, label: state.versions[index].label };
            state.current = index;
            state.merge = [mergeEntry(info), ...state.merge.slice(1)];
            renderFile();
            showTools();
            saveSession();
        } catch (err) {
            if (err.status === 404) markExpired();
            Toast.error(err.message);
        }
    }

    els.versionChips.addEventListener('click', e => {
        const chip = e.target.closest('[data-version]');
        if (chip) switchVersion(Number(chip.dataset.version));
    });
    els.versionUndo.addEventListener('click', () => switchVersion(state.current - 1));

    function note(kind, key, action, vars) {
        return `
            <div class="pdf-note ${kind}">
                <svg viewBox="0 0 24 24">${NOTE_ICONS[kind]}</svg>
                ${i18n.html(key, vars)}
                ${action ? `<button type="button" class="btn btn-ghost btn-small" data-open-tool="${action.tool}" data-i18n="${action.key}">${escapeHtml(t(action.key))}</button>` : ''}
            </div>
        `;
    }

    function renderNotes() {
        const info = file();
        const notes = [];
        if (info.encrypted) notes.push(note('warn', 'pdf_locked_note'));
        else {
            if (info.lost_pages) notes.push(note('warn', 'note_pdf_damaged', { tool: 'repair', key: 'repair_try' }, { count: info.lost_pages }));
            if (info.signed) notes.push(note('warn', 'pdf_note_signed'));
            if (info.restricted) notes.push(note('info', 'pdf_note_restricted', { tool: 'unlock', key: 'pdf_tool_unlock' }));
            if (info.has_forms) notes.push(note('info', 'pdf_note_forms'));
            if (info.text_ratio !== undefined && info.text_ratio < 0.5) notes.push(note('info', 'pdf_note_scanned', { tool: 'ocr', key: 'pdf_open_ocr' }));
        }
        els.notes.innerHTML = notes.join('');
    }

    function renderStrip() {
        const info = file();
        if (info.encrypted || !info.pages) {
            els.strip.classList.add('hidden');
            return;
        }
        els.strip.replaceChildren();
        extendStrip(info, 0);
        els.strip.classList.remove('hidden');
    }

    function extendStrip(info, from) {
        els.strip.querySelector('[data-more]')?.remove();
        const until = Math.min(info.pages, from + STRIP_PAGES);
        const thumbs = Array.from({ length: until - from }, (_, offset) => from + offset).map(i => `
            <button type="button" class="preview-thumb" data-page="${i}" aria-label="${escapeHtml(t('pdf_page_n', { n: i + 1 }))}">
                <img loading="lazy" src="${pageUrl(info.file_id, i, 140)}" alt="">
                <span>${i + 1}</span>
            </button>
        `).join('');
        const more = until < info.pages ? `<button type="button" class="btn btn-ghost btn-small preview-more" data-more="${until}">${i18n.html('pdf_more_pages', { count: info.pages - until })}</button>` : '';
        els.strip.insertAdjacentHTML('beforeend', thumbs + more);
    }

    els.strip.addEventListener('click', e => {
        const more = e.target.closest('[data-more]');
        if (more) {
            const from = Number(more.dataset.more);
            extendStrip(file(), from);
            els.strip.querySelector(`[data-page="${from}"]`)?.focus({ preventScroll: true });
            return;
        }
        const thumb = e.target.closest('[data-page]');
        if (thumb) openViewer(Number(thumb.dataset.page));
    });

    function openViewer(index) {
        const info = file();
        if (!info || info.encrypted) return;
        state.viewerIndex = Math.max(0, Math.min(info.pages - 1, index));
        els.viewerImg.src = pageUrl(info.file_id, state.viewerIndex, Math.min(1200, Math.round(window.innerWidth * 1.2)));
        els.viewerCounter.textContent = `${state.viewerIndex + 1} / ${info.pages}`;
        els.viewer.classList.remove('hidden');
        $('viewerClose').focus();
    }

    function closeViewer() {
        els.viewer.classList.add('hidden');
        els.viewerImg.removeAttribute('src');
    }

    $('viewerClose').addEventListener('click', closeViewer);
    $('viewerPrev').addEventListener('click', () => openViewer(state.viewerIndex - 1));
    $('viewerNext').addEventListener('click', () => openViewer(state.viewerIndex + 1));
    els.viewer.addEventListener('click', e => { if (e.target === els.viewer) closeViewer(); });
    document.addEventListener('keydown', e => {
        if (els.viewer.classList.contains('hidden')) return;
        if (e.key === 'Escape') closeViewer();
        if (e.key === 'ArrowLeft') openViewer(state.viewerIndex - 1);
        if (e.key === 'ArrowRight') openViewer(state.viewerIndex + 1);
    });

    function renderToolGroups() {
        const info = file();
        const locked = info.encrypted;
        const showUnlock = info.encrypted || info.restricted;
        const card = tool => `
            <button type="button" class="tool-card" data-tool="${tool}" ${locked && tool !== 'unlock' ? 'disabled' : ''}>
                <span class="tool-card-icon"><svg viewBox="0 0 24 24">${ICONS[tool]}</svg></span>
                <span class="tool-card-title" data-i18n="pdf_tool_${tool}">${escapeHtml(t(`pdf_tool_${tool}`))}</span>
                <span class="tool-card-desc" data-i18n="pdf_tool_${tool}_desc">${escapeHtml(t(`pdf_tool_${tool}_desc`))}</span>
            </button>`;
        const first = locked ? ['unlock', ...COMMON_TOOLS] : COMMON_TOOLS;
        const opened = els.groups.querySelector('.more-tools')?.open;
        els.groups.innerHTML = `
            <div class="tool-grid">${first.map(card).join('')}</div>
            <details class="more-tools" ${opened ? 'open' : ''}>
                <summary data-i18n="pdf_more_tools">${escapeHtml(t('pdf_more_tools'))}</summary>
                ${GROUPS.map(group => `
                    <div class="tool-group">
                        <h3 class="tool-group-title" data-i18n="${group.key}">${escapeHtml(t(group.key))}</h3>
                        <div class="tool-grid">${group.tools.filter(tool => tool !== 'unlock' || (showUnlock && !locked)).map(card).join('')}</div>
                    </div>
                `).join('')}
            </details>
        `;
    }

    return {
        offerCards, openViewer, renderCardsShortcut, renderFile, renderNotes, renderToolGroups, renderVersions
    };
};
