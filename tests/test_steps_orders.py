import json
import unittest
from unittest import mock

import pymupdf

from app.services.steps import Item, checked_steps, expected_types, missing_parts, orders, run_steps
from app.utils.exceptions import CodedError
from tests.test_anki import OFFLINE_URL, FakeModel
from tests.test_steps import StepsCase

TEXTS = {
    'skan1.pdf': 'Faktura VAT nr 7/2026\nHurtownia Kabel\nData wystawienia: 5 maja 2026\nDo zapłaty: 120,00 zł',
    'skan2.pdf': 'Umowa najmu lokalu\nzawarta 3 marca 2026 w Łodzi\nNajemca: Jan Lis',
    'skan3.pdf': 'Faktura VAT nr 9/2026\nBiuro Papier\nData wystawienia: 11 maja 2026\nDo zapłaty: 80,00 zł',
}


def fits(answer, quote='', same='yes'):
    return json.dumps({'is': 'x', 'wanted': 'x', 'same': same, 'quote': quote, 'fits': answer})


def named(name, day='', quote=''):
    return json.dumps({'name': name, 'date': day, 'date_quote': quote, 'amount': '', 'amount_quote': ''})


class OrdersTest(StepsCase):
    def files(self, texts=TEXTS):
        items = []
        for name, text in texts.items():
            path = self.folder / name
            if name.endswith('.pdf') and text is not None:
                with pymupdf.open() as document:
                    document.new_page().insert_htmlbox((50, 50, 550, 750), ''.join(f'<p>{line}</p>' for line in text.splitlines()))
                    document.save(path)
            else:
                path.write_bytes(b'to nie jest pdf' if text is None else text.encode())
            items.append(Item(str(path), name))
        return items

    def order(self, steps, items, replies=None, trial=0):
        self.work = self.context()
        self.work.trial = trial
        with FakeModel(replies) if replies is not None else mock.patch.dict('os.environ', {'LMSTUDIO_API_URL': OFFLINE_URL}):
            return [item.name for item in run_steps(checked_steps(steps), items, self.work)]

    def notes(self):
        return {note['code']: note for note in self.work.notes if note['count']}

    def test_files_are_chosen_by_type_and_name(self):
        items = self.files({**TEXTS, 'Lista ŁÓDŹ.txt': 'a', 'rachunek_gaz.txt': 'b', 'inne.txt': 'c'})
        self.assertEqual(self.order([{'id': 'choose', 'options': {'kind': 'pdf'}}], items), ['skan1.pdf', 'skan2.pdf', 'skan3.pdf'])
        self.assertEqual(self.notes()['note_choose']['total'], 6)
        self.assertEqual(self.order([{'id': 'choose', 'options': {'kind': 'pdf', 'except': True}}], items), ['Lista ŁÓDŹ.txt', 'rachunek_gaz.txt', 'inne.txt'])
        self.assertEqual(self.order([{'id': 'choose', 'options': {'name': 'lodz, rachunek gaz'}}], items), ['Lista ŁÓDŹ.txt', 'rachunek_gaz.txt'])
        with self.assertRaises(CodedError) as caught:
            self.order([{'id': 'choose', 'options': {'name': 'czegos takiego nie ma'}}], items)
        self.assertEqual(caught.exception.code, 'err_choose_nothing')

    def test_files_are_chosen_by_what_is_inside_and_a_claim_needs_a_quote(self):
        about = [{'id': 'choose', 'options': {'about': 'faktury z maja 2026'}}]
        self.assertEqual(self.order(about, self.files(), [fits('yes', 'Faktura VAT nr 7/2026'), fits('yes', 'Umowa najmu lokalu', same='no'), fits('yes', 'Tego tu nie ma')]), ['skan1.pdf'])
        self.assertEqual(self.notes()['note_choose_unsure']['names'], 'skan3.pdf')
        self.assertEqual(self.order([{'id': 'choose', 'options': {'about': 'faktury', 'except': True}}], self.files(), [fits('yes', 'Faktura VAT nr 7/2026'), fits('no'), fits('unsure')]), ['skan2.pdf'])

    def test_without_the_model_nothing_is_guessed(self):
        with self.assertRaises(CodedError) as caught:
            self.order([{'id': 'choose', 'options': {'about': 'faktury'}}], self.files())
        self.assertEqual(caught.exception.code, 'err_anki_llm_offline')

    def test_names_come_from_the_content(self):
        replies = [named('Faktura VAT Hurtownia Kabel', '2026-05-05', 'Data wystawienia: 5 maja 2026'), named('Umowa najmu Jan Lis', '2020-01-01', '3 marca 2026'), named('Zupełnie obce słowa')]
        self.assertEqual(self.order([{'id': 'rename', 'options': {'before': 'dom'}}], self.files(), replies), ['dom 2026-05-05 Faktura VAT Hurtownia Kabel.pdf', 'dom Umowa najmu Jan Lis.pdf', 'dom skan3.pdf'])
        self.assertEqual(self.notes()['note_rename_kept']['count'], 1)
        self.assertEqual(self.order([{'id': 'rename', 'options': {'way': 'number'}}], self.files()), ['01 skan1.pdf', '02 skan2.pdf', '03 skan3.pdf'])

    def test_new_names_stay_in_the_next_steps(self):
        made = self.order([{'id': 'rename', 'options': {'way': 'same', 'before': 'A'}}, {'id': 'convert', 'options': {'format': 'txt'}}], self.files())
        self.assertEqual(made, ['A skan1.txt', 'A skan2.txt', 'A skan3.txt'])

    def test_a_bad_file_does_not_stop_the_rest(self):
        items = self.files({**TEXTS, 'zly.pdf': None})
        self.assertEqual(self.order([{'id': 'convert', 'options': {'format': 'txt'}}], items), ['skan1.txt', 'skan2.txt', 'skan3.txt'])
        note = self.notes()['note_file_skipped']
        self.assertEqual((note['file'], note['reason'].startswith('err_')), ('zly.pdf', True))
        for bad in (items[3:], self.files({'a.pdf': None, 'b.pdf': None})):
            with self.assertRaises(Exception) as caught:
                self.order([{'id': 'convert', 'options': {'format': 'txt'}}], bad)
            self.assertNotIsInstance(caught.exception, AssertionError)

    def test_a_full_disk_stops_everything(self):
        with mock.patch('app.services.steps.documents.convert_with', side_effect=OSError(28, 'No space left on device')) as work, self.assertRaises(OSError):
            self.order([{'id': 'convert', 'options': {'format': 'txt'}}], self.files())
        self.assertEqual(work.call_count, 1)

    def test_a_trial_takes_two_files_that_fit(self):
        texts = {f'{number}.txt': 'x' for number in range(5)} | TEXTS
        made = self.order([{'id': 'choose', 'options': {'kind': 'pdf'}}, {'id': 'rename', 'options': {'way': 'number'}}], self.files(texts), trial=2)
        self.assertEqual((made, self.notes()['note_trial']['total']), (['01 skan1.pdf', '02 skan2.pdf'], 8))
        self.order([{'id': 'choose', 'options': {'about': 'faktury'}}, {'id': 'rename', 'options': {'way': 'number'}}], self.files(), [fits('yes', 'Faktura VAT nr 7/2026'), fits('yes', 'Umowa najmu lokalu')], trial=2)

    def test_pdfs_can_be_joined_by_name(self):
        items = self.files({'10.pdf': 'dziesiąty', '9.pdf': 'dziewiąty', 'a.pdf': 'ostatni'})
        for order, wanted in (('name', ['dziewiąty', 'dziesiąty', 'ostatni']), ('given', ['dziesiąty', 'dziewiąty', 'ostatni'])):
            made = run_steps(checked_steps([{'id': 'merge', 'options': {'order': order}}]), items, self.context())
            with pymupdf.open(made[0].path) as document:
                self.assertEqual([page.get_text().strip() for page in document], wanted)

    def test_types_and_needs_are_known_before_the_start(self):
        steps = checked_steps([{'id': 'choose', 'options': {'kind': 'pdf'}}, {'id': 'merge'}])
        self.assertEqual(expected_types(steps, ['pdf', 'txt'])[0], {'pdf'})
        with self.assertRaises(CodedError):
            expected_types(steps, ['txt'])
        self.assertEqual([missing_parts(checked_steps([{'id': 'choose', 'options': {'about': about}}])) for about in ('', 'faktury')], [[], ['model']])
        self.assertTrue(all(orders.TYPES.values()))

    def test_the_whole_order_through_the_page(self):
        items = self.files()
        ids = []
        for item in items:
            with open(item.path, 'rb') as handle:
                ids.append(self.upload(item.name, handle.read()))
        steps = [{'id': 'choose', 'options': {'about': 'faktury'}}, {'id': 'rename', 'options': {'way': 'number'}}]
        with FakeModel([fits('yes', 'Faktura VAT nr 7/2026'), fits('no'), fits('yes', 'Biuro Papier')]):
            state = self.finished(self.call('post', '/api/steps/run', steps=steps, file_ids=ids, ui_language='pl')['job_id'])
        self.assertEqual(state['result_names'], ['01 skan1.pdf', '02 skan3.pdf'])
        self.assertEqual([note['code'] for note in state['notes']], ['note_choose'])
        with FakeModel([fits('yes', 'Faktura VAT nr 7/2026'), fits('yes', 'Umowa najmu lokalu')]):
            state = self.finished(self.call('post', '/api/steps/run', steps=steps, file_ids=ids, trial=True)['job_id'])
        self.assertEqual(len(state['result_names']), 2)
        self.assert_no_work_left()


if __name__ == '__main__':
    unittest.main()
