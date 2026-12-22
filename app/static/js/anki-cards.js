const AnkiCards = host => {
    const { $, ACTIONS, DELETE_ICON, PAGE_SIZE, busy, els, errorText, invalid, placeText, save, state, view } = host;

    function sourceText(card) {
        if (!card.source?.file) return t('anki_source_own');
        const place = placeText(card.source) ? `${card.source.file}, ${placeText(card.source)}` : card.source.file;
        return t('anki_source', { source: card.source.chapter ? `${place} · ${card.source.chapter}` : place });
    }

    function fieldsOf(card) {
        if (card.type === 'occlusion') return [['front', 'anki_cover_name'], ['back', 'anki_cover_extra']];
        return card.type === 'cloze' ? [['text', 'anki_cloze_text']] : [['front', 'anki_front'], ['back', 'anki_back_side']];
    }

    const fold = text => String(text || '').toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/ł/g, 'l');
    const isOwn = card => !card.source?.file;
    const chaptersOf = () => [...new Set(state.cards.map(card => card.source?.chapter).filter(Boolean))];

    function similarGroups() {
        const cards = new Map(state.cards.map(card => [card.id, card]));
        return state.similar.map(ids => ids.map(id => cards.get(id)).filter(Boolean)).filter(group => group.length > 1);
    }

    function filterCards(filter) {
        if (filter === 'new') return state.cards.filter(card => card.fresh);
        if (filter === 'key') return state.cards.filter(card => card.weight === 3);
        if (filter === 'check') return state.cards.filter(card => card.visual || card.weak);
        if (filter === 'own') return state.cards.filter(isOwn);
        if (filter === 'similar') return similarGroups().flat();
        if (filter.startsWith('chapter:')) return state.cards.filter(card => card.source?.chapter === filter.slice(8));
        return state.cards;
    }

    function visibleCards() {
        const query = fold(view.query.trim());
        const cards = filterCards(view.filter);
        if (!query) return cards;
        return cards.filter(card => fold([card.front, card.back, AnkiMath.withoutGaps(card.text || '')].join('\n')).includes(query));
    }

    function resetView() {
        Object.assign(view, { query: '', filter: 'all', page: 0, openId: null });
        els.search.value = '';
    }

    function renderToolbar() {
        const options = [['all', t('anki_filter_all', { count: state.cards.length })]];
        for (const kind of ['new', 'similar', 'key', 'check', 'own']) {
            const count = filterCards(kind).length;
            if (count) options.push([kind, t(`anki_filter_${kind}`, { count })]);
        }
        const chapters = chaptersOf();
        if (chapters.length > 1) chapters.forEach(title => options.push([`chapter:${title}`, `${title} (${filterCards(`chapter:${title}`).length})`]));
        if (!options.some(([value]) => value === view.filter)) view.filter = 'all';
        els.filter.innerHTML = options.map(([value, label]) => `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`).join('');
        els.filter.value = view.filter;
        els.toolbar.classList.toggle('hidden', state.cards.length < 6 && !view.query);
    }

    function renderPagers(total) {
        const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
        const from = view.page * PAGE_SIZE + 1;
        const range = t('anki_page_range', { from, to: Math.min(total, from + PAGE_SIZE - 1), total });
        const button = (step, key, path, disabled) => `<button type="button" class="icon-btn" data-page-step="${step}" aria-label="${escapeHtml(t(key))}" title="${escapeHtml(t(key))}" ${disabled ? 'disabled' : ''}><svg viewBox="0 0 24 24"><path d="${path}"/></svg></button>`;
        const html = pages < 2 || state.mode === 'preview' ? '' : button(-1, 'anki_page_prev', 'M15 18l-6-6 6-6', !view.page) + `<span>${escapeHtml(range)}</span>` + button(1, 'anki_page_next', 'M9 18l6-6-6-6', view.page === pages - 1);
        els.pagers.forEach(pager => { pager.innerHTML = html; });
    }

    function summaryHtml(card) {
        const rich = text => AnkiMath.html(text, { flat: true });
        if (card.type === 'occlusion') return [rich(card.front || t('anki_cover_title')), escapeHtml(card.boxes.map(item => item.text).filter(Boolean).join(', '))];
        if (card.type !== 'cloze') return [rich(card.front), rich(card.back)];
        return [rich(card.text), ''];
    }

    const sourceOf = id => state.sources.find(source => source.file_id === id);
    const pictured = source => source && ['pdf', 'image'].includes(source.kind);

    function pictureSource(card) {
        const own = sourceOf(card.source?.file_id);
        return pictured(own) ? own : isOwn(card) ? state.sources.find(pictured) : null;
    }

    function quoteHtml(card) {
        const page = /^https?:\/\//i.test(card.source?.url || '') ? card.source.url : '';
        const source = page ? `<a href="${escapeHtml(page)}" target="_blank" rel="noopener noreferrer">${escapeHtml(sourceText(card))}</a>` : escapeHtml(sourceText(card));
        const open = sourceOf(card.source?.file_id) ? `<button type="button" class="anki-link" data-place>${escapeHtml(t('anki_show_place'))}</button>` : '';
        return `<div class="anki-card-source"><p>${source} ${open}</p>${card.quote ? `<blockquote ${open ? 'data-place' : ''}>${escapeHtml(card.quote)}</blockquote>` : ''}${card.visual ? `<p class="anki-warning">${escapeHtml(t('anki_visual_warning'))}</p>` : ''}</div>`;
    }

    const coveredHtml = (card, name) => `<span class="anki-covered"><img src="${escapeHtml(AnkiPages.cropUrl(card.image, 900))}" alt="${escapeHtml(t('anki_image_alt'))}">${AnkiPages.coversHtml(card.boxes, name)}</span>`;

    function imageHtml(card) {
        if (!card.image) return '';
        if (card.type === 'occlusion') {
            return `<figure class="anki-figure">${coveredHtml(card)}<figcaption><button type="button" class="btn btn-ghost btn-small" data-cover-edit>${escapeHtml(t('anki_cover_edit'))}</button></figcaption></figure>`;
        }
        const sides = ['front', 'back'].map(side => `<button type="button" data-side="${side}" aria-pressed="${card.image.side === side}">${escapeHtml(t(`anki_image_${side}`))}</button>`).join('');
        return `
            <figure class="anki-figure">
                <img src="${escapeHtml(AnkiPages.cropUrl(card.image))}" alt="${escapeHtml(t('anki_image_alt'))}">
                <figcaption>
                    ${card.type === 'basic' ? `<span class="segmented" role="group" aria-label="${escapeHtml(t('anki_image_side'))}">${sides}</span>` : ''}
                    <button type="button" class="btn btn-ghost btn-small" data-image-remove>${escapeHtml(t('anki_image_remove'))}</button>
                </figcaption>
            </figure>
        `;
    }

    function actionsHtml(card) {
        if (card.type === 'occlusion') return '';
        const working = busy.get(card.id);
        const actions = card.quote ? ACTIONS : ACTIONS.filter(action => action !== 'similar');
        const buttons = actions.map(action => `<button type="button" class="btn btn-ghost btn-small" data-action="${action}" ${working ? 'disabled' : ''}>${escapeHtml(t(`anki_action_${action}`))}</button>`).join('');
        const picture = pictureSource(card) ? `<button type="button" class="btn btn-ghost btn-small" data-image-add ${working ? 'disabled' : ''}>${escapeHtml(t(card.image ? 'anki_image_change' : 'anki_image_add'))}</button>` : '';
        return `<div class="anki-actions">${buttons}${picture}</div>${working ? `<p class="option-hint" role="status">${escapeHtml(t('anki_action_working'))}</p>` : ''}`;
    }

    function editorHtml(card) {
        return `
            <div class="anki-card-fields" id="ankiFields-${card.id}">
                ${fieldsOf(card).map(([name, key]) => `
                    <label class="field">
                        <span class="field-label">${escapeHtml(t(key))}</span>
                        <textarea class="text-input" rows="1" data-field="${name}">${escapeHtml(card[name])}</textarea>
                    </label>
                `).join('')}
                <p class="anki-card-error" role="alert">${escapeHtml(t(`anki_invalid_${card.type}`))}</p>
                <p class="option-hint no-math">${escapeHtml(t('anki_format_hint'))}</p>
                ${imageHtml(card)}
                ${actionsHtml(card)}
                <div class="anki-card-footer">
                    ${quoteHtml(card)}
                    <button type="button" class="btn btn-ghost btn-small" data-next-card title="${escapeHtml(t('anki_next_card_hint'))}">${escapeHtml(t('anki_next_card'))}</button>
                </div>
            </div>
        `;
    }

    function summaryText(card) {
        const [question, answer] = summaryHtml(card);
        return `
            <span class="anki-card-question">${question || escapeHtml(t('anki_empty_card'))}</span>
            ${answer ? `<span class="anki-card-answer">${answer}</span>` : ''}`;
    }

    function showSummary(card) {
        const box = rowOf(card.id)?.querySelector('.anki-card-text');
        if (!box) return;
        box.innerHTML = summaryText(card);
        AnkiMath.paint(box);
    }

    function badgesHtml(card) {
        const covers = card.type === 'occlusion' ? `<span class="anki-badge">${escapeHtml(t('anki_cover_badge', { count: card.boxes.length }))}</span>` : '';
        const badges = [card.visual && card.type !== 'occlusion' && 'anki_badge_visual', card.reversed && 'anki_badge_reversed'].filter(Boolean);
        return covers + badges.map(key => `<span class="anki-badge">${escapeHtml(t(key))}</span>`).join('');
    }

    function renderCard(card) {
        const open = card.id === view.openId;
        const number = state.cards.indexOf(card) + 1;
        const classes = ['anki-card', card.fresh && 'is-new', open && 'is-open', invalid.has(card.id) && 'is-invalid'].filter(Boolean).join(' ');
        return `
            <article class="${classes}" data-id="${card.id}">
                <div class="anki-card-head">
                    <button type="button" class="anki-card-toggle" data-toggle aria-expanded="${open}" ${open ? `aria-controls="ankiFields-${card.id}"` : ''}>
                        <span class="anki-card-number">${number}</span>
                        <span class="anki-card-text">${summaryText(card)}</span>
                        ${badgesHtml(card)}
                        ${card.source && placeText(card.source) ? `<span class="anki-card-page">${escapeHtml(placeText(card.source))}</span>` : ''}
                        <svg class="anki-card-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>
                    </button>
                    <button type="button" class="icon-btn danger" data-delete aria-label="${escapeHtml(`${t('anki_delete_card')} ${number}`)}" title="${escapeHtml(t('anki_delete_card'))}">${DELETE_ICON}</button>
                </div>
                ${open ? editorHtml(card) : ''}
            </article>
        `;
    }

    function withGroup(card, index, shown) {
        if (view.filter !== 'similar') return renderCard(card);
        const groupOf = item => similarGroups().findIndex(group => group.includes(item));
        if (index && groupOf(shown[index - 1]) === groupOf(card)) return renderCard(card);
        return `<div class="anki-group"><span>${escapeHtml(t('anki_similar_group'))}</span><button type="button" class="btn btn-ghost btn-small" data-keep="${card.id}">${escapeHtml(t('anki_similar_keep'))}</button></div>${renderCard(card)}`;
    }

    function renderList() {
        const cards = visibleCards();
        view.page = Math.max(0, Math.min(Math.ceil(cards.length / PAGE_SIZE) - 1, view.page));
        const shown = cards.slice(view.page * PAGE_SIZE, (view.page + 1) * PAGE_SIZE);
        const empty = t(state.cards.length ? 'anki_no_match' : 'anki_no_cards');
        els.cards.innerHTML = shown.length ? shown.map(withGroup).join('') : `<div class="anki-note"><span>${escapeHtml(empty)}</span></div>`;
        els.cards.querySelectorAll('textarea').forEach(fit);
        renderPagers(cards.length);
        AnkiMath.paint(els.cards);
    }

    function rowOf(id) {
        return els.cards.querySelector(`[data-id="${id}"]`);
    }

    function pageTo(id) {
        if (!visibleCards().some(card => card.id === id)) resetView();
        view.page = Math.floor(visibleCards().findIndex(card => card.id === id) / PAGE_SIZE);
    }

    function revealCard(id) {
        if (state.mode !== 'edit') return;
        pageTo(id);
        renderReview();
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function toggleCard(id) {
        view.openId = view.openId === id ? null : id;
        renderList();
        rowOf(id)?.querySelector(view.openId ? 'textarea' : '[data-toggle]')?.focus({ preventScroll: true });
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function openNext(id) {
        const cards = visibleCards();
        const next = cards[cards.findIndex(card => card.id === id) + 1];
        if (next) focusCard(next.id);
        else toggleCard(id);
    }

    function scrollToListStart() {
        const margin = parseFloat(getComputedStyle(els.cards).scrollMarginTop);
        if (els.cards.getBoundingClientRect().top < margin) els.cards.scrollIntoView({ behavior: 'instant', block: 'start' });
    }

    function changePage(step) {
        view.page += step;
        view.openId = null;
        renderList();
        scrollToListStart();
    }

    function fit(area) {
        area.style.height = 'auto';
        area.style.height = `${area.scrollHeight + 2}px`;
    }

    function scopeText(scope) {
        return scope.map(({ file: name, from, to, last, paged }) => {
            if (from === 1 && to === last) return t('anki_scope_file', { name });
            if (!paged) return t('anki_scope_parts', { name });
            return t(from === to ? 'anki_scope_page' : 'anki_scope_pages', { name, from, to });
        }).filter((text, index, all) => all.indexOf(text) === index).join('; ');
    }

    function noteText(note) {
        if (note.scope) return t(note.key, { scope: scopeText(note.scope) });
        return t(note.key, note.reason ? { reason: errorText(note.reason, { model: '' }) } : note.vars);
    }

    function coverageGroup(group, index) {
        const share = Math.round(group.covered / group.total * 100);
        const gaps = group.gaps.map((gap, number) => {
            const place = placeText(gap) ? `<small>${escapeHtml(placeText(gap))}</small>` : '';
            const text = `${place}<span>${escapeHtml(gap.text)}</span>`;
            return `<li>${sourceOf(gap.file_id) ? `<button type="button" data-gap="${index}:${number}">${text}</button>` : text}</li>`;
        }).join('');
        const title = group.chapter || (state.coverage.length > 1 ? group.file : t('anki_coverage_all'));
        const head = `<span class="anki-coverage-name">${escapeHtml(title)}</span><span>${group.covered} / ${group.total}</span><span class="progress-track"><span class="progress-bar" style="width:${share}%"></span></span>`;
        return gaps ? `<details class="anki-coverage-group"><summary>${head}</summary><ul>${gaps}</ul></details>` : `<div class="anki-coverage-group"><div class="anki-coverage-full">${head}</div></div>`;
    }

    function renderCoverage() {
        const total = state.coverage.reduce((sum, group) => sum + group.total, 0);
        els.coverage.classList.toggle('hidden', !total);
        if (!total) return;
        const covered = state.coverage.reduce((sum, group) => sum + group.covered, 0);
        i18n.set($('ankiCoverageTitle'), 'anki_coverage', { covered, total });
        $('ankiCoverageList').innerHTML = state.coverage.map(coverageGroup).join('');
        $('ankiFillGaps').classList.toggle('hidden', covered === total || Boolean(state.resume));
    }

    function renderReview() {
        i18n.set(els.cardCount, 'anki_cards', { count: state.cards.length });
        els.deck.value = state.deck;
        els.byChapter.checked = state.byChapter;
        $('ankiByChapterRow').classList.toggle('hidden', chaptersOf().length < 2);
        els.undo.classList.toggle('hidden', !host.changes.length);
        if (host.changes.length) i18n.set(els.undo.querySelector('span'), host.changes[host.changes.length - 1].kind === 'delete' ? 'anki_deleted' : 'anki_changed');
        els.notes.innerHTML = state.notes.map(note => `<div class="anki-note"><span>${escapeHtml(noteText(note))}</span>${note.resume && state.resume ? `<button type="button" class="btn btn-secondary btn-small" data-resume data-more-cards>${escapeHtml(t('anki_resume'))}</button>` : ''}</div>`).join('');
        renderCoverage();
        els.mode.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', button.dataset.mode === state.mode));
        renderToolbar();
        $('ankiCover').classList.toggle('hidden', !state.sources.some(pictured));
        const previewing = state.mode === 'preview' && visibleCards().length > 0;
        els.cards.classList.toggle('hidden', previewing);
        els.preview.classList.toggle('hidden', !previewing);
        renderList();
        if (previewing) renderPreview();
    }

    function previewCards() {
        return visibleCards().flatMap(card => {
            if (card.type === 'occlusion') return card.boxes.map((_, number) => ({ card, number }));
            if (card.type !== 'cloze') return [{ card }];
            const numbers = [...new Set(AnkiMath.gaps(card.text).map(gap => gap.number))].sort((a, b) => a - b);
            return (numbers.length ? numbers : [null]).map(number => ({ card, number }));
        });
    }

    function renderPreview() {
        const items = previewCards();
        host.previewIndex = Math.max(0, Math.min(items.length - 1, host.previewIndex));
        const { card, number } = items[host.previewIndex];
        const cloze = card.type === 'cloze';
        els.flipSide.textContent = t(host.flipped ? 'anki_answer' : 'anki_flip');
        els.flipFront.innerHTML = AnkiMath.html(cloze ? card.text : card.front, { asked: cloze ? { number, answer: host.flipped } : null });
        els.flipBack.innerHTML = cloze ? '' : AnkiMath.html(card.back);
        if (card.type === 'occlusion') {
            const name = index => (index === number ? (host.flipped ? 'is-answer' : 'is-asked') : card.hide_all ? 'is-covered' : 'is-free');
            els.flipFront.insertAdjacentHTML('beforeend', coveredHtml(card, name));
            els.flipBack.innerHTML = AnkiMath.html([card.boxes[number].text, card.back].filter(Boolean).join('\n'));
        } else if (card.image) {
            const side = !cloze && card.image.side === 'front' ? els.flipFront : els.flipBack;
            side.insertAdjacentHTML('beforeend', `<img src="${escapeHtml(AnkiPages.cropUrl(card.image, 900))}" alt="${escapeHtml(t('anki_image_alt'))}">`);
        }
        els.flipBack.classList.toggle('hidden', !host.flipped || (cloze && !card.image));
        els.flipSource.textContent = sourceText(card);
        els.flipSource.classList.toggle('hidden', !host.flipped);
        els.position.textContent = `${host.previewIndex + 1} / ${items.length}`;
        $('ankiPrev').disabled = host.previewIndex === 0;
        $('ankiNext').disabled = host.previewIndex === items.length - 1;
        AnkiMath.paint(els.flip);
    }

    function movePreview(step) {
        const next = host.previewIndex + step;
        if (next < 0 || next >= previewCards().length) return;
        host.previewIndex = next;
        host.flipped = false;
        renderPreview();
    }

    function setMode(mode) {
        if (mode === 'preview' && state.mode === 'edit') {
            const first = view.openId || visibleCards()[view.page * PAGE_SIZE]?.id;
            host.previewIndex = Math.max(0, previewCards().findIndex(item => item.card.id === first));
        }
        state.mode = mode;
        host.flipped = false;
        renderReview();
        save();
    }

    function focusCard(id) {
        pageTo(id);
        view.openId = id;
        renderReview();
        rowOf(id)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        rowOf(id)?.querySelector('textarea')?.focus({ preventScroll: true });
    }

    function deleteCard(id) {
        const index = state.cards.findIndex(card => card.id === id);
        if (index < 0) return;
        const row = rowOf(id);
        const neighbour = (row?.nextElementSibling || row?.previousElementSibling)?.dataset.id;
        host.changes.push({ kind: 'delete', index, added: [], cards: state.cards.splice(index, 1) });
        if (view.openId === id) view.openId = null;
        host.flipped = false;
        renderReview();
        if (state.mode === 'edit') rowOf(neighbour)?.querySelector('[data-toggle]').focus({ preventScroll: true });
        save();
    }

    return {
        changePage, deleteCard, fit, focusCard, movePreview, openNext, pictureSource, pictured,
        previewCards, renderList, renderPreview, renderReview, resetView, revealCard, scrollToListStart, setMode,
        showSummary, similarGroups, sourceOf, summaryHtml, toggleCard
    };
};
