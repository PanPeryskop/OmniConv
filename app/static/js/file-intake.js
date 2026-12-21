const OmniIntake = (() => {
    const ARCHIVE = /\.(zip|tar|tgz|tar\.gz|gz)$/i;

    function init({ zone, input, onFiles }) {
        const take = files => { if (files.length) onFiles([...files]); };
        const carriesFiles = event => [...(event.dataTransfer?.types || [])].includes('Files');

        document.addEventListener('dragover', event => {
            if (!carriesFiles(event)) return;
            event.preventDefault();
            zone.classList.add('dragging');
        });
        document.addEventListener('dragleave', event => { if (!event.relatedTarget) zone.classList.remove('dragging'); });
        document.addEventListener('drop', event => {
            zone.classList.remove('dragging');
            if (!carriesFiles(event)) return;
            event.preventDefault();
            take(event.dataTransfer.files);
        });
        input.addEventListener('change', () => {
            const files = [...input.files];
            input.value = '';
            take(files);
        });
        document.addEventListener('paste', event => {
            if (['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
            const files = [...(event.clipboardData?.files || [])];
            if (!files.length) return;
            event.preventDefault();
            take(files);
        });
    }

    return { init, isArchive: name => ARCHIVE.test(name) };
})();
