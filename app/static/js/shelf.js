const OmniShelf = (() => {
    const links = [...document.querySelectorAll('.nav-link[data-takes], .sub-nav a[data-takes]')];
    let current = null;
    let held = [];

    const takes = (link, files) => files.every(file => link.dataset.takes.split(',').includes(`.${OmniFormats.extension(file.name)}`)) && (files.length === 1 || link.hasAttribute('data-many'));

    function address(href, name, files) {
        const url = new URL(href, location.href);
        ['file', 'held'].forEach(key => url.searchParams.delete(key));
        if (files.length) url.searchParams.set(name, files.map(file => file.id).join(','));
        return url.href;
    }

    function carry(event) {
        if (!current && !held.length) return;
        const link = event.currentTarget;
        const mine = current ? current() : [];
        const files = mine.length ? mine : held;
        link.href = address(link.href, files.length && takes(link, files) ? 'file' : 'held', files);
        history.replaceState(null, '', address(location.href, mine.length ? 'file' : 'held', files));
    }

    async function restore() {
        const ids = (new URLSearchParams(location.search).get('held') || '').split(',').filter(Boolean);
        if (!ids.length) return;
        history.replaceState(null, '', address(location.href, 'held', []));
        const found = await Promise.all(ids.map(id => OmniApi.request(`/api/files/${encodeURIComponent(id)}`).catch(() => null)));
        held = found.filter(Boolean).map(file => ({ id: file.file_id, name: file.filename }));
    }

    links.forEach(link => link.addEventListener('click', carry));
    OmniApi.keep(() => held.map(file => file.id));
    if (links.length) restore();

    return { hold: files => { current = files; } };
})();
