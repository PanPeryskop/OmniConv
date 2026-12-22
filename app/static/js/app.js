const systemDark = matchMedia('(prefers-color-scheme: dark)');

const OmniTheme = (() => {
    const KEY = 'theme-preference';
    const COLORS = { dark: '#000000', light: '#ffffff' };

    function chosen() {
        try {
            const value = localStorage.getItem(KEY);
            return value in COLORS ? value : 'system';
        } catch (e) {
            return 'system';
        }
    }

    function apply() {
        const theme = chosen() === 'system' ? (systemDark.matches ? 'dark' : 'light') : chosen();
        document.documentElement.setAttribute('data-theme', theme);
        document.querySelector('meta[name="theme-color"]').content = COLORS[theme];
        document.dispatchEvent(new CustomEvent('themechange'));
    }

    function choose(value) {
        try {
            if (value in COLORS) localStorage.setItem(KEY, value);
            else localStorage.removeItem(KEY);
        } catch (e) {}
        apply();
    }

    systemDark.addEventListener('change', apply);
    apply();
    return { chosen, choose, toggle: () => choose(document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark') };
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

document.getElementById('themeToggle')?.addEventListener('click', OmniTheme.toggle);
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
