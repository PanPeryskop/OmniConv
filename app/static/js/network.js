const OmniNetwork = (() => {
    const listeners = [];
    let state = null;

    async function load() {
        state = await OmniApi.request('/api/network');
        if (state.local) state = await OmniApi.post('/api/network', {});
        listeners.forEach(listener => listener(state));
        return state;
    }

    async function update(changes) {
        state = await OmniApi.post('/api/network', changes);
        listeners.forEach(listener => listener(state));
        return state;
    }

    function connectUrl(current) {
        return current?.url && current.code ? `${current.url}/connect#code=${encodeURIComponent(current.code)}` : null;
    }

    return { load, update, connectUrl, subscribe: listener => listeners.push(listener), get: () => state };
})();

(() => {
    const modal = document.getElementById('mobileModal');
    if (!modal) return;
    const el = name => modal.querySelector(`[data-net="${name}"]`);
    const opener = document.getElementById('mobileConnectBtn');

    function render(state) {
        const url = OmniNetwork.connectUrl(state);
        el('on').classList.toggle('hidden', !url);
        el('off').classList.toggle('hidden', Boolean(url));
        el('qr').replaceChildren();
        if (!url) return;
        const box = document.createElement('div');
        el('qr').append(box);
        loadScript('qr').then(() => new QRCode(box, { text: url, width: 180, height: 180 })).catch(() => Toast.error(t('err_connection')));
        el('url').textContent = state.url;
        el('code').textContent = state.code;
    }

    async function run(action, message) {
        const buttons = modal.querySelectorAll('button');
        buttons.forEach(button => { button.disabled = true; });
        try {
            await action();
            if (message) Toast.success(t(message));
        } catch (error) {
            Toast.error(error.message);
        } finally {
            buttons.forEach(button => { button.disabled = false; });
        }
    }

    function close() {
        modal.classList.add('hidden');
        opener?.focus();
    }

    async function open() {
        modal.classList.remove('hidden');
        modal.querySelector('.modal-close').focus();
        await run(OmniNetwork.load);
    }

    OmniNetwork.subscribe(render);
    opener?.addEventListener('click', open);
    modal.querySelector('.modal-close').addEventListener('click', close);
    modal.addEventListener('click', e => { if (e.target === modal) close(); });
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && !modal.classList.contains('hidden')) close();
    });
    el('enable').addEventListener('click', () => run(() => OmniNetwork.update({ enabled: true })));
    el('disable').addEventListener('click', () => run(() => OmniNetwork.update({ enabled: false }), 'network_disabled'));
    el('rotate').addEventListener('click', () => run(() => OmniNetwork.update({ rotate: true }), 'network_code_changed'));
    window.openPhoneDialog = open;
})();
