import hashlib
from pathlib import Path

import numpy
import pymupdf

from app.services.forms.scans import drawn
from tests.form_files import SECRETS, ink_in, photo, tax_form, text_in
from tests.test_forms import FormCase

EXPECTED = {'Nazwisko': 'Łącka-Próbna', 'Pierwsze imię': 'Żaneta', 'Ulica': 'Zmyślona', 'Numer domu': '7a', 'Numer lokalu': '12', 'Miejscowość': 'Wymyślin'}


class ScanTest(FormCase):
    def scanned(self, name, turn):
        path = photo(tax_form(self.folder / 'form.pdf', False), self.folder / name, turn)
        self.save_details()
        before = hashlib.sha256(Path(path).read_bytes()).digest()
        review_id = self.filled(path, name=name)
        self.assertEqual(hashlib.sha256(Path(path).read_bytes()).digest(), before)
        return review_id

    def check(self, review_id):
        items = self.items(review_id)
        self.assertGreaterEqual(len(items), 18)
        own = {item['label'].partition('. ')[2]: item for item in items if 'podatnika' in item['group']}
        self.assertEqual({label: own[label]['value'] for label in EXPECTED}, EXPECTED)
        guarded = {item['reason'] for item in items if item['unsure']}
        self.assertLessEqual({'account', 'signature', 'consent'}, guarded)
        self.call('post', f'/api/reviews/{review_id}/accept')
        path, name = self.made(review_id)
        self.assertRegex(name, r'^skan_wypelniony(_\d+)?\.pdf$')
        text = text_in(path)
        for value in ('Żaneta', 'Łącka-Próbna', 'Zmyślona'):
            self.assertIn(value, text)
        self.assertNotIn(SECRETS[4], text)
        for label in EXPECTED:
            self.assertGreater(ink_in(path, own[label]['target']['box']), 20, label)
        return path

    def test_a_photo_of_a_form_is_filled(self):
        self.check(self.scanned('skan.jpg', 0.8))

    def test_a_scanned_page_that_lies_straight_is_kept(self):
        path = self.check(self.scanned('skan.pdf', 0))
        with pymupdf.open(self.folder / 'skan.pdf') as before, pymupdf.open(path) as after:
            self.assertEqual(before.extract_image(before[0].get_images()[0][0])['image'], after.extract_image(after[0].get_images()[0][0])['image'])

    def test_ruled_and_dotted_lines_are_found(self):
        gray = numpy.full((600, 1200), 255, numpy.uint8)
        gray[200:203, 100:700] = 0
        for x in range(100, 900, 8):
            gray[400:403, x:x + 3] = 0
        across, _down = drawn(gray, 200 / 72)
        self.assertEqual([round(y * 200 / 72, -1) for _x0, y, _x1 in across], [200, 400])
