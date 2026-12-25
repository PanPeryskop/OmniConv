(() => {
    const $ = id => document.getElementById(id);
    const COLUMNS_KEY = 'omniconv_table_columns';
    const LAST_KEY = 'omniconv_table_job';
    const formats = $('toolsArea').dataset.formats.split(',');
    const state = { many: false, whole: false, result: null };

    $('stepsOptions').append($('tableForm').content.cloneNode(true));
    i18n.apply();

    const columns = () => [...new Map($('tableColumns').value.split(/[,;\n]/).map(name => name.trim()).filter(Boolean).map(name => [name.toLowerCase(), name])).values()];

    function remember(key, value) {
        try { value === null ? sessionStorage.removeItem(key) : sessionStorage.setItem(key, value); } catch (e) {}
    }

    function shown(cell) {
        if (cell.kind === 'number') {
            const number = Number(cell.value);
            const money = /^[A-Z]{3}$/.test(cell.unit) || cell.value.includes('.');
            return `${number.toLocaleString(i18n.currentLang, { minimumFractionDigits: money ? 2 : 0, maximumFractionDigits: 15 })}${cell.unit ? ` ${cell.unit}` : ''}`;
        }
        return cell.value;
    }

    function cellHtml(cell, row, column) {
        if (!cell.value) return '<td class="is-empty"><span aria-hidden="true">–</span></td>';
        const hint = cell.unsure ? `${t('table_check')} ${cell.quote}` : cell.quote;
        const text = escapeHtml(shown(cell));
        const inside = cell.place ? `<button type="button" data-row="${row}" data-column="${column}" title="${escapeHtml(hint)}">${text}</button>` : `<span title="${escapeHtml(hint)}">${text}</span>`;
        return `<td class="${cell.kind === 'number' ? 'is-number' : ''} ${cell.unsure ? 'is-unsure' : ''}">${inside}</td>`;
    }

    function render() {
        const { columns: names, rows, failed, partial = [] } = state.result;
        const unsure = rows.reduce((sum, row) => sum + row.cells.filter(cell => cell.unsure).length, 0);
        const parts = [t('table_summary', { count: rows.length })];
        if (unsure) parts.push(t('table_unsure', { count: unsure }));
        $('tableSummary').textContent = parts.join(' ');
        $('tableExport').disabled = !rows.length;
        $('tableReview').classList.toggle('hidden', !state.result.review_id);
        $('tableReview').href = `/review/${encodeURIComponent(state.result.review_id || '')}`;
        $('tableHint').classList.toggle('hidden', !rows.length);
        $('tableFailed').classList.toggle('hidden', !failed.length);
        $('tableFailed').innerHTML = failed.map(item => `<li>${escapeHtml(item.file)}: ${escapeHtml(t(OmniSteps.known(item.code) ? item.code : 'err_table_failed', { name: item.file }))}</li>`).join('');
        $('tablePartial').classList.toggle('hidden', !partial.length);
        $('tablePartialList').innerHTML = partial.flatMap(item => [
            item.read && t(`table_partial_${item.unit}`, item), item.lost && t('table_lost', { file: item.file, count: item.lost })
        ]).filter(Boolean).map(text => `<li>${escapeHtml(text)}</li>`).join('');
        $('tableWhole').classList.toggle('hidden', !partial.some(item => item.read) || !runner.files().length);
        $('tableBody').innerHTML = `<thead><tr><th scope="col">${escapeHtml(t('table_file'))}</th>${names.map((name, column) => `<th scope="col" class="${rows.some(row => row.cells[column].kind === 'number') ? 'is-number' : ''}">${escapeHtml(name)}</th>`).join('')}</tr></thead>
            <tbody>${rows.map((row, index) => `<tr><th scope="row" title="${escapeHtml(row.file)}">${escapeHtml(row.file)}</th>${row.cells.map((cell, column) => cellHtml(cell, index, column)).join('')}</tr>`).join('')}</tbody>`;
        if (!rows.length && !failed.length) $('tableSummary').textContent = t('table_nothing');
    }

    const runner = OmniStepsRun.create({
        accepts: () => formats,
        steps: columns,
        onView: view => { if (view === 'source') { state.result = null; remember(LAST_KEY, null); } },
        job: {
            view: 'tableResult',
            run: (fileIds, onStart, onProgress) => {
                const whole = state.whole;
                state.whole = false;
                return OmniApi.task('/api/table', { file_ids: fileIds, columns: columns(), many: state.many, whole }, {
                    onStart: id => { onStart(id); remember(LAST_KEY, id); },
                    onProgress: data => onProgress({ ...data, phase: data.phase && `table_${data.phase}` })
                });
            },
            show: result => {
                state.result = result;
                render();
            }
        }
    });

    $('tableColumns').addEventListener('input', () => {
        try { localStorage.setItem(COLUMNS_KEY, $('tableColumns').value); } catch (e) {}
        runner.update();
    });
    $('tableColumns').addEventListener('keydown', event => { if (event.key === 'Enter') $('stepsStart').click(); });
    $('tableRows').addEventListener('click', event => {
        const button = event.target.closest('[data-many]');
        if (!button) return;
        state.many = button.dataset.many === 'true';
        $('tableRows').querySelectorAll('[data-many]').forEach(other => {
            other.classList.toggle('active', other === button);
            other.setAttribute('aria-checked', other === button);
        });
    });
    $('tableBody').addEventListener('click', event => {
        const button = event.target.closest('[data-row]');
        if (!button) return;
        const cell = state.result.rows[button.dataset.row].cells[button.dataset.column];
        AnkiPages.showSource(cell.place, cell.quote);
    });
    $('tableAgain').addEventListener('click', () => {
        if (!runner.files().length) return runner.reset();
        runner.show('setup');
        runner.update();
        $('tableColumns').focus();
    });
    $('tableWhole').addEventListener('click', () => {
        runner.show('setup');
        runner.update();
        if ($('stepsStart').disabled) return;
        state.whole = true;
        $('stepsStart').click();
    });
    $('tableExport').addEventListener('click', async () => {
        $('tableExport').disabled = true;
        try {
            const made = await OmniApi.post('/api/table/export', { columns: state.result.columns, rows: state.result.rows, title: t('nav_table'), ui_language: i18n.currentLang });
            location.href = made.download_url;
            OmniJobs.refresh();
        } catch (error) {
            Toast.error(error.message);
        } finally {
            $('tableExport').disabled = false;
        }
    });
    document.addEventListener('languagechange', () => { if (state.result) render(); });

    try { $('tableColumns').value = localStorage.getItem(COLUMNS_KEY) || ''; } catch (e) {}
    let last = null;
    try { last = sessionStorage.getItem(LAST_KEY); } catch (e) {}
    runner.refresh();
    if (last) {
        OmniApi.follow(last).then(result => {
            if (runner.view() !== 'source') return;
            state.result = result;
            runner.show('result');
            render();
        }).catch(() => remember(LAST_KEY, null));
    }
})();
