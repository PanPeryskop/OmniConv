import http.client
import os
import shutil
import socket
import urllib.request
from urllib.parse import urlparse

from .addresses import parse_ip

MIN_FREE_BYTES = 1024 ** 3


class RemoteAddressError(ValueError):
    def __init__(self, message, code='err_url_forbidden'):
        super().__init__(message)
        self.code = code


def private_urls_allowed():
    return os.environ.get('OMNICONV_ALLOW_PRIVATE_URLS', '0') == '1'


def check_address(address):
    ip = parse_ip(address)
    if ip is None or ((not ip.is_global or ip.is_multicast) and not private_urls_allowed()):
        raise RemoteAddressError('This address cannot be downloaded from')


def check_remote_url(url, require_dns=True):
    parsed = urlparse(url)
    try:
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    except ValueError:
        raise RemoteAddressError('Only http and https links are supported')
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise RemoteAddressError('Only http and https links are supported')
    try:
        infos = socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        if not require_dns:
            return
        raise RemoteAddressError(f'Host not found: {parsed.hostname}', 'err_url_host')
    for info in infos:
        check_address(info[4][0])


def check_socket(sock):
    try:
        check_address(sock.getpeername()[0])
    except RemoteAddressError:
        sock.close()
        raise


def check_free_space(folder, incoming=0):
    if shutil.disk_usage(folder).free - incoming < MIN_FREE_BYTES:
        raise OSError('Not enough free disk space')


class _GuardedHTTPConnection(http.client.HTTPConnection):
    def connect(self):
        super().connect()
        check_socket(self.sock)


class _GuardedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        super().connect()
        check_socket(self.sock)


class _GuardedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_GuardedHTTPConnection, req)


class _GuardedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_GuardedHTTPSConnection, req)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_remote_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def url_opener():
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.UnknownHandler(),
        _GuardedHTTPHandler(),
        _GuardedHTTPSHandler(),
        _SafeRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def guard_session(session):
    from requests.adapters import HTTPAdapter
    from urllib3.connection import HTTPConnection, HTTPSConnection
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

    class GuardedHTTP(HTTPConnection):
        def _new_conn(self):
            sock = super()._new_conn()
            check_socket(sock)
            return sock

    class GuardedHTTPS(HTTPSConnection):
        def _new_conn(self):
            sock = super()._new_conn()
            check_socket(sock)
            return sock

    class HTTPPool(HTTPConnectionPool):
        ConnectionCls = GuardedHTTP

    class HTTPSPool(HTTPSConnectionPool):
        ConnectionCls = GuardedHTTPS

    class GuardedAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {'http': HTTPPool, 'https': HTTPSPool}

        def send(self, request, **kwargs):
            check_remote_url(request.url, require_dns=False)
            return super().send(request, **kwargs)

    session.mount('http://', GuardedAdapter())
    session.mount('https://', GuardedAdapter())
    return session
