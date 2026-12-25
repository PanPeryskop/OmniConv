import ctypes
import faulthandler
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import urllib.request
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False

FROZEN = getattr(sys, 'frozen', False)
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))
START_ENV = dict(os.environ)
load_dotenv(os.path.join(APP_DIR, '.env'))
PORT = int(os.environ.get('OMNICONV_PORT', '5000'))
LOCAL_URL = f'http://127.0.0.1:{PORT}'
ARGS = set(sys.argv[1:])
AUTOSTART = '--autostart' in ARGS
OPEN_BROWSER = not AUTOSTART and '--no-browser' not in ARGS
IS_WINDOWS = sys.platform == 'win32'
CREATE_NO_WINDOW = 0x08000000
LOG_DIR = os.path.join(APP_DIR, 'logs')
LOG_FILE = os.path.join(LOG_DIR, 'omniconv.log')
CRASH_FILE = os.path.join(LOG_DIR, 'crash.log')
START_SECONDS = 120
CLOSE_SECONDS = 20
MAX_CRASH_BYTES = 1024 * 1024
MAX_INTERRUPTED = 3
MAX_SHOWN_NAME = 40
YTDLP_UPDATE_FILE = os.path.join(APP_DIR, 'data', 'yt-dlp-update.json')
YTDLP_WHEELS = os.path.join(APP_DIR, 'data', 'yt-dlp-wheels')
YTDLP_REQUIREMENTS = os.path.join(APP_DIR, 'data', 'yt-dlp-requirements.txt')
YTDLP_PUBLISHER = 'yt-dlp/yt-dlp'
YTDLP_MIN_AGE = timedelta(days=2)
STARTUP_LNK = os.path.join(
    os.environ.get('APPDATA', ''), 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', 'OmniConv.lnk'
)

