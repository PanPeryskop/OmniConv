import base64
import ctypes
import os
import sys

SEALED = 'sealed:'


class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_char))]


def _crypt(name, data):
    buffer = ctypes.create_string_buffer(data, len(data))
    source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError('The protected file cannot be read or written')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def write_protected(path, data):
    if sys.platform == 'win32':
        data = _crypt('CryptProtectData', data)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(data)


def read_protected(path):
    with open(path, 'rb') as handle:
        data = handle.read()
    return _crypt('CryptUnprotectData', data) if sys.platform == 'win32' else data


def seal(text):
    data = text.encode()
    return SEALED + base64.b64encode(_crypt('CryptProtectData', data) if sys.platform == 'win32' else data).decode()


def unseal(text):
    if not text or not text.startswith(SEALED):
        return text
    data = base64.b64decode(text[len(SEALED):])
    return (_crypt('CryptUnprotectData', data) if sys.platform == 'win32' else data).decode()
