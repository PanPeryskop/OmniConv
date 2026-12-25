const OmniAbilities = (() => {
    const number = value => value.toLocaleString(i18n.currentLang, { maximumFractionDigits: 1 });
    const usable = answer => ['ready', 'limited'].includes(answer.state);

    function sentence(answer) {
        const text = document.createElement('span');
        text.className = 'settings-hint';
        i18n.set(text, answer.text, answer.details);
        return text;
    }

    function link(offer) {
        const button = document.createElement('a');
        button.href = offer.url;
        button.target = '_blank';
        button.rel = 'noopener noreferrer';
        if (offer.gb) i18n.set(button, 'ability_do_get_model_size', { size: number(offer.gb) });
        else i18n.set(button, `ability_do_${offer.kind}`);
        return button;
    }

    async function startStudio(button, onDone) {
        button.disabled = true;
        i18n.set(button, 'ability_starting_lm');
        try {
            await OmniApi.post('/api/abilities/start-lm');
            onDone();
        } catch (error) {
            Toast.error(error.message);
            button.disabled = false;
            i18n.set(button, 'ability_do_start_lm');
        }
    }

    async function download(button, offer, onDone) {
        const model = OmniSpeech.model(offer.name);
        const stop = event => {
            event.stopImmediatePropagation();
            button.disabled = true;
            model.cancel(button.dataset.job).catch(error => Toast.error(error.message));
        };
        button.disabled = true;
        try {
            const done = await model.ready(progress => i18n.set(button, 'ability_do_cancel', { progress }), id => {
                button.dataset.job = id;
                button.disabled = false;
                i18n.set(button, 'ability_do_cancel', { progress: 0 });
                button.addEventListener('click', stop, true);
            });
            if (done) return onDone();
        } catch (error) {
            if (error.code !== 'err_cancelled') Toast.error(t(error.code && error.code in translations.en ? error.code : 'err_generic', error.details));
        }
        button.removeEventListener('click', stop, true);
        button.disabled = false;
        i18n.set(button, 'ability_do_download', { size: OmniSpeech.size(offer.size) });
    }

    function action(answer, onDone) {
        const { offer } = answer;
        if (!offer) return null;
        const button = offer.url ? link(offer) : document.createElement('button');
        button.className = 'btn btn-outline';
        if (offer.url) return button;
        button.type = 'button';
        if (offer.kind === 'start_lm') {
            i18n.set(button, 'ability_do_start_lm');
            button.addEventListener('click', () => startStudio(button, onDone));
        } else {
            i18n.set(button, 'ability_do_download', { size: OmniSpeech.size(offer.size) });
            button.addEventListener('click', () => download(button, offer, onDone));
        }
        return button;
    }

    function row(answer, onDone, tag = 'div') {
        const item = document.createElement(tag);
        item.className = 'settings-row ability-row';
        item.dataset.ability = answer.id;
        item.dataset.state = answer.state;
        const about = document.createElement('div');
        const title = document.createElement('strong');
        i18n.set(title, `ability_${answer.id}`);
        about.append(title, sentence(answer));
        item.append(about);
        const button = action(answer, onDone);
        if (button) item.append(button);
        return item;
    }

    function notice(box, answers, onDone) {
        box.classList.toggle('hidden', !answers.length);
        const title = document.createElement('strong');
        i18n.set(title, 'needs_title');
        const seen = new Set();
        const rows = answers.map(answer => {
            const offer = answer.offer && JSON.stringify(answer.offer);
            const again = offer && seen.has(offer);
            seen.add(offer);
            return row(again ? { ...answer, offer: null } : answer, onDone);
        });
        const hint = document.createElement('p');
        hint.className = 'settings-hint';
        if (answers.length && !answers.some(answer => answer.offer) && answers.some(answer => answer.state !== 'unavailable')) i18n.set(hint, 'needs_on_computer');
        box.replaceChildren(...(answers.length ? [title, ...rows, hint] : []));
    }

    return { usable, row, notice };
})();