TEXTS = {
    'pl': {
        'file_ready': 'Gotowe: {name}',
        'file_failed': 'Nie udało się: {name}. Powód jest w Zadaniach.',
        'starting': 'uruchamianie…',
        'updating': 'aktualizacja yt-dlp…',
        'running': 'działa',
        'ytdlp': 'yt-dlp {version}',
        'ytdlp_updated': 'Zaktualizowano yt-dlp do wersji {version}.',
        'ytdlp_ready': 'Pobrano yt-dlp {version}. Zainstaluje się przy następnym uruchomieniu.',
        'error': 'błąd serwera',
        'status': 'OmniConv: {state}',
        'open': 'Otwórz OmniConv',
        'youtube': 'Pobieranie wideo',
        'pdf': 'Narzędzia PDF',
        'outputs': 'Folder z plikami',
        'copy_lan': 'Kopiuj adres dla telefonu (kod: {code})',
        'autostart': 'Uruchamiaj razem z Windows',
        'logs': 'Pokaż logi',
        'restart': 'Uruchom ponownie',
        'quit': 'Zakończ',
        'tip_starting': 'OmniConv: uruchamianie…',
        'tip_running': 'OmniConv działa: {url}\nKliknij, aby otworzyć',
        'tip_error': 'OmniConv: błąd serwera, zobacz logi',
        'copied': 'Skopiowano {url}',
        'wait': 'OmniConv jeszcze się uruchamia. Otworzę przeglądarkę, gdy będzie gotowy.',
        'autostart_failed': 'Nie udało się zmienić autostartu.',
        'server_failed': 'Serwer nie wystartował. Szczegóły w logach.',
        'database_restored': 'Baza danych OmniConv była uszkodzona. Wczytano kopię z {when}. Nowsze zmiany mogą być niewidoczne.\n\nUszkodzony plik nie został usunięty. Leży tutaj:\n{folder}',
        'database_empty': 'Baza danych OmniConv była uszkodzona i nie ma jej kopii. OmniConv zaczyna z pustą listą.\n\nUszkodzony plik nie został usunięty. Leży tutaj:\n{folder}',
        'start_disk_full': 'OmniConv nie może wystartować, bo dysk jest pełny. Zwolnij trochę miejsca i uruchom go ponownie.',
        'close_stopped': 'Trwające zadania: {count}. Jeśli teraz zamkniesz OmniConv, zostaną przerwane.',
        'close_live': 'Trwa nagrywanie wykładu. To, co już nagrane, zostanie. Dalszy ciąg przepadnie, jeśli zamkniesz też stronę.',
        'close_night_started': 'Rozpoczęte zadania nocne: {count}. Zaczną się od nowa, gdy znowu włączysz OmniConv.',
        'close_night_waiting': 'Zadania czekające na noc: {count}. Nie znikną, ale ruszą dopiero, gdy OmniConv będzie włączony.',
        'close_question': 'Zamknąć?',
        'ended_suddenly': 'Ostatnio OmniConv nagle się zamknął podczas pracy nad: {names}. Szczegóły są w Zadaniach.',
        'folders_started_over': 'Spis plików z obserwowanych folderów był uszkodzony. Pliki, które już w nich były, zostały pominięte. Nowe będą przerabiane jak dotąd.',
        'port_taken': 'Port {port} zajmuje inny program, więc OmniConv nie może wystartować. Zamknij ten program albo ustaw inny port w pliku .env, na przykład OMNICONV_PORT=5050.',
        'still_starting': 'OmniConv jest już uruchomiony, ale nie odpowiada. Zakończ go w zasobniku obok zegara albo w Menedżerze zadań i uruchom ponownie.',
    },
    'en': {
        'file_ready': 'Ready: {name}',
        'file_failed': 'This did not work: {name}. See Jobs for the reason.',
        'starting': 'starting…',
        'updating': 'updating yt-dlp…',
        'running': 'running',
        'ytdlp': 'yt-dlp {version}',
        'ytdlp_updated': 'yt-dlp updated to {version}.',
        'ytdlp_ready': 'yt-dlp {version} is downloaded and will be installed at the next start.',
        'error': 'server error',
        'status': 'OmniConv: {state}',
        'open': 'Open OmniConv',
        'youtube': 'Video downloader',
        'pdf': 'PDF tools',
        'outputs': 'Output folder',
        'copy_lan': 'Copy the address for a phone (code: {code})',
        'autostart': 'Start with Windows',
        'logs': 'Show logs',
        'restart': 'Restart',
        'quit': 'Quit',
        'tip_starting': 'OmniConv: starting…',
        'tip_running': 'OmniConv is running: {url}\nClick to open',
        'tip_error': 'OmniConv: server error, see logs',
        'copied': 'Copied {url}',
        'wait': 'OmniConv is still starting. The browser will open when it is ready.',
        'autostart_failed': 'Could not change the autostart setting.',
        'server_failed': 'The server did not start. See the logs for details.',
        'database_restored': 'The OmniConv database was damaged. A copy from {when} was loaded. Later changes may be missing.\n\nThe damaged file was not deleted. It is here:\n{folder}',
        'database_empty': 'The OmniConv database was damaged and there is no copy of it. OmniConv starts with an empty list.\n\nThe damaged file was not deleted. It is here:\n{folder}',
        'start_disk_full': 'OmniConv cannot start because the disk is full. Free some space and start it again.',
        'close_stopped': 'Jobs in progress: {count}. Closing OmniConv now will stop them.',
        'close_live': 'A lecture is being recorded. What is recorded so far stays. The rest is lost if you also close the page.',
        'close_night_started': 'Night jobs already started: {count}. They will begin again when you open OmniConv.',
        'close_night_waiting': 'Jobs waiting for the night: {count}. They are kept, but they start only while OmniConv is open.',
        'close_question': 'Close it?',
        'ended_suddenly': 'Last time OmniConv closed suddenly while working on: {names}. See Jobs for details.',
        'folders_started_over': 'The list of files in watched folders was damaged. Files already there were left alone. New ones are handled as before.',
        'port_taken': 'Another program uses port {port}, so OmniConv cannot start. Close that program or set another port in the .env file, for example OMNICONV_PORT=5050.',
        'still_starting': 'OmniConv is already running but does not answer. Quit it from the tray next to the clock or in Task Manager, then start it again.',
    },
    'de': {
        'file_ready': 'Fertig: {name}',
        'file_failed': 'Das hat nicht geklappt: {name}. Den Grund findest du unter Aufgaben.',
        'starting': 'wird gestartet…',
        'updating': 'yt-dlp wird aktualisiert…',
        'running': 'läuft',
        'ytdlp': 'yt-dlp {version}',
        'ytdlp_updated': 'yt-dlp wurde auf Version {version} aktualisiert.',
        'ytdlp_ready': 'yt-dlp {version} ist heruntergeladen und wird beim nächsten Start installiert.',
        'error': 'Serverfehler',
        'status': 'OmniConv: {state}',
        'open': 'OmniConv öffnen',
        'youtube': 'Video herunterladen',
        'pdf': 'PDF-Werkzeuge',
        'outputs': 'Ordner mit Ergebnissen',
        'copy_lan': 'Adresse fürs Handy kopieren (Code: {code})',
        'autostart': 'Mit Windows starten',
        'logs': 'Protokoll anzeigen',
        'restart': 'Neu starten',
        'quit': 'Beenden',
        'tip_starting': 'OmniConv wird gestartet…',
        'tip_running': 'OmniConv läuft: {url}\nZum Öffnen klicken',
        'tip_error': 'OmniConv: Serverfehler, siehe Protokoll',
        'copied': '{url} kopiert',
        'wait': 'OmniConv startet noch. Der Browser öffnet sich, sobald es bereit ist.',
        'autostart_failed': 'Der Autostart konnte nicht geändert werden.',
        'server_failed': 'Der Server ist nicht gestartet. Einzelheiten stehen im Protokoll.',
        'database_restored': 'Die Datenbank von OmniConv war beschädigt. Eine Kopie vom {when} wurde geladen. Spätere Änderungen können fehlen.\n\nDie beschädigte Datei wurde nicht gelöscht. Sie liegt hier:\n{folder}',
        'database_empty': 'Die Datenbank von OmniConv war beschädigt und es gibt keine Kopie. OmniConv beginnt mit einer leeren Liste.\n\nDie beschädigte Datei wurde nicht gelöscht. Sie liegt hier:\n{folder}',
        'start_disk_full': 'OmniConv kann nicht starten, weil der Datenträger voll ist. Gib etwas Platz frei und starte es neu.',
        'close_stopped': 'Laufende Aufgaben: {count}. Wenn du OmniConv jetzt schließt, werden sie abgebrochen.',
        'close_live': 'Eine Vorlesung wird gerade aufgenommen. Das bisher Aufgenommene bleibt. Der Rest geht verloren, wenn du auch die Seite schließt.',
        'close_night_started': 'Begonnene Nachtaufgaben: {count}. Sie beginnen von vorn, wenn du OmniConv wieder öffnest.',
        'close_night_waiting': 'Aufgaben, die auf die Nacht warten: {count}. Sie bleiben erhalten, starten aber nur, wenn OmniConv geöffnet ist.',
        'close_question': 'Schließen?',
        'ended_suddenly': 'OmniConv wurde zuletzt plötzlich beendet, während es daran arbeitete: {names}. Einzelheiten stehen unter Aufgaben.',
        'folders_started_over': 'Die Dateiliste der überwachten Ordner war beschädigt. Vorhandene Dateien wurden ausgelassen. Neue werden wie bisher bearbeitet.',
        'port_taken': 'Port {port} wird von einem anderen Programm benutzt, deshalb kann OmniConv nicht starten. Schließe das Programm oder stelle in der Datei .env einen anderen Port ein, zum Beispiel OMNICONV_PORT=5050.',
        'still_starting': 'OmniConv läuft bereits, antwortet aber nicht. Beende es im Infobereich neben der Uhr oder im Task-Manager und starte es neu.',
    },
    'es': {
        'file_ready': 'Listo: {name}',
        'file_failed': 'No ha funcionado: {name}. El motivo está en Tareas.',
        'starting': 'iniciando…',
        'updating': 'actualizando yt-dlp…',
        'running': 'en marcha',
        'ytdlp': 'yt-dlp {version}',
        'ytdlp_updated': 'yt-dlp se ha actualizado a {version}.',
        'ytdlp_ready': 'yt-dlp {version} está descargado y se instalará en el próximo inicio.',
        'error': 'error del servidor',
        'status': 'OmniConv: {state}',
        'open': 'Abrir OmniConv',
        'youtube': 'Descargar vídeo',
        'pdf': 'Herramientas PDF',
        'outputs': 'Carpeta de resultados',
        'copy_lan': 'Copiar la dirección para el teléfono (código: {code})',
        'autostart': 'Iniciar con Windows',
        'logs': 'Mostrar los registros',
        'restart': 'Reiniciar',
        'quit': 'Salir',
        'tip_starting': 'OmniConv: iniciando…',
        'tip_running': 'OmniConv está en marcha: {url}\nHaz clic para abrirlo',
        'tip_error': 'OmniConv: error del servidor, consulta los registros',
        'copied': 'Se ha copiado {url}',
        'wait': 'OmniConv todavía se está iniciando. El navegador se abrirá cuando esté listo.',
        'autostart_failed': 'No se ha podido cambiar el inicio automático.',
        'server_failed': 'El servidor no se ha iniciado. Los detalles están en los registros.',
        'database_restored': 'La base de datos de OmniConv estaba dañada. Se cargó una copia del {when}. Pueden faltar cambios posteriores.\n\nEl archivo dañado no se ha borrado. Está aquí:\n{folder}',
        'database_empty': 'La base de datos de OmniConv estaba dañada y no hay ninguna copia. OmniConv empieza con una lista vacía.\n\nEl archivo dañado no se ha borrado. Está aquí:\n{folder}',
        'start_disk_full': 'OmniConv no puede iniciarse porque el disco está lleno. Libera algo de espacio y vuelve a iniciarlo.',
        'close_stopped': 'Tareas en curso: {count}. Si cierras OmniConv ahora, se detendrán.',
        'close_live': 'Se está grabando una clase. Lo grabado hasta ahora se conserva. El resto se pierde si también cierras la página.',
        'close_night_started': 'Tareas nocturnas ya iniciadas: {count}. Empezarán de nuevo cuando vuelvas a abrir OmniConv.',
        'close_night_waiting': 'Tareas que esperan a la noche: {count}. No se pierden, pero solo empiezan con OmniConv abierto.',
        'close_question': '¿Cerrarlo?',
        'ended_suddenly': 'La última vez OmniConv se cerró de repente mientras trabajaba en: {names}. Los detalles están en Tareas.',
        'folders_started_over': 'La lista de archivos de las carpetas vigiladas estaba dañada. Los que ya estaban se omitieron. Los nuevos se procesan como antes.',
        'port_taken': 'Otro programa usa el puerto {port}, así que OmniConv no puede iniciarse. Cierra ese programa o indica otro puerto en el archivo .env, por ejemplo OMNICONV_PORT=5050.',
        'still_starting': 'OmniConv ya está abierto, pero no responde. Ciérralo desde la bandeja junto al reloj o en el Administrador de tareas y vuelve a iniciarlo.',
    },
}


