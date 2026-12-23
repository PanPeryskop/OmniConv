(async () => {
    const $ = id => document.getElementById(id);
    const CACHE = 'omniconv-shared';
    const DOCUMENTS = ['pdf', 'docx', 'doc', 'pptx', 'ppt', 'epub', 'txt', 'md', 'markdown'];
    const about = (key, vars) => i18n.set($('shareAbout'), key, vars);
    const entries = [];

    async function takeShared() {
        if (!window.caches) return { files: [], words: '' };
        const cache = await caches.open(CACHE);
        const files = [];
        let words = '';
        for (const request of await cache.keys()) {
            const response = await cache.match(request);
            if (request.url.endsWith('/share/words')) words = await response.text();
            else {
                const blob = await response.blob();
                files.push(new File([blob], decodeURIComponent(response.headers.get('X-Name') || 'file'), { type: blob.type }));
            }
        }
        await caches.delete(CACHE);
        return { files, words };
    }

    function renderFiles() {
        $('shareFiles').classList.toggle('hidden', !entries.length);
        $('shareFiles').replaceChildren(...entries.map(entry => {
            const row = document.createElement('li');
            row.className = 'steps-file';
            const name = document.createElement('span');
            name.className = 'steps-file-name';
            name.textContent = entry.name;
            const state = document.createElement('span');
            state.className = 'steps-file-about';
            state.textContent = entry.error || (entry.id ? formatBytes(entry.size) : `${Math.round(entry.progress)}%`);
            row.append(name, state);
            return row;
        }));
    }

    function choicesFor(files) {
        const extensions = files.map(file => OmniFormats.extension(file.name));
        const every = list => extensions.every(extension => list.includes(extension));
        const groups = new Set(files.map(file => file.group));
        const only = (...wanted) => [...groups].every(group => wanted.includes(group));
        const one = files.length === 1;
        const choices = [];
        if (only('image')) choices.push(['scan', '/scan?tool=scan'], ['handwriting', '/scan?tool=handwriting']);
        if (only('audio', 'video')) choices.push(['lecture', '/recordings?tool=lecture'], ['recordings', '/recordings?tool=transcript']);
        if (every(['pdf'])) choices.push(['pdf', '/pdf']);
        if (one) choices.push(['convert', '/']);
        if (one && only('image', 'pdf', 'audio', 'video')) choices.push(['compress', '/compress']);
        if (every(DOCUMENTS)) choices.push(['listen', '/listen']);
        if (every(DOCUMENTS) || only('image') || only('audio', 'video')) choices.push(['chat', '/chat'], ['anki', '/anki']);
        choices.push(['recipes', '/recipes']);
        const ids = files.map(file => file.id).join(',');
        return choices.map(([name, path]) => [name, `${path}${path.includes('?') ? '&' : '?'}file=${ids}`]);
    }

    function renderChoices(choices) {
        $('shareChoices').innerHTML = choices.map(([name, url]) => `
            <a class="mode-option" href="${escapeHtml(url)}">
                <span class="mode-title" data-i18n="share_${name}">${escapeHtml(t(`share_${name}`))}</span>
                <span class="mode-desc" data-i18n="share_${name}_desc">${escapeHtml(t(`share_${name}_desc`))}</span>
            </a>`).join('');
        $('shareChoices').classList.toggle('hidden', !choices.length);
    }

    function linkIn(words) {
        const found = words.match(/https?:\/\/[^\s<>"]+/i);
        try { return found ? new URL(found[0]) : null; } catch (error) { return null; }
    }

    async function send(files) {
        about('share_sending');
        entries.push(...files.map(file => ({ name: file.name, progress: 0, source: file })));
        renderFiles();
        for (const entry of entries) {
            try {
                const data = await OmniApi.upload(entry.source, { onProgress: value => { entry.progress = value; renderFiles(); } });
                Object.assign(entry, { id: data.file_id, size: data.size, group: data.group });
            } catch (error) {
                entry.error = error.message;
            }
            delete entry.source;
            renderFiles();
        }
        const sent = entries.filter(entry => entry.id);
        if (!sent.length) return about('share_failed');
        about(sent.length === 1 ? 'share_ready_one' : 'share_ready_many', { count: sent.length });
        renderChoices(choicesFor(sent));
    }

    OmniApi.keep(() => entries.filter(entry => entry.id).map(entry => entry.id));
    const failed = new URLSearchParams(location.search).get('failed');
    const { files, words } = await takeShared().catch(() => ({ files: [], words: '' }));
    const link = files.length ? null : linkIn(words);
    if (files.length) return send(files);
    if (!link) return about(failed ? 'share_failed' : 'share_empty');
    about('share_link', { host: link.hostname.replace(/^www\./, '') });
    renderChoices([['download', `/youtube?url=${encodeURIComponent(link.href)}`]]);
})();
