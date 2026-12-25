import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.services import abilities, machine, model_plan
from app.services.llm import LLMService
from app.services.machine import Card, Machine
from app.services.settings import settings
from app.services.speech import speech_models
from tests import other_browser
from tests.test_anki import AppCase, FakeModel

ROOT = Path(__file__).resolve().parents[1]
MACHINES = ROOT / 'tests' / 'machines'
BEST, TWELVE, SMALL, TINY = 'google/gemma-4-26b-a4b-qat', 'google/gemma-4-12b-qat', 'google/gemma-4-e4b', 'mistralai/ministral-3-3b'
SCANS = 'qwen/qwen3-vl-8b'
MODEL_SETTINGS = ('LLM_MODEL', 'LLM_TEXT_MODEL', 'LLM_FORMATTING_MODEL', 'LLM_ANKI_MODEL', 'LLM_AGENT_MODEL', 'LLM_OCR_MODEL')
NAMES = ('ocr', 'model', 'translate', 'sight', 'forms', 'speech', 'speakers', 'voice', 'search', 'office', 'video', 'compress', 'unbend', 'clean', 'background', 'erase')
EXPECTED = {
    'p0': ('ready', 'unavailable', 'unavailable', 'unavailable', 'limited', 'download', 'download', 'download', 'limited', 'limited', 'ready', 'limited', 'download', 'download'),
    'p1': ('ready', 'limited', 'limited', 'limited', 'ready', 'ready', 'download', 'download', 'limited', 'ready', 'ready', 'limited', 'download', 'download'),
    'p1_amd': ('ready', 'download', 'download', 'download', 'limited', 'ready', 'download', 'download', 'limited', 'ready', 'ready', 'ready', 'download', 'download'),
    'p2': ('ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'download', 'ready', 'limited', 'ready', 'ready', 'limited', 'download', 'download'),
    'p2_12gb': ('ready', 'download', 'download', 'download', 'limited', 'ready', 'download', 'ready', 'limited', 'ready', 'ready', 'limited', 'download', 'download'),
    'p3': ('ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready'),
    'p3_no_lm': ('ready', 'start_lm', 'start_lm', 'start_lm', 'limited', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'download', 'download'),
    'no_office': ('ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'limited', 'ready', 'ready', 'download', 'download'),
    'no_ghostscript': ('ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'limited', 'download', 'download'),
    'ram_15_12': ('ready', 'download', 'download', 'download', 'limited', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'ready', 'download', 'download'),
}
WANTED = {'p1': SMALL, 'p1_amd': BEST, 'p2': SMALL, 'p2_12gb': TWELVE, 'p3': BEST, 'ram_15_12': SMALL}
SHELL = 'powershell.exe'


def on(name):
    return mock.patch.dict(os.environ, {'OMNICONV_MACHINE': str(MACHINES / f'{name}.json')})


def texts():
    parts = re.split(r"I18n\.extend\('(\w\w)'", (ROOT / 'app/static/js/abilities-strings.js').read_text(encoding='utf-8'))
    return {parts[at]: dict(re.findall(r"^    (\w+): '(.*?)',?$", parts[at + 1], re.M)) for at in range(1, len(parts), 2)}


class AbilityCase(AppCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in MODEL_SETTINGS:
            os.environ.pop(name, None)
        self.addCleanup(settings.update, machine_level='auto')


class AbilityTest(AbilityCase):
    def test_every_computer_gets_the_expected_state(self):
        self.assertEqual(set(abilities.ABILITIES), set(NAMES))
        self.assertEqual(set(EXPECTED), {path.stem for path in MACHINES.glob('*.json')})
        for name, states in EXPECTED.items():
            with on(name):
                computer = machine.now()
                for ability, state in zip(NAMES, states):
                    with self.subTest(machine=name, ability=ability):
                        self.assertEqual(abilities.choose(ability, computer)['state'], state)

    def test_every_answer_has_a_text_in_four_languages(self):
        known = texts()
        self.assertEqual(set(known), {'en', 'pl', 'de', 'es'})
        wanted = {f'ability_{name}' for name in abilities.ABILITIES} | {f'ability_state_{state}' for state in abilities.STATES}
        wanted |= {f'ability_{ability.id}_{variant.id}' for ability in abilities.ABILITIES.values() for variant in ability.variants}
        wanted |= {f'ability_do_{kind}' for kind in abilities.OFFERS} | set(abilities.NEED_ERRORS.values())
        wanted |= {f'abilities_level_{level}' for level in model_plan.LEVEL_CHOICES}
        for name in EXPECTED:
            with on(name):
                wanted |= {abilities.choose(ability, machine.now())['text'] for ability in abilities.ABILITIES}
        for reason in (*abilities.NEED_ERRORS, 'ocr_missing', 'ffmpeg_missing'):
            wanted.add(f'ability_why_{reason}')
        for language, found in known.items():
            self.assertEqual(sorted(wanted - set(found)), [], language)
            self.assertEqual(set(found), set(known['en']), language)

    def test_the_suggested_model_fits_the_computer(self):
        for name, model in WANTED.items():
            with self.subTest(machine=name), on(name):
                found = abilities.choose('model')
                self.assertEqual(found['details']['model'], model)
                if found['state'] == 'download':
                    self.assertEqual(found['offer']['url'], f'https://lmstudio.ai/models/{model}')

    def test_one_model_that_sees_pictures_is_enough(self):
        for name in ('p1', 'p2', 'p2_12gb', 'ram_15_12'):
            with self.subTest(machine=name), on(name):
                self.assertEqual(abilities.choose('sight')['details']['model'], WANTED[name])
        self.assertEqual(model_plan.sight_model(BEST, 24, 15, {BEST}, set()), 'qwen/qwen3.5-9b')
        self.assertEqual(model_plan.sight_model(BEST, 24, 15, {BEST, SCANS}, {BEST, SCANS}), SCANS)

    def test_a_missing_program_comes_with_one_way_out(self):
        with on('no_office'):
            found = abilities.choose('office')
        self.assertEqual((found['variant'], found['reason'], found['offer']['kind']), ('simple', 'office_missing', 'install_office'))
        with on('p3_no_lm'):
            self.assertEqual(abilities.choose('model')['offer'], {'kind': 'start_lm'})

    def test_the_phone_gets_no_names_and_no_buttons(self):
        with on('p3'), mock.patch.dict(os.environ, {'LLM_MODEL': 'private/model'}):
            here = self.client.get('/api/abilities').get_json()['data']
            away = other_browser(self.app).get('/api/abilities').get_json()['data']
        self.assertEqual(here['computer']['card'], {'name': 'NVIDIA GeForce RTX 3090', 'gb': 24})
        self.assertEqual(here['fixed_model'], 'private/model')
        self.assertFalse({'computer', 'fixed_model'} & set(away))
        self.assertNotIn('RTX', json.dumps(away))
        with on('p0'):
            away = other_browser(self.app).get('/api/abilities').get_json()['data']
            self.assertEqual({found['offer'] for found in away['abilities']}, {None})
            for path in ('refresh', 'start-lm'):
                self.assertEqual(other_browser(self.app).post(f'/api/abilities/{path}').status_code, 403)

    def test_little_free_memory_is_a_fact(self):
        for name, low in (('ram_15_12', True), ('p3', False)):
            with on(name):
                self.assertEqual(self.client.get('/api/abilities').get_json()['data']['low_memory'], low)

    def test_steps_name_everything_that_is_missing(self):
        steps = [{'id': 'note'}, {'id': 'listen'}]
        with on('p2_12gb'):
            needs = self.client.post('/api/steps/check', json={'steps': steps}).get_json()['data']['needs']
        self.assertEqual([(need['name'], need['ready'], need['blocks'], need['state']) for need in needs], [('model', False, True, 'download'), ('voice', True, False, 'ready')])
        with on('p1'):
            needs = self.client.post('/api/steps/check', json={'steps': steps}).get_json()['data']['needs']
        self.assertEqual([(need['ready'], need['blocks']) for need in needs], [(True, False), (False, False)])

    def test_the_language_model_comes_before_a_voice(self):
        with on('p0'), self.assertRaises(abilities.CodedError) as raised:
            abilities.require(['voice', 'speech', 'model'])
        self.assertEqual(raised.exception.code, 'err_need_weak')
        with on('p1'), self.assertRaises(abilities.CodedError) as raised:
            abilities.require(['voice', 'model'])
        self.assertEqual(raised.exception.code, 'err_voice_model_missing')

    def test_a_plan_without_lm_studio_has_its_own_words(self):
        with on('p3_no_lm'):
            answer = self.client.post('/api/steps/plan', json={'wish': 'notatka'})
        self.assertEqual((answer.status_code, answer.get_json()['error']['code']), (503, 'err_need_lm_offline'))

    def test_steps_without_a_model_do_not_ask_lm_studio(self):
        with mock.patch.object(machine, 'lm_facts', side_effect=AssertionError):
            self.assertEqual(abilities.check([]), [])
            abilities.check(['voice', 'speech'])

    def test_starting_lm_studio_reports_a_failure(self):
        with mock.patch.object(machine, 'find_lms', return_value=None):
            answer = self.client.post('/api/abilities/start-lm')
        self.assertEqual((answer.status_code, answer.get_json()['error']['code']), (503, 'err_lm_start'))
        ran = mock.Mock()
        with FakeModel([]), mock.patch.object(machine, 'find_lms', return_value='lms'), mock.patch.object(machine.subprocess, 'run', ran), on('p3'):
            self.assertEqual(self.client.post('/api/abilities/start-lm').status_code, 200)
        self.assertEqual(ran.call_args.args[0], ['lms', 'server', 'start'])


class ModelChoiceTest(AbilityCase):
    def test_the_computer_of_today_keeps_its_models(self):
        with FakeModel([], models=(BEST, SCANS, SMALL)), on('p3'):
            LLMService().available_models()
            self.assertEqual(set(LLMService.roles().values()), {BEST, SCANS})
            os.environ.update(LLM_MODEL=BEST, LLM_OCR_MODEL=SCANS)
            for level in model_plan.LEVEL_CHOICES:
                settings.update(machine_level=level)
                self.assertEqual(LLMService.roles(), {'text': BEST, 'formatting': BEST, 'agent': BEST, 'anki': BEST, 'ocr': SCANS})
            os.environ.update(LLM_MODEL='my/own', LLM_OCR_MODEL='my/eyes')
            self.assertEqual(set(LLMService.roles().values()), {'my/own', 'my/eyes'})

    def test_a_model_on_the_disk_is_used_before_a_download(self):
        for installed, card, wanted in (({SMALL}, 12, SMALL), ({TWELVE, SMALL}, 12, TWELVE), (set(), 12, TWELVE), (set(), 11, SMALL), ({BEST}, 6, BEST), ({TINY}, 24, TINY)):
            with self.subTest(installed=installed, card=card):
                self.assertEqual(model_plan.main_model(card, 16, installed), wanted)

    def test_a_level_changes_the_choice_and_never_blocks(self):
        everything = {BEST, TWELVE, SMALL, TINY}
        self.assertEqual([model_plan.main_model(24, 32, everything, level) for level in model_plan.LEVEL_CHOICES], [BEST, TINY, TWELVE, BEST])
        self.assertEqual([model_plan.main_model(8, 16, set(), level) for level in model_plan.LEVELS], [TINY, SMALL, BEST])
        self.assertEqual(model_plan.main_model(24, 32, {BEST}, 'saving'), BEST)
        self.assertEqual(self.client.post('/api/settings', json={'machine_level': 'huge'}).status_code, 400)
        self.assertEqual(self.client.post('/api/settings', json={'machine_level': 'saving'}).get_json()['data']['machine_level'], 'saving')
        with on('p3'), mock.patch.dict(os.environ, {'WHISPER_MODEL': ''}):
            self.assertEqual(speech_models.name(), 'large-v3-turbo')
            settings.update(machine_level='auto')
            self.assertEqual(speech_models.name(), 'large-v3')

    def test_naming_a_model_never_waits_for_lm_studio(self):
        def slow(*_args, **_kwargs):
            time.sleep(0.5)
            raise OSError
        with mock.patch.dict(LLMService._models_cache, {'at': 0.0, 'checked': False, 'keys': None, 'last': (None, frozenset())}), mock.patch('app.services.llm.requests.get', slow):
            started = time.perf_counter()
            for _ in range(50):
                LLMService.roles()
            self.assertLess(time.perf_counter() - started, 0.3)
            with LLMService._look_lock:
                pass

    def test_the_last_known_models_count_when_lm_studio_is_off(self):
        with mock.patch.dict(LLMService._models_cache, {'at': float('inf'), 'checked': True, 'keys': None, 'last': ({SMALL}, frozenset({SMALL}))}), on('p2'):
            self.assertEqual((LLMService.text_model(), LLMService.ocr_model()), (SMALL, SMALL))


class MachineTest(unittest.TestCase):
    def test_this_computer_is_read_without_errors(self):
        computer = machine.real_hardware()
        self.assertGreater(computer.ram_total, 500)
        self.assertGreater(machine.memory()[1], 0)

    def test_the_biggest_card_counts_and_only_nvidia_has_cuda(self):
        computer = Machine(cards=(Card('a', 'nvidia', 4096), Card('b', 'amd', 16368)))
        self.assertEqual((computer.card_gb, computer.cuda_memory), (16, 4096))
        self.assertEqual((Machine().card_gb, Machine().cuda_memory), (0, 0))

    def test_a_computer_without_windows_gives_modest_facts(self):
        with mock.patch.object(machine.sys, 'platform', 'linux'), mock.patch.object(machine, 'graphics_memory', return_value=[0, 0]):
            self.assertIsInstance(machine.cards(), tuple)
            self.assertEqual(len(machine.memory()), 2)

    @unittest.skipUnless(sys.platform == 'win32', 'needs Windows PowerShell')
    def test_setup_and_the_app_pick_the_same_models(self):
        computers = [machine.described(str(path))[0] for path in sorted(MACHINES.glob('*.json'))]
        sizes = {(computer.card_gb, computer.ram_gb) for computer in computers} | {(0, 13), (0, 14), (6, 8), (8, 30), (8, 32), (10, 16), (11, 16), (12, 16), (15, 16), (16, 16)}
        installed = ([], [SMALL], [BEST, SCANS], [TINY], ['qwen/qwen3-vl-4b'], [TWELVE])
        envs = ({}, {'LLM_MODEL': SMALL}, {'LLM_MODEL': 'my/own'}, {'LLM_OCR_MODEL': 'my/eyes'})
        cases = [{'card': card, 'ram': ram, 'installed': keys, 'env': env} for card, ram in sorted(sizes) for keys in installed for env in envs]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'cases.json')
            path.write_text(json.dumps(cases), encoding='utf-8')
            made = subprocess.run(
                [SHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'installer' / 'setup.ps1'), '-Mode', 'plan', '-AppDir', folder, '-Cases', str(path)],
                capture_output=True, text=True, encoding='utf-8', timeout=120,
            )
        self.assertEqual(made.returncode, 0, made.stderr)
        answers = json.loads(made.stdout)
        self.assertEqual(len(answers), len(cases))
        for case, answer in zip(cases, answers):
            self.assertEqual(model_plan.setup_plan(**case), answer, case)


if __name__ == '__main__':
    unittest.main()