def detect_language():
    if IS_WINDOWS:
        try:
            return {0x15: 'pl', 0x07: 'de', 0x0A: 'es'}.get(ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF, 'en')
        except Exception:
            return 'en'
    import locale
    name = (locale.getlocale()[0] or '').lower()
    return next((language for language in ('pl', 'de', 'es') if name.startswith(language)), 'en')


LANG = detect_language()


def tr(key, **kwargs):
    return TEXTS[LANG][key].format(**kwargs)


class TeeStream:
    def __init__(self, primary, secondary):
        self.primary = primary
        self.secondary = secondary

    def write(self, data):
        self.primary.write(data)
        if self.secondary is not None:
            try:
                self.secondary.write(data)
            except Exception:
                self.secondary = None
        return len(data)

    def flush(self):
        self.primary.flush()
        if self.secondary is not None:
            try:
                self.secondary.flush()
            except Exception:
                self.secondary = None

    def isatty(self):
        return False

    def fileno(self):
        return self.primary.fileno()


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    from app.utils.logs import LogFile
    log_stream = LogFile(LOG_FILE)
    sys.stdout = TeeStream(log_stream, sys.stdout)
    sys.stderr = TeeStream(log_stream, sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
        stream=sys.stderr,
    )


def record_crashes():
    try:
        if os.path.exists(CRASH_FILE) and os.path.getsize(CRASH_FILE) > MAX_CRASH_BYTES:
            os.replace(CRASH_FILE, CRASH_FILE + '.old')
        trace = open(CRASH_FILE, 'a', encoding='utf-8', buffering=1)
        trace.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} start\n')
        faulthandler.enable(trace, all_threads=False)
    except (OSError, RuntimeError):
        logging.warning('The crash log could not be opened', exc_info=True)


