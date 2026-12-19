const AnkiPages = (() => {
    const WIDTH = 1100;
    const MIN_SIZE = 0.02;
    const MIN_BOX = 0.008;
    const POLL_MS = 300;
    const CLOSE_ICON = '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>';
    const ARROWS = { '-1': 'M15 18l-6-6 6-6', 1: 'M9 18l6-6-6-6' };
    let dialog = null;
    let finish = null;
    let shown = null;
    let start = null;
    let covered = null;
    let answer = null;

    const base = file => `/api/anki/sources/${encodeURIComponent(file)}`;

    function pageUrl(file, page, extra = {}) {
        return `${base(file)}/page/${page || 1}?${new URLSearchParams({ w: WIDTH, ...extra })}`;
    }

    function cropUrl(image, width = 600) {
        const [x0, y0, x1, y1] = image.crop;
        return pageUrl(image.file_id, image.page, { w: width, x0, y0, x1, y1 });
    }

    async function get(url) {
        const response = await fetch(url, { cache: 'no-store' });
        const body = await response.json();
        if (!body.success) throw new Error(body.error?.code);
        return body.data;
    }

    function build() {
        dialog = document.createElement('dialog');
        dialog.className = 'anki-dialog';
        dialog.innerHTML = `
            <div class="anki-dialog-head">
                <h2 class="anki-dialog-title" id="ankiDialogTitle"></h2>
                <div class="anki-pager" data-pages></div>
                <button type="button" class="icon-btn" data-close>${CLOSE_ICON}</button>
            </div>
            <p class="option-hint" data-hint></p>
            <div class="anki-dialog-body" data-body></div>
            <div class="anki-dialog-foot" data-foot></div>
        `;
        dialog.setAttribute('aria-labelledby', 'ankiDialogTitle');
        document.querySelector('.anki-area').appendChild(dialog);
        dialog.addEventListener('click', e => {
            const step = e.target.closest('[data-step]');
            const crop = e.target.closest('[data-crop]');
            const box = e.target.closest('[data-box]');
            const hide = e.target.closest('[data-hide]');
            if (e.target === dialog || e.target.closest('[data-close]')) dialog.close();
            else if (step) open({ ...shown, page: shown.page + Number(step.dataset.step), quote: '' });
            else if (crop) choose(shown.crops[Number(crop.dataset.crop)]);
            else if (box) toggleBox(Number(box.dataset.box));
            else if (hide) setHide(hide.dataset.hide === 'all');
            else if (e.target.closest('[data-cover-save]')) saveCover();
        });
        dialog.addEventListener('close', () => {
            const [done, value] = [finish, answer];
            finish = answer = covered = null;
            part('body').querySelector('audio')?.pause();
            done?.(value);
        });
        dialog.addEventListener('pointerdown', startDrawing);
        dialog.addEventListener('pointermove', draw);
        dialog.addEventListener('pointerup', stopDrawing);
        dialog.addEventListener('pointercancel', () => { start = null; });
    }

    const part = name => dialog.querySelector(`[data-${name}]`);

    function choose(crop) {
        answer = { file_id: shown.file, page: shown.page, crop };
        dialog.close();
    }

    function point(e) {
        const box = part('page').getBoundingClientRect();
        const clamp = value => Math.max(0, Math.min(1, value));
        return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
    }

    const area = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    const place = ([x0, y0, x1, y1]) => `left:${x0 * 100}%;top:${y0 * 100}%;width:${(x1 - x0) * 100}%;height:${(y1 - y0) * 100}%`;

    function startDrawing(e) {
        if (!shown?.picking || e.button || !e.target.closest('[data-page]') || e.target.closest('[data-crop], [data-box]')) return;
        e.preventDefault();
        start = point(e);
        part('page').setPointerCapture(e.pointerId);
    }

    function draw(e) {
        if (!start) return;
        const frame = part('frame');
        frame.hidden = false;
        frame.style.cssText = place(area(start, point(e)));
    }

    function stopDrawing(e) {
        if (!start) return;
        const crop = area(start, point(e));
        start = null;
        part('frame').hidden = true;
        const least = covered ? MIN_BOX : MIN_SIZE;
        if (crop[2] - crop[0] < least || crop[3] - crop[1] < least) return;
        const rounded = crop.map(value => Math.round(value * 10000) / 10000);
        if (covered) addBox(rounded);
        else choose(rounded);
    }

    function pagesHtml() {
        if (shown.pages < 2) return '';
        const button = (step, key) => `<button type="button" class="icon-btn" data-step="${step}" aria-label="${escapeHtml(t(key))}" title="${escapeHtml(t(key))}" ${shown.page + step < 1 || shown.page + step > shown.pages ? 'disabled' : ''}><svg viewBox="0 0 24 24"><path d="${ARROWS[step]}"/></svg></button>`;
        return `${button(-1, 'anki_page_prev')}<span>${escapeHtml(t('anki_page_of', { page: shown.page, pages: shown.pages }))}</span>${button(1, 'anki_page_next')}`;
    }

    function paintPage() {
        const boxes = shown.crops.map((crop, index) => `<button type="button" class="anki-crop" data-crop="${index}" style="${place(crop)}" aria-label="${escapeHtml(t('anki_crop_add', { number: index + 1 }))}"></button>`).join('');
        const url = pageUrl(shown.file, shown.page, shown.quote ? { quote: shown.quote } : {});
        part('body').innerHTML = `<div class="anki-page ${shown.picking ? 'is-picking' : ''}" data-page><img src="${escapeHtml(url)}" alt="${escapeHtml(t('anki_page_alt', { page: shown.page }))}" draggable="false">${boxes}<div class="anki-frame" data-frame hidden></div></div>`;
        part('pages').innerHTML = pagesHtml();
        part('hint').textContent = shown.picking ? t(shown.crops.length ? 'anki_pick_hint' : 'anki_pick_hint_none') : '';
    }

    function paintText(found, file) {
        const heard = Number.isInteger(found.time);
        part('pages').innerHTML = '';
        part('hint').textContent = '';
        part('body').innerHTML = `${heard ? `<audio class="anki-sound" controls preload="metadata" src="${escapeHtml(`${base(file)}/sound#t=${found.time}`)}"></audio>` : ''}<p class="anki-excerpt">${escapeHtml(found.before)}<mark>${escapeHtml(found.quote)}</mark>${escapeHtml(found.after)}</p>`;
        part('body').querySelector('mark').scrollIntoView({ block: 'center' });
        part('body').querySelector('audio')?.play().catch(() => {});
    }

    async function open(next) {
        if (!dialog) build();
        shown = { crops: [], pages: 1, ...next };
        const current = shown;
        dialog.querySelector('h2').textContent = t(shown.picking ? 'anki_pick_title' : 'anki_place_title');
        part('foot').innerHTML = '';
        part('close').setAttribute('aria-label', t('close'));
        if (!dialog.open) {
            part('body').innerHTML = '';
            part('pages').innerHTML = '';
            part('hint').textContent = '';
            dialog.showModal();
        }
        try {
            if (shown.picking) {
                const found = await get(`${base(shown.file)}/graphics/${shown.page}`);
                Object.assign(current, found);
            } else if (!shown.known) {
                const found = await get(`${base(shown.file)}/place?${new URLSearchParams({ unit: shown.unit, quote: shown.quote || '' })}`);
                if (shown !== current) return;
                if (!found.visual) return paintText(found, current.file);
                Object.assign(current, { page: found.page || 1, pages: found.pages || 1, known: true });
            }
            if (shown === current) paintPage();
        } catch (e) {
            if (shown === current) part('hint').textContent = t('err_anki_source_gone');
        }
    }

    function showSource({ file_id: file, unit, page }, quote) {
        return open({ file, unit: unit || page || 1, quote });
    }

    function pickImage(file, page) {
        return new Promise(resolve => {
            finish = resolve;
            open({ file, page: page || 1, picking: true });
        });
    }

    async function findLabels(image) {
        const response = await fetch(`${base(image.file_id)}/labels`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ page: image.page, crop: image.crop }) });
        const started = await response.json();
        if (!started.success) throw new Error(started.error?.code);
        for (;;) {
            const job = await get(`/api/anki/jobs/${encodeURIComponent(started.data.job_id)}`);
            if (job.status === 'completed') return job.result;
            if (job.status !== 'processing') throw new Error(job.error?.code);
            await new Promise(resolve => setTimeout(resolve, POLL_MS));
        }
    }

    function paintBoxes() {
        const kept = covered.boxes.filter(item => item.keep).length;
        part('boxes').innerHTML = covered.boxes.map((item, index) => `<button type="button" class="anki-cover ${item.keep ? 'is-covered' : ''}" data-box="${index}" style="${place(item.box)}" aria-pressed="${item.keep}" aria-label="${escapeHtml(item.text || t('anki_cover_own'))}" title="${escapeHtml(item.text)}"></button>`).join('');
        part('hint').textContent = t(covered.busy ? 'anki_cover_busy' : covered.boxes.length ? 'anki_cover_hint' : 'anki_cover_none');
        const choice = (value, key) => `<button type="button" data-hide="${value}" aria-pressed="${covered.hide_all === (value === 'all')}">${escapeHtml(t(key))}</button>`;
        part('foot').innerHTML = `<span class="segmented" role="group" aria-label="${escapeHtml(t('anki_cover_mode'))}">${choice('all', 'anki_cover_all')}${choice('one', 'anki_cover_one')}</span>
            <button type="button" class="btn btn-primary btn-small" data-cover-save ${kept && !covered.busy ? '' : 'disabled'}>${escapeHtml(t('anki_cover_save', { count: kept }))}</button>`;
    }

    function toggleBox(index) {
        const item = covered.boxes[index];
        if (item.own) covered.boxes.splice(index, 1);
        else item.keep = !item.keep;
        paintBoxes();
    }

    function addBox(box) {
        covered.boxes.push({ box, text: '', keep: true, own: true });
        paintBoxes();
    }

    function setHide(all) {
        covered.hide_all = all;
        paintBoxes();
    }

    function saveCover() {
        const { boxes, hide_all, title } = covered;
        answer = { title, hide_all, boxes: boxes.filter(item => item.keep).map(({ box, text }) => ({ box, text })) };
        dialog.close();
    }

    function coverLabels(image, card) {
        if (!dialog) build();
        const current = covered = { title: '', hide_all: card?.hide_all ?? true, boxes: (card?.boxes || []).map(item => ({ ...item, keep: true, own: true })), busy: !card };
        shown = { picking: true, crops: [], pages: 1 };
        dialog.querySelector('h2').textContent = t('anki_cover_title');
        part('close').setAttribute('aria-label', t('close'));
        part('pages').innerHTML = '';
        part('body').innerHTML = `<div class="anki-page is-picking" data-page><img src="${escapeHtml(cropUrl(image, 1400))}" alt="${escapeHtml(t('anki_image_alt'))}" draggable="false"><div data-boxes></div><div class="anki-frame" data-frame hidden></div></div>`;
        paintBoxes();
        if (!dialog.open) dialog.showModal();
        if (!card) {
            findLabels(image).catch(() => ({ title: '', labels: [] })).then(({ title, labels }) => {
                if (covered !== current) return;
                Object.assign(covered, { title, busy: false, boxes: [...labels, ...covered.boxes] });
                paintBoxes();
            });
        }
        return new Promise(resolve => { finish = resolve; });
    }

    const coversHtml = (boxes, name = () => 'is-covered') => boxes.map((item, index) => `<span class="anki-cover ${name(index)}" style="${place(item.box)}"></span>`).join('');

    return { showSource, pickImage, cropUrl, coverLabels, coversHtml };
})();
