(() => {
    const running = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
    const apple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const row = document.getElementById('installRow');
    const buttons = document.querySelectorAll('[data-install]');
    const navButton = document.getElementById('navInstall');
    let prompt = null;
    let network = null;

    function hint() {
        const url = network?.install_url;
        if (network?.local) return url ? ['install_phone', { url }] : ['install_needs_https', { port: location.port || 5000 }];
        if (prompt) return ['install_ready'];
        if (apple) return ['install_apple'];
        if (window.isSecureContext) return ['install_menu'];
        return url ? ['install_other_address', { url }] : ['install_needs_https', { port: location.port || 5000 }];
    }

    function render() {
        buttons.forEach(button => button.classList.toggle('hidden', !prompt));
        navButton?.classList.toggle('hidden', !prompt || !network || network.local);
        if (!row || !network) return;
        const url = network.install_url;
        row.classList.toggle('hidden', running);
        i18n.set(document.getElementById('installHint'), ...hint());
        document.getElementById('installQrToggle').classList.toggle('hidden', !(network.local && url));
        const open = document.getElementById('installOpen');
        open.classList.toggle('hidden', network.local || window.isSecureContext || apple || !url);
        if (url) open.href = url;
    }

    async function install() {
        const shown = prompt;
        if (!shown) return;
        prompt = null;
        render();
        shown.prompt();
        await shown.userChoice;
    }

    function toggleQr() {
        const box = document.getElementById('installQr');
        box.classList.toggle('hidden');
        if (box.childElementCount) return;
        loadScript('qr').then(() => new QRCode(box, { text: network.install_url, width: 180, height: 180 })).catch(() => Toast.error(t('err_connection')));
    }

    window.addEventListener('beforeinstallprompt', event => {
        event.preventDefault();
        prompt = event;
        render();
        if (!network) OmniNetwork.load().catch(() => null);
    });
    window.addEventListener('appinstalled', () => {
        prompt = null;
        render();
        Toast.success(t('install_done'));
    });
    buttons.forEach(button => button.addEventListener('click', install));
    document.getElementById('installQrToggle')?.addEventListener('click', toggleQr);
    OmniNetwork.subscribe(state => { network = state; render(); });
})();
