(function () {
    const STRINGS = {
        en: {
            sp_page_title: 'SharePoint Downloader - OmniConv',
            sp_hero_title: '<span class="hero-heading-accent">SharePoint</span> Downloader',
            sp_url_public: 'Recordings that need a login also need your cookies. OmniConv will ask for them.',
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
            sp_url_desc: 'Copy the link to the recording from SharePoint or Teams and paste it below.',
            sp_url_placeholder: 'Paste the link here',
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
            sp_status_queued: 'Too many downloads are running. This one starts on its own.',
            sp_err_disk_full: 'There is not enough free disk space.',
            sp_err_invalid_url: 'This link is not valid or its address is not allowed.',
            sp_cookies_kept: 'The uploaded cookies are kept for {days} days after the last use.',
            sp_hint_auth: 'Open the link in your browser to make sure you still have access, then export and upload fresh cookies.',
            sp_hint_auth_none: 'This link needs a login. Upload cookies.txt from a browser where you are signed in.',
            sp_hint_format: 'Open "All formats" and pick a DASH format.',
        },
        pl: {
            sp_page_title: 'Pobieranie z SharePoint - OmniConv',
            sp_hero_title: 'Pobieranie z <span class="hero-heading-accent">SharePoint</span>',
            sp_url_public: 'Nagranie wymagające logowania potrzebuje ciasteczek. OmniConv poprosi o nie, gdy będą potrzebne.',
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
            sp_url_desc: 'Skopiuj link do nagrania z SharePoint lub Teams i wklej go poniżej.',
            sp_url_placeholder: 'Wklej tutaj link',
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
            sp_status_queued: 'Trwa już kilka pobrań. To zacznie się samo.',
            sp_err_disk_full: 'Na dysku jest za mało wolnego miejsca.',
            sp_err_invalid_url: 'Ten link jest nieprawidłowy albo jego adres jest niedozwolony.',
            sp_cookies_kept: 'Wgrane ciasteczka są trzymane {days} dni od ostatniego użycia.',
            sp_hint_auth: 'Otwórz link w przeglądarce, żeby upewnić się, że nadal masz dostęp, potem wyeksportuj i wgraj świeże ciasteczka.',
            sp_hint_auth_none: 'Ten link wymaga logowania. Wgraj cookies.txt z przeglądarki, w której jesteś zalogowany.',
            sp_hint_format: 'Otwórz „Wszystkie formaty” i wybierz format DASH.',
        },
        de: {
            sp_page_title: 'SharePoint-Downloader - OmniConv',
            sp_hero_title: '<span class="hero-heading-accent">SharePoint</span>-Downloader',
            sp_url_public: 'Aufnahmen mit Anmeldung brauchen deine Cookies. OmniConv fragt danach, wenn sie nötig sind.',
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
            sp_url_desc: 'Kopiere den Link zur Aufnahme aus SharePoint oder Teams und füge ihn unten ein.',
            sp_url_placeholder: 'Link hier einfügen',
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
            sp_status_queued: 'Es laufen schon mehrere Downloads. Dieser startet von selbst.',
            sp_err_disk_full: 'Auf dem Datenträger ist zu wenig Platz.',
            sp_err_invalid_url: 'Dieser Link ist ungültig oder seine Adresse ist nicht erlaubt.',
            sp_cookies_kept: 'Die hochgeladenen Cookies werden {days} Tage nach der letzten Nutzung aufbewahrt.',
            sp_hint_auth: 'Öffne den Link im Browser, um sicherzugehen, dass du noch Zugriff hast, und lade dann neue Cookies hoch.',
            sp_hint_auth_none: 'Dieser Link erfordert eine Anmeldung. Lade cookies.txt aus einem Browser hoch, in dem du angemeldet bist.',
            sp_hint_format: 'Öffne „Alle Formate“ und wähle ein DASH-Format.',
        },
        es: {
            sp_page_title: 'Descargar de SharePoint - OmniConv',
            sp_hero_title: 'Descarga de <span class="hero-heading-accent">SharePoint</span>',
            sp_url_public: 'Las grabaciones que exigen iniciar sesión también necesitan tus cookies. OmniConv te las pedirá.',
            sp_cookies_title: 'Cookies',
            sp_cookies_none: 'No has subido cookies. Los enlaces públicos funcionan igualmente.',
            sp_cookies_loaded: '{count} cookies de {filename}, subidas el {date}',
            sp_cookies_expired: '{expired} de ellas han caducado. Si la descarga falla, exporta cookies nuevas.',
            sp_cookies_upload: 'Subir cookies.txt',
            sp_cookies_replace: 'Reemplazar',
            sp_cookies_remove: 'Quitar',
            sp_cookies_saved: 'Cookies guardadas',
            sp_cookies_removed: 'Cookies eliminadas',
            sp_cookies_invalid: 'Este no es un archivo cookies.txt en formato Netscape.',
            sp_cookies_empty: 'El archivo no contiene cookies.',
            sp_cookies_too_large: 'El archivo es demasiado grande para ser un cookies.txt.',
            sp_cookies_how: '¿Cómo consigo el archivo cookies.txt?',
            sp_cookies_step1: 'Inicia sesión en SharePoint en tu navegador y abre la grabación una vez.',
            sp_cookies_step2: 'Exporta las cookies de ese sitio con una extensión como "cookies.txt" (Firefox) o "Get cookies.txt LOCALLY" (Chrome, Brave, Edge).',
            sp_cookies_step3: 'Sube el archivo aquí o suéltalo sobre esta tarjeta. Se queda en este ordenador y se usa solo para tus descargas.',
            sp_url_title: 'Enlace',
            sp_url_desc: 'Copia el enlace de la grabación en SharePoint o Teams y pégalo abajo.',
            sp_url_placeholder: 'Pega aquí el enlace',
            sp_check: 'Comprobar el enlace',
            sp_checking: 'Comprobando…',
            sp_invalid_url: 'Escribe un enlace que empiece por http:// o https://',
            sp_choose: 'Qué descargar',
            sp_mode_auto: 'Vídeo, la mejor calidad',
            sp_mode_auto_desc: 'La grabación completa en un MP4. Funciona aunque el botón Descargar esté desactivado.',
            sp_mode_audio: 'Solo audio (MP3)',
            sp_mode_audio_desc: 'Archivo más pequeño, útil para transcribir.',
            sp_all_formats: 'Todos los formatos',
            sp_tag_recommended: 'recomendado',
            sp_tag_source: 'archivo original, a menudo bloqueado',
            sp_tag_hls: 'puede quedar cortado',
            sp_kind_video: 'solo vídeo',
            sp_kind_audio: 'solo audio',
            sp_kind_av: 'vídeo + audio',
            sp_file_desc: 'Este enlace lleva a un archivo normal. Se descargará tal cual.',
            sp_badge_file: 'archivo',
            sp_back: 'Atrás',
            sp_download: 'Descargar',
            sp_status_starting: 'Iniciando la descarga…',
            sp_status_waiting: 'Esperando en la cola…',
            sp_status_downloading: 'Descargando…',
            sp_status_processing: 'Uniendo y comprobando el archivo…',
            sp_remaining: 'quedan {time}',
            sp_complete: 'Descarga terminada',
            sp_save: 'Guardar archivo',
            sp_another: 'Descargar otro',
            sp_failed: 'La descarga ha fallado',
            sp_retry: 'Reintentar',
            sp_try_other: 'Probar con otro enlace',
            sp_err_auth: 'Acceso denegado. Faltan las cookies, han caducado o son de otra cuenta.',
            sp_err_not_found: 'No hay nada en este enlace. Puede que lo hayan borrado o que la dirección esté incompleta.',
            sp_err_network: 'Error de red. Comprueba la conexión e inténtalo de nuevo.',
            sp_err_unsupported: 'Este enlace no lleva a un vídeo ni a un archivo que se pueda descargar.',
            sp_err_rate_limited: 'Demasiadas descargas a la vez. Espera un momento e inténtalo de nuevo.',
            sp_err_private: 'Este contenido es privado.',
            sp_status_queued: 'Hay demasiadas descargas en curso. Esta empezará sola.',
            sp_err_disk_full: 'No hay suficiente espacio libre en el disco.',
            sp_err_invalid_url: 'Este enlace no es válido o su dirección no está permitida.',
            sp_cookies_kept: 'Las cookies subidas se conservan {days} días después del último uso.',
            sp_hint_auth: 'Abre el enlace en tu navegador para asegurarte de que sigues teniendo acceso y luego exporta y sube cookies nuevas.',
            sp_hint_auth_none: 'Este enlace exige iniciar sesión. Sube el cookies.txt de un navegador donde tengas la sesión abierta.',
            sp_hint_format: 'Abre "Todos los formatos" y elige un formato DASH.'
        },
    };
    Object.entries(STRINGS).forEach(([lang, dict]) => I18n.extend(lang, dict));
})();