def tell_about_start():
    from app.services.database import database
    from app.services.job_registry import registry
    from app.services.watched import watched_folders
    found = []
    if database.replaced:
        when, folder = database.replaced['copy'], database.replaced['aside']
        text = tr('database_restored', when=f'{when:%Y-%m-%d %H:%M}', folder=folder) if when else tr('database_empty', folder=folder)
        threading.Thread(target=show_message, args=(text,), daemon=True, name='database-message').start()
    elif registry.interrupted:
        found.append(tr('ended_suddenly', names=interrupted_names(list(registry.interrupted.values()))))
    if watched_folders.lost or watched_folders.started_over:
        found.append(tr('folders_started_over'))
    return found


def interrupted_names(names):
    shown = [name if len(name) <= MAX_SHOWN_NAME else f'{name[:MAX_SHOWN_NAME - 1]}…' for name in names[:MAX_INTERRUPTED]]
    return ', '.join([*shown, f'+{len(names) - len(shown)}'] if len(names) > len(shown) else shown)


def enable_dpi_awareness():
    if not IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def port_in_use(port=PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(('127.0.0.1', port)) == 0


def is_omniconv(port=PORT):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/static/manifest.json', timeout=5) as response:
            return json.load(response).get('name') == 'OmniConv'
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False


def show_message(text, question=False):
    if not IS_WINDOWS:
        print(text, flush=True)
        return True
    kind = 0x4 | 0x20 | 0x100 if question else 0x30
    return ctypes.windll.user32.MessageBoxW(None, text, 'OmniConv', kind | 0x10000 | 0x40000) in (1, 6)


def agreed_to_close(quitting):
    from app.services.shutdown import unfinished_work
    found = {name: count for name, count in unfinished_work().items() if count}
    if not found or (not quitting and set(found) == {'night_waiting'}):
        return True
    lines = [tr(f'close_{name}', count=count) for name, count in found.items()]
    return show_message('\n\n'.join([*lines, tr('close_question')]), question=True)


def wait_until(predicate, timeout, interval=0.3):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def version_tuple(version):
    return tuple(int(part) for part in re.findall(r'\d+', version or ''))


def installed_version(package):
    from importlib import metadata
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def newest_release(package, timeout=10):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{package}/json', timeout=timeout) as response:
        releases = json.load(response)['releases']
    limit = datetime.now(timezone.utc) - YTDLP_MIN_AGE
    ready = [
        version for version, files in releases.items()
        if re.fullmatch(r'[\d.]+', version) and files and not any(item.get('yanked') for item in files)
        and all(datetime.fromisoformat(item['upload_time_iso_8601'].replace('Z', '+00:00')) <= limit for item in files)
    ]
    return max(ready, key=version_tuple) if ready else None


def published_by_project(package, version):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{package}/{version}/json', timeout=10) as response:
        wheels = [item['filename'] for item in json.load(response)['urls'] if item['filename'].endswith('.whl')]
    for name in wheels:
        with urllib.request.urlopen(f'https://pypi.org/integrity/{package}/{version}/{name}/provenance', timeout=10) as response:
            bundles = json.load(response)['attestation_bundles']
        if not any(item['publisher'].get('kind') == 'GitHub' and item['publisher'].get('repository') == YTDLP_PUBLISHER for item in bundles):
            return False
    return bool(wheels)


def wheel_hashes(folder):
    lines = []
    for name in sorted(os.listdir(folder)):
        if name.endswith('.whl'):
            package, version = name.split('-')[:2]
            with open(os.path.join(folder, name), 'rb') as file:
                lines.append(f'{package}=={version} --hash=sha256:{hashlib.file_digest(file, "sha256").hexdigest()}')
    return '\n'.join(lines) + '\n'


def find_uv():
    local = os.path.join(os.path.expanduser('~'), '.local', 'bin', 'uv.exe' if IS_WINDOWS else 'uv')
    return shutil.which('uv') or (local if os.path.exists(local) else None)


def find_lms():
    local = os.path.join(os.path.expanduser('~'), '.lmstudio', 'bin', 'lms.exe' if IS_WINDOWS else 'lms')
    return local if os.path.exists(local) else shutil.which('lms')


def start_lmstudio_server():
    if os.environ.get('OMNICONV_LMSTUDIO_AUTOSTART', '1') == '0' or port_in_use(1234):
        return
    lms = find_lms()
    if not lms:
        return
    try:
        result = subprocess.run(
            [lms, 'server', 'start'], capture_output=True, text=True, timeout=120,
            creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
        )
        logging.info('LM Studio server start: exit %s', result.returncode)
    except Exception as e:
        logging.warning('LM Studio server could not be started: %s', e)


def run_quietly(command, timeout):
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=timeout,
        creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip()[-2000:])


