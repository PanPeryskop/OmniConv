const systemDark = matchMedia('(prefers-color-scheme: dark)');

const OmniTheme = (() => {
    const KEY = 'theme-preference';
    const COLOUR_KEY = 'colour-preference';
    const MODES = ['dark', 'light'];
    const root = document.documentElement;
    const sheet = new CSSStyleSheet();
    let mode = read(KEY);
    let colour = saved();

    function read(key) {
        try {
            return localStorage.getItem(key);
        } catch (e) {
            return null;
        }
    }

    function write(key, value) {
        try {
            if (value) localStorage.setItem(key, value);
            else localStorage.removeItem(key);
        } catch (e) {}
    }

    function saved() {
        try {
            const { name } = JSON.parse(read(COLOUR_KEY));
            return OmniPalette.known(name) ? name : 'graphite';
        } catch (e) {
            return 'graphite';
        }
    }

    const chosen = () => (MODES.includes(mode) ? mode : 'system');
    const shown = () => (chosen() === 'system' ? (systemDark.matches ? 'dark' : 'light') : mode);

    function apply() {
        sheet.replaceSync(OmniPalette.css(colour));
        document.adoptedStyleSheets = [sheet];
        root.setAttribute('data-theme', shown());
        document.querySelector('meta[name="theme-color"]').content = getComputedStyle(root).getPropertyValue('--bg-primary').trim();
        document.dispatchEvent(new CustomEvent('themechange'));
    }

    function choose(value, source) {
        mode = MODES.includes(value) ? value : null;
        write(KEY, mode);
        OmniMotion.spread(source, apply);
    }

    function paint(value, source) {
        if (!OmniPalette.known(value)) return;
        colour = value;
        const css = OmniPalette.css(value);
        write(COLOUR_KEY, css && JSON.stringify({ name: value, css }));
        OmniMotion.spread(source, apply);
    }

    addEventListener('storage', event => {
        if (![KEY, COLOUR_KEY, null].includes(event.key)) return;
        mode = read(KEY);
        colour = saved();
        apply();
    });
    systemDark.addEventListener('change', apply);
    apply();
    return { chosen, choose, paint, colour: () => colour, toggle: source => choose(shown() === 'dark' ? 'light' : 'dark', source) };
})();

['omni_history', 'omniconv_history'].forEach(key => { try { localStorage.removeItem(key); } catch (e) {} });

['dragover', 'drop'].forEach(name => window.addEventListener(name, event => {
    if (event.defaultPrevented || event.target.closest?.('input, textarea, [contenteditable="true"]')) return;
    event.preventDefault();
    if (name === 'dragover') event.dataTransfer.dropEffect = 'none';
}));

function toggleNav(force) {
    const nav = document.getElementById('navMenu');
    const open = typeof force === 'boolean' ? force : !nav.classList.contains('active');
    nav.classList.toggle('active', open);
    document.body.classList.toggle('nav-open', open);
    document.getElementById('hamburgerBtn').setAttribute('aria-expanded', open);
}

document.getElementById('themeToggle')?.addEventListener('click', event => OmniTheme.toggle(event.currentTarget));
document.getElementById('hamburgerBtn')?.addEventListener('click', () => toggleNav());
document.getElementById('navBackdrop')?.addEventListener('click', () => toggleNav(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape') toggleNav(false); });
window.matchMedia('(min-width: 1280px)').addEventListener('change', e => { if (e.matches) toggleNav(false); });

function focusNext(element) {
    const current = document.activeElement;
    if (!current || current === document.body || !current.offsetParent || current.disabled) element.focus();
}

function showCurrentTab() {
    const tab = document.querySelector('.sub-nav .active');
    if (tab) tab.parentElement.scrollLeft = tab.offsetLeft - tab.parentElement.offsetLeft - (tab.parentElement.clientWidth - tab.offsetWidth) / 2;
}

showCurrentTab();
document.addEventListener('languagechange', showCurrentTab);
