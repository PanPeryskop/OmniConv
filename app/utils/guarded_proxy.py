import contextlib
import select
import socket
import socketserver
import threading
import urllib.request
from urllib.parse import urlsplit

from .remote import RemoteAddressError, check_address

CONNECT_SECONDS = 20
IDLE_SECONDS = 120
CHUNK = 256 * 1024
MAX_HEAD = 64 * 1024
HOP_HEADERS = (b'proxy-connection', b'proxy-authorization', b'connection', b'keep-alive')


def connect_public(host, port):
    failure = OSError('The address could not be found')
    for family, kind, protocol, _name, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        check_address(address[0])
        remote = socket.socket(family, kind, protocol)
        remote.settimeout(CONNECT_SECONDS)
        try:
            remote.connect(address)
            return remote
        except OSError as error:
            remote.close()
            failure = error
    raise failure


def relay(first, second):
    sockets = [first, second]
    for item in sockets:
        item.settimeout(IDLE_SECONDS)
    while True:
        ready, _, _ = select.select(sockets, [], [], IDLE_SECONDS)
        if not ready:
            return
        for source in ready:
            data = source.recv(CHUNK)
            if not data:
                return
            (second if source is first else first).sendall(data)


class ProxyHandler(socketserver.BaseRequestHandler):
    def read_head(self):
        self.request.settimeout(CONNECT_SECONDS)
        data = b''
        while b'\r\n\r\n' not in data:
            chunk = self.request.recv(CHUNK)
            if not chunk or len(data) > MAX_HEAD:
                return None, b''
            data += chunk
        head, rest = data.split(b'\r\n\r\n', 1)
        return head.split(b'\r\n'), rest

    def refuse(self, status):
        self.request.sendall(f'HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'.encode())

    def handle(self):
        with contextlib.suppress(OSError, ValueError):
            lines, rest = self.read_head()
            if not lines:
                return
            method, target, version = lines[0].decode('latin-1').split(' ', 2)
            tunnel = method.upper() == 'CONNECT'
            parts = urlsplit(f'//{target}' if tunnel else target)
            if not parts.hostname or not (tunnel or parts.scheme == 'http'):
                return self.refuse('400 Bad Request')
            try:
                remote = connect_public(parts.hostname, parts.port or (443 if tunnel else 80))
            except RemoteAddressError:
                return self.refuse('403 Forbidden')
            except OSError:
                return self.refuse('502 Bad Gateway')
            with remote:
                if tunnel:
                    self.request.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
                    if rest:
                        remote.sendall(rest)
                else:
                    path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
                    kept = [line for line in lines[1:] if line.split(b':', 1)[0].strip().lower() not in HOP_HEADERS]
                    head = [f'{method} {path} {version}'.encode('latin-1'), *kept, b'Connection: close']
                    remote.sendall(b'\r\n'.join(head) + b'\r\n\r\n' + rest)
                relay(self.request, remote)


class ProxyServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 64


class GuardedProxy:
    def __init__(self):
        self._lock = threading.Lock()
        self._server = None

    def address(self):
        if urllib.request.getproxies():
            return None
        with self._lock:
            if not self._server:
                self._server = ProxyServer(('127.0.0.1', 0), ProxyHandler)
                threading.Thread(target=self._server.serve_forever, daemon=True, name='guarded-proxy').start()
            return f'http://127.0.0.1:{self._server.server_address[1]}'


guarded_proxy = GuardedProxy()