def updates_disabled():
    return FROZEN or '--no-update' in ARGS or bool(os.environ.get('OMNICONV_NO_UPDATE'))


def pending_update():
    try:
        with open(YTDLP_UPDATE_FILE, encoding='utf-8') as file:
            version = json.load(file)['version']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    current = installed_version('yt-dlp')
    if not re.fullmatch(r'[\d.]+', str(version)) or (current and version_tuple(current) >= version_tuple(version)):
        return None
    return version


def clear_pending_update():
    shutil.rmtree(YTDLP_WHEELS, ignore_errors=True)
    for path in (YTDLP_UPDATE_FILE, YTDLP_REQUIREMENTS):
        if os.path.exists(path):
            os.remove(path)


def install_pending_update():
    if updates_disabled():
        return None
    version = pending_update()
    if not version:
        return None
    checked = ['--require-hashes', '-r', YTDLP_REQUIREMENTS]
    uv = find_uv()
    if uv:
        command = [uv, 'pip', 'install', '--offline', '--python', sys.executable, '--quiet', *checked]
    else:
        command = [sys.executable, '-m', 'pip', 'install', '--no-index', '--find-links', YTDLP_WHEELS, '--no-deps', '--quiet', *checked]
    try:
        run_quietly(command, 60)
        logging.info('yt-dlp updated to %s', version)
        return version
    except Exception as e:
        logging.error('yt-dlp update failed: %s', e)
        return None
    finally:
        clear_pending_update()


