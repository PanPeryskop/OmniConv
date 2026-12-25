(() => {
    const $ = id => document.getElementById(id);
    const LAST_KEY = 'omniconv_compare_job';
    const SHORT = 160;
    const FEW = 200;
    const ROOM = 360;
    const VIEWS = ['compareStart', 'compareProgress', 'compareResult'];
    const REMOVE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
    const formats = $('compareArea').dataset.formats.split(',');
    const panes = { left: $('compareLeft'), right: $('compareRight') };
    const state = { files: [], jobId: null, result: null, current: -1, driver: 'right', marks: { left: [], right: [] }, busy: false };

    const other = side => (side === 'left' ? 'right' : 'left');

    function show(id) {
        VIEWS.forEach(view => $(view).classList.toggle('hidden', view !== id));
        document.body.classList.toggle('has-work', id !== 'compareStart');
    }

    function remember(id) {
        try { id ? sessionStorage.setItem(LAST_KEY, id) : sessionStorage.removeItem(LAST_KEY); } catch (e) {}
    }

    function renderFiles() {
        $('compareFiles').classList.toggle('hidden', !state.files.length);
        $('compareFiles').innerHTML = state.files.map((file, index) => `<li class="steps-file"><span class="steps-file-name">${escapeHtml(file.name)}</span><span class="steps-file-about">${file.id ? formatBytes(file.size) : `${Math.round(file.progress)}%`}</span><button type="button" class="icon-btn" data-remove="${index}" aria-label="${escapeHtml(t('remove_file'))}">${REMOVE}</button></li>`).join('');
        i18n.set($('compareHeading'), state.files.length === 1 ? 'compare_drop_second' : 'compare_drop');
    }

    async function add(list) {
        if (state.busy) return Toast.info(t('intake_busy'));
        const wanted = [...list].filter(file => {
            const fits = formats.includes(file.name.split('.').pop().toLowerCase());
            if (!fits) Toast.error(t('compare_wrong_file', { name: file.name }));
            return fits;
        });
        if (!wanted.length) return;
        if (state.result) reset();
        const room = 2 - state.files.length;
        if (wanted.length > room) Toast.info(t('compare_two'));
        const entries = wanted.slice(0, room).map(file => ({ name: file.name, size: file.size, changed: file.lastModified, progress: 0, id: null, source: file, upload: new AbortController() }));
        if (entries.length === 2) entries.sort((a, b) => a.changed - b.changed);
        state.files.push(...entries);
        renderFiles();
        const lost = [];
        for (const entry of entries) {
            if (entry.upload.signal.aborted) continue;
            try {
                const data = await OmniApi.upload(entry.source, { signal: entry.upload.signal, onProgress: value => { entry.progress = value; renderFiles(); } });
                entry.id = data.file_id;
            } catch (error) {
                if (OmniApi.lost(error)) lost.push(entry.source);
                else if (!(error instanceof JobCancelled)) Toast.error(`${entry.name}: ${error.message}`);
                state.files = state.files.filter(file => file !== entry);
            }
            renderFiles();
        }
        if (lost.length) Toast.retry(t('err_upload_failed'), () => add(lost));
        if (state.files.length === 2 && state.files.every(file => file.id)) run();
    }

    async function run() {
        if (state.busy) return;
        state.busy = true;
        progress({ progress: 0 });
        show('compareProgress');
        try {
            const result = await OmniApi.task('/api/compare', { left: state.files[0].id, right: state.files[1].id }, {
                onStart: id => { state.jobId = id; remember(id); },
                onProgress: progress
            });
            open(result);
        } catch (error) {
            show('compareStart');
            if (error instanceof JobCancelled) Toast.info(t('err_cancelled'));
            else Toast.error(error.message);
            state.files = [];
            renderFiles();
        } finally {
            state.busy = false;
            state.jobId = null;
        }
    }

    function progress(data) {
        $('comparePercent').textContent = `${Math.round(data.progress)}%`;
        $('compareBar').style.width = `${data.progress}%`;
    }

    function short(text) {
        return text.length > SHORT ? `${text.slice(0, SHORT).trimEnd()}…` : text;
    }

    function itemHtml(item, index) {
        const page = (item.right[0] || item.left[0] || item.right_at).page + 1;
        let body;
        if (item.kind === 'changed') body = `<del>${escapeHtml(short(item.before))}</del> <ins>${escapeHtml(short(item.after))}</ins>`;
        else if (item.kind === 'removed') body = `<del>${escapeHtml(short(item.before))}</del>`;
        else if (item.kind === 'added') body = `<ins>${escapeHtml(short(item.after))}</ins>`;
        else body = item.after ? `<span>${escapeHtml(short(item.after))}</span>` : '';
        const context = item.context && item.kind !== 'moved' ? `<small>…${escapeHtml(item.context)}</small> ` : '';
        return `<li><button type="button" data-change="${index}"><span class="compare-kind is-${item.kind}">${escapeHtml(t(`compare_kind_${item.kind}`))}</span><span class="compare-text">${context}${body}</span><span class="compare-page-number">${escapeHtml(t('compare_page', { page }))}</span></button></li>`;
    }

    function summary() {
        const { total, counts, same } = state.result;
        if (!total) return t('compare_same');
        if (same < 0.2) return t('compare_different');
        const kinds = Object.entries(counts).map(([kind, count]) => t(`compare_count_${kind}`, { count }));
        return `${t('compare_total', { count: total })} ${kinds.join(', ')}.`;
    }

    function drawPages(side) {
        const { pages, file_id: file } = state.result[side];
        const width = Math.min(1200, Math.max(500, Math.round((panes[side].clientWidth || 600) * Math.min(2, window.devicePixelRatio || 1))));
        const sheets = pages.map((page, index) => {
            const sheet = document.createElement('div');
            const picture = document.createElement('img');
            sheet.className = 'compare-page';
            sheet.style.aspectRatio = `1 / ${page.ratio}`;
            Object.assign(picture, { loading: 'lazy', decoding: 'async', draggable: false, src: `/api/pdf/page/${encodeURIComponent(file)}/${index}?w=${width}`, alt: t('compare_page', { page: index + 1 }) });
            sheet.append(picture);
            return sheet;
        });
        state.result.changes.forEach((item, index) => item[side].forEach(({ page, box }) => {
            const mark = document.createElement('i');
            mark.className = `is-${item.kind}`;
            mark.dataset.change = index;
            Object.assign(mark.style, { left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` });
            sheets[page]?.append(mark);
        }));
        panes[side].replaceChildren(...sheets);
    }

    function render() {
        const { changes, left, right } = state.result;
        $('compareSummary').textContent = summary();
        $('compareList').innerHTML = changes.slice(0, FEW).map(itemHtml).join('') + (changes.length > FEW ? `<li class="compare-more">${escapeHtml(t('compare_more', { count: changes.length - FEW }))}</li>` : '');
        $('compareList').classList.toggle('hidden', !changes.length);
        $('compareTools').classList.toggle('is-same', !changes.length);
        $('compareLeftName').textContent = `${t('compare_old')}: ${left.name}`;
        $('compareRightName').textContent = `${t('compare_newer')}: ${right.name}`;
        place();
    }

    function place() {
        const { changes } = state.result;
        $('comparePlace').textContent = changes.length ? `${state.current + 1} / ${changes.length}` : '';
        document.querySelectorAll('#compareResult [data-change]').forEach(element => element.classList.toggle('is-current', Number(element.dataset.change) === state.current));
    }

    function open(result) {
        state.result = result;
        state.current = -1;
        show('compareResult');
        render();
        ['left', 'right'].forEach(side => {
            drawPages(side);
            panes[side].scrollTop = 0;
        });
        measure();
    }

    function offset(side, { page, y }) {
        const element = panes[side].children[page];
        return element ? element.offsetTop + y * element.offsetHeight : 0;
    }

    function measure() {
        if (!state.result) return;
        const points = [{ left: 0, right: 0 }];
        [...state.result.anchors.map(item => ({ left: offset('left', item.left), right: offset('right', item.right) })), { left: panes.left.scrollHeight, right: panes.right.scrollHeight }].forEach(point => {
            const last = points[points.length - 1];
            if (point.left > last.left && point.right >= last.right) points.push(point);
        });
        state.points = points;
    }

    function follow(side) {
        if (side !== state.driver || !state.points) return;
        const target = other(side);
        const middle = panes[side].scrollTop + panes[side].clientHeight / 3;
        const next = state.points.findIndex(point => point[side] >= middle);
        const to = state.points[next < 1 ? 1 : next] || state.points[state.points.length - 1];
        const from = state.points[Math.max(0, (next < 1 ? 1 : next) - 1)];
        const share = to[side] > from[side] ? Math.min(1, (middle - from[side]) / (to[side] - from[side])) : 0;
        panes[target].scrollTop = from[target] + share * (to[target] - from[target]) - panes[target].clientHeight / 3;
    }

    function choose(index) {
        const item = state.result.changes[index];
        if (!item) return;
        state.current = index;
        state.driver = null;
        side(item.right.length ? 'right' : 'left');
        ['left', 'right'].forEach(name => {
            const spot = item[name][0] ? { page: item[name][0].page, y: item[name][0].box[1] } : item[`${name}_at`];
            panes[name].scrollTo({ top: offset(name, spot) - panes[name].clientHeight / 3 });
        });
        place();
        $('compareList').querySelector('.is-current')?.scrollIntoView({ block: 'nearest' });
        const { top } = $('compareView').getBoundingClientRect();
        if (top > window.innerHeight - ROOM || top < 0) $('compareTools').scrollIntoView({ block: 'start' });
    }

    function side(name) {
        $('compareView').dataset.shown = name;
        document.querySelectorAll('[data-side]').forEach(button => button.setAttribute('aria-pressed', button.dataset.side === name));
        measure();
    }

    function reset() {
        state.files.forEach(file => file.upload?.abort());
        Object.assign(state, { files: [], result: null, current: -1, points: null });
        remember(null);
        renderFiles();
        show('compareStart');
    }

    OmniIntake.init({ zone: $('compareDrop'), input: $('compareInput'), onFiles: add });
    OmniJobs.takeHandoffs().then(files => {
        if (!files.length) return restore();
        state.files = files.slice(0, 2).map(file => ({ id: file.file_id, name: file.filename, size: file.size }));
        renderFiles();
        if (state.files.length === 2) run();
    }).catch(error => Toast.error(error.message));
    OmniApi.keep(() => [...state.files.map(file => file.id), state.result?.left.file_id, state.result?.right.file_id]);
    $('compareFiles').addEventListener('click', event => {
        const button = event.target.closest('[data-remove]');
        if (!button) return;
        const [removed] = state.files.splice(Number(button.dataset.remove), 1);
        removed.upload?.abort();
        renderFiles();
    });
    $('compareCancel').addEventListener('click', () => { if (state.jobId) OmniApi.cancel(state.jobId); });
    $('compareNew').addEventListener('click', reset);
    $('compareSwap').addEventListener('click', () => {
        const { left, right } = state.result;
        state.files = [right, left].map(file => ({ id: file.file_id, name: file.name, size: 0 }));
        run();
    });
    $('compareResult').addEventListener('click', event => {
        const change = event.target.closest('[data-change]');
        const pick = event.target.closest('[data-side]');
        if (change) choose(Number(change.dataset.change));
        else if (pick) side(pick.dataset.side);
    });
    $('comparePrevious').addEventListener('click', () => choose(state.current > 0 ? state.current - 1 : state.result.changes.length - 1));
    $('compareNext').addEventListener('click', () => choose((state.current + 1) % state.result.changes.length));
    Object.entries(panes).forEach(([name, pane]) => {
        ['pointerdown', 'pointerenter', 'wheel', 'touchstart', 'keydown'].forEach(type => pane.addEventListener(type, () => { state.driver = name; }, { passive: true }));
        pane.addEventListener('scroll', () => follow(name), { passive: true });
    });
    new ResizeObserver(measure).observe($('compareView'));
    document.addEventListener('languagechange', () => { if (state.result) render(); });

    async function restore() {
        let last = null;
        try { last = sessionStorage.getItem(LAST_KEY); } catch (e) {}
        if (!last) return;
        try {
            const result = await OmniApi.follow(last);
            if (!state.files.length && !state.busy) open(result);
        } catch (error) {
            remember(null);
        }
    }

    renderFiles();
})();
