import functools
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from http.cookies import SimpleCookie
from urllib.parse import quote, urlsplit

from ..services.settings import settings
from .addresses import parse_ip

logger = logging.getLogger(__name__)

ACCESS_COOKIE = 'oc_access'
ACCESS_HEADER = 'HTTP_X_OMNICONV_CODE'
ACCESS_MAX_AGE = 30 * 24 * 3600
SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}
PUBLIC_PATHS = ('/connect', '/static/', '/favicon.ico')
PROXY_HEADERS = ('HTTP_X_FORWARDED_FOR', 'HTTP_CF_CONNECTING_IP', 'HTTP_X_REAL_IP', 'HTTP_FORWARDED')
MAX_CODE_FAILURES = 10
CODE_FAILURE_WINDOW = 600
EXTENSION_SCHEMES = ('moz-extension', 'chrome-extension')
TAILNET_NETWORKS = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))
TAILNET_CHECK_SECONDS = 30
MAX_EXTENSIONS = 10
ACCESS_RENEW = 24 * 3600
EXTENSION_BLOCKED = ('/api/network', '/api/settings', '/api/local', '/api/data', '/api/forms', '/api/invoices', '/api/letters', '/connect')


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('10.255.255.255', 1))
            return probe.getsockname()[0]
    except OSError:
        return '127.0.0.1'


def host_name(netloc):
    try:
        return (urlsplit(f'//{netloc}').hostname or '').rstrip('.').lower()
    except ValueError:
        return ''


def extra_hosts():
    return {host.strip().lower() for host in os.environ.get('OMNICONV_ALLOWED_HOSTS', '').split(',') if host.strip()}


def is_loopback_host(host):
    ip = parse_ip(host)
    return host == 'localhost' or bool(ip and ip.is_loopback)


def machine_hosts():
    name = socket.gethostname().lower()
    return {name, f'{name}.local', f'{name}.lan', f'{name}.home'}


def is_tailnet_ip(value):
    ip = parse_ip(value)
    return bool(ip) and any(ip in network for network in TAILNET_NETWORKS)


def is_tailnet_host(host):
    name = socket.gethostname().lower()
    return host.startswith(f'{name}.') and host.endswith('.ts.net') and host.count('.') == 3


def run_tailscale(*arguments):
    program = shutil.which('tailscale') or os.path.join(os.environ.get('PROGRAMFILES', ''), 'Tailscale', 'tailscale.exe')
    return subprocess.run([program, *arguments], capture_output=True, text=True, encoding='utf-8', timeout=5, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True).stdout


@functools.lru_cache(maxsize=8)
def ask_tailscale(address):
    found = run_tailscale('ip', '-4').split()
    if not found:
        raise OSError('Tailscale has no address yet')
    return address in found


def tailscale_owns(address):
    try:
        return ask_tailscale(address)
    except (OSError, subprocess.SubprocessError):
        return False


def tailnet_ip():
    try:
        found = {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None) if is_tailnet_ip(info[4][0])}
    except OSError:
        return None
    address = next((item for item in sorted(found) if ':' not in item), None)
    if not address:
        return None
    return address if any(':' in item for item in found) or tailscale_owns(address) else None


def secure_addresses():
    try:
        sites = json.loads(run_tailscale('serve', 'status', '--json')).get('Web') or {}
        found = {}
        for site, details in sites.items():
            target = urlsplit((details.get('Handlers') or {}).get('/', {}).get('Proxy') or '')
            host, _, port = site.rpartition(':')
            if target.port and is_loopback_host(target.hostname or '') and is_tailnet_host(host.lower()):
                found[target.port] = f'https://{host}' + ('' if port == '443' else f':{port}')
        return found
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return {}


class TailnetAddress:
    def __init__(self, locate=None):
        self._locate = locate or tailnet_ip
        self._lock = threading.Lock()
        self._checked = 0.0
        self._address = None

    def get(self, max_age=TAILNET_CHECK_SECONDS):
        with self._lock:
            now = time.monotonic()
            if not self._checked or now - self._checked >= max_age:
                self._address, self._checked = self._locate(), now
            return self._address


tailnet_address = TailnetAddress()
tailnet_sites = TailnetAddress(secure_addresses)


def tailnet_wanted():
    return tailnet_address.get() if settings.get('tailnet_access') else None


def host_allowed(host):
    return (
        is_loopback_host(host) or parse_ip(host) is not None or host in machine_hosts()
        or is_tailnet_host(host) or host in extra_hosts()
    )


