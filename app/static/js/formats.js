const OmniFormats = (() => {
    const KEY = 'omniconv_defaults';
    const GROUPS = ['audio', 'video', 'image', 'pdf', 'word', 'slides', 'ebook', 'markdown', 'sheet', 'page', 'text', 'open', 'notebook', 'drawing'];
    const TRANSLATE_ONLY = ['captions'];
    const DRAWING_SIZE = { name: 'drawing_size', label: 'drawing_size', values: ['small', 'medium', 'large'], start: () => 'medium' };
    const CHOICES = {
        'drawing:png': DRAWING_SIZE, 'drawing:jpg': DRAWING_SIZE, 'drawing:webp': DRAWING_SIZE,
        'sheet:csv': { name: 'csv_style', label: 'csv_style', values: ['local', 'standard'], start: () => (i18n.currentLang === 'en' ? 'standard' : 'local') }
    };
    const ICONS = {
        audio: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
        video: '<polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/>',
        image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
        pdf: '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
        other: '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/>'
    };
    Object.assign(ICONS, {
        markdown: ICONS.pdf, document: ICONS.pdf, word: ICONS.pdf, text: ICONS.pdf, drawing: ICONS.image, open: ICONS.pdf, notebook: ICONS.pdf,
        sheet: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18"/>',
        page: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>',
        captions: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 11h4M14 11h3M7 15h10"/>',
        slides: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21l4-4 4 4"/>',
        ebook: '<path d="M4 19.5A2.5 2.5 0 016.5 17H20V2H6.5A2.5 2.5 0 004 4.5z"/><path d="M20 17v5H6.5a2.5 2.5 0 010-5"/>'
    });

    function text(key) {
        return key in translations.en ? t(key) : '';
    }

    function label(format) {
        const name = String(format || '').toLowerCase();
        if (name.startsWith('ocr-')) return `OCR · ${name.slice(4).toUpperCase()}`;
        return text(`fmt_${name.replace('-', '_')}`) || name.toUpperCase();
    }

    function describe(name, group) {
        const format = name.replace('-', '_');
        return text(`fmt_${format}_${group}_desc`) || text(`fmt_${format}_desc`);
    }

    const extensionOf = format => String(format || '').replace(/^(?:ocr|speech)-/, '');

    function choice(group, format) {
        const found = CHOICES[`${group}:${format}`];
        if (!found) return null;
        const select = document.createElement('select');
        select.append(...found.values.map(value => new Option(t(`${found.name}_${value}`), value)));
        select.value = found.start();
        return { ...found, select };
    }

    function icon(group) {
        return `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[group] || ICONS.other}</svg>`;
    }

    function saved() {
        try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; }
    }

    function save(group, format) {
        const values = saved();
        if (format) values[group] = format;
        else delete values[group];
        try { localStorage.setItem(KEY, JSON.stringify(values)); } catch (e) {}
    }

    function preferred(group, formats, fallback, source) {
        const choice = saved()[group];
        return formats.includes(choice) && choice !== source ? choice : fallback;
    }

    function extension(filename) {
        const match = /\.([^.]+)$/.exec(filename || '');
        return match ? match[1].toLowerCase() : '';
    }

    function unsupported(filename) {
        const ext = extension(filename);
        return new AppError(ext ? { key: 'err_unsupported_ext', vars: { ext: `.${ext}` } } : { key: 'unsupported_format' });
    }

    return { GROUPS, TRANSLATE_ONLY, choice, label, describe, extensionOf, icon, saved, save, preferred, extension, unsupported };
})();