const SP_ERROR_KEYS = ['auth', 'not_found', 'network', 'unsupported', 'rate_limited', 'private', 'disk_full', 'invalid_url'];
const SP_API = '/api/sharepoint';

const sp = {
    info: null,
    url: null,
    jobId: null,
    watcher: null,
    hasCookies: false,
};

function spEl(id) { return document.getElementById(id); }

const { setRaw, formatDuration, setRing: setProgress } = MediaJob;

function show(id, visible = true) { spEl(id).classList.toggle('hidden', !visible); }

function renderCookies(state) {
    sp.cookieState = state;
    sp.hasCookies = !!state.present;
    show('cookiePanel', sp.hasCookies || Boolean(sp.needsCookies));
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
    else if (state.kept_days) text += '. ' + t('sp_cookies_kept', { days: state.kept_days });
    setRaw(status, text);
    domains.innerHTML = (state.domains || []).slice(0, 12)
        .map(d => `<span class="sp-domain">${escapeHtml(d)}</span>`).join('')
        + ((state.domains || []).length > 12 ? `<span class="sp-domain">+${state.domains.length - 12}</span>` : '');
    show('cookieDomains', (state.domains || []).length > 0);
}

async function loadCookies() {
    try {
        const res = await fetch('/api/sharepoint/cookies');
        renderCookies((await res.json()).data || { present: false });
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
            throw new Error(key ? t(key) : (data.error?.message || t('sp_cookies_invalid')));
        }
        renderCookies(data.data);
        Toast.success(t('sp_cookies_saved'));
        if (sp.needsCookies && sp.url) {
            sp.needsCookies = false;
            resetPage();
            fetchInfo();
        }
    } catch (e) {
        Toast.error(e.message);
    } finally {
        spEl('cookieInput').value = '';
    }
}