class AccessControl:
    def __init__(self):
        self._failures = {}
        self._lock = threading.Lock()

    @staticmethod
    def _signature(issued):
        message = f"{settings.get('access_code', '')}:{issued}"
        return hmac.new(settings.get('secret', '').encode(), message.encode(), hashlib.sha256).hexdigest()

    def token(self):
        issued = int(time.time())
        return f'{issued}.{self._signature(issued)}'

    @staticmethod
    def token_age(value):
        issued = (value or '').partition('.')[0]
        return time.time() - int(issued) if issued.isascii() and issued.isdigit() and len(issued) < 12 else None

    def _recent_failures(self, address):
        now = time.time()
        recent = [at for at in self._failures.get(address, []) if now - at < CODE_FAILURE_WINDOW]
        if recent:
            self._failures[address] = recent
        else:
            self._failures.pop(address, None)
        return recent

    def blocked(self, address):
        with self._lock:
            return len(self._recent_failures(address)) >= MAX_CODE_FAILURES

    def check_code(self, code, address):
        expected = settings.get('access_code') or ''
        if not expected or self.blocked(address):
            return False
        if hmac.compare_digest(str(code or '').strip().upper().encode(), expected.encode()):
            return True
        with self._lock:
            self._failures.setdefault(address, []).append(time.time())
        return False

    def check_cookie(self, value):
        age = self.token_age(value)
        if age is None or not -60 <= age <= ACCESS_MAX_AGE:
            return False
        issued, _, signature = value.partition('.')
        return hmac.compare_digest(signature.encode(), self._signature(issued).encode())


access = AccessControl()


class ExtensionAccess:
    def __init__(self):
        self._lock = threading.Lock()
        self.waiting = None

    def accepts(self, environ):
        origin = environ.get('HTTP_ORIGIN') or ''
        if not from_extension(environ) or environ.get('REQUEST_METHOD') == 'OPTIONS':
            return True
        if environ.get(ACCESS_HEADER) and access.check_code(environ[ACCESS_HEADER], environ.get('REMOTE_ADDR')):
            return True
        with self._lock:
            allowed = settings.get('extensions') or []
            if origin in allowed:
                return True
            self.waiting = origin
            return False

    def state(self):
        return {'allowed': len(settings.get('extensions') or []), 'waiting': bool(self.waiting)}

    def allow_waiting(self):
        with self._lock:
            if self.waiting:
                settings.update(extensions=[*(settings.get('extensions') or []), self.waiting][-MAX_EXTENSIONS:])
                self.waiting = None

    def refuse_waiting(self):
        with self._lock:
            self.waiting = None

    def forget(self):
        with self._lock:
            settings.update(extensions=[])
            self.waiting = None


extensions = ExtensionAccess()


def client_address(environ, host):
    remote = environ.get('REMOTE_ADDR')
    ip = parse_ip(remote)
    if not (ip and ip.is_loopback) or host not in extra_hosts():
        return remote
    forwarded = [part.strip() for part in environ.get('HTTP_X_FORWARDED_FOR', '').split(',') if part.strip()]
    return forwarded[-1] if forwarded else remote


def is_encrypted(environ):
    return environ.get('wsgi.url_scheme') == 'https' or environ.get('HTTP_X_FORWARDED_PROTO', '').lower() == 'https'


def from_extension(environ):
    return (environ.get('HTTP_ORIGIN') or '').partition(':')[0] in EXTENSION_SCHEMES


def with_access_cookie(environ, start_response):
    def respond(status, headers, exc_info=None):
        secure = '; Secure' if is_encrypted(environ) else ''
        cookie = f'{ACCESS_COOKIE}={access.token()}; Max-Age={ACCESS_MAX_AGE}; Path=/; HttpOnly; SameSite=Lax{secure}'
        return start_response(status, [*headers, ('Set-Cookie', cookie)], exc_info)
    return respond


