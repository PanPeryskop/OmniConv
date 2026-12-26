(() => {
    const $ = id => document.getElementById(id);
    const area = $('toolsArea');
    const formats = area.dataset.formats.split(',');
    const forms = area.dataset.forms.split(',');
    const NONE = '';
    const state = { form: null, profile: null, flat: false };

    $('stepsOptions').append($('formOptions').content.cloneNode(true));
    i18n.apply();

    const candidates = () => (runner?.files() || []).filter(file => forms.includes(OmniFormats.extension(file.name)));
    const form = () => candidates().find(file => file === state.form) || candidates()[0];

    function paintFiles() {
        const [chosen, found] = [form(), candidates()];
        const names = found.map(file => file.name).join('\n');
        if ($('formFile').dataset.names !== names) {
            $('formFile').dataset.names = names;
            $('formFile').replaceChildren(...found.map((file, index) => new Option(file.name, index)));
        }
        $('formFile').value = String(found.indexOf(chosen));
        $('formResult').classList.toggle('hidden', Boolean(chosen) && OmniFormats.extension(chosen.name) === 'docx');
        const others = runner.files().length - (chosen ? 1 : 0);
        i18n.set($('formSources'), !chosen ? 'forms_need_form' : others ? 'forms_sources' : 'forms_no_sources', { count: others });
    }

    function paintPeople(people) {
        const list = $('formProfile');
        if (!list) return;
        const chosen = state.profile ?? people[0]?.id ?? NONE;
        list.replaceChildren(new Option(t(people.length ? 'forms_details_none' : 'forms_details_empty'), NONE), ...people.map(person => new Option(OmniDetails.title(person), person.id)));
        state.profile = people.some(person => person.id === chosen) ? chosen : people[0]?.id ?? NONE;
        list.value = state.profile;
        state.people = people;
    }

    const loadPeople = () => OmniDetails.load().then(paintPeople).catch(error => { paintPeople([]); Toast.error(error.message); });

    let runner = null;
    runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: () => (form() ? ['form'] : []),
        onFiles: () => runner && paintFiles(),
        uploadPath: () => '/api/forms/upload',
        job: {
            view: 'formsDone',
            run: async (fileIds, onStart, onProgress) => {
                const file = form().id;
                const { job_id: jobId } = await OmniApi.post('/api/forms/fill', { file_id: file, source_ids: fileIds.filter(id => id !== file), profile: state.profile || '', flat: state.flat, ui_language: i18n.currentLang });
                onStart(jobId);
                OmniJobs.refresh();
                const done = await OmniApi.waitForJob(jobId, (progress, queued, data) => onProgress({ progress, queued, phase: data?.phase?.startsWith('forms_') && data.phase }));
                const id = done.reviews[0].id;
                const { items } = await OmniApi.request(`/api/reviews/${encodeURIComponent(id)}`);
                return { review_id: id, fields: items.length, filled: items.filter(item => item.value).length };
            },
            show: result => {
                i18n.set($('formsCount'), 'forms_count', { count: result.fields, filled: result.filled });
                $('formsReview').href = `/review/${encodeURIComponent(result.review_id)}`;
                $('formsReview').focus();
                OmniJobs.refresh();
            }
        }
    });

    $('formFile').addEventListener('change', () => { state.form = candidates()[Number($('formFile').value)]; paintFiles(); });
    $('formResult').addEventListener('click', event => {
        const button = event.target.closest('[data-flat]');
        if (!button) return;
        state.flat = button.dataset.flat === 'true';
        $('formResult').querySelectorAll('[data-flat]').forEach(other => {
            other.classList.toggle('active', other === button);
            other.setAttribute('aria-checked', other === button);
        });
    });
    if ($('formProfile')) {
        $('formProfile').addEventListener('change', () => { state.profile = $('formProfile').value; });
        $('formDetails').addEventListener('click', () => OmniDetails.open(state.profile));
        OmniDetails.onSaved(people => { if (!state.profile) state.profile = null; paintPeople(people); });
        loadPeople();
        document.addEventListener('languagechange', () => paintPeople(state.people || []));
    }
    runner.refresh();
})();