def download_update():
    if updates_disabled():
        return None
    try:
        current = installed_version('yt-dlp')
        version = newest_release('yt-dlp')
        if not version or (current and version_tuple(current) >= version_tuple(version)):
            logging.info('yt-dlp %s is up to date', current)
            return None
        if not published_by_project('yt-dlp', version):
            logging.warning('yt-dlp %s was skipped, because it was not published by its authors', version)
            return None
        spec = f'yt-dlp[default]=={version}'
        os.makedirs(YTDLP_WHEELS, exist_ok=True)
        uv = find_uv()
        if uv:
            wanted = os.path.join(YTDLP_WHEELS, 'wanted.in')
            with open(wanted, 'w', encoding='utf-8') as file:
                file.write(spec)
            run_quietly([uv, 'pip', 'compile', wanted, '--generate-hashes', '--no-header', '--python', sys.executable, '--quiet', '-o', YTDLP_REQUIREMENTS], 120)
            run_quietly([uv, 'pip', 'install', '--python', sys.executable, '--target', YTDLP_WHEELS, '--quiet', '--require-hashes', '-r', YTDLP_REQUIREMENTS], 300)
        else:
            run_quietly([sys.executable, '-m', 'pip', 'download', '--disable-pip-version-check', '--quiet', '--only-binary', ':all:', '-d', YTDLP_WHEELS, spec], 300)
            with open(YTDLP_REQUIREMENTS, 'w', encoding='utf-8') as file:
                file.write(wheel_hashes(YTDLP_WHEELS))
        with open(YTDLP_UPDATE_FILE, 'w', encoding='utf-8') as file:
            json.dump({'version': version}, file)
        logging.info('yt-dlp %s is ready for the next start', version)
        return version
    except Exception as e:
        logging.warning('yt-dlp update could not be downloaded: %s', e)
        return None


def open_url(path=''):
    webbrowser.open(LOCAL_URL + path)


def open_path(path):
    if IS_WINDOWS:
        os.startfile(path)
    else:
        subprocess.Popen(['xdg-open', path])


def copy_to_clipboard(text):
    if IS_WINDOWS:
        subprocess.run(['clip'], input=text.encode('utf-8'), creationflags=CREATE_NO_WINDOW, check=False)


def autostart_enabled():
    return IS_WINDOWS and os.path.exists(STARTUP_LNK)


def set_autostart(enable):
    if not enable:
        if os.path.exists(STARTUP_LNK):
            os.remove(STARTUP_LNK)
        return
    if FROZEN:
        target, arguments = sys.executable, '--autostart'
    else:
        target, arguments = 'wscript.exe', '//nologo "{}" --autostart'.format(os.path.join(APP_DIR, 'start.vbs'))
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:OC_LNK);"
        "$s.TargetPath = $env:OC_TARGET;"
        "$s.Arguments = $env:OC_ARGS;"
        "$s.WorkingDirectory = $env:OC_DIR;"
        "$s.IconLocation = $env:OC_ICON;"
        "$s.Save()"
    )
    env = dict(
        os.environ,
        OC_LNK=STARTUP_LNK,
        OC_TARGET=target,
        OC_ARGS=arguments,
        OC_DIR=APP_DIR,
        OC_ICON=os.path.join(APP_DIR, 'app', 'static', 'ico.ico'),
    )
    subprocess.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
        env=env, creationflags=CREATE_NO_WINDOW, check=True, timeout=30,
    )


def taskbar_is_light():
    if not IS_WINDOWS:
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            return winreg.QueryValueEx(key, 'SystemUsesLightTheme')[0] == 1
    except OSError:
        return False


