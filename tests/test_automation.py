import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.routes.api_common import conversion_jobs
from app.services import watched, windows_menu
from app.services.beside import put_beside
from app.services.settings import settings
from app.services.step_jobs import step_jobs
from app.services.watched import watched_folders
from tests import other_browser
from tests.test_anki import FACTS, pdf_bytes
from tests.test_steps import StepsCase


class FolderCase(StepsCase):
    def setUp(self):
        super().setUp()
        self.place = Path(tempfile.mkdtemp(prefix='watched_'))
        self.addCleanup(shutil.rmtree, self.place, True)
        self.addCleanup(settings.update, watched=[], windows_menu='', night_hour=23)

    def until(self, check, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail(f'Nothing happened, the folder holds {sorted(os.listdir(self.place))}')


class WatchedTest(FolderCase):
    def add(self, action='step:compress', status=200):
        data = self.call('post', '/api/local/folders', status, path=str(self.place), action=action, ui_language='pl')
        return data['folders'][0] if status == 200 else data

    def look(self, folder, times=1):
        for _ in range(times):
            state = watched_folders.check(folder)
        return state

    def test_a_new_file_gets_its_result_beside_it_once(self):
        (self.place / 'old.pdf').write_bytes(pdf_bytes(FACTS))
        with mock.patch.object(watched, 'CHECK_SECONDS', 0.1):
            folder = self.add()
            (self.place / 'umowa.pdf').write_bytes(pdf_bytes(FACTS))
            self.until(lambda: (self.place / 'umowa_mniejszy.pdf').exists())
        self.look(folder, 4)
        time.sleep(0.5)
        self.assertEqual(sorted(os.listdir(self.place)), ['old.pdf', 'umowa.pdf', 'umowa_mniejszy.pdf'])
        self.assertEqual((self.place / 'umowa.pdf').read_bytes()[:5], b'%PDF-')

    def test_a_file_still_being_copied_waits(self):
        folder = {'id': 'a', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        with mock.patch.object(watched_folders, 'start') as start:
            self.look(folder)
            (self.place / 'film.mp4').write_bytes(b'a')
            self.look(folder)
            (self.place / 'film.mp4').write_bytes(b'ab')
            self.look(folder)
            start.assert_not_called()
            self.look(folder)
            start.assert_called_once()

    def test_a_full_disk_leaves_nothing_behind_and_is_told_once(self):
        folder = {'id': 'c', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        (self.place / 'umowa.pdf').write_bytes(pdf_bytes(FACTS))
        with mock.patch('app.services.step_jobs.keep_copy', side_effect=OSError('No space left')), mock.patch.object(step_jobs, 'announce') as announce:
            self.look(folder, 5)
        announce.assert_called_once_with('failed', 'umowa.pdf')
        self.assertEqual(os.listdir(step_jobs.folder), [])

    def test_work_cut_by_closing_the_program_is_done_once_more(self):
        folder = {'id': 'e', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        (self.place / 'umowa.pdf').write_bytes(pdf_bytes(FACTS))
        with mock.patch.object(step_jobs, 'launch', return_value='lost') as launch:
            for wanted in (1, 2, 2):
                conversion_jobs['lost'] = {'status': 'processing'}
                self.look(folder, 4)
                self.assertEqual(launch.call_count, wanted)
                with mock.patch.object(watched_folders, 'watch'):
                    watched_folders.init_app(self.app)
        conversion_jobs.pop('lost', None)

    def test_finished_and_cancelled_work_is_not_repeated(self):
        folder = {'id': 'f', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        (self.place / 'umowa.pdf').write_bytes(pdf_bytes(FACTS))
        with mock.patch.object(step_jobs, 'launch', return_value='done') as launch:
            conversion_jobs['done'] = {'status': 'processing'}
            self.look(folder, 3)
            conversion_jobs['done']['status'] = 'cancelled'
            self.look(folder)
            with mock.patch.object(watched_folders, 'watch'):
                watched_folders.init_app(self.app)
            self.look(folder, 4)
            self.assertEqual(launch.call_count, 1)
        conversion_jobs.pop('done', None)

    def start_again(self):
        self.addCleanup(watched_folders.init_app, self.app)
        with mock.patch.object(watched_folders, 'watch'):
            watched_folders.init_app(self.app)

    def test_a_damaged_list_does_not_start_work_on_old_files(self):
        good = json.dumps({'other': {}})
        for number, content in enumerate(('{"a": {"x.pdf": [1, 2', '[]', '{"%s": {"old.pdf": 5}}', '\0' * 40, good, None)):
            place = self.place / str(number)
            place.mkdir()
            for name in ('old.pdf', 'older.pdf'):
                (place / name).write_bytes(pdf_bytes(FACTS))
            folder = {'id': f'lost{number}', 'path': str(place), 'action': 'step:compress', 'language': 'en'}
            settings.update(watched=[folder])
            path = Path(watched_folders.path)
            path.unlink(missing_ok=True)
            if content:
                path.write_text(content.replace('%s', folder['id']), encoding='utf-8')
            with self.subTest(content), mock.patch.object(watched_folders, 'start') as start:
                self.start_again()
                self.assertEqual(self.look(folder, 3), 'started_over')
                self.start_again()
                self.assertEqual(self.look(folder, 3), 'ok')
                start.assert_not_called()
                (place / 'new.pdf').write_bytes(pdf_bytes(FACTS))
                self.look(folder, 2)
                self.assertEqual([call.args[2] for call in start.call_args_list], ['new.pdf'])

    def test_a_damaged_list_waits_for_a_folder_that_is_away(self):
        away = self.place / 'usb'
        folder = {'id': 'away', 'path': str(away), 'action': 'step:compress', 'language': 'en'}
        settings.update(watched=[folder])
        Path(watched_folders.path).write_text('{', encoding='utf-8')
        with mock.patch.object(watched_folders, 'start') as start:
            for _ in range(2):
                self.start_again()
                self.assertEqual(self.look(folder), 'missing')
            away.mkdir()
            (away / 'old.pdf').write_bytes(pdf_bytes(FACTS))
            self.assertEqual(self.look(folder, 3), 'started_over')
            start.assert_not_called()

    def test_own_results_and_other_types_are_left_alone(self):
        folder = {'id': 'b', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        result = self.place / 'made.tmp'
        result.write_bytes(b'%PDF-')
        with mock.patch.object(watched_folders, 'start') as start:
            watched_folders.deliver(folder, [(str(result), 'made.pdf')])
            (self.place / 'notes.txt').write_text('text')
            (self.place / '~$umowa.docx').write_text('lock')
            self.look(folder, 3)
            start.assert_not_called()

    def test_a_result_announced_before_it_exists_is_not_forgotten(self):
        folder = {'id': 'c', 'path': str(self.place), 'action': 'step:compress', 'language': 'en'}
        watched_folders.known['c'] = {'soon.pdf': [time.time(), 0, True]}
        self.look(folder)
        self.assertIn('soon.pdf', watched_folders.known['c'])

    def test_states_say_why_nothing_happens(self):
        folder = {'id': 'd', 'path': str(self.place / 'gone'), 'action': 'step:compress', 'language': 'en'}
        self.assertEqual(self.look(folder), 'missing')
        self.assertEqual(self.look({**folder, 'path': str(self.place), 'action': 'recipe:none'}), 'no_action')
        (self.place / 'talk.mp3').write_bytes(b'sound')
        with mock.patch.object(watched_folders, 'parts_ready', return_value=False):
            self.assertEqual(self.look({**folder, 'path': str(self.place), 'action': 'step:transcript'}, 2), 'no_model')

    def test_wrong_folders_are_refused(self):
        self.assertEqual(self.call('post', '/api/local/folders', 400, path='nothing', action='step:compress')['code'], 'err_watched_missing')
        self.assertEqual(self.call('post', '/api/local/folders', 400, path=str(self.app.config['OUTPUT_FOLDER']), action='step:compress')['code'], 'err_watched_own')
        self.assertEqual(self.add('step:merge', 400)['code'], 'err_watched_action')
        self.add()
        self.assertEqual(self.add(status=400)['code'], 'err_watched_twice')

    def test_a_recipe_can_be_used_and_the_folder_removed(self):
        recipe = self.call('post', '/api/recipes', title='Moje', steps=[{'id': 'compress'}])['id']
        folder = self.add(f'recipe:{recipe}')
        self.assertEqual(self.call('put', f'/api/local/folders/{folder["id"]}', action='ready:paper')['folders'][0]['action'], 'ready:paper')
        self.assertEqual(self.call('delete', f'/api/local/folders/{folder["id"]}')['folders'], [])
        self.assertNotIn(folder['id'], watched_folders.known)


class SendTest(FolderCase):
    def test_the_result_appears_beside_the_file(self):
        source = self.place / 'raport.pdf'
        source.write_bytes(pdf_bytes(FACTS))
        (self.place / 'raport_smaller.pdf').write_text('mine')
        told = []
        with mock.patch.object(step_jobs, 'announce', lambda kind, name: told.append((kind, name))):
            self.finished(self.call('post', '/api/local/send', action='smaller', path=str(source))['job_id'])
        self.assertEqual(told, [('ready', 'raport_smaller (2).pdf')])
        self.assertEqual((self.place / 'raport_smaller.pdf').read_text(), 'mine')

    def test_a_refusal_is_told_and_listed(self):
        source = self.place / 'raport.txt'
        source.write_text('text')
        told = []
        with mock.patch.object(step_jobs, 'announce', lambda kind, name: told.append((kind, name))):
            self.assertEqual(self.call('post', '/api/local/send', 400, action='smaller', path=str(source))['code'], 'err_steps_order')
        self.assertEqual(told, [('failed', 'raport.txt')])
        self.assertEqual(self.client.get('/api/jobs').get_json()['data']['jobs'][0]['status'], 'failed')
        self.assertEqual(self.call('post', '/api/local/send', 404, action='smaller', path=str(self.place / 'none.pdf'))['code'], 'err_file_missing')

    def test_other_devices_cannot_reach_files_of_the_computer(self):
        phone = other_browser(self.app)
        for method, url in (('get', '/api/local/automation'), ('post', '/api/local/send'), ('post', '/api/local/folders'), ('post', '/api/local/pick-folder')):
            self.assertEqual(getattr(phone, method)(url, json={}).status_code, 403, url)

    def test_several_results_keep_their_names(self):
        first, second = self.place / 'a.tmp', self.place / 'b.tmp'
        first.write_text('1')
        second.write_text('2')
        self.assertEqual(put_beside([(str(first), 'x.txt'), (str(second), 'x.txt')], str(self.place)), ['x.txt', 'x (2).txt'])
        self.assertEqual((self.place / 'x (2).txt').read_text(), '2')


class SettingsTest(FolderCase):
    def test_night_hour(self):
        self.assertEqual(self.call('post', '/api/local/automation', night_hour=1)['night_hour'], 1)
        self.call('post', '/api/local/automation', 400, night_hour=24)
        self.call('post', '/api/local/automation', 400, night_hour=True)

    def test_uploaded_file_can_be_opened_only_by_its_owner(self):
        file_id = self.upload('a.pdf', pdf_bytes(FACTS))
        self.assertEqual(self.client.get(f'/api/files/{file_id}').get_json()['data']['filename'], 'a.pdf')
        self.assertEqual(other_browser(self.app).get(f'/api/files/{file_id}').status_code, 404)


@unittest.skipUnless(windows_menu.SUPPORTED, 'The menu exists only on Windows')
class MenuTest(FolderCase):
    root = r'Software\OmniConvTests'

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(windows_menu, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(windows_menu.delete_tree, self.root)

    def value(self, path, name=''):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf'{self.root}\{path}') as key:
                return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    def test_each_type_gets_only_what_works(self):
        types = windows_menu.actions_by_type()
        self.assertEqual(types['pdf'], ['smaller', 'searchable'])
        for name in ('docx', 'xlsx', 'csv', 'html', 'txt', 'odt', 'ipynb', 'svg'):
            self.assertEqual(types[name], ['pdf'])
        self.assertEqual(types['mp3'], ['smaller', 'transcript'])

    def test_turning_on_and_off(self):
        self.assertTrue(self.call('post', '/api/local/automation', menu=True, ui_language='pl')['menu']['on'])
        self.assertEqual(self.value(r'.docx\shell\OmniConv\shell\1pdf', 'MUIVerb'), 'Zamień na PDF')
        self.assertTrue(self.value(r'.pdf\shell\OmniConv\shell\1smaller\command').endswith('"%1"'))
        self.assertFalse(self.call('post', '/api/local/automation', menu=False)['menu']['on'])
        self.assertIsNone(self.value(r'.docx\shell\OmniConv', 'MUIVerb'))

    def test_a_moved_program_repairs_the_menu(self):
        windows_menu.turn(True, 'en')
        with mock.patch.object(windows_menu, 'SENDER', r'D:\new\send.py'):
            windows_menu.refresh()
        self.assertIn(r'D:\new\send.py', self.value(r'.pdf\shell\OmniConv\shell\1smaller\command'))


class ManifestTest(unittest.TestCase):
    def test_phones_can_share_files(self):
        manifest = json.loads((Path(__file__).parent.parent / 'app/static/manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['share_target']['action'], '/share')
        self.assertEqual(manifest['share_target']['params']['files'][0]['name'], 'files')


if __name__ == '__main__':
    unittest.main()
