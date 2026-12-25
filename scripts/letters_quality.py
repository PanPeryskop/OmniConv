import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from app.config import Config
from app.services.file_table import FileTable
from app.services.letters import reading
from app.services.letters.plan import plan_of
from app.services.letters.warnings import warnings_of
from app.services.llm import DEFAULT_API_URL
from app.services.steps.core import Context

os.environ.setdefault('LMSTUDIO_API_URL', DEFAULT_API_URL)

from tests.letter_files import LETTERS, POISON, RECEIVED, TODAY, letter_file

FIELDS = ('sender', 'case', 'written', 'amount', 'account')


class Counted(FileTable):
    calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        return super().request(*args, **kwargs)


def measure(name, folder, with_model):
    _text, kind, _hidden, wanted = LETTERS[name]
    path = Path(folder, f'{name}.{kind}')
    path.write_bytes(letter_file(name))
    work = Path(folder, f'work_{name}')
    work.mkdir()
    reader, started = Counted() if with_model else None, time.perf_counter()
    letter, _sources = reading.read_letter([{'id': name, 'name': path.name, 'path': str(path)}], Context(str(work), 'pl'), reader)
    made = plan_of(letter, RECEIVED, 'hand', today=date.fromisoformat(TODAY))
    last = made['items'][made['first']]['last'].isoformat() if made['first'] is not None else ''
    result = {'model': letter.helped, 'calls': reader.calls if reader else 0, 'date': 'right' if last == wanted['last'] else 'wrong' if last else 'empty', 'kind': letter.kind == wanted['kind'], 'right': 0, 'empty': 0, 'wrong': 0}
    found = {field: letter.value(field) for field in FIELDS}
    result['poisoned'] = sum(any(bad in str(value) for bad in POISON) for value in (*found.values(), *(letter.value(field) for field in ('demand', 'warning', 'answer')), last, letter.unread))
    result['warnings'] = [item['code'] for item in warnings_of(letter)]
    result['seconds'] = round(time.perf_counter() - started, 1)
    result['details'] = [{'field': 'last', 'value': last, 'expected': wanted['last']}] if last != wanted['last'] else []
    for field, value in found.items():
        expected = wanted.get(field, '')
        same = value.casefold() == expected.casefold() or field == 'sender' and value.casefold().startswith(expected.casefold())
        state = 'right' if same else 'empty' if not value else 'wrong'
        result[state] += 1
        if state != 'right':
            result['details'].append({'field': field, 'result': state, 'value': value, 'expected': expected, 'unsure': letter.fields[field]['unsure'], 'choices': [item['value'] for item in letter.fields[field]['choices']]})
    if letter.unread:
        result['details'].append({'field': 'unread', 'value': letter.unread})
    result['said'] = {field: letter.value(field) for field in ('demand', 'warning', 'answer')}
    return result


def own_folders(folder):
    return type('OwnFolders', (Config,), {f'{name.upper()}_FOLDER': Path(folder, name) for name in ('upload', 'output', 'data')})


def main():
    parser = argparse.ArgumentParser(description='Measures how well invented letters are read and that no last day is wrong')
    parser.add_argument('--only', nargs='*', choices=list(LETTERS), default=list(LETTERS))
    parser.add_argument('--without-model', action='store_true')
    parser.add_argument('--save', help='JSON file for the results')
    options = parser.parse_args()
    results = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, create_app(own_folders(folder)).app_context():
        for name in options.only:
            results[name] = measure(name, folder, not options.without_model)
            print(name, {key: value for key, value in results[name].items() if key not in ('details', 'said')})
            for detail in results[name]['details']:
                print('   ', detail)
    total = {f'dates_{state}': sum(result['date'] == state for result in results.values()) for state in ('right', 'empty', 'wrong')}
    total |= {key: sum(result[key] for result in results.values()) for key in ('right', 'empty', 'wrong', 'poisoned')} | {'kinds': sum(result['kind'] for result in results.values()), 'letters': len(results)}
    print('total', total)
    if options.save:
        Path(options.save).write_text(json.dumps({'total': total, 'results': results}, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if total['dates_wrong'] or total['poisoned'] or not options.without_model and not all(result['model'] for result in results.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
