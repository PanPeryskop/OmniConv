const OmniFormats = (() => {
    const KEY = 'omniconv_defaults';
    const GROUPS = ['audio', 'video', 'image', 'pdf', 'markdown'];
    const ICONS = {
        audio: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
        video: '<polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/>',
        image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
        pdf: '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
        other: '<path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/>'
    };
    ICONS.markdown = ICONS.document = ICONS.pdf;

    function text(key) {
        return key in translations.en ? t(key) : '';
    }

    function label(format) {
        const name = String(format || '').toLowerCase();
        if (name.startsWith('ocr-')) return `OCR · ${name.slice(4).toUpperCase()}`;
        return text(`fmt_${name}`) || name.toUpperCase();
    }

    function describe(format, group) {
        return text(`fmt_${format}_${group}_desc`) || text(`fmt_${format}_desc`);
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

    return { GROUPS, label, describe, icon, saved, save, preferred, extension, unsupported };
})();
