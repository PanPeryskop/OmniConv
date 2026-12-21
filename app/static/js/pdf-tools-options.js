const PdfToolOptions = host => {
    const { $, clearFieldErrors, file, groupValue, isImage, pageUrl, state, uploadOne } = host;

    function initConvert() {
        const info = file();
        $('convertScanHint').classList.toggle('hidden', !(info.text_ratio < 0.5));
        updateConvert();
    }

    document.querySelector('[data-group="convertFormat"]').addEventListener('choice', updateConvert);
    function updateConvert() {
        $('imageOptions').classList.toggle('hidden', groupValue('convertFormat') !== 'images');
    }

    async function loadEngines(force) {
        if (state.engines && !force) return state.engines;
        try {
            const res = await fetch('/api/ocr/engines');
            const body = await res.json();
            state.engines = body.data || {};
        } catch (e) {
            state.engines = { rapid: { available: true } };
        }
        return state.engines;
    }

    async function initOcr() {
        if (!state.rapidOptions) state.rapidOptions = OcrRapidOptions.init(document.querySelector('.tool-options[data-tool="ocr"] [data-ocr-rapid]'));
        const engines = await loadEngines(true);
        const select = $('ocrEngine');
        const previous = select.value || 'rapid';
        select.innerHTML = ['rapid', 'qwen'].map(id => {
            const info = engines[id] || { available: false, reason: 'llm_offline' };
            const label = t(`ocr_engine_${id}`) + (info.available ? '' : ` (${t('ocr_unavailable')})`);
            return `<option value="${id}" ${info.available ? '' : 'disabled'}>${escapeHtml(label)}</option>`;
        }).join('');
        select.value = engines[previous]?.available ? previous : 'rapid';
        updateOcr();
    }

    function reasonText(info) {
        if (!info || info.available) return '';
        return t(`ocr_reason_${info.reason}`, { model: info.model || '' });
    }

    function updateOcr() {
        const engines = state.engines || {};
        const engine = $('ocrEngine').value;
        const output = groupValue('ocrOutput');
        const correction = engines.correction || { available: false, reason: 'llm_offline' };
        const hints = [t(`ocr_engine_${engine}_desc`)];
        if (engine === 'rapid' && ['md', 'html', 'docx'].includes(output) && engines.qwen?.available) hints.push(t('ocr_tip_structure'));
        state.rapidOptions?.setVisible(engine === 'rapid');
        const unavailable = ['rapid', 'qwen'].filter(id => engines[id] && !engines[id].available);
        unavailable.forEach(id => hints.push(`${t(`ocr_engine_${id}`)}: ${reasonText(engines[id])}`));
        $('ocrEngineHint').textContent = hints.join(' ');
        $('ocrCorrect').closest('.check-row').classList.toggle('hidden', engine !== 'rapid');
        $('ocrCorrectHint').classList.toggle('hidden', engine !== 'rapid');
        $('ocrCorrect').disabled = !correction.available;
        if (!correction.available) $('ocrCorrect').checked = false;
        $('ocrCorrectHint').textContent = correction.available ? t('ocr_ai_correction_desc') : reasonText(correction);
        $('ocrForceRow').classList.toggle('hidden', output !== 'pdf');
        $('ocrHtmlOptions').classList.toggle('hidden', output !== 'html');
    }

    document.querySelector('[data-group="ocrOutput"]').addEventListener('choice', updateOcr);
    $('ocrEngine').addEventListener('change', updateOcr);
    $('ocrCorrect').addEventListener('change', updateOcr);

    function initProtect() {
        $('protectPassword').value = '';
        $('protectPassword2').value = '';
        updateProtect();
    }

    function updateProtect() {
        const required = $('protectRequireOpen').checked;
        i18n.set(document.querySelector('.perm-box legend'), required ? 'pdf_permissions_after_open' : 'pdf_permissions');
    }
    $('protectRequireOpen').addEventListener('change', updateProtect);

    function initUnlock() {
        const encrypted = file().encrypted;
        $('unlockPasswordField').classList.toggle('hidden', !encrypted);
        $('unlockRestrictedHint').classList.toggle('hidden', encrypted);
        $('unlockPassword').value = '';
    }

    const wm = {
        text: $('watermarkText'), opacity: $('watermarkOpacity'), opacityValue: $('watermarkOpacityValue'), size: $('watermarkSize'),
        diagonal: $('watermarkDiagonal'), behind: $('watermarkBehind'), preview: $('watermarkPreview'), previewImg: $('watermarkPreviewImg'),
        previewText: $('watermarkPreviewText'), previewLogo: $('watermarkPreviewLogo'), pagesMode: $('watermarkPagesMode')
    };
    const WM_COLORS = { gray: '#808080', black: '#1a1a1a', red: '#cc1a1a', blue: '#1a4dcc' };

    function initWatermark() {
        if (!wm.text.value) wm.text.value = t('pdf_watermark_default');
        wm.previewImg.src = pageUrl(file().file_id, 0, 400);
        wm.preview.style.aspectRatio = `${file().page_width || 595} / ${file().page_height || 842}`;
        updateWatermark();
    }

    function updateWatermark() {
        const kind = groupValue('watermarkKind');
        const position = groupValue('watermarkPosition');
        $('watermarkTextField').classList.toggle('hidden', kind !== 'text');
        $('watermarkColorField').classList.toggle('hidden', kind !== 'text');
        $('watermarkImageField').classList.toggle('hidden', kind !== 'image');
        $('watermarkDiagonalRow').classList.toggle('hidden', kind !== 'text' || position !== 'center');
        $('watermarkPagesField').classList.toggle('hidden', wm.pagesMode.value !== 'custom');
        wm.opacityValue.textContent = `${wm.opacity.value}%`;
        wm.preview.classList.toggle('behind', wm.behind.checked);

        const width = wm.preview.clientWidth || 200;
        const pageW = file()?.page_width || 595;
        const pageH = file()?.page_height || 842;
        const height = width * pageH / pageW;
        const opacity = Number(wm.opacity.value) / 100;
        const ratio = Number(wm.size.value) / 100;
        const top = position === 'top' ? '8%' : position === 'bottom' ? '92%' : '50%';

        wm.previewText.classList.toggle('hidden', kind !== 'text');
        wm.previewLogo.classList.toggle('hidden', kind !== 'image' || !state.watermarkImage);
        if (kind === 'text') {
            const diagonal = wm.diagonal.checked && position === 'center';
            let fontSize = Math.min(width, height) * ratio;
            wm.previewText.textContent = wm.text.value;
            wm.previewText.style.fontSize = `${fontSize}px`;
            const maxWidth = width * 0.85 / (diagonal ? 0.75 : 1);
            if (wm.previewText.scrollWidth > maxWidth) {
                fontSize *= maxWidth / wm.previewText.scrollWidth;
                wm.previewText.style.fontSize = `${fontSize}px`;
            }
            wm.previewText.style.color = WM_COLORS[groupValue('watermarkColor')] || WM_COLORS.gray;
            wm.previewText.style.opacity = opacity;
            wm.previewText.style.top = top;
            wm.previewText.style.transform = `translate(-50%, -50%) rotate(${diagonal ? -45 : 0}deg)`;
        } else if (state.watermarkImage) {
            wm.previewLogo.src = state.watermarkImage.url;
            wm.previewLogo.style.width = `${Math.min(95, ratio * 500)}%`;
            wm.previewLogo.style.opacity = opacity;
            wm.previewLogo.style.top = top;
        }
    }

    ['watermarkKind', 'watermarkPosition', 'watermarkColor'].forEach(name => {
        document.querySelector(`[data-group="${name}"]`).addEventListener('choice', updateWatermark);
    });
    [wm.text, wm.opacity, wm.size].forEach(el => el.addEventListener('input', updateWatermark));
    [wm.diagonal, wm.behind, wm.pagesMode].forEach(el => el.addEventListener('change', updateWatermark));

    $('watermarkImageBtn').addEventListener('click', () => $('watermarkImageInput').click());
    $('watermarkImageInput').addEventListener('change', e => {
        const f = e.target.files[0];
        e.target.value = '';
        if (f) setWatermarkImage(f);
    });

    async function setWatermarkImage(f) {
        if (!isImage(f)) {
            Toast.error(t('err_pdf_watermark_image'));
            return;
        }
        try {
            const data = await uploadOne(f);
            if (state.watermarkImage?.url) URL.revokeObjectURL(state.watermarkImage.url);
            state.watermarkImage = { file_id: data.file_id, url: URL.createObjectURL(f), name: f.name };
            $('watermarkImageName').textContent = f.name;
            clearFieldErrors($('watermarkImageField'));
            updateWatermark();
        } catch (err) {
            Toast.error(err.message);
        }
    }

    const NUMBER_PRESETS = { n: '{n}', n_total: '{n} / {total}', dash: '- {n} -', bates: 'ABC{n}' };

    function initNumbers() {
        updateNumbers();
    }

    function updateNumbers() {
        const preset = $('numberPreset').value;
        $('numberDigitsField').classList.toggle('hidden', preset !== 'bates' && preset !== 'custom');
        $('numberPagesField').classList.toggle('hidden', $('numberPagesMode').value !== 'custom');
        const template = $('numberTemplate').value || '{n}';
        const digits = preset === 'bates' || preset === 'custom' ? Number($('numberDigits').value) || 0 : 0;
        const start = Number($('numberStart').value) || 0;
        const pad = v => digits ? String(v).padStart(digits, '0') : String(v);
        const total = file() ? start + file().pages - 1 - ($('numberPagesMode').value === 'skip_first' ? 1 : 0) : 10;
        const example = template.replace('{total}', pad(total)).replace('{n}', pad(start));
        $('numberExample').textContent = t('pdf_numbers_example', { example });
    }

    $('numberPreset').addEventListener('change', () => {
        const preset = $('numberPreset').value;
        if (preset === 'words') $('numberTemplate').value = t('pdf_numbers_tpl_words');
        else if (NUMBER_PRESETS[preset]) $('numberTemplate').value = NUMBER_PRESETS[preset];
        if (preset === 'bates') $('numberDigits').value = 6;
        if (preset === 'custom') $('numberTemplate').focus();
        updateNumbers();
    });
    $('numberTemplate').addEventListener('input', () => {
        const value = $('numberTemplate').value;
        const match = Object.entries(NUMBER_PRESETS).find(([, v]) => v === value);
        if (!match && value !== t('pdf_numbers_tpl_words') && $('numberPreset').value !== 'bates') $('numberPreset').value = 'custom';
        updateNumbers();
    });
    ['numberStart', 'numberDigits'].forEach(id => $(id).addEventListener('input', updateNumbers));
    $('numberPagesMode').addEventListener('change', updateNumbers);

    function initMetadata() {
        const meta = file().metadata || {};
        document.querySelectorAll('.meta-input').forEach(input => {
            input.value = meta[input.dataset.key] || '';
            input.disabled = $('metaStrip').checked;
        });
    }

    $('metaStrip').addEventListener('change', () => {
        document.querySelectorAll('.meta-input').forEach(input => { input.disabled = $('metaStrip').checked; });
    });

    return { initConvert, initMetadata, initNumbers, initOcr, initProtect, initUnlock, initWatermark, setWatermarkImage, updateNumbers, wm };
};
