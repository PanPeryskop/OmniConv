import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WAIT_SECONDS = 120


def ask(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', data=data, headers={'Content-Type': 'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as response:
        return json.loads(response.read())


def running(port):
    try:
        return 'data' in ask(port, '/api/settings')
    except (OSError, ValueError):
        return False


def start_once(port):
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    turn = ctypes.c_void_p(kernel.CreateMutexW(None, False, 'OmniConvSend'))
    kernel.WaitForSingleObject(turn, WAIT_SECONDS * 1000)
    try:
        return start(port)
    finally:
        kernel.ReleaseMutex(turn)


def start(port):
    if running(port):
        return True
    subprocess.Popen(['wscript.exe', '//nologo', os.path.join(ROOT, 'start.vbs'), '--autostart'], cwd=ROOT, close_fds=True)
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        time.sleep(0.7)
        if running(port):
            return True
    return False


def main():
    action, port, path = sys.argv[1], int(sys.argv[2]), os.path.abspath(sys.argv[3])
    if not start_once(port):
        return 1
    try:
        ask(port, '/api/local/send', {'action': action, 'path': path})
    except urllib.error.HTTPError:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
