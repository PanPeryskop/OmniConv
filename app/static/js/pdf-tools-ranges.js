const PdfToolRanges = host => {
    const { file, pageUrl, ToolError } = host;

    function parseRanges(spec, count) {
        const result = [];
        const parts = String(spec || '').split(/[,;]/).map(p => p.trim()).filter(Boolean);
        if (!parts.length) return null;
        for (const part of parts) {
            let match = /^(\d*)\s*-\s*(\d*)$/.exec(part);
            let start, end;
            if (match) {
                start = match[1] ? Number(match[1]) : 1;
                end = match[2] ? Number(match[2]) : count;
            } else if (/^\d+$/.test(part)) {
                start = end = Number(part);
            } else {
                return null;
            }
            if (start < 1 || end > count || start > end) return null;
            for (let i = start; i <= end; i++) result.push(i - 1);
        }
        return result;
    }

    function toRanges(indices) {
        const sorted = [...new Set(indices)].sort((a, b) => a - b);
        const parts = [];
        for (let i = 0; i < sorted.length; i++) {
            let j = i;
            while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
            parts.push(i === j ? `${sorted[i] + 1}` : `${sorted[i] + 1}-${sorted[j] + 1}`);
            i = j;
        }
        return parts.join(', ');
    }

    function setupPicker(field) {
        const input = field.querySelector('.pages-input-row input');
        const toggle = field.querySelector('.picker-toggle');
        const picker = field.querySelector('.page-picker');
        let anchor = null;

        function selection() {
            return new Set(parseRanges(input.value, file().pages) || []);
        }

        function render() {
            const info = file();
            const selected = selection();
            const count = info.pages;
            picker.innerHTML = `
                <div class="page-picker-tools">
                    <button type="button" class="btn btn-ghost btn-small" data-pick="all">${escapeHtml(t('pdf_pick_all'))}</button>
                    <button type="button" class="btn btn-ghost btn-small" data-pick="none">${escapeHtml(t('pdf_pick_none'))}</button>
                    <span class="option-hint">${escapeHtml(t('pdf_pick_hint'))}</span>
                </div>
                <div class="page-picker-grid">
                    ${Array.from({ length: count }, (_, i) => `
                        <button type="button" class="picker-page ${selected.has(i) ? 'selected' : ''}" data-index="${i}" aria-pressed="${selected.has(i)}">
                            <img loading="lazy" src="${pageUrl(info.file_id, i, 110)}" alt="">
                            <span>${i + 1}</span>
                        </button>
                    `).join('')}
                </div>
            `;
        }

        function sync() {
            if (picker.classList.contains('hidden') || !picker.innerHTML) return;
            const selected = selection();
            picker.querySelectorAll('.picker-page').forEach(b => {
                const on = selected.has(Number(b.dataset.index));
                b.classList.toggle('selected', on);
                b.setAttribute('aria-pressed', on);
            });
        }

        toggle.addEventListener('click', () => {
            const opening = picker.classList.contains('hidden');
            picker.classList.toggle('hidden', !opening);
            if (opening) render();
        });

        picker.addEventListener('click', e => {
            const pick = e.target.closest('[data-pick]');
            if (pick) {
                input.value = pick.dataset.pick === 'all' ? toRanges([...Array(file().pages).keys()]) : '';
                input.dispatchEvent(new Event('input', { bubbles: true }));
                return;
            }
            const page = e.target.closest('.picker-page');
            if (!page) return;
            const index = Number(page.dataset.index);
            const selected = selection();
            if (e.shiftKey && anchor !== null) {
                const on = !selected.has(index);
                for (let i = Math.min(anchor, index); i <= Math.max(anchor, index); i++) on ? selected.add(i) : selected.delete(i);
            } else if (selected.has(index)) selected.delete(index);
            else selected.add(index);
            anchor = index;
            input.value = toRanges([...selected]);
            input.dispatchEvent(new Event('input', { bubbles: true }));
        });

        input.addEventListener('input', sync);
    }

    document.querySelectorAll('.pages-field').forEach(setupPicker);

    function readRanges(input, { required = true } = {}) {
        const value = input.value.trim();
        if (!value) {
            if (required) throw new ToolError('err_pdf_ranges', null, input);
            return '';
        }
        if (!parseRanges(value, file().pages)) throw new ToolError('pdf_err_ranges_count', null, input, { count: file().pages });
        return value;
    }

    return { readRanges };
};
