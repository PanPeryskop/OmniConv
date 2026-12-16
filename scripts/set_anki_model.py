import os
import re
import sys
import tempfile
from pathlib import Path

NAME = 'LLM_ANKI_MODEL'
DEFAULT = 'google/gemma-4-26b-a4b-qat'
VALID = re.compile(r'[\w./:@+-]+')


def set_variable(path, name, value):
    path = Path(path)
    data = path.read_bytes() if path.exists() else b''
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    entry = f'{name}={value}'.encode()
    pattern = re.compile(rb'^[ \t]*(?:export[ \t]+)?' + re.escape(name.encode()) + rb'[ \t]*=[^\r\n]*', re.M)
    data, updated = pattern.subn(lambda match: entry, data)
    if not updated:
        if data and not data.endswith(b'\n'):
            data += newline
        data += entry + newline
    handle, temporary = tempfile.mkstemp(prefix='.env.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(handle, 'wb') as output:
            output.write(data)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise
    return 'updated' if updated else 'added'


def main(argv):
    value = argv[0] if argv else DEFAULT
    if not VALID.fullmatch(value):
        print('Invalid model name')
        return 1
    try:
        result = set_variable(Path(__file__).resolve().parent.parent / '.env', NAME, value)
    except OSError:
        print(f'{NAME}: .env could not be written')
        return 1
    print(f'{NAME}: {result}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