async function removeCookies() {
    try {
        await OmniApi.request('/api/sharepoint/cookies', { method: 'DELETE' });
    } catch (error) {
        return Toast.error(error.message);
    }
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

    MediaJob.setThumbnail(spEl('thumbnail'), data.thumbnail);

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
            showError(data.error?.message, data.category, false);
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

const ACTIONS = { removeCookies, fetchInfo, resetPage, startDownload, cancelDownload };
document.querySelectorAll('[data-action]').forEach(button => button.addEventListener('click', () => ACTIONS[button.dataset.action]?.()));
spEl('urlInput').addEventListener('keydown', e => { if (e.key === 'Enter') fetchInfo(); });

function selectedMode() {
    if (sp.info?.kind === 'file') return { mode: 'file' };
    const input = document.querySelector('input[name="spMode"]:checked');
    if (!input) return { mode: 'auto' };
    if (input.value === 'format') return { mode: 'format', format_id: input.dataset.format };
    return { mode: input.value };
}

async function startDownload() {
    if (!sp.url) return;
    sp.jobId = null;
    sp.cancelled = false;
    ['infoSection', 'errorSection', 'resultSection'].forEach(id => show(id, false));
    show('statusArea');
    setProgress(0);
    i18n.set(spEl('statusText'), 'sp_status_starting');
    spEl('speedText').textContent = '';

    spEl('cancelBtn').disabled = false;
    try {
        const started = await MediaJob.call(`${SP_API}/download`, { url: sp.url, title: sp.info?.title || '', ...selectedMode() });
        sp.jobId = started.job_id;
        if (sp.cancelled) MediaJob.cancel(SP_API, sp.jobId);
        OmniJobs.refresh();
        sp.watcher = MediaJob.watch(SP_API, sp.jobId, renderStatus);
        const job = await sp.watcher.promise;
        show('statusArea', false);
        show('resultSection');
        setRaw(spEl('resultFilename'), job.filename || '');
        spEl('resultDownloadBtn').href = `${SP_API}/download-file/${sp.jobId}`;
    } catch (e) {
        if (e.category === 'cancelled') {
            show('statusArea', false);
            show('infoSection');
            Toast.info(t('err_cancelled'));
        } else showError(e.message, e.category, e.retry !== false);
    } finally {
        OmniJobs.refresh();
    }
}

function renderStatus(s) {
    setProgress(s.progress);
    const statusKey = s.status_text === 'processing' ? 'sp_status_processing'
        : s.status_text === 'queued' ? (s.queue_position ? 'yt_status_queue_position' : 'sp_status_queued')
        : s.status === 'pending' ? 'sp_status_waiting' : 'sp_status_downloading';
    i18n.set(spEl('statusText'), statusKey, { position: s.queue_position });
    const parts = [];
    if (s.downloaded) parts.push(s.total ? `${formatBytes(s.downloaded)} / ${formatBytes(s.total)}` : formatBytes(s.downloaded));
    if (s.speed) parts.push(`${formatBytes(s.speed)}/s`);
    if (s.eta) parts.push(t('sp_remaining', { time: MediaJob.formatTime(s.eta) }));
    spEl('speedText').textContent = parts.join(' · ');
}

function cancelDownload() {
    spEl('cancelBtn').disabled = true;
    i18n.set(spEl('statusText'), 'conv_status_cancelling');
    sp.cancelled = true;
    if (sp.jobId) MediaJob.cancel(SP_API, sp.jobId);
}

function showError(message, category, retryPossible) {
    ['statusArea', 'infoSection', 'inputSection', 'resultSection'].forEach(id => show(id, false));
    show('errorSection');

    const text = spEl('errorText');
    if (SP_ERROR_KEYS.includes(category)) i18n.set(text, `sp_err_${category}`);
    else if (message) setRaw(text, message);
    else i18n.set(text, 'sp_failed');

    if (category === 'auth') {
        sp.needsCookies = true;
        show('cookiePanel');
    }
    const hintKey = category === 'auth' ? (sp.hasCookies ? 'sp_hint_auth' : 'sp_hint_auth_none')
        : category === 'format_error' && sp.info?.kind === 'media' ? 'sp_hint_format' : null;
    show('errorHint', !!hintKey);
    if (hintKey) i18n.set(spEl('errorHintText'), hintKey);

    show('retryBtn', !!retryPossible && !!sp.info);
}

function resetPage() {
    sp.watcher?.stop();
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
