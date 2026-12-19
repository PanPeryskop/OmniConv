function toggleTheme() {
    const root = document.documentElement;
    const theme = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem('theme-preference', theme); } catch (e) {}
}

function toggleNav(force) {
    const nav = document.getElementById('navMenu');
    const open = typeof force === 'boolean' ? force : !nav.classList.contains('active');
    nav.classList.toggle('active', open);
    document.body.classList.toggle('nav-open', open);
    document.getElementById('hamburgerBtn').setAttribute('aria-expanded', open);
}

document.getElementById('themeToggle')?.addEventListener('click', toggleTheme);
document.getElementById('hamburgerBtn')?.addEventListener('click', () => toggleNav());
document.getElementById('navBackdrop')?.addEventListener('click', () => toggleNav(false));
document.addEventListener('keydown', e => { if (e.key === 'Escape') toggleNav(false); });
window.matchMedia('(min-width: 1280px)').addEventListener('change', e => { if (e.matches) toggleNav(false); });

function focusNext(element) {
    const current = document.activeElement;
    if (!current || current === document.body || !current.offsetParent || current.disabled) element.focus();
}
