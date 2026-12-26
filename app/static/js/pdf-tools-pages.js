const PdfPageTools = host => {
    const {
        $, clearFieldErrors, els, file, groupValue, intake, mergeEntry,
        openFlashcards, openViewer, pageUrl, postJson, saveSession, showFieldError, state
    } = host;

    function initOrganize() {
        state.sources = [file().file_id];
        state.sourceNames = {};
        state.pages =Array.from({ length: file().pages }, (_, index) => ({ key: ++state.pageKey, src: 0, index, rotate: 0, deleted: false }));
        state.organizeHistory = [];
        renderOrganize();
        if (!els.organizeGrid._sortable) {
            els.organizeGrid._sortable = Sortable.create(els.organizeGrid, {
                animation: 160,
                delay: 180,
                delayOnTouchOnly: true,
                touchStartThreshold: 5,
                filter: '.icon-btn',
                preventOnFilter: false,
                onStart: () => pushOrganizeHistory(),
                onEnd: () => {
                    const order = Array.from(els.organizeGrid.children).map(el => Number(el.dataset.key));
                    state.pages.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
                    renderOrganize();
                }
            });
        }
    }

    function pushOrganizeHistory() {
        state.organizeHistory.push(JSON.stringify(state.pages));
        if (state.organizeHistory.length > 60) state.organizeHistory.shift();
        els.organizeUndo.disabled = false;
    }

    function undoOrganize() {
        const snapshot = state.organizeHistory.pop();
        if (!snapshot) return;
        state.pages = JSON.parse(snapshot);
        els.organizeUndo.disabled = !state.organizeHistory.length;
        renderOrganize();
    }

    function pageLabel(page) {
        if (page.blank) return t('pdf_blank_page');
        return page.src === 0 ? `${page.index + 1}` : `${page.index + 1} · ${state.sourceNames[page.src] || ''}`;
    }

    function renderOrganize(focusKey) {
        els.organizeGrid.innerHTML = state.pages.map((page, position) => {
            const label = pageLabel(page);
            const aria = t('pdf_page_position', { n: position + 1, label });
            const img = page.blank
                ? `<div class="blank-page" style="transform: rotate(${page.rotate}deg)"></div>`
                : `<img loading="lazy" src="${pageUrl(state.sources[page.src], page.index, 180)}" alt="" style="transform: rotate(${page.rotate}deg)">`;
            return `
                <div class="page-thumb ${page.deleted ? 'deleted' : ''}" data-key="${page.key}" tabindex="0" role="listitem" aria-label="${escapeHtml(aria)}">
                    <div class="page-thumb-img">${img}</div>
                    <div class="page-thumb-bar">
                        <span class="page-thumb-num" title="${escapeHtml(label)}">${escapeHtml(label)}</span>
                        <span class="page-thumb-actions">
                            <button type="button" class="icon-btn" data-action="left" tabindex="-1" title="${escapeHtml(t('pdf_rotate_left'))}" aria-label="${escapeHtml(t('pdf_rotate_left'))}"><svg viewBox="0 0 24 24"><path d="M3 10a9 9 0 1 1 3 6.7"/><path d="M3 4v6h6"/></svg></button>
                            <button type="button" class="icon-btn" data-action="right" tabindex="-1" title="${escapeHtml(t('pdf_rotate_right'))}" aria-label="${escapeHtml(t('pdf_rotate_right'))}"><svg viewBox="0 0 24 24"><path d="M21 10a9 9 0 1 0-3 6.7"/><path d="M21 4v6h-6"/></svg></button>
                            <button type="button" class="icon-btn" data-action="duplicate" tabindex="-1" title="${escapeHtml(t('pdf_duplicate_page'))}" aria-label="${escapeHtml(t('pdf_duplicate_page'))}"><svg viewBox="0 0 24 24"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 00-2-2H6a2 2 0 00-2 2v8a2 2 0 002 2h2"/></svg></button>
                            <button type="button" class="icon-btn danger" data-action="delete" tabindex="-1" title="${escapeHtml(t(page.deleted ? 'pdf_restore_page' : 'pdf_delete_page'))}" aria-label="${escapeHtml(t(page.deleted ? 'pdf_restore_page' : 'pdf_delete_page'))}">${page.deleted
                                ? '<svg viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>'
                                : '<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg>'}</button>
                        </span>
                    </div>
                </div>
            `;
        }).join('');
        const kept = state.pages.filter(p => !p.deleted).length;
        i18n.set(els.organizeSummary, 'pdf_organize_summary', { count: kept });
        if (focusKey !== undefined) els.organizeGrid.querySelector(`[data-key="${focusKey}"]`)?.focus();
    }

    function pageAction(key, action) {
        const position = state.pages.findIndex(p => p.key === key);
        if (position < 0) return;
        const page = state.pages[position];
        pushOrganizeHistory();
        if (action === 'left') page.rotate = (page.rotate + 270) % 360;
        if (action === 'right') page.rotate = (page.rotate + 90) % 360;
        if (action === 'delete') page.deleted = !page.deleted;
        if (action === 'duplicate') {
            const copy = { ...page, key: ++state.pageKey, deleted: false };
            state.pages.splice(position + 1, 0, copy);
            renderOrganize(copy.key);
            return;
        }
        if (action === 'earlier' || action === 'later') {
            const target = position + (action === 'earlier' ? -1 : 1);
            if (target < 0 || target >= state.pages.length) {
                state.organizeHistory.pop();
                return;
            }
            state.pages.splice(position, 1);
            state.pages.splice(target, 0, page);
        }
        renderOrganize(key);
    }

    els.organizeGrid.addEventListener('click', e => {
        const btn = e.target.closest('.icon-btn');
        if (!btn) return;
        pageAction(Number(btn.closest('.page-thumb').dataset.key), btn.dataset.action);
    });

    els.organizeGrid.addEventListener('keydown', e => {
        const thumb = e.target.closest('.page-thumb');
        if (!thumb) return;
        const key = Number(thumb.dataset.key);
        const horizontal = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
        if (horizontal && e.altKey) {
            e.preventDefault();
            pageAction(key, horizontal < 0 ? 'earlier' : 'later');
        } else if (horizontal && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
            e.preventDefault();
            (horizontal < 0 ? thumb.previousElementSibling : thumb.nextElementSibling)?.focus();
        } else if (e.key === 'r' || e.key === 'R') {
            e.preventDefault();
            pageAction(key, e.shiftKey ? 'left' : 'right');
        } else if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault();
            pageAction(key, 'delete');
        } else if (e.key === 'd' || e.key === 'D') {
            e.preventDefault();
            pageAction(key, 'duplicate');
        } else if (e.key === 'Enter' && !state.pages.find(p => p.key === key)?.blank) {
            const page = state.pages.find(p => p.key === key);
            if (page.src === 0) openViewer(page.index);
        }
    });

    document.addEventListener('keydown', e => {
        const typing = e.target instanceof Element && e.target.closest('input, textarea');
        if (state.tool === 'organize' && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !typing) {
            e.preventDefault();
            undoOrganize();
        }
    });

    $('rotateAllLeft').addEventListener('click', () => { pushOrganizeHistory(); state.pages.forEach(p => { p.rotate = (p.rotate + 270) % 360; }); renderOrganize(); });
    $('rotateAllRight').addEventListener('click', () => { pushOrganizeHistory(); state.pages.forEach(p => { p.rotate = (p.rotate + 90) % 360; }); renderOrganize(); });
    $('organizeBlank').addEventListener('click', () => {
        pushOrganizeHistory();
        const page = { key: ++state.pageKey, blank: true, rotate: 0, deleted: false };
        state.pages.push(page);
        renderOrganize(page.key);
    });
    els.organizeUndo.addEventListener('click', undoOrganize);
    $('organizeReset').addEventListener('click', initOrganize);
    $('organizeInsert').addEventListener('click', () => $('organizeInsertInput').click());
    $('organizeInsertInput').addEventListener('change', e => {
        insertPages(e.target.files);
        e.target.value = '';
    });

    async function insertPages(list) {
        const files = intake.sort(list);
        if (!files.length) return;
        $('organizeInsert').disabled = true;
        try {
            while (files.length) {
                const [info] = await intake.open([files[0]]);
                files.shift();
                if (!info) continue;
                if (info.encrypted) {
                    Toast.error(t('pdf_err_merge_locked', { name: info.filename }));
                    continue;
                }
                pushOrganizeHistory();
                state.sources.push(info.file_id);
                const src = state.sources.length - 1;
                state.sourceNames[src] = info.filename.replace(/\.pdf$/i, '');
                for (let i = 0; i < info.pages; i++) state.pages.push({ key: ++state.pageKey, src, index: i, rotate: 0, deleted: false });
                Toast.success(t('pdf_inserted_pages', { count: info.pages, name: info.filename }));
            }
        } catch (err) {
            intake.failed(err, () => insertPages(files));
        } finally {
            renderOrganize();
            $('organizeInsert').disabled = false;
        }
    }

    function initSplit() {
        const bookmarks = file().bookmarks || 0;
        i18n.set($('splitChaptersDesc'), bookmarks ? 'pdf_split_chapters_bookmarks' : 'pdf_split_chapters_desc', { count: bookmarks });
        updateSplit();
    }

    document.querySelector('[data-group="splitMode"]').addEventListener('choice', updateSplit);
    function updateSplit() {
        const mode = groupValue('splitMode');
        $('splitNField').classList.toggle('hidden', mode !== 'every_n');
        $('splitRangesField').classList.toggle('hidden', mode !== 'ranges' && mode !== 'extract');
        $('splitChaptersField').classList.toggle('hidden', mode !== 'chapters');
        i18n.set($('splitRangesHint'), mode === 'extract' ? 'pdf_ranges_hint_extract' : 'pdf_ranges_hint', { count: file()?.pages || 0 });
        if (mode === 'chapters' && state.chapters?.fileId !== file()?.file_id) loadChapters();
    }

    const JOIN_ICON = '<svg viewBox="0 0 24 24"><path d="M7 11l5-5 5 5M12 6v12"/></svg>';

    async function loadChapters({ level = 1, source = 'auto' } = {}) {
        const current = file();
        if (!current) return;
        const run = state.chapters = { fileId: current.file_id, pages: current.pages, loading: true, items: [], source: null, level, levels: 0, bookmarks: false, scanned: false, error: false };
        renderChapters();
        const { body } = await postJson('/api/pdf/chapters', { file_id: current.file_id, level, source }).catch(() => ({ body: null }));
        if (state.chapters !== run) return;
        run.loading = false;
        if (!body?.success) {
            run.error = true;
            run.items = [{ start: 0, title: '' }];
        } else {
            const data = body.data;
            Object.assign(run, { source: data.source, level: data.level, levels: data.levels, bookmarks: data.bookmarks, scanned: data.scanned, pages: data.pages });
            run.items = data.chapters.map(part => ({ start: part.start, title: part.title }));
        }
        renderChapters();
    }

    function chapterParts() {
        const run = state.chapters;
        return run.items.map((item, i) => ({ ...item, end: (run.items[i + 1]?.start ?? run.pages) - 1 }));
    }

    function chapterStatus(run, count) {
        if (run.loading) return t('pdf_chapters_loading');
        if (run.error) return t('pdf_chapters_failed');
        if (run.source === 'bookmarks') return t('pdf_chapters_from_bookmarks', { count });
        if (run.source === 'headings') return t('pdf_chapters_from_headings', { count });
        return t(run.scanned ? 'pdf_chapters_scanned' : 'pdf_chapters_none');
    }

    function renderChapters() {
        const run = state.chapters;
        if (!run) return;
        const parts = run.loading ? [] : chapterParts();
        const list = $('chapterList');
        list.setAttribute('aria-busy', String(run.loading));
        $('chaptersStatus').textContent = chapterStatus(run, parts.length);
        const levels = $('chaptersLevel');
        levels.classList.toggle('hidden', run.loading || run.source !== 'bookmarks' || run.levels < 2);
        levels.querySelectorAll('[data-level]').forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.level) === run.level)));
        const switcher = $('chaptersSource');
        switcher.classList.toggle('hidden', run.loading || !run.bookmarks);
        switcher.textContent = t(run.source === 'bookmarks' ? 'pdf_chapters_use_headings' : 'pdf_chapters_use_bookmarks');
        list.innerHTML = parts.map((part, i) => {
            const range = part.start === part.end ? t('pdf_chapters_page', { page: part.start + 1 }) : t('pdf_chapters_range', { from: part.start + 1, to: part.end + 1 });
            const join = i ? `<button type="button" class="icon-btn" data-join="${i}" title="${escapeHtml(t('pdf_chapters_join'))}" aria-label="${escapeHtml(t('pdf_chapters_join_part', { n: i + 1 }))}">${JOIN_ICON}</button>` : '';
            return `<div class="chapter-item" role="listitem">
                <button type="button" class="chapter-thumb" data-view="${part.start}" aria-label="${escapeHtml(t('pdf_chapters_preview', { page: part.start + 1 }))}"><img src="${escapeHtml(pageUrl(run.fileId, part.start, 96))}" alt="" loading="lazy"></button>
                <div class="chapter-main">
                    <input type="text" class="text-input" data-title="${i}" maxlength="120" value="${escapeHtml(part.title)}" placeholder="${escapeHtml(t('pdf_chapters_part', { n: i + 1 }))}" aria-label="${escapeHtml(t('pdf_chapters_name', { n: i + 1 }))}">
                    <span class="chapter-pages">${escapeHtml(range)} · ${escapeHtml(t('pdf_pages', { count: part.end - part.start + 1 }))}</span>
                </div>
                ${join}
            </div>`;
        }).join('');
        $('chapterAddPage').max = run.pages;
        $('chapterAdd').disabled = run.loading;
        $('chaptersSummary').textContent = run.loading ? '' : t('pdf_chapters_summary', { count: parts.length });
        $('chaptersCards').classList.toggle('hidden', parts.length < 2);
    }

    function addChapter() {
        const run = state.chapters;
        const input = $('chapterAddPage');
        if (!run || run.loading) return;
        const page = Number(input.value);
        if (!Number.isInteger(page) || page < 2 || page > run.pages) {
            return showFieldError(input, 'err_pdf_chapters_page', { count: run.pages });
        }
        clearFieldErrors($('splitChaptersField'));
        const start = page - 1;
        if (!run.items.some(item => item.start === start)) {
            run.items.push({ start, title: '' });
            run.items.sort((a, b) => a.start - b.start);
        }
        input.value = '';
        renderChapters();
        $('chapterList').querySelector(`[data-title="${run.items.findIndex(item => item.start === start)}"]`)?.focus();
    }

    $('chapterAdd').addEventListener('click', addChapter);
    $('chaptersCards').addEventListener('click', () => openFlashcards(chapterParts().map(({ start, title }) => ({ start, title }))));
    $('chapterAddPage').addEventListener('keydown', e => {
        if (e.key === 'Enter') {
            e.preventDefault();
            addChapter();
        }
    });
    $('chapterList').addEventListener('input', e => {
        const index = e.target.dataset.title;
        if (index !== undefined && state.chapters) state.chapters.items[Number(index)].title = e.target.value;
    });
    $('chapterList').addEventListener('click', e => {
        const view = e.target.closest('[data-view]');
        if (view) return openViewer(Number(view.dataset.view));
        const join = e.target.closest('[data-join]');
        if (!join || !state.chapters) return;
        const index = Number(join.dataset.join);
        state.chapters.items.splice(index, 1);
        renderChapters();
        $('chapterList').querySelector(`[data-title="${index - 1}"]`)?.focus();
    });
    $('chaptersLevel').addEventListener('click', e => {
        const button = e.target.closest('[data-level]');
        if (button && state.chapters && Number(button.dataset.level) !== state.chapters.level) loadChapters({ level: Number(button.dataset.level), source: 'bookmarks' });
    });
    $('chaptersSource').addEventListener('click', () => {
        if (state.chapters) loadChapters({ source: state.chapters.source === 'bookmarks' ? 'headings' : 'bookmarks' });
    });
    document.addEventListener('languagechange', () => state.chapters && renderChapters());

    function renderMerge(focusIndex) {
        els.mergeList.innerHTML = state.merge.map((item, i) => `
            <div class="merge-item" data-index="${i}" tabindex="0" role="listitem" aria-label="${escapeHtml(`${i + 1}. ${item.filename}`)}">
                <span class="merge-item-handle"><svg viewBox="0 0 24 24"><path d="M8 6h.01M8 12h.01M8 18h.01M16 6h.01M16 12h.01M16 18h.01"/></svg></span>
                <span class="merge-item-name">${escapeHtml(item.filename)}</span>
                <span class="merge-item-meta" data-i18n="pdf_pages" data-i18n-vars="${escapeHtml(JSON.stringify({ count: item.pages }))}">${escapeHtml(t('pdf_pages', { count: item.pages }))}</span>
                <button type="button" class="icon-btn danger" data-remove="${i}" tabindex="-1" title="${escapeHtml(t('remove_file'))}" aria-label="${escapeHtml(t('remove_file'))}"><svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg></button>
            </div>
        `).join('');
        if (!els.mergeList._sortable) {
            els.mergeList._sortable = Sortable.create(els.mergeList, {
                animation: 160,
                delay: 180,
                delayOnTouchOnly: true,
                touchStartThreshold: 5,
                filter: '.icon-btn',
                preventOnFilter: false,
                onEnd: () => {
                    const order = Array.from(els.mergeList.children).map(el => Number(el.dataset.index));
                    state.merge = order.map(i => state.merge[i]);
                    renderMerge();
                    saveSession();
                }
            });
        }
        if (focusIndex !== undefined) els.mergeList.querySelector(`[data-index="${focusIndex}"]`)?.focus();
    }

    function moveMerge(index, delta) {
        const target = index + delta;
        if (target < 0 || target >= state.merge.length) return;
        const [item] = state.merge.splice(index, 1);
        state.merge.splice(target, 0, item);
        renderMerge(target);
        saveSession();
    }

    els.mergeList.addEventListener('click', e => {
        const btn = e.target.closest('[data-remove]');
        if (!btn) return;
        state.merge.splice(Number(btn.dataset.remove), 1);
        renderMerge();
        saveSession();
    });

    els.mergeList.addEventListener('keydown', e => {
        const item = e.target.closest('.merge-item');
        if (!item) return;
        const index = Number(item.dataset.index);
        if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
            e.preventDefault();
            moveMerge(index, e.key === 'ArrowUp' ? -1 : 1);
        } else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
            e.preventDefault();
            (e.key === 'ArrowUp' ? item.previousElementSibling : item.nextElementSibling)?.focus();
        } else if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault();
            state.merge.splice(index, 1);
            renderMerge(Math.min(index, state.merge.length - 1));
            saveSession();
        }
    });

    async function addToMerge(fileList) {
        const files = intake.sort(fileList);
        if (!files.length) return;
        els.mergeAdd.disabled = true;
        const known = state.merge.length;
        try {
            while (files.length) {
                const [info] = await intake.open([files[0]]);
                files.shift();
                if (!info) continue;
                if (info.encrypted) {
                    Toast.error(t('pdf_err_merge_locked', { name: info.filename }));
                    continue;
                }
                state.merge.push(mergeEntry(info));
            }
        } catch (err) {
            intake.failed(err, () => addToMerge(files));
        } finally {
            const added = state.merge.length - known;
            if (added > 0) Toast.info(t('pdf_added_to_merge', { count: added }));
            renderMerge();
            saveSession();
            els.mergeAdd.disabled = false;
        }
    }

    els.mergeAdd.addEventListener('click', () => els.mergeInput.click());
    els.mergeInput.addEventListener('change', () => {
        addToMerge(els.mergeInput.files);
        els.mergeInput.value = '';
    });

    return { addToMerge, chapterParts, initOrganize, initSplit, renderMerge, renderOrganize };
};
