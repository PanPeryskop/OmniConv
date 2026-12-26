const OmniActions = (() => {
    const DOCUMENTS = ['pdf', 'word', 'slides', 'ebook', 'markdown'];
    const PRINTED = [...DOCUMENTS, 'sheet', 'page', 'text', 'open', 'notebook', 'drawing'];
    const READABLE = [...DOCUMENTS, 'text'];
    const MEDIA = ['video', 'audio'];
    const LIST = [
        { id: 'to_pdf', url: '/?format=pdf', takes: ['image', 'word', 'slides', 'ebook', 'markdown', 'sheet', 'page', 'text', 'open', 'notebook', 'drawing'] },
        { id: 'to_word', url: '/?format=docx', takes: ['pdf', 'slides', 'ebook', 'markdown', 'page', 'text', 'open', 'notebook'] },
        { id: 'ocr', url: '/pdf?tool=ocr', takes: ['pdf', 'image'], needs: ['ocr'] },
        { id: 'scan_word', url: '/?format=ocr-docx', takes: ['image', 'pdf'], needs: ['ocr'] },
        { id: 'compress', url: '/compress', takes: ['pdf', 'image', ...MEDIA] },
        { id: 'merge', url: '/pdf?tool=merge', takes: [...PRINTED, 'image'], several: true },
        { id: 'translate', url: '/?format=translate', takes: ['pdf', 'image', 'word', 'slides', 'ebook', 'markdown', 'sheet', 'page', 'captions'], needs: ['translate'] },
        { id: 'translate_pdf', url: '/pdf?tool=edit&first=translate', takes: ['pdf'], needs: ['model'] },
        { id: 'forms', url: '/forms', takes: ['pdf', 'word', 'image'], needs: ['forms'], several: true },
        { id: 'invoices', url: '/invoices', takes: ['xml', 'pdf', 'image'], several: true },
        { id: 'letters', url: '/letters', takes: ['image', 'pdf', 'word'], several: true, formats: ['pdf', 'docx', 'bmp', 'jpeg', 'jpg', 'png', 'tif', 'tiff', 'webp'] },
        { id: 'repair', url: '/repair', takes: [...DOCUMENTS, 'sheet', 'image', ...MEDIA], several: true },
        { id: 'check', url: '/check', takes: ['pdf', 'word', 'slides', 'sheet', 'image'], several: true, formats: ['pdf', 'docx', 'xlsx', 'pptx', 'jpg', 'jpeg', 'png', 'webp', 'tiff', 'tif', 'heic', 'heif', 'gif'] },
        { id: 'ask', url: '/chat', takes: [...READABLE, 'image', ...MEDIA], needs: ['model'], several: true },
        { id: 'cheat_sheet', url: '/chat?tab=gather&gather=sheet', takes: [...READABLE, 'image', ...MEDIA], several: true },
        { id: 'conflicts', url: '/chat?tab=gather&gather=check', takes: [...READABLE, 'image', ...MEDIA], several: true },
        { id: 'topic_page', url: '/chat?tab=gather&gather=topic', takes: [...READABLE, 'image', ...MEDIA], several: true },
        { id: 'notes_gaps', url: '/chat?tab=gather&gather=gaps', takes: [...READABLE, 'image', ...MEDIA], several: true },
        { id: 'bibliography', url: '/chat?tab=gather&gather=refs', takes: [...READABLE, 'image'], several: true },
        { id: 'cards', url: '/anki', takes: [...READABLE, 'image', ...MEDIA], needs: ['model'], several: true },
        { id: 'edit', url: '/pdf?tool=edit', takes: ['pdf'] },
        { id: 'sign', url: '/pdf?tool=edit&first=sign', takes: ['pdf'] },
        { id: 'protect', url: '/pdf?tool=protect', takes: ['pdf'] },
        { id: 'unlock', url: '/pdf?tool=unlock', takes: ['pdf'] },
        { id: 'split', url: '/pdf?tool=split', takes: ['pdf'] },
        { id: 'organize', url: '/pdf?tool=organize', takes: ['pdf'] },
        { id: 'to_excel', url: '/?format=xlsx', takes: ['pdf'] },
        { id: 'to_images', url: '/?format=images', takes: ['pdf'] },
        { id: 'hide', url: '/pdf?tool=hide', takes: ['pdf'] },
        { id: 'watermark', url: '/pdf?tool=watermark', takes: ['pdf'] },
        { id: 'page_numbers', url: '/pdf?tool=page_numbers', takes: ['pdf'] },
        { id: 'metadata', url: '/pdf?tool=metadata', takes: ['pdf'] },
        { id: 'extract_images', url: '/pdf?tool=extract_images', takes: ['pdf'] },
        { id: 'scan', url: '/scan?tool=scan', takes: ['image'], several: true },
        { id: 'background', url: '/photo?tool=background', takes: ['image'], needs: ['background'], several: true },
        { id: 'erase', url: '/photo?tool=erase', takes: ['image'], needs: ['erase'] },
        { id: 'signature', url: '/photo?tool=signature', takes: ['image'] },
        { id: 'pile', url: '/pile', takes: ['pdf', 'image'], several: true },
        { id: 'handwriting', url: '/scan?tool=handwriting', takes: ['image', 'pdf'], needs: ['sight'], several: true },
        { id: 'listen', url: '/listen', takes: READABLE, needs: ['voice'], several: true },
        { id: 'table', url: '/table', takes: [...READABLE, 'image'], needs: ['model'], several: true },
        { id: 'compare', url: '/compare', takes: [...new Set([...PRINTED, 'image'])], exactly: 2 },
        { id: 'lecture', url: '/recordings?tool=lecture', takes: MEDIA, needs: ['speech', 'model'], several: true },
        { id: 'transcript', url: '/recordings?tool=transcript', takes: MEDIA, needs: ['speech'], several: true },
        { id: 'subtitles', url: '/recordings?tool=subtitles', takes: MEDIA, needs: ['speech'], several: true },
        { id: 'to_mp3', url: '/?format=mp3', takes: ['video', 'audio'] },
        { id: 'silence', url: '/recordings?tool=silence', takes: MEDIA, several: true },
        { id: 'clean', url: '/recordings?tool=clean', takes: MEDIA, needs: ['clean'], several: true },
        { id: 'slides', url: '/recordings?tool=slides', takes: ['video'], several: true },
        { id: 'to_gif', url: '/?format=gif', takes: ['video'] },
        { id: 'live', url: '/recordings?tool=live', takes: [], needs: ['speech'] },
        { id: 'youtube', url: '/youtube', takes: [] },
        { id: 'sharepoint', url: '/sharepoint', takes: [] },
        { id: 'to_jpg', url: '/?format=jpg', takes: ['image', 'drawing'] },
        { id: 'convert', url: '/', takes: [...PRINTED, 'image', ...MEDIA] },
        { id: 'recipes', url: '/recipes', takes: [...PRINTED, 'image', ...MEDIA], several: true }
    ];
    const CONVERTED_ONLY = ['xls', 'ods', 'csv', 'tsv', 'avif', 'psd'];
    const CONVERSIONS = ['to_pdf', 'to_word', 'to_jpg', 'scan_word', 'compress', 'merge', 'compare', 'convert', 'recipes'];
    const FIRST = {
        pdf: ['compress', 'edit', 'translate', 'ask', 'cards', 'split', 'ocr'], word: ['translate', 'ask', 'cards', 'listen', 'table'], slides: ['translate', 'cards', 'ask', 'listen', 'table'],
        ebook: ['translate', 'cards', 'ask', 'listen', 'table'], markdown: ['cards', 'ask', 'listen', 'table'], text: ['to_pdf', 'cards', 'ask', 'listen', 'table'],
        drawing: ['to_jpg', 'to_pdf', 'merge', 'convert'], notebook: ['to_pdf', 'to_word', 'merge', 'convert'], open: ['to_pdf', 'to_word', 'merge', 'convert'], page: ['to_pdf', 'to_word', 'translate', 'convert'], sheet: ['to_pdf', 'translate', 'check', 'convert'], image: ['compress', 'ocr', 'translate', 'scan', 'background', 'ask'], video: ['compress', 'transcript', 'lecture', 'subtitles'], audio: ['transcript', 'lecture', 'compress', 'silence']
    };
    const FIRST_TOGETHER = ['merge', 'transcript', 'lecture', 'ask', 'cards', 'cheat_sheet', 'compare', 'scan', 'pile'];
    const FORMATS = { ...JSON.parse(document.currentScript.dataset.formats), text: ['txt'], xml: ['xml'] };
    const SMALL = 'a ale an and archivo archivos as auf aus chce como con das datei dateien de del den der die do dla ein eine einen el en file files for from how i im in into it its jak la las los me mi mir mit moj moja moje my na nach o of on or para pliki plik plikami plikow pliku por prosze se to un una und von w wie with y z ze zu'.split(' ');
    const OWN = 3;
    const FOREIGN = 2;
    const KIND = 1;
    const GOAL = 1;
    const LONG = 4;
    const SHORT = 3;
    const ENDING = 2;
    const NEXT = 3;
    const RECENT = 4;
    const KEY = 'omniconv_actions';

    const fold = text => text.toLowerCase().replace(/ł/g, 'l').replace(/ß/g, 'ss').normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
    const split = text => fold(text).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
    const plain = word => word.replace(/([aou])e/g, '$1');
    const name = action => t(`action_${action.id}`);
    const texts = (key, languages) => languages.flatMap(language => split(translations[language]?.[key] || ''));
    const groupOf = file => Object.keys(FORMATS).find(group => FORMATS[group].includes(OmniFormats.extension(file)));

    function same(asked, known) {
        if (known.startsWith(asked)) return asked.length > 1 || asked === known;
        if (!asked.startsWith(known)) return false;
        return known.length >= LONG || (known.length === SHORT && asked.length <= SHORT + ENDING);
    }

    const has = (words, asked) => words.some(word => same(asked, word) || same(plain(asked), plain(word)));

    function vocabulary(action) {
        const own = i18n.currentLang;
        const foreign = LANGUAGES.filter(language => language !== own);
        const key = `action_${action.id}`;
        return [
            [OWN, [...texts(key, [own]), ...texts(`${key}_words`, [own])]], [FOREIGN, [...texts(key, foreign), ...texts(`${key}_words`, foreign)]],
            [KIND, action.takes.flatMap(group => [...texts(`action_kind_${group}`, LANGUAGES), ...(FORMATS[group] || [])])]
        ].map(([points, words]) => [points, words.filter(word => !SMALL.includes(word))]);
    }

    function aims(action, word) {
        const goal = split(name(action)).pop();
        return goal === word ? GOAL : 0;
    }

    function find(question, list = LIST) {
        const all = split(question);
        const asked = all.filter(word => !SMALL.includes(word));
        if (!asked.length) return [];
        const rated = list.map(action => {
            const known = vocabulary(action);
            const points = asked.map(word => known.find(([, words]) => has(words, word))?.[0] || 0);
            return { action, matched: points.filter(Boolean).length, sure: Math.max(...points) > KIND, points: points.reduce((sum, value) => sum + value, asked.length > 1 ? aims(action, asked[asked.length - 1]) : 0) };
        }).filter(({ sure }) => sure);
        const most = Math.max(0, ...rated.map(({ matched }) => matched));
        return rated.filter(({ matched }) => matched === most).sort((first, second) => second.points - first.points)
            .map(({ action, matched }) => ({ ...action, whole: matched === asked.length }));
    }

    function forFiles(names) {
        const groups = names.map(groupOf);
        const counts = action => (action.exactly ? names.length === action.exactly : names.length < 2 || action.several);
        const known = action => names.every(file => {
            const extension = OmniFormats.extension(file);
            return (!action.formats || action.formats.includes(extension)) && (!CONVERTED_ONLY.includes(extension) || CONVERSIONS.includes(action.id));
        });
        const fits = LIST.filter(action => counts(action) && known(action) && groups.every(group => action.takes.includes(group)));
        const best = (names.length > 1 ? FIRST_TOGETHER : FIRST[groups[0]] || []).map(id => fits.find(action => action.id === id)).filter(Boolean);
        return [...best, ...fits.filter(action => !best.includes(action))];
    }

    function link(action, { files = [], job = null } = {}) {
        const url = new URL(action.url, location.origin);
        if (job) url.searchParams.set('job', job);
        else if (files.length) url.searchParams.set('file', files.join(','));
        return url.pathname + url.search;
    }

    function announce() {
        const wanted = location.search && LIST.find(action => action.url === location.pathname + location.search);
        if (wanted) i18n.set(document.querySelector('.hero-description'), 'action_next', { name: name(wanted) });
    }

    let known = {};
    async function load() {
        const { abilities } = await OmniApi.request('/api/abilities').catch(() => ({ abilities: [] }));
        known = Object.fromEntries(abilities.map(ability => [ability.id, ability]));
        return known;
    }

    function missing(action, abilities) {
        return (action.needs || []).map(id => abilities[id]).find(ability => ability && !['ready', 'limited'].includes(ability.state)) || null;
    }

    const actionOf = id => LIST.find(action => action.id === id);

    function stored() {
        let value = null;
        try { value = JSON.parse(localStorage.getItem(KEY)); } catch (error) {}
        const ids = list => (Array.isArray(list) ? list.filter(actionOf) : []);
        return { pinned: ids(value?.pinned), recent: ids(value?.recent) };
    }

    function store(value) {
        try { localStorage.setItem(KEY, JSON.stringify(value)); } catch (error) {}
    }

    function used(id) {
        if (!actionOf(id)) return;
        const { pinned, recent } = stored();
        store({ pinned, recent: [id, ...recent.filter(other => other !== id)].slice(0, RECENT) });
    }

    function finished({ kind, dst }) {
        const url = { convert: `/?format=${dst}`, compress: '/compress', pdf: `/pdf?tool=${dst}` }[kind];
        used(LIST.find(action => (url ? action.url === url : kind === 'steps' && action.url.endsWith(`?tool=${dst}`)))?.id);
    }

    const pinned = id => stored().pinned.includes(id);

    function pin(id) {
        const { pinned: before, recent } = stored();
        store({ pinned: before.includes(id) ? before.filter(other => other !== id) : [...before, id], recent });
    }

    function mine() {
        const { pinned: own, recent } = stored();
        return [...new Set([...own, ...recent])].map(actionOf);
    }

    const forget = () => store({ ...stored(), recent: [] });

    document.addEventListener('click', event => used(event.target.closest?.('a[data-action]')?.dataset.action), true);

    const FROM_ORIGINAL = { clean: ['transcript', 'lecture', 'subtitles'] };

    function after(job) {
        const done = action => action.id === job.dst || FROM_ORIGINAL[job.dst]?.includes(action.id) || new URLSearchParams(action.url.split('?')[1]).get('tool') === job.dst || action.url === location.pathname;
        const fits = forFiles([job.output_name]).filter(action => !done(action) && !action.url.startsWith('/?') && !['convert', 'recipes'].includes(action.id) && works(action, known));
        const [check, convert] = ['check', 'convert'].map(actionOf);
        const pile = job.many_pages ? fits.filter(({ id }) => id === 'pile') : [];
        const first = [...pile, ...fits.filter(action => action !== check && action.id !== 'pile')].slice(0, fits.includes(check) ? NEXT - 1 : NEXT);
        return [...first, ...(fits.includes(check) ? [check] : []), ...(job.open_in.includes('convert') ? [convert] : [])];
    }

    const works = (action, abilities) => (missing(action, abilities)?.state || 'download') === 'download';

    if (document.querySelector('.next-steps')) load();

    return { after, all: () => LIST, announce, find, finished, fold, forFiles, forget, link, load, mine, missing, name, pin, pinned, works };
})();
