const Toast = {
    durations: { success: 5000, info: 5000, warning: 9000, error: 12000 },
    limit: 4,
    icons: {
        success: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        error: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
        info: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
        warning: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>'
    },

    show(message, type = 'info', duration = this.durations[type] ?? 5000) {
        const container = document.getElementById('toastContainer');
        if (!container) return;
        const text = String(message ?? '');

        [...container.children].forEach(other => {
            if (other.dataset.type === type && other.querySelector('.toast-message').textContent === text) other.remove();
        });

        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.dataset.type = type;
        if (type === 'error') toast.setAttribute('role', 'alert');
        toast.innerHTML = `
            <span class="toast-icon">${this.icons[type] || this.icons.info}</span>
            <span class="toast-message"></span>
            <button type="button" class="toast-close">
                <svg viewBox="0 0 24 24" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
            </button>
        `;
        toast.querySelector('.toast-message').textContent = text;

        const close = toast.querySelector('.toast-close');
        close.setAttribute('aria-label', t('close'));
        close.dataset.i18nAria = 'close';
        close.addEventListener('click', () => this.dismiss(toast));
        container.appendChild(toast);

        [...container.children].slice(0, -this.limit).forEach(other => other.remove());
        if (duration > 0) this.expire(toast, duration);
        return toast;
    },

    expire(toast, duration) {
        let timer = null;
        const start = () => {
            clearTimeout(timer);
            timer = setTimeout(() => this.dismiss(toast), duration);
        };
        ['pointerenter', 'focusin'].forEach(name => toast.addEventListener(name, () => clearTimeout(timer)));
        ['pointerleave', 'focusout'].forEach(name => toast.addEventListener(name, start));
        start();
    },

    ask(message, actions) {
        const toast = this.show(message, 'warning', 0);
        const row = document.createElement('div');
        row.className = 'toast-actions';
        row.append(...actions.map(({ label, primary, run }) => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = `btn btn-small ${primary ? 'btn-primary' : 'btn-ghost'}`;
            button.textContent = label;
            button.addEventListener('click', () => {
                this.dismiss(toast);
                run();
            });
            return button;
        }));
        toast.append(row);
        return toast;
    },

    retry(message, run) {
        return this.ask(message, [{ label: t('cancel'), run: () => null }, { label: t('try_again'), primary: true, run }]);
    },

    dismiss(toast) {
        if (!toast || toast.classList.contains('removing')) return;
        toast.classList.add('removing');
        toast.addEventListener('animationend', () => toast.remove());
        setTimeout(() => toast.remove(), 1000);
    },

    success(msg, dur) { return this.show(msg, 'success', dur); },
    error(msg, dur) { return this.show(msg, 'error', dur); },
    info(msg, dur) { return this.show(msg, 'info', dur); },
    warning(msg, dur) { return this.show(msg, 'warning', dur); }
};