class AccessGuard:
    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    @staticmethod
    def is_local(environ, host):
        ip = parse_ip(environ.get('REMOTE_ADDR'))
        return bool(ip and ip.is_loopback) and is_loopback_host(host) and not any(environ.get(h) for h in PROXY_HEADERS)

    @staticmethod
    def is_tailnet(environ, host):
        remote = environ.get('REMOTE_ADDR')
        if not settings.get('tailnet_access'):
            return False
        if is_tailnet_ip(remote):
            return environ.get('SERVER_NAME') == tailnet_address.get()
        ip = parse_ip(remote)
        if not (ip and ip.is_loopback and is_tailnet_host(host)) or environ.get('HTTP_TAILSCALE_FUNNEL_REQUEST'):
            return False
        forwarded = [part.strip() for part in environ.get('HTTP_X_FORWARDED_FOR', '').split(',') if part.strip()]
        return len(forwarded) == 1 and is_tailnet_ip(forwarded[0])

    @staticmethod
    def same_site(environ):
        origin = environ.get('HTTP_ORIGIN')
        if origin:
            parts = urlsplit(origin)
            return parts.scheme in EXTENSION_SCHEMES or parts.netloc.lower() == environ.get('HTTP_HOST', '').lower()
        return environ.get('HTTP_SEC_FETCH_SITE', 'same-origin') in ('same-origin', 'none')

    @staticmethod
    def reject(environ, start_response, status, code, message):
        body = json.dumps({
            'success': False, 'data': None,
            'error': {'type': 'AccessError', 'code': code, 'message': message},
        }).encode()
        start_response(status, [('Content-Type', 'application/json'), ('Content-Length', str(len(body)))])
        return [] if environ.get('REQUEST_METHOD') == 'HEAD' else [body]

    def __call__(self, environ, start_response):
        host = host_name(environ.get('HTTP_HOST') or environ.get('SERVER_NAME', ''))
        if not host_allowed(host):
            return self.reject(environ, start_response, '403 Forbidden', 'err_access_host', 'This host name is not allowed')

        path = environ.get('PATH_INFO', '')
        method = environ.get('REQUEST_METHOD', 'GET')
        if (method not in SAFE_METHODS or path.startswith('/socket.io')) and not self.same_site(environ):
            return self.reject(environ, start_response, '403 Forbidden', 'err_access_origin', 'Requests from other sites are not allowed')

        if from_extension(environ) and method != 'OPTIONS' and path.startswith(EXTENSION_BLOCKED):
            return self.reject(environ, start_response, '403 Forbidden', 'err_access_local_only', 'Browser extensions cannot use this')

        environ['omniconv.extension'] = from_extension(environ)
        environ['omniconv.client'] = client_address(environ, host)
        local = self.is_local(environ, host)
        environ['omniconv.local'] = local
        tailnet = not local and self.is_tailnet(environ, host)
        environ['omniconv.tailnet'] = tailnet
        through_tailscale_site = tailnet and is_tailnet_host(host)
        if (local or tailnet) and not through_tailscale_site and not extensions.accepts(environ):
            return self.reject(environ, start_response, '403 Forbidden', 'err_access_extension', 'Open the OmniConv settings and allow this browser extension')
        if local or tailnet or method == 'OPTIONS' or path.startswith(PUBLIC_PATHS):
            return self.wsgi_app(environ, start_response)

        if not settings.get('lan_access') and host not in extra_hosts():
            return self.reject(environ, start_response, '403 Forbidden', 'err_access_lan_off', 'Network access is turned off')

        cookies = SimpleCookie()
        try:
            cookies.load(environ.get('HTTP_COOKIE', ''))
        except Exception:
            cookies = SimpleCookie()
        if ACCESS_COOKIE in cookies and access.check_cookie(cookies[ACCESS_COOKIE].value):
            renew = access.token_age(cookies[ACCESS_COOKIE].value) > ACCESS_RENEW and not path.startswith('/socket.io')
            return self.wsgi_app(environ, with_access_cookie(environ, start_response) if renew else start_response)

        if environ.get(ACCESS_HEADER) and access.check_code(environ[ACCESS_HEADER], environ['omniconv.client']):
            return self.wsgi_app(environ, with_access_cookie(environ, start_response))

        if path.startswith(('/api/', '/socket.io')) or method not in SAFE_METHODS:
            return self.reject(environ, start_response, '401 Unauthorized', 'err_access_code', 'An access code is required')
        query = environ.get('QUERY_STRING', '')
        target = quote(path + (f'?{query}' if query else ''), safe='')
        start_response('302 Found', [('Location', f'/connect?next={target}'), ('Content-Length', '0')])
        return [b'']


class LanServer:
    on_change = None

    def __init__(self, locate=get_local_ip, label='Network access'):
        self.locate = locate
        self.label = label
        self._lock = threading.Lock()
        self._server = None
        self._failed = None
        self.address = None
        self.port = None

    @property
    def running(self):
        return self._server is not None

    def start(self, app, port):
        with self._lock:
            address = self.locate()
            if self._server and (self.address, self.port) == (address, port):
                return True
            self._stop_locked()
            ip = parse_ip(address)
            started = ip is not None and not ip.is_loopback and self._start_locked(app, address, port)
        self._changed()
        return started

    def _start_locked(self, app, address, port):
        from werkzeug.serving import make_server
        try:
            server = make_server(address, port, app, threaded=True)
        except (OSError, SystemExit) as error:
            if self._failed != (address, port):
                logger.error('%s could not be started on %s:%s: %s', self.label, address, port, error)
            self._failed = (address, port)
            return False
        self._failed = None
        self._server, self.address, self.port = server, address, port
        threading.Thread(target=server.serve_forever, daemon=True, name=self.label).start()
        logger.info('%s is on at http://%s:%s', self.label, address, port)
        return True

    def _stop_locked(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        self._server = None
        self.address = None
        self.port = None

    def stop(self):
        with self._lock:
            self._stop_locked()
        self._changed()

    def _changed(self):
        if self.on_change:
            self.on_change()


lan_server = LanServer()
tailnet_server = LanServer(tailnet_wanted, 'Tailscale access')


def start_lan_access(app, port):
    return bool(settings.get('lan_access')) and lan_server.start(app, port)


def refresh_tailnet_access(app, port):
    address = tailnet_wanted()
    if address != tailnet_server.address and (address is None or address != lan_server.address):
        tailnet_server.start(app, port)


def keep_tailnet_access(app, port):
    def watch():
        while True:
            refresh_tailnet_access(app, port)
            time.sleep(TAILNET_CHECK_SECONDS)
    threading.Thread(target=watch, daemon=True, name='tailnet-watch').start()
