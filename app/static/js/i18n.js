function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

const LANGUAGES = ['en', 'pl', 'de'];
const TOUCH = matchMedia('(hover: none) and (pointer: coarse)').matches;

class I18n {
    constructor() {
        this.currentLang = this.detectLanguage();
    }

    static extend(lang, dict) {
        translations[lang] = Object.assign(translations[lang] || {}, dict);
        if (typeof i18n !== 'undefined') i18n.apply();
    }

    detectLanguage() {
        let saved = null;
        try { saved = localStorage.getItem('lang'); } catch (e) {}
        const browser = (navigator.language || 'en').slice(0, 2).toLowerCase();
        return [saved, browser].find(lang => LANGUAGES.includes(lang)) || 'en';
    }

    lookup(lang, key, vars) {
        const dict = translations?.[lang];
        if (!dict) return undefined;
        if (TOUCH && dict[`${key}_touch`] !== undefined) return dict[`${key}_touch`];
        if (vars && typeof vars.count === 'number') {
            const rule = new Intl.PluralRules(lang).select(vars.count);
            if (dict[`${key}_${rule}`] !== undefined) return dict[`${key}_${rule}`];
            if (dict[`${key}_other`] !== undefined) return dict[`${key}_other`];
        }
        return dict[key];
    }

    t(key, vars) {
        const fallback = typeof vars === 'string' ? vars : undefined;
        const params = typeof vars === 'object' && vars !== null ? vars : null;
        const template = this.lookup(this.currentLang, key, params) ?? this.lookup('en', key, params) ?? fallback ?? key;
        if (!params) return template;
        return template.replace(/\{(\w+)\}/g, (match, name) => (name in params ? params[name] : match));
    }

    html(key, vars, tag = 'span') {
        const varsAttr = vars ? ` data-i18n-vars="${escapeHtml(JSON.stringify(vars))}"` : '';
        return `<${tag} data-i18n="${key}"${varsAttr}>${escapeHtml(this.t(key, vars))}</${tag}>`;
    }

    set(el, key, vars) {
        if (!el) return;
        el.dataset.i18n = key;
        if (vars) el.dataset.i18nVars = JSON.stringify(vars);
        else delete el.dataset.i18nVars;
        el.textContent = this.t(key, vars);
    }

    load(lang) {
        if (translations[lang] && 'convert_btn' in translations[lang]) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = `/static/js/i18n/${lang}.js`;
            script.onload = resolve;
            script.onerror = reject;
            document.head.appendChild(script);
        });
    }

    async setLanguage(lang) {
        if (!LANGUAGES.includes(lang)) return;
        await this.load(lang);
        this.currentLang = lang;
        try { localStorage.setItem('lang', lang); } catch (e) {}
        this.apply();
    }

    apply() {
        const lang = this.currentLang;
        const dict = translations?.[lang];
        if (!dict) return;

        document.documentElement.lang = lang;

        document.querySelectorAll('.lang-switch [data-lang]').forEach(btn => {
            const active = btn.dataset.lang === lang;
            btn.classList.toggle('active', active);
            btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        });

        document.querySelectorAll('[data-i18n]').forEach(el => {
            const key = el.getAttribute('data-i18n');
            const rawVars = el.getAttribute('data-i18n-vars');
            if (rawVars) {
                let vars = null;
                try { vars = JSON.parse(rawVars); } catch (e) {}
                el.textContent = this.t(key, vars);
                return;
            }
            const text = this.lookup(lang, key);
            if (text === undefined) return;
            if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
                el.placeholder = text;
            } else if (el.tagName === 'TITLE') {
                document.title = text;
            } else {
                el.innerHTML = text;
            }
        });

        document.querySelectorAll('[data-i18n-aria]').forEach(el => {
            const key = el.getAttribute('data-i18n-aria');
            if (dict[key]) el.setAttribute('aria-label', dict[key]);
        });

        document.querySelectorAll('[data-i18n-title]').forEach(el => {
            const key = el.getAttribute('data-i18n-title');
            if (dict[key]) el.setAttribute('title', dict[key]);
        });

        document.querySelectorAll('[data-i18n-alt]').forEach(el => {
            const key = el.getAttribute('data-i18n-alt');
            if (dict[key]) el.setAttribute('alt', dict[key]);
        });

        document.dispatchEvent(new CustomEvent('languagechange', { detail: { lang } }));
    }
}

const i18n = new I18n();
try {
    i18n.apply();
} finally {
    document.documentElement.classList.remove('i18n-pending');
}

document.querySelectorAll('.lang-switch [data-lang]').forEach(button => {
    button.addEventListener('click', () => i18n.setLanguage(button.dataset.lang));
});

const SIZE_UNITS = [[1073741824, 'GB', 2], [1048576, 'MB', 1], [1024, 'KB', 1], [1, 'B', 0]];

function formatBytes(bytes) {
    const [size, unit, digits] = SIZE_UNITS.find(([size]) => bytes >= size) || SIZE_UNITS[3];
    return `${(bytes / size).toLocaleString(i18n.currentLang, { maximumFractionDigits: digits })} ${unit}`;
}

function t(key, vars) {
    return i18n.t(key, vars);
}
