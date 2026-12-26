(() => {
    const $ = id => document.getElementById(id);
    const KINDS = $('toolsArea').dataset.tools.split(',');
    const TOOLS = { background: ['add', 'remove', 'move'], erase: ['mark', 'box', 'unmark', 'move'], signature: ['move'] };
    const FIRST = { background: 'remove', erase: 'mark', signature: 'move' };
    const SIGNATURE_SIDE = 1200;
    const { layer, trace, MARK } = PhotoView;
    const models = { background: OmniSpeech.model('background'), erase: OmniSpeech.model('erase') };
    const state = { kind: null, file: null, turn: 0, job: null, look: null, base: null, edited: null, patches: [], found: null, ink: null, strokes: { background: [], erase: [] }, tool: null, saving: false };
    const layers = {};
    const formats = $('toolsArea').dataset.formats.split(',');
    let form = null;
    let runner = null;

    const view = PhotoView.create({ canvas: $('photoCanvas'), stage: $('photoStage'), onStroke: paint, onEdit: keepStroke });

    runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: () => (form && state.kind === 'background' && !state.file ? [{ id: 'background', options: form.values() }] : []),
        onFiles: files => {
            const only = files.length === 1 && files[0].id ? files[0] : null;
            if (only?.id !== state.file?.id) open(only);
            arrange();
        },
        onTake: () => {
            if (state.file) runner.reset();
            return true;
        },
        onView: arrange
    });

    function arrange() {
        const shown = Boolean(state.file);
        $('photoEditor').classList.toggle('hidden', !shown);
        const wanted = runner?.view();
        $('stepsArea').classList.toggle('hidden', shown && (!wanted || ['setup', 'source'].includes(wanted)));
        const wrong = !shown && state.kind !== 'background' && (runner?.files().length || 0) > 1;
        $('stepsOptions').replaceChildren(...(wrong ? [note('photo_single')] : state.kind === 'background' && form ? [form.box] : []));
    }

    function note(key) {
        const line = document.createElement('p');
        line.className = 'settings-hint';
        i18n.set(line, key);
        return line;
    }

    const image = async (job, name) => {
        const picture = new Image();
        picture.src = `/api/photo/${encodeURIComponent(job)}/${name}`;
        try {
            await picture.decode();
        } catch (error) {
            throw new AppError({ key: 'err_photo_failed' });
        }
        return picture;
    };

    const copy = picture => {
        const made = layer(picture.width, picture.height);
        made.getContext('2d').drawImage(picture, 0, 0);
        return made;
    };

    function say(key, warning = false) {
        i18n.set($('photoSay'), key);
        $('photoSay').classList.toggle('is-warning', warning);
    }

    function busy(key, progress = 0, vars = {}) {
        $('photoBusy').classList.toggle('hidden', !key);
        if (key) i18n.set($('photoBusyText'), key, vars);
        $('photoBusyBar').style.width = `${progress}%`;
        state.busy = Boolean(key);
        view.set({ locked: state.busy });
        refresh();
    }

    async function work(key, action) {
        const { turn } = state;
        const current = () => turn === state.turn;
        const begun = id => {
            if (current()) state.job = id;
            else OmniApi.cancel(id);
        };
        busy(key);
        try {
            await action({
                current,
                model: name => models[name].ready(progress => { if (current()) busy('steps_model', progress, { progress }); }, begun),
                async task(path, body) {
                    let id = null;
                    if (current()) busy(key);
                    const result = await OmniApi.task(path, { file_id: state.file.id, patches: state.patches.map(patch => patch.job), ...body }, {
                        onStart: job => { id = job; begun(job); }, onProgress: data => { if (current()) busy(data.queued ? 'status_queued' : key, data.progress); }
                    });
                    return { id, result };
                }
            });
        } catch (error) {
            if (current() && !(error instanceof JobCancelled) && error.code !== 'err_cancelled') {
                Toast.error(error instanceof AppError ? error.message : t(error.code in translations.en ? error.code : 'err_generic', error.details));
            }
        } finally {
            if (current()) {
                state.job = null;
                busy(null);
            }
        }
    }

    function open(file) {
        state.turn += 1;
        if (state.job) OmniApi.cancel(state.job);
        Object.assign(state, { file, job: null, look: null, base: null, edited: null, patches: [], found: null, ink: null, strokes: { background: [], erase: [] } });
        $('photoCompare').value = 0;
        $('photoKept').classList.add('hidden');
        view.set({ before: null, after: null, marks: null, compare: 0 });
        busy(null);
        arrange();
        if (!file) return;
        say('photo_opening');
        work('photo_opening', async ({ task, current }) => {
            const { id, result } = await task('/api/photo/look', {});
            const base = await image(id, 'view');
            if (!current()) return;
            Object.assign(state, { look: result, base: copy(base), edited: copy(base) });
            $('photoFormat').value = result.jpg ? 'jpg' : 'png';
            show();
        }).then(() => { if (state.file === file && state.base) begin(); });
    }

    function begin() {
        if (!state.base || state.busy) return;
        if (state.kind === 'background' && !state.found) find();
        if (state.kind === 'signature' && !state.ink) lift();
    }

    const find = () => work('photo_finding', async ({ task, model, current }) => {
        if (!await model('background') || !current()) return;
        const { id, result } = await task('/api/photo/background', {});
        const [mask, front] = await Promise.all([image(id, 'mask'), image(id, 'front')]);
        if (!current()) return;
        const auto = copy(mask);
        const ctx = auto.getContext('2d', { willReadFrequently: true });
        const pixels = ctx.getImageData(0, 0, auto.width, auto.height);
        for (let at = 0; at < pixels.data.length; at += 4) pixels.data[at + 3] = pixels.data[at];
        ctx.putImageData(pixels, 0, 0);
        state.found = { job: id, verdict: result.verdict, auto, front };
        state.strokes.background = [];
        if (result.verdict === 'nothing' && state.kind === 'background') choose('add');
        show();
    });

    const lift = () => work('photo_lifting', async ({ task, current }) => {
        const { id, result } = await task('/api/photo/signature', {});
        const ink = await image(id, 'ink');
        if (!current()) return;
        state.ink = { picture: copy(ink), verdict: result.verdict };
        show();
    });

    const wipe = () => work('photo_filling', async ({ task, model, current }) => {
        if (!await model('erase') || !current()) return;
        const { id, result } = await task('/api/photo/erase', { marks: await exported('#000', () => '#fff', state.strokes.erase, 'unmark') });
        const over = await image(id, 'over');
        if (!current()) return;
        state.patches.push({ job: id, over, soft: result.soft, strokes: state.strokes.erase });
        state.strokes.erase = [];
        afterErase();
    });

    function afterErase() {
        const edited = copy(state.base);
        state.patches.forEach(({ over }) => edited.getContext('2d').drawImage(over, 0, 0));
        Object.assign(state, { edited, found: null });
        state.strokes.background = [];
        show();
    }

    async function exported(empty, color, strokes, clearing) {
        const made = layer(state.base.width, state.base.height);
        const ctx = made.getContext('2d');
        ctx.fillStyle = empty;
        ctx.fillRect(0, 0, made.width, made.height);
        strokes.forEach(stroke => {
            ctx.fillStyle = ctx.strokeStyle = stroke.tool === clearing ? empty : color(stroke);
            trace(ctx, stroke);
        });
        const blob = await new Promise(resolve => made.toBlob(resolve, 'image/png'));
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let text = '';
        for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
        return btoa(text);
    }

    function paint(stroke, from) {
        if (state.kind === 'erase') {
            const ctx = layers.marks.getContext('2d');
            ctx.globalCompositeOperation = stroke.tool === 'unmark' ? 'destination-out' : 'source-over';
            ctx.fillStyle = ctx.strokeStyle = MARK;
            trace(ctx, stroke, from);
            return;
        }
        if (!state.found) return;
        const mask = layers.mask.getContext('2d');
        mask.globalCompositeOperation = stroke.tool === 'remove' ? 'destination-out' : 'source-over';
        mask.strokeStyle = '#fff';
        trace(mask, stroke, from);
        if (stroke.tool === 'add') {
            const colors = layers.colors.getContext('2d');
            colors.strokeStyle = colors.createPattern(state.edited, 'no-repeat');
            trace(colors, stroke, from);
        }
        cut();
    }

    function cut() {
        const ctx = layers.cut.getContext('2d');
        ctx.globalCompositeOperation = 'copy';
        ctx.drawImage(layers.colors, 0, 0);
        ctx.globalCompositeOperation = 'destination-in';
        ctx.drawImage(layers.mask, 0, 0);
    }

    function keepStroke(stroke = null) {
        if (stroke) state.strokes[state.kind].push(stroke);
        if (!stroke || stroke.box) show();
        else refresh();
    }

    function show() {
        if (!state.base) return refresh();
        const backdrop = state.kind === 'background' && $('photoBackdrop').value ? $('photoColor').value : null;
        if (state.kind === 'signature') {
            view.set({ before: state.ink ? state.ink.picture : state.base, after: null, marks: null, backdrop: state.ink ? '#fff' : null });
        } else if (state.kind === 'background' && state.found) {
            Object.assign(layers, { mask: copy(state.found.auto), colors: copy(state.found.front), cut: layer(state.base.width, state.base.height) });
            state.strokes.background.forEach(stroke => paint(stroke, 0));
            cut();
            view.set({ before: state.edited, after: layers.cut, marks: null, backdrop });
        } else if (state.kind === 'erase') {
            layers.marks = layer(state.base.width, state.base.height);
            state.strokes.erase.forEach(stroke => paint(stroke, 0));
            view.set({ before: state.base, after: state.patches.length ? state.edited : null, marks: layers.marks, backdrop: null });
        } else view.set({ before: state.edited, after: null, marks: null, backdrop: null });
        refresh();
    }

    function tell() {
        if (!state.base) return;
        const { kind, found, ink, patches } = state;
        if (kind === 'background') return found ? say(`photo_say_${found.verdict}`, found.verdict !== 'clear') : say('photo_say_find');
        if (kind === 'signature') return ink ? say(ink.verdict === 'clear' ? 'photo_say_ink' : 'photo_say_ink_unsure', ink.verdict !== 'clear') : say('step_signature_desc');
        const last = patches[patches.length - 1];
        return last && !state.strokes.erase.length ? say(last.soft ? 'photo_say_soft' : 'photo_say_erased', last.soft) : say('photo_say_mark');
    }

    function refresh() {
        const { kind, busy: working, base, found, ink, patches } = state;
        const visible = {
            photoFind: kind === 'background' && !found, photoErase: kind === 'erase', photoKeepSign: kind === 'signature' && ink, photoUndo: kind !== 'signature',
            photoSave: kind === 'background' ? found : kind === 'erase' ? patches.length : ink, photoBackdropRow: kind === 'background' && found, photoCompareRow: kind === 'background' ? found : kind === 'erase' && patches.length,
            photoFormatRow: kind === 'erase' ? patches.length : kind === 'background' && found && $('photoBackdrop').value, photoSizeRow: !['move', 'box'].includes(state.tool) && (kind === 'erase' || found),
            photoTools: kind === 'erase' || (kind === 'background' && found), photoColor: $('photoBackdrop').value
        };
        Object.entries(visible).forEach(([id, on]) => $(id).classList.toggle('hidden', !on));
        ['photoFind', 'photoKeepSign'].forEach(id => { $(id).disabled = working || !base; });
        $('photoErase').disabled = working || !state.strokes.erase.some(stroke => stroke.tool !== 'unmark');
        $('photoSave').disabled = working || state.saving || state.strokes.erase.length > 0;
        $('photoUndo').disabled = working || !(state.strokes[kind]?.length || (kind === 'erase' && patches.length));
        tell();
    }

    function undo() {
        if ($('photoUndo').disabled || $('photoUndo').classList.contains('hidden')) return;
        const strokes = state.strokes[state.kind];
        if (strokes.length) {
            strokes.pop();
            return show();
        }
        state.strokes.erase = state.patches.pop().strokes;
        afterErase();
    }

    function choose(tool) {
        state.tool = tool;
        $('photoTools').querySelectorAll('button').forEach(button => {
            const active = button.dataset.tool === tool;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
        view.set({ tool });
        refresh();
    }

    function select(kind) {
        if (state.busy && state.kind !== kind) {
            state.turn += 1;
            if (state.job) OmniApi.cancel(state.job);
            state.job = null;
            busy(null);
            if (!state.base && state.file) {
                state.kind = kind;
                mark(kind);
                return open(state.file);
            }
        }
        state.kind = kind;
        mark(kind);
        $('photoCompare').value = 0;
        view.set({ compare: 0 });
        arrange();
        runner.update();
        show();
        begin();
    }

    function mark(kind) {
        $('photoKinds').querySelectorAll('[data-kind]').forEach(button => {
            const active = button.dataset.kind === kind;
            button.classList.toggle('active', active);
            button.setAttribute('aria-checked', active);
        });
        try { history.replaceState(null, '', `${location.pathname}?tool=${kind}`); } catch (error) {}
        $('photoTools').replaceChildren(...TOOLS[kind].map(tool => {
            const button = document.createElement('button');
            button.type = 'button';
            button.dataset.tool = tool;
            button.setAttribute('role', 'radio');
            i18n.set(button, `photo_tool_${tool}`);
            button.addEventListener('click', () => choose(tool));
            return button;
        }));
        choose(FIRST[kind]);
    }

    async function save() {
        if (state.saving) return;
        state.saving = true;
        refresh();
        const { kind, found, strokes } = state;
        await runner.follow(async () => {
            const marks = kind === 'background' && strokes.background.length ? await exported('#808080', stroke => (stroke.tool === 'add' ? '#fff' : '#000'), strokes.background) : null;
            return OmniApi.post('/api/photo/save', {
                file_id: state.file.id, kind, found: found?.job, marks, patches: state.patches.map(patch => patch.job), color: $('photoBackdrop').value ? $('photoColor').value : null,
                format: $('photoFormat').value, ui_language: i18n.currentLang
            });
        });
        state.saving = false;
        refresh();
    }

    function keepSignature() {
        const { picture } = state.ink;
        const scale = Math.min(1, SIGNATURE_SIDE / Math.max(picture.width, picture.height));
        const small = layer(Math.max(1, Math.round(picture.width * scale)), Math.max(1, Math.round(picture.height * scale)));
        const ctx = small.getContext('2d');
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(picture, 0, 0, small.width, small.height);
        const url = small.toDataURL('image/png');
        PdfSign.add(url);
        const kept = PdfSign.list().some(item => item.url === url);
        $('photoKept').classList.toggle('hidden', !kept);
        if (!kept) Toast.error(t('photo_sign_full'));
    }

    $('photoKinds').addEventListener('click', event => {
        const button = event.target.closest('[data-kind]');
        if (button) select(button.dataset.kind);
    });
    $('photoFind').addEventListener('click', find);
    $('photoErase').addEventListener('click', wipe);
    $('photoSave').addEventListener('click', save);
    $('photoKeepSign').addEventListener('click', keepSignature);
    $('photoUndo').addEventListener('click', undo);
    $('photoOther').addEventListener('click', () => runner.reset());
    $('photoCancel').addEventListener('click', () => { if (state.job) OmniApi.cancel(state.job); });
    $('photoZoomIn').addEventListener('click', view.zoomIn);
    $('photoZoomOut').addEventListener('click', view.zoomOut);
    $('photoZoomFit').addEventListener('click', view.fit);
    $('photoSize').addEventListener('input', () => view.set({ brush: Number($('photoSize').value) }));
    $('photoCompare').addEventListener('input', () => view.set({ compare: Number($('photoCompare').value) }));
    ['photoBackdrop', 'photoColor'].forEach(id => $(id).addEventListener('input', show));
    document.addEventListener('keydown', event => {
        if (event.key.toLowerCase() !== 'z' || !(event.ctrlKey || event.metaKey) || !state.file || ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
        event.preventDefault();
        undo();
    });

    const wanted = new URLSearchParams(location.search).get('tool');
    select(KINDS.includes(wanted) ? wanted : KINDS[0]);
    OmniSteps.load().then(({ byId }) => {
        form = OmniSteps.form(byId.background, {}, () => runner.update());
        arrange();
        runner.refresh();
    }).catch(error => Toast.error(error.message));
})();
