import os
import re
import sys
import tempfile
from pathlib import Path

NAME = 'LLM_MODEL'
ROLES = ('LLM_TEXT_MODEL', 'LLM_FORMATTING_MODEL', 'LLM_ANKI_MODEL', 'LLM_AGENT_MODEL')
DEFAULT = 'google/gemma-4-26b-a4b-qat'
VALID = re.compile(r'[\w./:@+-]+')


def entry_pattern(name, ending=rb''):
    return re.compile(rb'^[ \t]*(?:export[ \t]+)?' + re.escape(name.encode()) + rb'[ \t]*=[^\r\n]*' + ending, re.M)


def set_variable(path, name, value, drop=()):
    path = Path(path)
    data = path.read_bytes() if path.exists() else b''
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    removed = []
    for other in drop:
        data, found = entry_pattern(other, rb'(?:\r\n|\n|\Z)').subn(b'', data)
        if found:
            removed.append(other)
    entry = f'{name}={value}'.encode()
    data, updated = entry_pattern(name).subn(lambda match: entry, data)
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
    return 'updated' if updated else 'added', removed


def main(argv):
    value = argv[0] if argv else DEFAULT
    if not VALID.fullmatch(value):
        print('Invalid model name')
        return 1
    try:
        result, removed = set_variable(Path(__file__).resolve().parent.parent / '.env', NAME, value, ROLES)
    except OSError:
        print(f'{NAME}: .env could not be written')
        return 1
    print(f'{NAME}: {result}')
    for name in removed:
        print(f'{name}: removed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
