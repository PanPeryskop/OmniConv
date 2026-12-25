(() => {
    const $ = id => document.getElementById(id);
    const LAST_KEY = 'omniconv_compare_job';
    const SHORT = 160;
    const FEW = 200;
    const ROOM = 360;
    const PHONE = 760;
    const NARROW = 0.5;
    const GROUPS = ['important', 'misread', 'words', 'layout'];
    const VIEWS = ['compareStart', 'compareProgress', 'compareResult'];
    const REMOVE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>';
    const formats = $('compareArea').dataset.formats.split(',');
    const panes = { left: $('compareLeft'), right: $('compareRight') };
    const state = { files: [], jobId: null, result: null, current: -1, driver: 'right', order: [], describing: null, asked: 0, busy: false };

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
                const data = await OmniApi.upload(entry.source, { path: '/api/compare/upload', signal: entry.upload.signal, onProgress: value => { entry.progress = value; renderFiles(); } });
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
            const { job_id: id } = await OmniApi.post('/api/compare', { left: state.files[0].id, right: state.files[1].id, ui_language: i18n.currentLang });
            await wait(id);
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

    async function wait(id) {
        state.jobId = id;
        remember(id);
        const done = await OmniApi.waitForJob(id, value => progress({ progress: value }));
        remember(null);
        await load(done.reviews[0].id);
    }

    async function load(id) {
        open(await OmniApi.request(`/api/compare/${encodeURIComponent(id)}`));
        history.replaceState(null, '', `${location.pathname}?review=${encodeURIComponent(id)}`);
    }

    function progress(data) {
        $('comparePercent').textContent = `${Math.round(data.progress)}%`;
        $('compareBar').style.width = `${data.progress}%`;
    }

    function short(text) {
        return text.length > SHORT ? `${text.slice(0, SHORT).trimEnd()}…` : text;
    }

    function narrowed([x0, y0, x1, y1], places) {
        const left = Math.min(...places.map(({ box }) => box[0]));
        const right = Math.max(...places.map(({ box }) => box[2]));
        if (window.innerWidth > PHONE || right - left > NARROW) return [x0, y0, x1, y1];
        const start = Math.min(x1 - NARROW, Math.max(x0, places.length ? (left + right - NARROW) / 2 : x0));
        return [start, y0, start + NARROW, y1].map(value => Number(value.toFixed(4)));
    }

    function cropHtml(item, name) {
        const crop = item[`${name}_crop`];
        const label = t(name === 'left' ? 'compare_old' : 'compare_newer');
        if (!crop) return '';
        const [x0, y0, x1, y1] = narrowed(crop.box, item[name]);
        const { ratio } = state.result[name].pages[crop.page];
        const query = new URLSearchParams({ v: state.asked, w: 900, x0, y0, x1, y1 });
        const marks = item[name].filter(({ page, box }) => page === crop.page && box[1] < y1).map(({ box }) => `<i style="left:${(box[0] - x0) / (x1 - x0) * 100}%;top:${(box[1] - y0) / (y1 - y0) * 100}%;width:${(box[2] - box[0]) / (x1 - x0) * 100}%;height:${(box[3] - box[1]) / (y1 - y0) * 100}%"></i>`).join('');
        return `<span class="compare-crop is-${name}"><small>${escapeHtml(label)}, ${escapeHtml(t('compare_page', { page: crop.page + 1 }))}</small><span style="aspect-ratio:${(x1 - x0) / ((y1 - y0) * ratio)}"><img loading="lazy" decoding="async" src="/api/reviews/${encodeURIComponent(state.result.id)}/files/${name}/page/${crop.page + 1}?${escapeHtml(String(query))}" alt="${escapeHtml(label)}">${marks}</span></span>`;
    }

    function itemHtml(index) {
        const item = state.result.changes[index];
        const page = (item.right[0] || item.left[0] || item.right_at).page + 1;
        const full = ['important', 'misread'].includes(item.group);
        let body;
        if (item.count) body = `<span>${item.count}</span>`;
        else if (item.kind === 'removed') body = `<del>${escapeHtml(short(item.before))}</del>`;
        else if (item.kind === 'added') body = `<ins>${escapeHtml(short(item.after))}</ins>`;
        else if (item.kind === 'moved') body = `<span>${escapeHtml(short(item.after))}</span>`;
        else body = `<del>${escapeHtml(short(item.before))}</del> → <ins>${escapeHtml(short(item.after))}</ins>`;
        const context = item.kind === 'moved' ? '' : item.cell ? `<small>${escapeHtml(item.cell)}</small> ` : item.context ? `<small>…${escapeHtml(item.context)}</small> ` : '';
        const reasons = item.reasons.map(name => t(`compare_reason_${name}`)).join(', ');
        const extra = [
            item.about && `<span class="compare-about" title="${escapeHtml(t('compare_about'))}">${escapeHtml(item.about)}</span>`,
            item.doubt && `<span class="compare-doubt">${escapeHtml(t(`compare_doubt_${item.doubt}`))}</span>`,
            full && `<span class="compare-crops">${cropHtml(item, 'left')}${cropHtml(item, 'right')}</span>`
        ].filter(Boolean).join('');
        return `<li><button type="button" data-change="${index}"${full ? ' class="is-full"' : ''}><span class="compare-kind is-${item.kind}">${escapeHtml(t(`compare_kind_${item.kind}`))}</span><span class="compare-text">${context}${body}</span><span class="compare-page-number">${escapeHtml([item.times && `×${item.times}`, reasons, t('compare_page', { page })].filter(Boolean).join(' · '))}</span>${extra}</button></li>`;
    }

    const inGroup = name => state.order.filter(index => state.result.changes[index].group === name);

    function groupHtml(name, opened) {
        const items = inGroup(name);
        if (!items.length) return '';
        const more = state.result.groups[name] - Math.min(FEW, items.length);
        return `<details class="compare-group" data-group="${name}"${opened ? ' open' : ''}><summary>${escapeHtml(t(`compare_group_${name}`))} <b>${state.result.groups[name]}</b></summary><ol>${items.slice(0, FEW).map(itemHtml).join('')}${more ? `<li class="compare-more">${escapeHtml(t('compare_more', { count: more }))}</li>` : ''}</ol></details>`;
    }

    function summary() {
        const { total, groups, same } = state.result;
        if (!total) return t('compare_same');
        if (same < 0.2) return t('compare_different');
        return `${t('compare_total', { count: total })} ${GROUPS.filter(name => groups[name]).map(name => t(`compare_count_${name}`, { count: groups[name] })).join(', ')}.`;
    }

    function hint() {
        const { total, groups, notes } = state.result;
        const unread = notes.some(note => note.code === 'note_compare_empty');
        const none = !total || groups.important ? null : t(groups.misread || unread ? 'compare_none_unsure' : 'compare_none');
        return [none, OmniJobs.notes(notes)].filter(Boolean).join('\n');
    }

    function drawPages(side) {
        const { pages } = state.result[side];
        const width = Math.min(1200, Math.max(500, Math.round((panes[side].clientWidth || 600) * Math.min(2, window.devicePixelRatio || 1))));
        const sheets = pages.map((page, index) => {
            const sheet = document.createElement('div');
            const picture = document.createElement('img');
            sheet.className = 'compare-page';
            sheet.style.aspectRatio = `1 / ${page.ratio}`;
            Object.assign(picture, { loading: 'lazy', decoding: 'async', draggable: false, src: `/api/reviews/${encodeURIComponent(state.result.id)}/files/${side}/page/${index + 1}?w=${width}&v=${state.asked}`, alt: t('compare_page', { page: index + 1 }) });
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
        $('compareHint').textContent = hint();
        const closed = new Set([...document.querySelectorAll('.compare-group')].filter(group => !group.open).map(group => group.dataset.group));
        const known = $('compareList').childElementCount > 0;
        $('compareList').innerHTML = GROUPS.map(name => groupHtml(name, known ? !closed.has(name) : name !== 'layout')).join('');
        $('compareList').classList.toggle('hidden', !changes.length);
        ['docx', 'pdf'].forEach(format => { $(`compareSave_${format}`).href = `/api/compare/${encodeURIComponent(state.result.id)}/report?format=${format}&language=${i18n.currentLang}`; });
        renderDescribe();
        $('compareTools').classList.toggle('is-same', !changes.length);
        $('compareLeftName').textContent = `${t('compare_old')}: ${left.name}`;
        $('compareRightName').textContent = `${t('compare_newer')}: ${right.name}`;
        place();
    }

    function place() {
        const { changes } = state.result;
        $('comparePlace').textContent = changes.length ? `${state.order.indexOf(state.current) + 1} / ${changes.length}` : '';
        document.querySelectorAll('#compareResult [data-change]').forEach(element => element.classList.toggle('is-current', Number(element.dataset.change) === state.current));
    }

    function open(result) {
        state.result = result;
        state.current = -1;
        state.asked = Date.now();
        state.order = GROUPS.flatMap(name => result.changes.map((item, index) => index).filter(index => result.changes[index].group === name).sort((one, two) => name === 'misread' ? Number(!result.changes[one].reasons.length) - Number(!result.changes[two].reasons.length) : 0));
        $('compareList').replaceChildren();
        show('compareResult');
        render();
        ['left', 'right'].forEach(side => {
            drawPages(side);
            panes[side].scrollTop = 0;
        });
        measure();
        if (result.model === 'loaded' && describable()) describe(true);
    }

    const describable = () => state.result.model && !state.result.described && state.result.groups.important > 0;

    function renderDescribe(percent = null) {
        const button = $('compareDescribe');
        button.classList.toggle('hidden', !describable());
        button.disabled = Boolean(state.describing);
        if (!state.describing) i18n.set(button, 'compare_describe');
        else if (percent !== null) i18n.set(button, 'compare_describing', { percent });
    }

    async function describe(quiet = false) {
        const { id } = state.result;
        if (state.describing) return;
        state.describing = id;
        renderDescribe(0);
        try {
            await OmniApi.task(`/api/compare/${encodeURIComponent(id)}/describe`, {}, { onProgress: data => renderDescribe(Math.round(data.progress)) });
            const data = await OmniApi.request(`/api/compare/${encodeURIComponent(id)}`);
            state.describing = null;
            if (state.result?.id !== id || state.result.swaps !== data.swaps) return;
            state.result = data;
            render();
        } catch (error) {
            state.describing = null;
            if (state.result) renderDescribe();
            if (!quiet && !(error instanceof JobCancelled)) Toast.error(error.message);
        }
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
        const shown = $('compareList').querySelector('.is-current');
        if (shown) shown.closest('details').open = true;
        shown?.scrollIntoView({ block: 'nearest' });
        const { top } = $('compareView').getBoundingClientRect();
        if (top > window.innerHeight - ROOM || top < 0) $('compareTools').scrollIntoView({ block: 'start' });
    }

    function step(by) {
        const { order } = state;
        const at = order.indexOf(state.current);
        choose(order[at < 0 ? (by > 0 ? 0 : order.length - 1) : (at + by + order.length) % order.length]);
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
        history.replaceState(null, '', location.pathname);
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
    OmniApi.keep(() => state.files.map(file => file.id));
    $('compareFiles').addEventListener('click', event => {
        const button = event.target.closest('[data-remove]');
        if (!button) return;
        const [removed] = state.files.splice(Number(button.dataset.remove), 1);
        removed.upload?.abort();
        renderFiles();
    });
    $('compareCancel').addEventListener('click', () => { if (state.jobId) OmniApi.cancel(state.jobId); });
    $('compareNew').addEventListener('click', reset);
    $('compareSwap').addEventListener('click', async () => {
        try {
            open(await OmniApi.post(`/api/compare/${encodeURIComponent(state.result.id)}/swap`));
        } catch (error) {
            Toast.error(error.message);
        }
    });
    $('compareDescribe').addEventListener('click', () => describe());
    $('compareResult').addEventListener('click', event => {
        const change = event.target.closest('[data-change]');
        const pick = event.target.closest('[data-side]');
        if (change) choose(Number(change.dataset.change));
        else if (pick) side(pick.dataset.side);
    });
    $('comparePrevious').addEventListener('click', () => step(-1));
    $('compareNext').addEventListener('click', () => step(1));
    Object.entries(panes).forEach(([name, pane]) => {
        ['pointerdown', 'pointerenter', 'wheel', 'touchstart', 'keydown'].forEach(type => pane.addEventListener(type, () => { state.driver = name; }, { passive: true }));
        pane.addEventListener('scroll', () => follow(name), { passive: true });
    });
    new ResizeObserver(measure).observe($('compareView'));
    document.addEventListener('languagechange', () => { if (state.result) render(); });

    async function restore() {
        const review = new URLSearchParams(location.search).get('review');
        let last = null;
        try { last = sessionStorage.getItem(LAST_KEY); } catch (e) {}
        if (!review && !last) return;
        try {
            if (review) return await load(review);
            state.busy = true;
            show('compareProgress');
            await wait(last);
        } catch (error) {
            remember(null);
            show('compareStart');
            if (review) {
                history.replaceState(null, '', location.pathname);
                Toast.error(error.message);
            }
        } finally {
            state.busy = false;
            state.jobId = null;
        }
    }

    renderFiles();
})();
