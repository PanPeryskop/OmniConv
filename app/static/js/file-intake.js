const OmniIntake = (() => {
    const ARCHIVE = /\.(zip|tar|tgz|gz|tbz2|bz2|txz|xz)$/i;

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

    async function recognize(file) {
        const EDGE = 65536;
        const form = new FormData();
        form.append('name', file.name);
        form.append('start', file.slice(0, EDGE), 'start');
        form.append('end', file.slice(-EDGE), 'end');
        const { name } = await OmniApi.send('/api/recognize', form);
        Toast.info(t('file_opened_as', { file: file.name, name }));
        return new File([file], name, { type: file.type, lastModified: file.lastModified });
    }

    return { init, recognize, isArchive: name => ARCHIVE.test(name) };
})();
