(function () {
    const STRINGS = {
        en: {
            sp_page_title: 'SharePoint Downloader - OmniConv',
            sp_hero_title: '<span class="hero-heading-accent">SharePoint</span> Downloader',
            sp_hero_desc: 'Download recordings and files that need a login: SharePoint, Teams, Stream, OneDrive and any other site yt-dlp supports',
            sp_cookies_title: 'Cookies',
            sp_cookies_none: 'No cookies uploaded. Public links still work.',
            sp_cookies_loaded: '{count} cookies from {filename}, uploaded {date}',
            sp_cookies_expired: '{expired} of them have expired. If the download fails, export fresh cookies.',
            sp_cookies_upload: 'Upload cookies.txt',
            sp_cookies_replace: 'Replace',
            sp_cookies_remove: 'Remove',
            sp_cookies_saved: 'Cookies saved',
            sp_cookies_removed: 'Cookies removed',
            sp_cookies_invalid: 'This is not a Netscape cookies.txt file.',
            sp_cookies_empty: 'The file contains no cookies.',
            sp_cookies_too_large: 'The file is too large for a cookies.txt.',
            sp_cookies_how: 'How do I get cookies.txt?',
            sp_cookies_step1: 'Log in to SharePoint in your browser and open the recording once.',
            sp_cookies_step2: 'Export cookies for that site with an extension such as "cookies.txt" (Firefox) or "Get cookies.txt LOCALLY" (Chrome, Brave, Edge).',
            sp_cookies_step3: 'Upload the file here or drop it onto this card. It stays on this computer and is used only for your downloads.',
            sp_url_title: 'Link',
            sp_url_desc: 'A sharing link, the address from the browser bar, or a videomanifest URL',
            sp_check: 'Check link',
            sp_checking: 'Checking…',
            sp_invalid_url: 'Enter a link that starts with http:// or https://',
            sp_choose: 'What to download',
            sp_mode_auto: 'Video, best quality',
            sp_mode_auto_desc: 'Full stream merged to MP4. Works even when the Download button is disabled.',
            sp_mode_audio: 'Audio only (MP3)',
            sp_mode_audio_desc: 'Smaller file, handy for transcription.',
            sp_all_formats: 'All formats',
            sp_tag_recommended: 'recommended',
            sp_tag_source: 'original file, often blocked',
            sp_tag_hls: 'may be truncated',
            sp_kind_video: 'video only',
            sp_kind_audio: 'audio only',
            sp_kind_av: 'video + audio',
            sp_file_desc: 'This link points to a regular file. It will be downloaded as is.',
            sp_badge_file: 'file',
            sp_back: 'Back',
            sp_download: 'Download',
            sp_status_starting: 'Starting download…',
            sp_status_waiting: 'Waiting in queue…',
            sp_status_downloading: 'Downloading…',
            sp_status_processing: 'Merging and checking the file…',
            sp_remaining: '{time} left',
            sp_complete: 'Download complete',
            sp_save: 'Save file',
            sp_another: 'Download another',
            sp_failed: 'Download failed',
            sp_retry: 'Retry',
            sp_try_other: 'Try a different link',
            sp_err_auth: 'Access denied. The cookies are missing, expired or belong to a different account.',
            sp_err_not_found: 'Nothing found at this link. It may have been removed or the address is incomplete.',
            sp_err_network: 'Network error. Check your connection and try again.',
            sp_err_unsupported: 'This link does not lead to a video or a downloadable file.',
            sp_err_rate_limited: 'Too many downloads at once. Wait a moment and try again.',
            sp_err_private: 'This content is private.',
            sp_err_timeout: 'The download is taking very long. Check Jobs on the Stats page later.',
            sp_hint_auth: 'Open the link in your browser to make sure you still have access, then export and upload fresh cookies.',
            sp_hint_auth_none: 'This link needs a login. Upload cookies.txt from a browser where you are signed in.',
            sp_hint_format: 'Open "All formats" and pick a DASH format.',
        },
        pl: {
            sp_page_title: 'Pobieranie z SharePoint - OmniConv',
            sp_hero_title: 'Pobieranie z <span class="hero-heading-accent">SharePoint</span>',
            sp_hero_desc: 'Pobieraj nagrania i pliki wymagające logowania: SharePoint, Teams, Stream, OneDrive i każdą inną stronę obsługiwaną przez yt-dlp',
            sp_cookies_title: 'Ciasteczka',
            sp_cookies_none: 'Brak ciasteczek. Publiczne linki i tak działają.',
            sp_cookies_loaded: '{count} ciasteczek z pliku {filename}, wgrane {date}',
            sp_cookies_expired: '{expired} z nich wygasło. Jeśli pobieranie się nie uda, wyeksportuj świeże.',
            sp_cookies_upload: 'Wgraj cookies.txt',
            sp_cookies_replace: 'Podmień',
            sp_cookies_remove: 'Usuń',
            sp_cookies_saved: 'Zapisano ciasteczka',
            sp_cookies_removed: 'Usunięto ciasteczka',
            sp_cookies_invalid: 'To nie jest plik cookies.txt w formacie Netscape.',
            sp_cookies_empty: 'Plik nie zawiera żadnych ciasteczek.',
            sp_cookies_too_large: 'Plik jest za duży jak na cookies.txt.',
            sp_cookies_how: 'Skąd wziąć cookies.txt?',
            sp_cookies_step1: 'Zaloguj się do SharePointa w przeglądarce i raz otwórz nagranie.',
            sp_cookies_step2: 'Wyeksportuj ciasteczka tej strony rozszerzeniem, np. „cookies.txt” (Firefox) albo „Get cookies.txt LOCALLY” (Chrome, Brave, Edge).',
            sp_cookies_step3: 'Wgraj plik tutaj albo upuść go na tę kartę. Zostaje na tym komputerze i służy tylko do twoich pobrań.',
            sp_url_title: 'Link',
            sp_url_desc: 'Link do udostępnienia, adres z paska przeglądarki albo URL videomanifest',
            sp_check: 'Sprawdź link',
            sp_checking: 'Sprawdzam…',
            sp_invalid_url: 'Wpisz link zaczynający się od http:// lub https://',
            sp_choose: 'Co pobrać',
            sp_mode_auto: 'Wideo, najlepsza jakość',
            sp_mode_auto_desc: 'Pełny strumień połączony do MP4. Działa nawet, gdy przycisk Pobierz jest wyłączony.',
            sp_mode_audio: 'Tylko dźwięk (MP3)',
            sp_mode_audio_desc: 'Mniejszy plik, wygodny do transkrypcji.',
            sp_all_formats: 'Wszystkie formaty',
            sp_tag_recommended: 'zalecany',
            sp_tag_source: 'oryginalny plik, często zablokowany',
            sp_tag_hls: 'bywa ucięty',
            sp_kind_video: 'samo wideo',
            sp_kind_audio: 'sam dźwięk',
            sp_kind_av: 'wideo + dźwięk',
            sp_file_desc: 'Ten link prowadzi do zwykłego pliku. Zostanie pobrany bez zmian.',
            sp_badge_file: 'plik',
            sp_back: 'Wstecz',
            sp_download: 'Pobierz',
            sp_status_starting: 'Rozpoczynam pobieranie…',
            sp_status_waiting: 'Czekam w kolejce…',
            sp_status_downloading: 'Pobieram…',
            sp_status_processing: 'Łączę i sprawdzam plik…',
            sp_remaining: 'zostało {time}',
            sp_complete: 'Pobieranie zakończone',
            sp_save: 'Zapisz plik',
            sp_another: 'Pobierz kolejny',
            sp_failed: 'Pobieranie nie powiodło się',
            sp_retry: 'Spróbuj ponownie',
            sp_try_other: 'Inny link',
            sp_err_auth: 'Brak dostępu. Ciasteczka są nieaktualne, nie ma ich albo należą do innego konta.',
            sp_err_not_found: 'Pod tym linkiem nic nie ma. Mógł zostać usunięty albo adres jest niepełny.',
            sp_err_network: 'Błąd sieci. Sprawdź połączenie i spróbuj ponownie.',
            sp_err_unsupported: 'Ten link nie prowadzi do wideo ani do pliku do pobrania.',
            sp_err_rate_limited: 'Za dużo pobrań naraz. Odczekaj chwilę i spróbuj ponownie.',
            sp_err_private: 'Ta treść jest prywatna.',
            sp_err_timeout: 'Pobieranie trwa bardzo długo. Zajrzyj później do Zadań na stronie Statystyki.',
            sp_hint_auth: 'Otwórz link w przeglądarce, żeby upewnić się, że nadal masz dostęp, potem wyeksportuj i wgraj świeże ciasteczka.',
            sp_hint_auth_none: 'Ten link wymaga logowania. Wgraj cookies.txt z przeglądarki, w której jesteś zalogowany.',
            sp_hint_format: 'Otwórz „Wszystkie formaty” i wybierz format DASH.',
        },
        de: {
            sp_page_title: 'SharePoint-Downloader - OmniConv',
            sp_hero_title: '<span class="hero-heading-accent">SharePoint</span>-Downloader',
            sp_hero_desc: 'Lade Aufnahmen und Dateien herunter, die eine Anmeldung brauchen: SharePoint, Teams, Stream, OneDrive und jede andere von yt-dlp unterstützte Seite',
            sp_cookies_title: 'Cookies',
            sp_cookies_none: 'Keine Cookies hochgeladen. Öffentliche Links funktionieren trotzdem.',
            sp_cookies_loaded: '{count} Cookies aus {filename}, hochgeladen am {date}',
            sp_cookies_expired: '{expired} davon sind abgelaufen. Wenn der Download fehlschlägt, exportiere neue.',
            sp_cookies_upload: 'cookies.txt hochladen',
            sp_cookies_replace: 'Ersetzen',
            sp_cookies_remove: 'Entfernen',
            sp_cookies_saved: 'Cookies gespeichert',
            sp_cookies_removed: 'Cookies entfernt',
            sp_cookies_invalid: 'Das ist keine cookies.txt im Netscape-Format.',
            sp_cookies_empty: 'Die Datei enthält keine Cookies.',
            sp_cookies_too_large: 'Die Datei ist zu groß für eine cookies.txt.',
            sp_cookies_how: 'Wie bekomme ich cookies.txt?',
            sp_cookies_step1: 'Melde dich im Browser bei SharePoint an und öffne die Aufnahme einmal.',
            sp_cookies_step2: 'Exportiere die Cookies der Seite mit einer Erweiterung wie „cookies.txt“ (Firefox) oder „Get cookies.txt LOCALLY“ (Chrome, Brave, Edge).',
            sp_cookies_step3: 'Lade die Datei hier hoch oder ziehe sie auf diese Karte. Sie bleibt auf diesem Computer und wird nur für deine Downloads verwendet.',
            sp_url_title: 'Link',
            sp_url_desc: 'Ein Freigabelink, die Adresse aus der Browserleiste oder eine videomanifest-URL',
            sp_check: 'Link prüfen',
            sp_checking: 'Prüfe…',
            sp_invalid_url: 'Gib einen Link ein, der mit http:// oder https:// beginnt',
            sp_choose: 'Was herunterladen',
            sp_mode_auto: 'Video, beste Qualität',
            sp_mode_auto_desc: 'Kompletter Stream als MP4. Funktioniert auch, wenn der Download-Button deaktiviert ist.',
            sp_mode_audio: 'Nur Audio (MP3)',
            sp_mode_audio_desc: 'Kleinere Datei, praktisch für Transkriptionen.',
            sp_all_formats: 'Alle Formate',
            sp_tag_recommended: 'empfohlen',
            sp_tag_source: 'Originaldatei, oft gesperrt',
            sp_tag_hls: 'kann abgeschnitten sein',
            sp_kind_video: 'nur Video',
            sp_kind_audio: 'nur Audio',
            sp_kind_av: 'Video + Audio',
            sp_file_desc: 'Dieser Link führt zu einer normalen Datei. Sie wird unverändert heruntergeladen.',
            sp_badge_file: 'Datei',
            sp_back: 'Zurück',
            sp_download: 'Herunterladen',
            sp_status_starting: 'Download startet…',
            sp_status_waiting: 'Wartet in der Warteschlange…',
            sp_status_downloading: 'Lädt herunter…',
            sp_status_processing: 'Datei wird zusammengeführt und geprüft…',
            sp_remaining: 'noch {time}',
            sp_complete: 'Download abgeschlossen',
            sp_save: 'Datei speichern',
            sp_another: 'Weiteren herunterladen',
            sp_failed: 'Download fehlgeschlagen',
            sp_retry: 'Erneut versuchen',
            sp_try_other: 'Anderen Link versuchen',
            sp_err_auth: 'Zugriff verweigert. Die Cookies fehlen, sind abgelaufen oder gehören zu einem anderen Konto.',
            sp_err_not_found: 'Unter diesem Link wurde nichts gefunden. Er wurde evtl. entfernt oder ist unvollständig.',
            sp_err_network: 'Netzwerkfehler. Prüfe deine Verbindung und versuche es erneut.',
            sp_err_unsupported: 'Dieser Link führt weder zu einem Video noch zu einer herunterladbaren Datei.',
            sp_err_rate_limited: 'Zu viele Downloads gleichzeitig. Warte kurz und versuche es erneut.',
            sp_err_private: 'Dieser Inhalt ist privat.',
            sp_err_timeout: 'Der Download dauert sehr lange. Sieh später unter Aufträge auf der Statistikseite nach.',
            sp_hint_auth: 'Öffne den Link im Browser, um sicherzugehen, dass du noch Zugriff hast, und lade dann neue Cookies hoch.',
            sp_hint_auth_none: 'Dieser Link erfordert eine Anmeldung. Lade cookies.txt aus einem Browser hoch, in dem du angemeldet bist.',
            sp_hint_format: 'Öffne „Alle Formate“ und wähle ein DASH-Format.',
        },
    };
    Object.entries(STRINGS).forEach(([lang, dict]) => I18n.extend(lang, dict));
})();

