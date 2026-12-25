const OmniCheckFile = (() => {
    const GROUPS = ['who', 'hidden', 'talk', 'active'];
    const TOLD = ['gps', 'versions'];
    const MOST_NAMED = 4;
    const COMPANY_LIMIT = 10 * 1024 * 1024;
    const MAIL_LIMIT = 18 * 1024 * 1024;
    const PAGE_WIDTH = 1000;
    const SMALLER = ['pdf', 'picture'];

    const known = key => key in translations.en;

    function make(tag, name = '', text = '') {
        const element = document.createElement(tag);
        if (name) element.className = name;
        if (text) element.textContent = text;
        return element;
    }

    function inside(text) {
        if (i18n.currentLang === 'de' && !/^\p{L}+ \p{Lu}/u.test(text)) return text;
        return text.charAt(0).toLowerCase() + text.slice(1);
    }

    function summary({ kinds }) {
        const seen = kind => kind.kind === 'fields' && !kind.items.some(item => item.label === 'unseen_field');
        const secret = kinds.filter(kind => (kind.group !== 'who' || TOLD.includes(kind.kind)) && !seen(kind));
        const told = secret.length ? secret : kinds;
        if (!told.length) return t('check_sum_none');
        const names = told.map(kind => inside(t(`check_kind_${kind.kind}`)));
        const shown = names.slice(0, MOST_NAMED).join(', ');
        const rest = names.length - MOST_NAMED;
        return t(secret.length ? 'check_sum_hidden' : 'check_sum_who', { list: rest > 0 ? `${shown} ${t('check_and_more', { count: rest })}` : shown });
    }

    function place(kind, item) {
        const parts = [];
        if (item.page !== undefined) parts.push(t('check_place_page', { page: item.page + 1 }));
        for (const name of ['slide', 'sheet', 'cell', 'columns', 'near']) if (item[name]) parts.push(t(`check_place_${name}`, { [name]: item[name] }));
        if (item.rows) parts.push(t(kind === 'pivot' ? 'check_place_records' : 'check_place_rows', { rows: item.rows }));
        return parts;
    }

    function preview(file, item, button) {
        const old = button.nextElementSibling;
        if (old) {
            old.remove();
            return button.setAttribute('aria-expanded', 'false');
        }
        const figure = make('figure', 'check-page');
        const image = make('img');
        image.alt = t('check_page_picture', { page: item.page + 1 });
        image.src = `/api/check/page/${encodeURIComponent(file.id)}/${item.page}?w=${PAGE_WIDTH}`;
        image.addEventListener('load', () => {
            if (!item.box) return;
            const [x0, y0, x1, y1] = item.box;
            const mark = make('i');
            Object.assign(mark.style, { left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` });
            figure.append(mark);
        });
        image.addEventListener('error', () => figure.replaceChildren(make('span', 'check-item', t('err_check_failed'))));
        figure.append(image);
        button.after(figure);
        button.setAttribute('aria-expanded', 'true');
    }

    function row(file, kind, item) {
        const line = make('li');
        const paged = item.page !== undefined;
        const box = make(paged ? 'button' : 'div', 'check-item');
        const label = item.label && known(`check_label_${item.label}`) ? t(`check_label_${item.label}`, { share: item.share, count: item.number }) : '';
        const about = [item.quote && label, item.name, item.author, ...place(kind, item)].filter(Boolean).join(' · ');
        box.append(make('span', '', item.quote || label || t(`check_kind_${kind}`)));
        if (about) box.append(make('small', '', about));
        if (paged) {
            box.type = 'button';
            box.setAttribute('aria-expanded', 'false');
            box.addEventListener('click', () => preview(file, item, box));
        }
        line.append(box);
        return line;
    }

    function details(file, kind, items, more, title) {
        const box = make('details');
        box.append(make('summary', '', title));
        const rows = make('ul', 'check-items');
        rows.append(...items.map(item => row(file, kind, item)));
        box.append(rows);
        if (more > 0) box.append(make('p', 'option-hint', t('check_more_items', { count: more })));
        return box;
    }

    function wayChoice(file, kind, onChange) {
        const label = make('label', 'check-way');
        const select = make('select', 'select-input');
        select.append(...kind.ways.map(way => new Option(t(`check_way_${way}`), way)));
        select.value = file.ways[kind.kind] || kind.ways[0];
        select.addEventListener('change', () => {
            file.ways[kind.kind] = select.value;
            onChange();
        });
        label.append(make('span', '', t('check_way_label')), select);
        return label;
    }

    function kindRow(file, kind, onChange) {
        const box = make('div', 'check-kind');
        box.dataset.kind = kind.kind;
        const pick = make('label', 'check-pick');
        const input = make('input');
        input.type = 'checkbox';
        input.checked = file.chosen.has(kind.kind);
        input.disabled = kind.kind === 'versions';
        const words = make('span');
        words.append(make('strong', '', kind.count > 1 ? `${t(`check_kind_${kind.kind}`)} (${kind.count.toLocaleString(i18n.currentLang)})` : t(`check_kind_${kind.kind}`)), make('small', '', t(`check_about_${kind.kind}`)));
        pick.append(input, words);
        const more = make('div', 'check-more');
        if (kind.warning) more.append(make('p', 'check-warning', t(`check_warn_${kind.warning}`, { count: kind.used })));
        if (kind.charts) more.append(make('p', 'check-warning', t('check_warn_charts', { count: kind.charts })));
        if (kind.xfa) more.append(make('p', 'check-warning', t('check_warn_xfa')));
        const way = kind.ways.length > 1 ? wayChoice(file, kind, onChange) : null;
        if (way) {
            way.classList.toggle('hidden', !input.checked);
            more.append(way);
        }
        if (kind.items.length) {
            const about = details(file, kind.kind, kind.items, kind.more, t('check_where'));
            about.querySelector('summary').setAttribute('aria-label', `${t('check_where')}: ${t(`check_kind_${kind.kind}`)}`);
            more.append(about);
        }
        input.addEventListener('change', () => {
            if (input.checked) file.chosen.add(kind.kind);
            else file.chosen.delete(kind.kind);
            way?.classList.toggle('hidden', !input.checked);
            onChange();
        });
        box.append(pick, more);
        return box;
    }

    function link(key, url) {
        const element = make('a', '', t(key));
        element.href = url;
        return element;
    }

    function names(file, redraw) {
        const box = make('div', 'check-names');
        if (file.names) {
            const found = file.names;
            if (!found.count) box.append(make('p', '', t('check_names_none')));
            else box.append(details(file, 'names', found.names, found.count - found.names.length, `${t('check_names_found')} (${found.count})`), make('p', '', t('check_names_limit')));
            return box;
        }
        const button = make('button', 'btn btn-secondary', t('check_names_find'));
        button.type = 'button';
        const status = make('p', '', t('check_names_hint'));
        status.setAttribute('aria-live', 'polite');
        button.addEventListener('click', async () => {
            button.disabled = true;
            const progress = value => { status.textContent = t('check_names_working', { progress: Math.round(value || 0) }); };
            progress(0);
            try {
                file.names = await OmniApi.task('/api/check/names', { file_id: file.id }, { onProgress: data => progress(data.progress) });
                redraw();
            } catch (error) {
                button.disabled = false;
                status.textContent = error.message;
            }
        });
        box.append(button, status);
        return box;
    }

    function info(file, abilities, redraw) {
        const { family, numbers, size, unchecked, has_text: hasText } = file.result;
        const box = make('section', 'check-info');
        box.append(make('h3', '', t('check_info')));
        numbers.forEach(entry => box.append(details(file, 'numbers', entry.items, entry.count - entry.items.length, `${t(`check_number_${entry.kind}`)} (${entry.count})`)));
        if (numbers.length) {
            const hint = make('p', '', `${t('check_info_numbers_hint')} `);
            if (family === 'pdf') hint.append(link('check_hide_link', `/pdf?tool=hide&file=${encodeURIComponent(file.id)}`));
            box.append(hint);
        }
        if (hasText && ['ready', 'limited'].includes(abilities.model?.state)) box.append(names(file, redraw));
        const limit = size > MAIL_LIMIT ? 'check_size_big' : size > COMPANY_LIMIT ? 'check_size_ten' : '';
        const weight = make('p', '', `${t('check_size', { size: formatBytes(size) })} ${limit ? t(limit) : ''} `);
        if (limit && SMALLER.includes(family)) weight.append(link('check_size_link', `/compress?file=${encodeURIComponent(file.id)}`));
        const skipped = unchecked.map(({ code, count }) => t(`check_${code}`, { count }));
        box.append(weight, make('p', '', t('check_checked', { list: t(`check_scope_${family}`) })), make('p', '', t('check_unchecked', { list: [...skipped, t(`check_limits_${family}`)].join(', ') })));
        return box;
    }

    function passwordForm(file, retry) {
        const form = make('form', 'check-password');
        const input = make('input', 'text-input');
        input.type = 'password';
        input.autocomplete = 'off';
        input.required = true;
        input.setAttribute('aria-label', t('check_password_label'));
        const button = make('button', 'btn btn-primary', t('check_open'));
        form.append(input, button);
        form.addEventListener('submit', async event => {
            event.preventDefault();
            button.disabled = true;
            await retry(file, input.value);
        });
        return form;
    }

    function draw(file, { abilities, onChange, retry }) {
        const card = make('article', 'panel check-file');
        const redraw = () => card.replaceWith(draw(file, { abilities, onChange, retry }));
        const title = make('p', 'check-summary');
        title.tabIndex = -1;
        card.append(make('h2', 'check-name', file.name), title);
        if (file.error) {
            const locked = ['err_pdf_password', 'err_pdf_wrong_password'].includes(file.error.key);
            title.textContent = locked ? t(file.error.key === 'err_pdf_password' ? 'check_password' : 'check_password_wrong') : t('check_failed', { reason: file.error.key ? t(file.error.key, file.error.vars) : file.error.message });
            if (locked) card.append(passwordForm(file, retry));
            return card;
        }
        title.textContent = summary(file.result);
        file.result.warnings.forEach(code => card.append(make('p', 'check-warning', t(`check_${code}`))));
        GROUPS.forEach(group => {
            const kinds = file.result.kinds.filter(kind => kind.group === group);
            if (!kinds.length) return;
            const box = make('fieldset', 'check-group');
            box.append(make('legend', '', t(`check_group_${group}`)), ...kinds.map(kind => kindRow(file, kind, onChange)));
            card.append(box);
        });
        card.append(info(file, abilities, redraw));
        return card;
    }

    function choices(file) {
        if (!file.result) return {};
        return Object.fromEntries(file.result.kinds.filter(kind => file.chosen.has(kind.kind)).map(kind => [kind.kind, file.ways[kind.kind] || kind.ways[0]]));
    }

    return { choices, draw };
})();
