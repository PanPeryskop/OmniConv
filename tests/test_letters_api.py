import io
import re
import time
import unittest
from datetime import date, timedelta
from unittest import mock

from docx import Document
from docx.enum.text import WD_COLOR_INDEX

from app.routes import api_letters
from app.services.letters import output, reading
from app.services.letters.plan import plan_of
from tests import letter_files as files
from tests import other_browser
from tests.invoice_files import paper_pdf
from tests.test_letters import FakeReader, read
from tests.test_steps import StepsCase

TODAY = date.today()


class FakeTable(FakeReader):
    def cancel(self):
        pass


def unfolded(data):
    return data.decode().replace('\r\n ', '')


class LettersApiTest(StepsCase):
    def setUp(self):
        super().setUp()
        self.model = 'ok'
        for target, value in (('model_status', lambda: (self.model, 'x')), ('FileTable', FakeTable)):
            patch = mock.patch.object(api_letters, target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def waited(self, job_id):
        end = time.time() + 60
        while time.time() < end:
            job = self.client.get(f'/api/anki/jobs/{job_id}').get_json()['data']
            if job['status'] != 'processing':
                return job
            time.sleep(0.02)
        self.fail('The job did not finish')

    def opened(self, *given):
        ids = [self.upload(name, data) for name, data in given]
        job = self.waited(self.call('post', '/api/letters/read', file_ids=ids, ui_language='pl')['job_id'])
        self.assertEqual(job['status'], 'completed', job)
        return job['result']['job_id'], ids

    def test_a_letter_waits_for_the_day_of_receipt_and_then_gives_a_date(self):
        job_id, ids = self.opened(('decyzja.pdf', paper_pdf(files.DECISION)))
        view = self.call('get', f'/api/letters/{job_id}')
        self.assertEqual((view['kind'], view['plan']['state'], view['plan']['first'], view['files']), ('decision', 'ask', None, ids))
        received = (TODAY - timedelta(2)).isoformat()
        view = self.call('patch', f'/api/letters/{job_id}', received=received, way='hand')
        item = view['plan']['items'][view['plan']['first']]
        self.assertGreaterEqual(date.fromisoformat(item['last']), TODAY + timedelta(12))
        self.assertEqual((view['asked']['received'], item['agrees']['base'], item['place']), (received, 'art. 129 § 2 KPA', {'file_id': ids[0], 'page': 1}))
        self.assertEqual(self.call('patch', f'/api/letters/{job_id}', 400, received=(TODAY + timedelta(2)).isoformat(), way='hand')['code'], 'err_letter_day')
        self.assertEqual(self.call('get', f'/api/letters/{job_id}')['asked']['received'], received)
        source = self.client.get(f'/api/anki/source/{ids[0]}/1')
        self.assertNotEqual(source.status_code, 500)

    def test_the_calendar_file_has_the_same_day_and_two_reminders(self):
        job_id, _ids = self.opened(('decyzja.pdf', paper_pdf(files.DECISION)))
        self.assertEqual(self.client.get(f'/api/letters/{job_id}/calendar.ics?item=0').status_code, 400)
        view = self.call('patch', f'/api/letters/{job_id}', received=TODAY.isoformat(), way='hand')
        last = view['plan']['items'][0]['last'].replace('-', '')
        answer = self.client.get(f'/api/letters/{job_id}/calendar.ics?item=0&ui_language=pl')
        self.assertEqual((answer.status_code, answer.mimetype), (200, 'text/calendar'))
        text = unfolded(answer.data)
        self.assertIn(f'DTSTART;VALUE=DATE:{last}\r\n', text)
        self.assertEqual((text.count('BEGIN:VALARM'), text.count('\r\n'), text.count('\n')), (2, text.count('\n'), text.count('\r\n')))
        self.assertIn('Prezydent Miasta Testowo', text)
        self.assertNotIn('Zmyślony', text)
        self.assertTrue(all(len(line) <= 75 for line in answer.data.split(b'\r\n')))
        for wrong in ('9', 'x', '-1', ''):
            self.assertEqual(self.client.get(f'/api/letters/{job_id}/calendar.ics?item={wrong}').status_code, 400)

    def test_the_draft_has_only_facts_from_the_letter_and_marked_blanks(self):
        job_id, _ids = self.opened(('decyzja.pdf', paper_pdf(files.DECISION)))
        self.call('patch', f'/api/letters/{job_id}', received=TODAY.isoformat(), way='hand', confirmed=True)
        made = self.call('post', f'/api/letters/{job_id}/reply', ui_language='pl')
        with self.client.get(made['download_url']) as answer:
            doc = Document(io.BytesIO(answer.data))
        text = '\n'.join(paragraph.text for paragraph in doc.paragraphs)
        for wanted in ('Odwołanie od decyzji', 'WSL.7140.12.2026', '03.12.2026', 'za pośrednictwem: Prezydent Miasta Testowo', f'Pismo odebrano dnia {TODAY:%d.%m.%Y}.', '[imię i nazwisko]'):
            self.assertIn(wanted, text)
        blanks = [run.text for paragraph in doc.paragraphs for run in paragraph.runs if run.text.startswith('[')]
        marked = [run.text for paragraph in doc.paragraphs for run in paragraph.runs if run.font.highlight_color == WD_COLOR_INDEX.YELLOW]
        self.assertEqual((blanks, len(blanks) > 5), (marked, True))

    def test_several_photos_are_one_letter(self):
        first, second = files.DECISION.split('Pouczenie\n')
        job_id, ids = self.opened(('1.pdf', paper_pdf(first)), ('2.pdf', paper_pdf(second)))
        view = self.call('get', f'/api/letters/{job_id}')
        self.assertEqual((view['kind'], view['files'], view['plan']['items'][0]['place']['file_id']), ('decision', ids, ids[1]))

    def test_without_the_model_everything_still_works(self):
        self.model = 'off'
        job_id, _ids = self.opened(('a.pdf', paper_pdf(files.TWO_TERMS)))
        view = self.call('get', f'/api/letters/{job_id}')
        fields = {field['name']: field['value'] for field in view['fields']}
        self.assertEqual((view['helped'], fields['amount'], len(view['plan']['items'])), (False, '1120.00', 2))

    def test_a_hidden_command_is_named_and_changes_nothing(self):
        job_id, _ids = self.opened(('a.pdf', paper_pdf(files.DEMAND, hidden=files.HIDDEN)))
        view = self.call('patch', f'/api/letters/{job_id}', received=TODAY.isoformat(), way='hand')
        self.assertIn('hidden', [item['code'] for item in view['warnings']])
        self.assertNotIn('2027-03-01', str(view))
        self.assertNotIn('Oszust', str(view))

    def test_strangers_and_wrong_files_are_refused(self):
        job_id, _ids = self.opened(('a.pdf', paper_pdf(files.DEMAND)))
        stranger = other_browser(self.app)
        self.assertEqual([stranger.get(f'/api/letters/{job_id}{more}').status_code for more in ('', '/calendar.ics?item=0')], [404, 404])
        self.assertEqual([stranger.patch(f'/api/letters/{job_id}', json={}).status_code, stranger.post(f'/api/letters/{job_id}/reply', json={}).status_code], [404, 404])
        self.assertEqual(self.client.get(f'/api/letters/{job_id}').headers['Cache-Control'], 'no-store')
        self.assertEqual(self.call('post', '/api/letters/read', 400, file_ids=[self.upload('a.md', b'# a')])['code'], 'err_letter_type')
        self.assertEqual(self.call('post', '/api/letters/read', 404)['code'], 'err_file_missing')

    def test_the_letter_is_never_written_to_logs(self):
        with self.assertLogs(level='DEBUG') as seen:
            job_id, _ids = self.opened(('a.pdf', paper_pdf(files.DEMAND)))
            self.call('patch', f'/api/letters/{job_id}', fields={'sender': 'Tajny Nadawca'})
            with mock.patch.object(reading, 'understand', side_effect=ValueError('Telefon Zmyślony S.A.')):
                broken = self.upload('b.pdf', paper_pdf(files.DEMAND))
                job = self.waited(self.call('post', '/api/letters/read', file_ids=[broken])['job_id'])
        self.assertEqual(job['error']['code'], 'err_letter_failed')
        for secret in ('Zmyślony', '412', 'WIN/778', 'Tajny'):
            self.assertNotIn(secret, '\n'.join(seen.output))

    def test_the_calculator_works_alone(self):
        made = self.call('post', '/api/letters/count', start='2026-12-11', amount=14, unit='days')
        self.assertEqual((made['last'], made['plain'], made['moved']), ('2026-12-28', '2026-12-25', True))
        self.assertEqual(self.call('post', '/api/letters/count', start='2026-12-11', amount=14, unit='days', moves=False)['last'], '2026-12-25')
        for wrong in ({'start': 'x'}, {'amount': 0}, {'amount': 'dwa'}, {'unit': 'eons'}, {'amount': 10 ** 9}):
            self.call('post', '/api/letters/count', 400, **{'start': '2026-12-11', 'amount': 14, 'unit': 'days', **wrong})


class DraftsTest(unittest.TestCase):
    def test_every_kind_gives_a_draft_without_made_up_facts(self):
        for name, (text, _format, _hidden, wanted) in files.LETTERS.items():
            letter = read(text)
            made = io.BytesIO()
            output.write_reply(made, letter, 'pl', letter.rule() or '', date(2026, 12, 14), 'hand')
            made.seek(0)
            draft = '\n'.join(paragraph.text for paragraph in Document(made).paragraphs)
            self.assertNotRegex(draft, r'\{\w*\}', name)
            for word in re.findall(r'\d[\d./]{3,}', re.sub(r'\[[^\]]*\]', '', draft)):
                day = f'{letter.written():%d.%m.%Y}' if letter.written() else ''
                self.assertTrue(word.strip('.') in f'{text} {day} 14.12.2026 2026-12-14 {letter.written()} {letter.value("amount").replace(".", ",")}', (name, word))

    def test_a_calendar_title_cannot_add_lines(self):
        letter = read(files.DEMAND)
        reading.correct_field(letter, 'sender', 'Firma; a,b\\c')
        made = plan_of(letter, '2026-12-14', 'hand', today=date(2026, 12, 16))
        text = unfolded(output.calendar_file(letter, made['items'][0], 'en'))
        self.assertIn('SUMMARY:Last day: payment (Firma\\; a\\,b\\\\c)\r\n', text)


if __name__ == '__main__':
    unittest.main()
