(() => {
    if (!['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) return;
    const ADDRESS = '/api/settings/extensions';
    let question = null;

    async function answer(allow) {
        try {
            await OmniApi.post(ADDRESS, { allow });
            if (allow) Toast.success(t('extension_allowed'));
            document.dispatchEvent(new CustomEvent('extensionaccess'));
        } catch (error) {
            Toast.error(error.message);
        }
    }

    async function check() {
        if (document.hidden) return;
        const state = await OmniApi.request(ADDRESS).catch(() => null);
        if (!state?.waiting) {
            Toast.dismiss(question);
            question = null;
        } else if (!question?.isConnected) {
            question = Toast.ask(t('extension_wants_access'), [
                { label: t('settings_extension_allow'), primary: true, run: () => answer(true) },
                { label: t('extension_refuse'), run: () => answer(false) }
            ]);
        }
    }

    document.addEventListener('visibilitychange', check);
    window.addEventListener('focus', check);
    check();
})();