def render_icon_master(size=1024, light=None):
    light = taskbar_is_light() if light is None else light
    black, white = (0, 0, 0, 255), (255, 255, 255, 255)
    disc, mark = (black, white) if light else (white, black)
    icon = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(icon)
    draw.ellipse([0, 0, size - 1, size - 1], fill=disc)
    unit = size / 32
    points = [(10.5 * unit, 16.5 * unit), (14.5 * unit, 20.5 * unit), (22 * unit, 12.5 * unit)]
    width = round(3.2 * unit)
    draw.line(points, fill=mark, width=width, joint='curve')
    for x, y in (points[0], points[-1]):
        draw.ellipse([x - width / 2, y - width / 2, x + width / 2, y + width / 2], fill=mark)
    return icon


ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def build_frames(master, dimmed):
    source = master
    if dimmed:
        source = master.copy()
        source.putalpha(master.getchannel('A').point(lambda a: a * 45 // 100))
    return {s: source.resize((s, s), Image.Resampling.LANCZOS) for s in ICON_SIZES}


if TRAY_AVAILABLE:
    class TrayIcon(pystray.Icon):
        frames = None

        def _assert_icon_handle(self):
            if not IS_WINDOWS or not self.frames:
                return super()._assert_icon_handle()
            if self._icon_handle:
                return
            load_image = ctypes.WINFUNCTYPE(
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint
            )(('LoadImageW', ctypes.windll.user32))
            size = ctypes.windll.user32.GetSystemMetrics(49) or 16
            fd, path = tempfile.mkstemp(suffix='.ico')
            os.close(fd)
            try:
                base = self.frames[256]
                base.save(
                    path, format='ICO',
                    sizes=[(s, s) for s in ICON_SIZES],
                    append_images=[self.frames[s] for s in ICON_SIZES if s != 256],
                )
                self._icon_handle = load_image(None, path, 1, size, size, 0x10)
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass


class TrayApp:
    def __init__(self):
        self.app = None
        self.state = 'starting'
        self.ytdlp_version = installed_version('yt-dlp') or '?'
        self.open_when_ready = OPEN_BROWSER
        master = render_icon_master()
        self.frames_ready = build_frames(master, dimmed=False)
        self.frames_dimmed = build_frames(master, dimmed=True)
        self.icon = TrayIcon('OmniConv', self.frames_dimmed[256], tr('tip_starting'), menu=self.build_menu())
        self.icon.frames = self.frames_dimmed

    def build_menu(self):
        Item = pystray.MenuItem
        return pystray.Menu(
            Item(lambda item: tr('status', state=tr(self.state)), None, enabled=False),
            Item(lambda item: tr('ytdlp', version=self.ytdlp_version), None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item(tr('open'), self.open_home, default=True),
            Item(tr('youtube'), lambda: self.open_page('/youtube')),
            Item(tr('pdf'), lambda: self.open_page('/pdf')),
            pystray.Menu.SEPARATOR,
            Item(tr('outputs'), self.open_outputs),
            Item(lambda item: tr('copy_lan', code=self.lan_address()[1]), self.copy_lan, visible=lambda item: bool(self.lan_address()[0])),
            pystray.Menu.SEPARATOR,
            Item(tr('autostart'), self.toggle_autostart, checked=lambda item: autostart_enabled(), visible=IS_WINDOWS),
            Item(tr('logs'), self.open_logs),
            Item(tr('restart'), self.restart),
            Item(tr('quit'), self.quit),
        )

    def set_state(self, state):
        self.state = state
        frames = self.frames_ready if state == 'running' else self.frames_dimmed
        self.icon.frames = frames
        self.icon.icon = frames[256]
        self.icon.title = {
            'running': tr('tip_running', url=LOCAL_URL),
            'error': tr('tip_error'),
        }.get(state, tr('tip_starting'))
        self.icon.update_menu()

    def notify(self, message):
        try:
            self.icon.notify(message, 'OmniConv')
        except Exception:
            logging.debug('Notification failed', exc_info=True)

    def open_page(self, path):
        if self.state == 'running':
            open_url(path)
        else:
            self.open_when_ready = True
            self.notify(tr('wait'))

    def open_home(self):
        self.open_page('/start')

    def open_outputs(self):
        folder = str(self.app.config['OUTPUT_FOLDER']) if self.app else os.path.join(APP_DIR, 'outputs')
        os.makedirs(folder, exist_ok=True)
        open_path(folder)

    def open_logs(self):
        open_path(LOG_FILE if os.path.exists(LOG_FILE) else LOG_DIR)

    def lan_address(self):
        if not self.app:
            return None, ''
        from app.services.settings import settings
        from app.utils.network import lan_server
        if not lan_server.running:
            return None, ''
        return f'http://{lan_server.address}:{lan_server.port}', settings.get('access_code', '')

    def copy_lan(self):
        url, _ = self.lan_address()
        if url:
            copy_to_clipboard(url)
            self.notify(tr('copied', url=url))

    def toggle_autostart(self):
        try:
            set_autostart(not autostart_enabled())
        except Exception:
            logging.exception('Autostart change failed')
            self.notify(tr('autostart_failed'))
        self.icon.update_menu()

    def may_close(self, quitting):
        if not self.app:
            return True
        from app.services.shutdown import stop_jobs
        if not agreed_to_close(quitting):
            return False
        stop_jobs()
        return True

    def restart(self):
        if not self.may_close(quitting=False):
            return
        if FROZEN:
            cmd = [sys.executable, '--wait-port', '--no-browser']
        else:
            cmd = [sys.executable, os.path.abspath(__file__), '--wait-port', '--no-browser']
        subprocess.Popen(cmd, cwd=APP_DIR, env=START_ENV, creationflags=CREATE_NO_WINDOW if IS_WINDOWS else 0, close_fds=True)
        self.close()

    def quit(self):
        if self.may_close(quitting=True):
            self.close()

    def close(self):
        try:
            self.icon.visible = False
            self.icon.stop()
        finally:
            os._exit(0)

    def fail(self, error=None):
        from app.utils.exceptions import shortage_code
        if self.state != 'error':
            self.set_state('error')
            self.notify(tr('start_disk_full' if error and shortage_code(error) == 'err_disk_full' else 'server_failed'))

    def watch_startup(self):
        if wait_until(port_in_use, timeout=120):
            self.set_state('running')
            if self.open_when_ready:
                self.open_when_ready = False
                open_url('/start')
        else:
            self.fail()

    def prepare_update(self):
        version = download_update()
        if version:
            self.notify(tr('ytdlp_ready', version=version))

    def boot(self, icon):
        icon.visible = True
        threading.Thread(target=start_lmstudio_server, daemon=True, name='lmstudio').start()
        if pending_update():
            self.set_state('updating')
        updated = install_pending_update()
        if updated:
            self.ytdlp_version = updated
            self.notify(tr('ytdlp_updated', version=updated))
        self.set_state('starting')
        try:
            self.app = create_application()
            from app.utils.network import lan_server
            lan_server.on_change = self.icon.update_menu
            from app.services.step_jobs import step_jobs
            step_jobs.announce = lambda kind, name: self.notify(tr(f'file_{kind}', name=name))
            for text in tell_about_start():
                self.notify(text)
        except Exception as error:
            logging.exception('App initialisation failed')
            free_data()
            self.fail(error)
            return
        threading.Thread(target=self.watch_startup, daemon=True, name='startup-watch').start()
        threading.Thread(target=self.prepare_update, daemon=True, name='yt-dlp-update').start()
        try:
            run_server(self.app)
        except Exception:
            logging.exception('Server crashed')
        free_data()
        self.fail()

    def run(self):
        self.icon.run(setup=self.boot)


def create_application():
    from app import create_app
    from app.services.llm import LLMService
    from app.utils.network import keep_tailnet_access, start_lan_access
    app = create_app()
    LLMService().look_in_background()
    print(f'\nOmniConv is running at {LOCAL_URL}')
    keep_tailnet_access(app, PORT)
    if start_lan_access(app, PORT):
        from app.utils.network import lan_server
        print(f'Other devices can connect at http://{lan_server.address}:{lan_server.port}')
    print('', flush=True)
    return app


def run_server(app):
    app.socketio.run(app, host='127.0.0.1', port=PORT, debug=False, use_reloader=False, allow_unsafe_werkzeug=True)


def reserve_data():
    from app.config import Config
    from app.utils.data_lock import data_lock
    return data_lock.take(str(Config.DATA_FOLDER))


def free_data():
    from app.utils.data_lock import data_lock
    data_lock.release()


def wait_for_other_start():
    logging.info('Another OmniConv is starting on the same data')
    wait_until(lambda: port_in_use() or reserve_data(), timeout=START_SECONDS)
    if port_in_use():
        if OPEN_BROWSER:
            open_url('/start')
        return False
    if reserve_data():
        return True
    logging.error('Another OmniConv holds the data and does not answer')
    if OPEN_BROWSER:
        show_message(tr('still_starting'))
    return False


def main():
    setup_logging()
    record_crashes()
    enable_dpi_awareness()

    if '--wait-port' in ARGS:
        wait_until(reserve_data, timeout=CLOSE_SECONDS)
    if port_in_use():
        if '--wait-port' in ARGS:
            wait_until(lambda: not port_in_use(), timeout=CLOSE_SECONDS)
        if port_in_use():
            if not is_omniconv():
                logging.error('Port %s is used by another program', PORT)
                show_message(tr('port_taken', port=PORT))
                sys.exit(1)
            logging.info('OmniConv is already running on port %s', PORT)
            if OPEN_BROWSER:
                open_url('/start')
            return

    if not reserve_data() and not wait_for_other_start():
        return

    if TRAY_AVAILABLE:
        TrayApp().run()
        return

    threading.Thread(target=start_lmstudio_server, daemon=True, name='lmstudio').start()
    install_pending_update()
    app = create_application()
    for text in tell_about_start():
        print(text, flush=True)
    threading.Thread(target=download_update, daemon=True, name='yt-dlp-update').start()
    if OPEN_BROWSER:
        threading.Thread(
            target=lambda: wait_until(port_in_use, timeout=120) and open_url('/start'), daemon=True
        ).start()
    run_server(app)


if __name__ == '__main__':
    main()
