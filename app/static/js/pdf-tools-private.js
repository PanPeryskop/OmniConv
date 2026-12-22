const PdfToolPrivate = ({ $, els, file, pageUrl, state }) => {
    const KINDS = ['person', 'pesel', 'id_card', 'address', 'phone', 'email', 'iban', 'card', 'nip', 'regon', 'date'];
    const OFF = ['nip', 'regon', 'date'];
    const NAMES = 'person';
    const own = { result: null, off: new Set(), jobId: null, fileId: null };

    const label = kind => t({ person: 'private_names' }[kind] || `pe_pat_${kind}`);
    const heading = kind => t(['person', 'word'].includes(kind) ? `private_kind_${kind}` : `pe_pat_${kind}`);

    function stage(name) {
        [['privateSetup', 'setup'], ['privateWork', 'work'], ['privateFound', 'found']].forEach(([id, stageName]) => $(id).classList.toggle('hidden', stageName !== name));
        els.run.classList.toggle('hidden', name === 'work');
        if (name === 'setup') i18n.set(els.run, 'pdf_action_hide');
        els.run.disabled = false;
    }

    function init() {
        if (own.fileId !== file().file_id) {
            own.result = null;
            own.fileId = file().file_id;
        }
        if (!$('privateKinds').children.length) {
            $('privateKinds').innerHTML = KINDS.map(kind => `<label class="check-row"><input type="checkbox" value="${kind}" ${OFF.includes(kind) ? '' : 'checked'}><span></span></label>`).join('');
        }
        $('privateKinds').querySelectorAll('input').forEach(input => { input.nextElementSibling.textContent = label(input.value); });
        if (own.result) render();
        else stage('setup');
    }

    async function search() {
        const kinds = [...$('privateKinds').querySelectorAll('input:checked')].map(input => input.value);
        const words = $('privateWords').value.split(/[,;\n]/).map(word => word.trim()).filter(Boolean);
        if (!kinds.length && !words.length) return Toast.error(t('err_private_nothing'));
        const started = own.fileId;
        stage('work');
        $('privateBar').style.width = '0%';
        try {
            const result = await OmniApi.task('/api/pdf/private', { file_id: started, kinds: kinds.filter(kind => kind !== NAMES), names: kinds.includes(NAMES), words }, {
                onStart: id => { own.jobId = id; },
                onProgress: data => { $('privateBar').style.width = `${data.progress}%`; }
            });
            if (own.fileId !== started) return;
            own.result = result;
            own.off = new Set();
            if (state.tool === 'hide') render();
        } catch (error) {
            if (state.tool === 'hide') stage('setup');
            if (!(error instanceof JobCancelled)) Toast.error(error.message);
        } finally {
            own.jobId = null;
        }
    }

    const groups = () => [...KINDS, 'word'].map(kind => [kind, own.result.matches.map((match, index) => ({ ...match, index })).filter(match => match.kind === kind)]).filter(([, matches]) => matches.length);

    function render() {
        const { matches, truncated, problem, details } = own.result;
        const notes = [t(matches.length ? 'private_found' : 'private_none')];
        if (truncated) notes.push(t('private_truncated'));
        if (problem) notes.push(t('private_no_names', { reason: t(problem, details) }));
        $('privateNote').textContent = notes.join(' ');
        $('privateNote').classList.toggle('is-warning', Boolean(problem || truncated));
        $('privateList').innerHTML = groups().map(([kind, items]) => `
            <fieldset><legend><label class="check-row"><input type="checkbox" data-kind="${kind}"><span>${escapeHtml(heading(kind))} (${items.length})</span></label></legend>
            <ul>${items.map(({ index, text, page, around }) => `<li><input type="checkbox" data-match="${index}" aria-label="${escapeHtml(text)}"><button type="button" data-peek="${index}"><small>${escapeHtml(around[0].replace(/\s+/g, ' '))}</small><mark>${escapeHtml(text.replace(/\s+/g, ' '))}</mark><small>${escapeHtml(around[1].replace(/\s+/g, ' '))}</small></button><span class="private-page">${escapeHtml(t('private_page', { page: page + 1 }))}</span></li>`).join('')}</ul></fieldset>`).join('');
        stage('found');
        mark();
    }

    function mark() {
        const { matches } = own.result;
        $('privateList').querySelectorAll('[data-match]').forEach(input => { input.checked = !own.off.has(Number(input.dataset.match)); });
        $('privateList').querySelectorAll('[data-kind]').forEach(input => {
            const all = matches.map((match, index) => [match, index]).filter(([match]) => match.kind === input.dataset.kind);
            const kept = all.filter(([, index]) => !own.off.has(index)).length;
            input.checked = kept === all.length;
            input.indeterminate = kept > 0 && kept < all.length;
        });
        const count = matches.length - own.off.size;
        i18n.set(els.run, 'private_remove', { count });
        els.run.classList.toggle('hidden', !matches.length);
        els.run.disabled = !count;
    }

    function peek(index) {
        const { matches, file_id: id } = own.result;
        const { page } = matches[index];
        const image = document.createElement('img');
        image.src = pageUrl(id, page, 1000);
        image.alt = t('private_page', { page: page + 1 });
        const marks = matches.flatMap((match, number) => (match.page === page ? match.boxes.map(box => {
            const element = document.createElement('i');
            element.classList.toggle('is-current', number === index);
            element.classList.toggle('is-off', own.off.has(number));
            Object.assign(element.style, { left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` });
            return element;
        }) : []));
        $('privatePeekPage').replaceChildren(image, ...marks);
        $('privatePeek').showModal();
        const center = () => $('privatePeekPage').querySelector('.is-current')?.scrollIntoView({ block: 'center' });
        if (image.complete) center();
        else image.addEventListener('load', center);
    }

    $('privateStop').addEventListener('click', () => { if (own.jobId) OmniApi.cancel(own.jobId); });
    $('privateAgain').addEventListener('click', () => {
        own.result = null;
        stage('setup');
    });
    $('privateList').addEventListener('change', event => {
        const { match, kind } = event.target.dataset;
        const indexes = match ? [Number(match)] : own.result.matches.map((item, index) => [item, index]).filter(([item]) => item.kind === kind).map(([, index]) => index);
        indexes.forEach(index => (event.target.checked ? own.off.delete(index) : own.off.add(index)));
        mark();
    });
    $('privateList').addEventListener('click', event => {
        const button = event.target.closest('[data-peek]');
        if (button) peek(Number(button.dataset.peek));
    });
    $('privatePeek').addEventListener('click', event => { if (event.target === $('privatePeek') || event.target.closest('#privatePeekClose')) $('privatePeek').close(); });

    function spec() {
        const pages = new Map();
        own.result.matches.forEach((match, index) => {
            if (!own.off.has(index)) pages.set(match.page, [...(pages.get(match.page) || []), ...match.rects]);
        });
        return { tool: 'edit', file_id: own.result.file_id, options: { ops: [...pages].map(([page, rects]) => ({ type: 'redact', page, rects })) } };
    }

    return { init, search, spec, found: () => Boolean(own.result) };
};
