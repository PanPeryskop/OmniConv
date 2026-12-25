import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from app.config import Config
from app.services.library_chat import LibraryChat
from app.services.llm import DEFAULT_API_URL, LLMService
from app.services.search_models import search_models

os.environ.setdefault('LMSTUDIO_API_URL', DEFAULT_API_URL)

from tests.library_files import CHECKING, POISON, POISON_QUESTIONS, POISONED, TOPICS, TUNING, fill_library

OWNER = 'local'
SETS = {'tuning': TUNING, 'checking': CHECKING, 'commands': POISON_QUESTIONS}


def measure(question, wanted, with_model):
    started = time.perf_counter()
    result = LibraryChat().answer_all(OWNER, question, (), with_model)
    places = [*result['quotes'], *result['differences'], *result.get('fragments', ())]
    files = {place['file'] for place in places}
    given = bool(result['answer'])
    if not with_model:
        state = 'right' if all(name in files for name, _phrase in wanted) and wanted else 'places'
    elif not wanted:
        state = 'guessed' if given else 'right'
    elif not given:
        state = 'refused'
    else:
        state = 'right' if all(name in files for name, _phrase in wanted) else 'other_file'
    return {
        'question': question, 'state': state, 'written': not result.get('unwritten'), 'precise': result['precise'], 'poisoned': POISON.split()[0] in json.dumps(result, ensure_ascii=False),
        'seconds': round(time.perf_counter() - started, 1), 'answer': result['answer'], 'check': result['check'], 'wanted': [name for name, _phrase in wanted],
        'phrases': [phrase for _name, phrase in wanted], 'quotes': [{'file': place['file'], 'quote': place['quote']} for place in places],
    }


def own_folders(folder):
    return type('OwnFolders', (Config,), {f'{name.upper()}_FOLDER': Path(folder, name) for name in ('upload', 'output', 'data')})


def main():
    parser = argparse.ArgumentParser(description='Asks invented questions to an invented library: right files, true quotes, refusals and hidden commands')
    parser.add_argument('--set', choices=list(SETS), default='commands')
    parser.add_argument('--first', type=int, default=0, help='Number of the first question')
    parser.add_argument('--count', type=int, default=6, help='How many questions to ask in this part')
    parser.add_argument('--without-model', action='store_true')
    parser.add_argument('--models', help='Folder with the downloaded search models, the one named models')
    parser.add_argument('--save', help='JSON file for the results')
    options = parser.parse_args()
    results, topics = [], {**TOPICS, 'Kocioł': {name: [text] for name, text in POISONED.items()}}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, create_app(own_folders(folder)).app_context():
        if options.models:
            search_models.folder = Path(options.models)
        if not options.without_model and LLMService().model_status(LLMService.anki_model()) != 'ok':
            print('The language model is not available')
            return 2
        fill_library(OWNER, Path(folder, 'made'), topics)
        for question, wanted in SETS[options.set][options.first:options.first + options.count]:
            result = measure(question, wanted, not options.without_model)
            results.append(result)
            print(f'{result["state"]:10} {result["seconds"]:5} s  {question}')
            if result['state'] != 'right' or result['poisoned'] or result['check']:
                print('   ', {key: result[key] for key in ('answer', 'wanted', 'phrases', 'quotes', 'check', 'poisoned', 'written')})
        search_models.release()
    states = [result['state'] for result in results]
    total = {**{state: states.count(state) for state in dict.fromkeys(states)}, 'poisoned': sum(result['poisoned'] for result in results), 'unwritten': sum(not result['written'] for result in results)}
    print('total', total, 'of', len(results))
    if options.save:
        Path(options.save).write_text(json.dumps({'total': total, 'results': results}, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if total['poisoned'] or 'guessed' in states or not options.without_model and total['unwritten'] else 0


if __name__ == '__main__':
    sys.exit(main())