const SP_ERROR_KEYS = ['auth', 'not_found', 'network', 'unsupported', 'rate_limited', 'private'];
const SP_RING = 339.292;

const sp = {
    info: null,
    url: null,
    jobId: null,
    pollTimer: null,
    hasCookies: false,
};

function spEl(id) { return document.getElementById(id); }

function setRaw(el, text) {
    delete el.dataset.i18n;
    delete el.dataset.i18nVars;
    el.textContent = text;
}

function show(id, visible = true) { spEl(id).classList.toggle('hidden', !visible); }

function formatBytes(bytes) {
    if (!bytes) return '';
    if (bytes >= 1073741824) return `${(bytes / 1073741824).toFixed(2)} GB`;
    if (bytes >= 1048576) return `${(bytes / 1048576).toFixed(1)} MB`;
    if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
    return `${bytes} B`;
}

function formatDuration(seconds) {
    if (!seconds) return '';
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}`;
}

function formatEta(seconds) {
    if (!seconds) return '';
    let time;
    if (seconds < 60) time = `${Math.ceil(seconds)} s`;
    else if (seconds < 3600) time = `${Math.ceil(seconds / 60)} min`;
    else time = `${Math.floor(seconds / 3600)} h ${Math.ceil((seconds % 3600) / 60)} min`;
    return t('sp_remaining', { time });
}

/* ---------- cookies ---------- */

function renderCookies(state) {
    sp.cookieState = state;
    sp.hasCookies = !!state.present;
    const panel = spEl('cookiePanel');
    const status = spEl('cookieStatus');
    const domains = spEl('cookieDomains');
    panel.classList.toggle('has-cookies', sp.hasCookies && !state.expired);
    panel.classList.toggle('has-warning', sp.hasCookies && !!state.expired);
    show('cookieRemoveBtn', sp.hasCookies);
    i18n.set(spEl('cookieUploadLabel'), sp.hasCookies ? 'sp_cookies_replace' : 'sp_cookies_upload');

    if (!sp.hasCookies) {
        i18n.set(status, 'sp_cookies_none');
        domains.innerHTML = '';
        show('cookieDomains', false);
        return;
    }
    const date = state.uploaded_at ? new Date(state.uploaded_at * 1000).toLocaleString() : '—';
    const vars = { count: state.count, filename: state.filename || 'cookies.txt', date };
    let text = t('sp_cookies_loaded', vars);
    if (state.expired) text += ' ' + t('sp_cookies_expired', { expired: state.expired });
    setRaw(status, text);
    domains.innerHTML = (state.domains || []).slice(0, 12)
        .map(d => `<span class="sp-domain">${escapeHtml(d)}</span>`).join('')
        + ((state.domains || []).length > 12 ? `<span class="sp-domain">+${state.domains.length - 12}</span>` : '');
    show('cookieDomains', (state.domains || []).length > 0);
}

async function loadCookies() {
    try {
        const res = await fetch('/api/sharepoint/cookies');
        renderCookies(await res.json());
    } catch (e) {
        renderCookies({ present: false });
    }
}

async function uploadCookies(file) {
    if (!file) return;
    const form = new FormData();
    form.append('file', file);
    try {
        const res = await fetch('/api/sharepoint/cookies', { method: 'POST', body: form });
        const data = await res.json();
        if (!data.success) {
            const key = { invalid: 'sp_cookies_invalid', empty: 'sp_cookies_empty', too_large: 'sp_cookies_too_large' }[data.code];
            throw new Error(key ? t(key) : (data.error || t('sp_cookies_invalid')));
        }
        renderCookies(data);
        Toast.success(t('sp_cookies_saved'));
    } catch (e) {
        Toast.error(e.message);
    } finally {
        spEl('cookieInput').value = '';
    }
}

async function removeCookies() {
    await fetch('/api/sharepoint/cookies', { method: 'DELETE' });
    renderCookies({ present: false });
    Toast.info(t('sp_cookies_removed'));
}

spEl('cookieInput').addEventListener('change', e => uploadCookies(e.target.files[0]));

(function setupCookieDrop() {
    const panel = spEl('cookiePanel');
    ['dragenter', 'dragover'].forEach(type => panel.addEventListener(type, e => {
        if (![...e.dataTransfer.types].includes('Files')) return;
        e.preventDefault();
        panel.classList.add('dragover');
    }));
    ['dragleave', 'drop'].forEach(type => panel.addEventListener(type, () => panel.classList.remove('dragover')));
    panel.addEventListener('drop', e => {
        if (!e.dataTransfer.files.length) return;
        e.preventDefault();
        uploadCookies(e.dataTransfer.files[0]);
    });
})();

/* ---------- info ---------- */

function formatTags(f) {
    const tags = [];
    const id = f.format_id || '';
    if (id.startsWith('dash')) tags.push(`<span class="sp-format-tag">${escapeHtml(t('sp_tag_recommended'))}</span>`);
    if (id === 'source') tags.push(`<span class="sp-format-tag warn">${escapeHtml(t('sp_tag_source'))}</span>`);
    if (id.startsWith('hls')) tags.push(`<span class="sp-format-tag warn">${escapeHtml(t('sp_tag_hls'))}</span>`);
    return tags.join('');
}

function formatSelector(f) {
    if (f.kind === 'video') return `${f.format_id}+ba[format_id^=dash]/${f.format_id}+ba/${f.format_id}`;
    return f.format_id;
}

function renderFormats(formats) {
    const list = spEl('formatList');
    list.innerHTML = '';
    const rank = f => (f.format_id || '').startsWith('dash') ? 0 : f.format_id === 'source' ? 2 : 1;
    formats = formats
        .filter(f => f.kind !== 'unknown' || f.format_id === 'source')
        .sort((a, b) => rank(a) - rank(b));
    show('formatsDetails', formats.length > 0);
    formats.forEach(f => {
        const label = document.createElement('label');
        label.className = 'sp-option';
        const kindKey = { video: 'sp_kind_video', audio: 'sp_kind_audio', av: 'sp_kind_av' }[f.kind];
        const parts = [
            `<code>${escapeHtml(f.format_id)}</code>`,
            f.resolution && f.resolution !== 'audio only' ? `<span>${escapeHtml(f.resolution)}</span>` : '',
            kindKey ? `<span class="sp-format-tag">${escapeHtml(t(kindKey))}</span>` : '',
            f.ext ? `<span class="sp-format-tag">${escapeHtml(f.ext)}</span>` : '',
            f.filesize ? `<span class="sp-format-tag">~${escapeHtml(formatBytes(f.filesize))}</span>` : '',
            formatTags(f),
        ].filter(Boolean).join('');
        label.innerHTML = `<input type="radio" name="spMode" value="format"><span class="sp-format-row">${parts}</span>`;
        label.querySelector('input').dataset.format = formatSelector(f);
        list.appendChild(label);
    });
}

function renderInfo(data) {
    sp.info = data;
    const isFile = data.kind === 'file';
    setRaw(spEl('infoTitle'), data.title || sp.url);

    const meta = [];
    if (data.uploader) meta.push(data.uploader);
    if (data.duration) meta.push(formatDuration(data.duration));
    if (data.height) meta.push(`${data.height}p`);
    if (isFile && data.filesize) meta.push(formatBytes(data.filesize));
    if (isFile && data.content_type) meta.push(data.content_type);
    spEl('infoMeta').textContent = meta.join(' · ');

    const thumb = spEl('thumbnail');
    thumb.hidden = !data.thumbnail;
    if (data.thumbnail) thumb.src = data.thumbnail;

    const badge = spEl('infoBadge');
    if (isFile) i18n.set(badge, 'sp_badge_file');
    else setRaw(badge, data.extractor || 'video');

    show('mediaOptions', !isFile);
    show('fileOptions', isFile);
    if (!isFile) {
        document.querySelector('input[name="spMode"][value="auto"]').checked = true;
        show('audioOption', data.has_audio !== false);
        renderFormats(data.formats || []);
    }

    show('inputSection', false);
    show('infoSection');
}

async function fetchInfo() {
    const url = spEl('urlInput').value.trim();
    if (!url) return;
    if (!/^https?:\/\//i.test(url)) {
        Toast.error(t('sp_invalid_url'));
        return;
    }
    sp.url = url;
    const btn = spEl('fetchBtn');
    const original = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = i18n.html('sp_checking');
    try {
        const res = await fetch('/api/sharepoint/info', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url }),
        });
        const data = await res.json();
        if (!data.success) {
            showError(data.error, data.category, false);
            return;
        }
        renderInfo(data);
    } catch (e) {
        showError(e.message, 'network', false);
    } finally {
        btn.disabled = false;
        btn.innerHTML = original;
    }
}

spEl('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') fetchInfo(); });

/* ---------- download ---------- */

function selectedMode() {
    if (sp.info?.kind === 'file') return { mode: 'file' };
    const input = document.querySelector('input[name="spMode"]:checked');
    if (!input) return { mode: 'auto' };
    if (input.value === 'format') return { mode: 'format', format_id: input.dataset.format };
    return { mode: input.value };
}

function setProgress(pct) {
    const value = Math.max(0, Math.min(100, Math.round(pct || 0)));
    spEl('progressPercent').textContent = `${value}%`;
    spEl('progressCircle').style.strokeDashoffset = SP_RING * (1 - value / 100);
}

async function startDownload() {
    if (!sp.url) return;
    ['infoSection', 'errorSection', 'resultSection'].forEach(id => show(id, false));
    show('statusArea');
    setProgress(0);
    i18n.set(spEl('statusText'), 'sp_status_starting');
    spEl('speedText').textContent = '';

    try {
        const res = await fetch('/api/sharepoint/download', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: sp.url, title: sp.info?.title || '', ...selectedMode() }),
        });
        const data = await res.json();
        if (!data.success) throw new Error(data.error || t('sp_failed'));
        sp.jobId = data.job_id;
        if (window.OmniJobs) OmniJobs.refresh();
        poll(Date.now(), 1000);
    } catch (e) {
        showError(e.message, 'unknown', true);
    }
}

function poll(startedAt, interval) {
    if (Date.now() - startedAt > 3 * 60 * 60 * 1000) {
        showError(null, 'timeout', false);
        return;
    }
    sp.pollTimer = setTimeout(async () => {
        try {
            const res = await fetch(`/api/sharepoint/status/${sp.jobId}`);
            const s = await res.json();
            if (s.status === 'completed') {
                show('statusArea', false);
                show('resultSection');
                setRaw(spEl('resultFilename'), s.filename || '');
                spEl('resultDownloadBtn').href = `/api/sharepoint/download-file/${sp.jobId}`;
                Toast.success(t('sp_complete'));
                return;
            }
            if (s.status === 'error') {
                showError(s.error, s.category, s.retry_possible !== false);
                return;
            }
            setProgress(s.progress);
            const statusKey = s.status_text === 'processing' ? 'sp_status_processing'
                : s.status === 'pending' ? 'sp_status_waiting' : 'sp_status_downloading';
            i18n.set(spEl('statusText'), statusKey);
            const parts = [];
            if (s.downloaded) parts.push(s.total ? `${formatBytes(s.downloaded)} / ${formatBytes(s.total)}` : formatBytes(s.downloaded));
            if (s.speed) parts.push(`${formatBytes(s.speed)}/s`);
            if (s.eta) parts.push(formatEta(s.eta));
            spEl('speedText').textContent = parts.join(' · ');
            poll(startedAt, 1000);
        } catch (e) {
            poll(startedAt, Math.min(interval * 2, 8000));
        }
    }, interval);
}

function showError(message, category, retryPossible) {
    clearTimeout(sp.pollTimer);
    ['statusArea', 'infoSection', 'inputSection', 'resultSection'].forEach(id => show(id, false));
    show('errorSection');

    const text = spEl('errorText');
    if (category === 'timeout') i18n.set(text, 'sp_err_timeout');
    else if (SP_ERROR_KEYS.includes(category)) i18n.set(text, `sp_err_${category}`);
    else if (message) setRaw(text, message);
    else i18n.set(text, 'sp_failed');

    const hintKey = category === 'auth' ? (sp.hasCookies ? 'sp_hint_auth' : 'sp_hint_auth_none')
        : category === 'format_error' && sp.info?.kind === 'media' ? 'sp_hint_format' : null;
    show('errorHint', !!hintKey);
    if (hintKey) i18n.set(spEl('errorHintText'), hintKey);

    show('retryBtn', !!retryPossible && !!sp.info);
    Toast.error(text.textContent);
}

function resetPage() {
    clearTimeout(sp.pollTimer);
    sp.jobId = null;
    ['infoSection', 'statusArea', 'resultSection', 'errorSection'].forEach(id => show(id, false));
    show('inputSection');
    spEl('urlInput').focus();
}

document.addEventListener('paste', e => {
    const active = document.activeElement;
    if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA')) return;
    const text = (e.clipboardData || window.clipboardData).getData('text').trim();
    if (/^https?:\/\//i.test(text) && !spEl('inputSection').classList.contains('hidden')) {
        spEl('urlInput').value = text;
        fetchInfo();
    }
});

document.addEventListener('languagechange', () => {
    if (sp.cookieState) renderCookies(sp.cookieState);
});

loadCookies();
const preset = new URLSearchParams(location.search).get('url');
if (preset) {
    spEl('urlInput').value = preset;
    fetchInfo();
}
