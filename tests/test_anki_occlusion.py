import contextlib
import io
import json
import sqlite3
import unittest
import zipfile
from unittest import mock

import pymupdf

from app.services import anki_export, anki_occlusion, anki_visual
from app.services.anki_cards import CardGenerator
from app.services.anki_source import extract
from tests import other_browser
from tests.test_anki import FACTS, AppCase, basic

LABELS = ('Aorta', 'Left atrium', 'Right atrium', 'Septum')
BOXES = [{'box': [0.1, 0.2, 0.3, 0.25], 'text': 'Aorta'}, {'box': [0.5, 0.5, 0.75, 0.56], 'text': 'Septum'}]


class NoReading:
    def read_boxes(self, _path):
        raise AssertionError('Printed labels do not need OCR')


def scheme(rows=LABELS):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((60, 60), FACTS[0])
        page.draw_oval(pymupdf.Rect(200, 250, 400, 500), color=(1, 0, 0), fill=(1, 0.8, 0.8))
        for number in range(5):
            page.draw_oval(pymupdf.Rect(220, 270 + number * 40, 290, 300 + number * 40), color=(0, 0, 1), fill=(0.8, 0.8, 1))
        for number, text in enumerate(rows):
            page.draw_line((300, 290 + number * 50), (430, 290 + number * 50))
            page.insert_text((432, 294 + number * 50), text)
        page.insert_text((280, 495), '12')
        return doc.tobytes()


class LabelTest(AppCase):
    def picture(self):
        path = self.folder / 'scheme.pdf'
        path.write_bytes(scheme())
        return str(path), anki_visual.graphics(str(path), 0)[0]

    def test_whole_labels_are_inside_the_found_picture(self):
        path, crop = self.picture()
        with pymupdf.open(path) as doc:
            page = doc[0]
            area = pymupdf.Rect(crop[0] * page.rect.width, crop[1] * page.rect.height, crop[2] * page.rect.width, crop[3] * page.rect.height)
            for text in LABELS:
                self.assertTrue(area.contains(page.search_for(text)[0]), text)

    def test_words_of_one_label_make_one_box(self):
        path, crop = self.picture()
        labels = anki_occlusion.find_labels(path, 0, crop, NoReading())
        self.assertEqual([label['text'] for label in labels if label['keep']], list(LABELS))
        self.assertEqual([label['text'] for label in labels if not label['keep']], ['12'])
        self.assertTrue(all(0 <= value <= 1 for label in labels for value in label['box']))

    def test_lines_under_each_other_are_one_label(self):
        lines = [[10, 10, 60, 20, 'Left'], [10, 22, 70, 32, 'atrium'], [10, 80, 60, 90, 'Septum']]
        self.assertEqual([label['text'] for label in anki_occlusion.joined_lines(lines)], ['Left atrium', 'Septum'])

    def test_scanned_pictures_are_read_with_ocr(self):
        path, crop = self.picture()
        service = mock.Mock()
        service.read_boxes.return_value = [('Aorta -', 0.9, [100, 100, 300, 140]), ('2', 0.9, [500, 600, 520, 640])]
        with mock.patch.object(anki_occlusion, 'printed_words', return_value=([], 1, 1)):
            labels = anki_occlusion.find_labels(path, 0, crop, service)
        self.assertEqual([(label['text'], label['keep']) for label in labels], [('Aorta', True), ('2', False)])

    def test_wrong_boxes_are_refused(self):
        self.assertEqual(anki_occlusion.checked_boxes(BOXES)[1]['text'], 'Septum')
        for wrong in (None, [], [{}], [{'box': [0, 0, 1]}], [{'box': [0.5, 0.5, 0.4, 0.9]}], [{'box': [0, 0, 2, 1]}], [{'box': [True, 0, 1, 1]}], BOXES * 31):
            self.assertIsNone(anki_occlusion.checked_boxes(wrong), wrong)

    def test_tables_and_charts_are_detected_by_layout(self):
        table = [
            {'box': [x, y, x + 0.14, y + 0.08], 'text': f'Cell {r}{c}', 'keep': True}
            for r, y in enumerate((0.1, 0.3, 0.5, 0.7))
            for c, x in enumerate((0.05, 0.35, 0.68))
        ]
        two_col_table = [
            {'box': [x, y, x + 0.2, y + 0.08], 'text': f'Cell {r}{c}', 'keep': True}
            for r, y in enumerate((0.1, 0.3, 0.5))
            for c, x in enumerate((0.05, 0.42))
        ]
        two_side_diagram = [
            {'box': [x, y, x + 0.15, y + 0.05], 'text': f'Part {r}{c}', 'keep': True}
            for r, y in enumerate((0.2, 0.5, 0.8))
            for c, x in enumerate((0.04, 0.80))
        ]
        y_ticks = [{'box': [0.05, 0.15 + n * 0.15, 0.11, 0.19 + n * 0.15], 'text': f'{n * 20}%', 'keep': False} for n in range(5)]
        x_ticks = [{'box': [0.15 + n * 0.16, 0.85, 0.21 + n * 0.16, 0.89], 'text': f'{n * 10}°C', 'keep': False} for n in range(5)]
        path, crop = self.picture()
        heart = anki_occlusion.find_labels(path, 0, crop, NoReading())
        self.assertTrue(anki_occlusion.is_table(table))
        self.assertTrue(anki_occlusion.is_table(two_col_table))
        self.assertFalse(anki_occlusion.is_table(two_side_diagram))
        self.assertFalse(anki_occlusion.is_table(heart))
        self.assertTrue(anki_occlusion.is_chart(y_ticks))
        self.assertTrue(anki_occlusion.is_chart(x_ticks))
        self.assertFalse(anki_occlusion.is_chart(heart))


class CoverCardTest(AppCase):
    def made(self, choice, **options):
        file_id = self.source('scheme.pdf', scheme())['file_id']
        path = self.folder / 'own.pdf'
        path.write_bytes(scheme())
        source = {**extract(str(path), 'pdf'), 'name': 'scheme.pdf', 'id': file_id, 'path': str(path)}
        generator, names = CardGenerator(), []

        def request(output, *_args):
            names.append(output['json_schema']['name'])
            if names[-1] == 'labels':
                return json.dumps(choice)
            if names[-1] == 'graphic_cards':
                return json.dumps({'cards': [{'weight': 3, 'front': 'What pumps blood into the aorta?', 'back': 'The left ventricle'}]})
            return json.dumps({'cards': [basic()]})

        with mock.patch.object(generator, 'request', request), mock.patch.object(generator, 'parallel', lambda: 1), \
                mock.patch('app.services.llm.LLMService.sees_images', return_value=True):
            return generator.generate([source], 'basic', 'auto', None, mode='fast', **options)['cards'], names

    def test_a_labelled_picture_becomes_one_card_with_boxes(self):
        cards, names = self.made({'kind': 'diagram', 'title': 'Parts of the heart', 'labels': [1, 2, 3]}, occlusions=True)
        card = cards[-1]
        self.assertEqual((card['type'], card['front'], card['hide_all'], len(card['boxes'])), ('occlusion', 'Parts of the heart', True, 3))
        self.assertNotIn('graphic_cards', names)

    def test_a_picture_without_enough_labels_or_wrong_kind_is_left_out(self):
        for choice in (
            {'kind': 'diagram', 'title': 'Heart', 'labels': []},
            {'kind': 'diagram', 'title': 'Heart', 'labels': [1, 2]},
            {'kind': 'chart', 'title': 'Chart', 'labels': [1, 2, 3]},
            {'kind': 'table', 'title': 'Table', 'labels': [1, 2, 3]},
        ):
            cards, _names = self.made(choice, occlusions=True)
            self.assertNotIn('occlusion', [card['type'] for card in cards])

    def test_covered_diagram_skips_visual_cards_while_chart_gets_them(self):
        cards, names = self.made({'kind': 'diagram', 'title': 'Parts of the heart', 'labels': [1, 2, 3]}, visuals=True, occlusions=True)
        self.assertIn('occlusion', [card['type'] for card in cards])
        self.assertNotIn('graphic_cards', names)
        cards, names = self.made({'kind': 'chart', 'title': 'Chart', 'labels': [1, 2, 3]}, visuals=True, occlusions=True)
        self.assertNotIn('occlusion', [card['type'] for card in cards])
        self.assertIn('graphic_cards', names)
        self.assertEqual(cards[-1]['image']['side'], 'back')

    def test_labels_are_found_on_request(self):
        file_id = self.source('scheme.pdf', scheme())['file_id']
        url = f'/api/anki/sources/{file_id}/labels'
        with mock.patch('app.services.llm.LLMService.model_status', return_value='offline'):
            job = self.run_job(url, {'page': 1, 'crop': [0.2, 0.25, 0.95, 0.65]})
        self.assertEqual(job['status'], 'completed', job)
        self.assertLessEqual(set(LABELS), {label['text'] for label in job['result']['labels']})
        self.assertError(self.client.post(url, json={'page': 1}), 'err_anki_options')
        self.assertEqual(other_browser(self.app).post(url, json={'page': 1, 'crop': [0, 0, 1, 1]}).status_code, 404)

    def card(self, file_id, **extra):
        return {'type': 'occlusion', 'front': 'Heart', 'back': '', 'boxes': BOXES, 'hide_all': True, 'source': {'file': 'scheme.pdf', 'page': 1},
                'image': {'file_id': file_id, 'page': 1, 'crop': [0.2, 0.25, 0.95, 0.65], 'side': 'front'}, **extra}

    def test_export_is_a_native_image_occlusion_note(self):
        file_id = self.source('scheme.pdf', scheme())['file_id']
        cards = [self.card(file_id), self.card(file_id, hide_all=False, front='', back='Extra')]
        data = self.client.post('/api/anki/export', json={'cards': cards, 'deck_name': 'x', 'ui_language': 'en'}).get_json()['data']
        with self.client.get(data['download_url']) as response, zipfile.ZipFile(io.BytesIO(response.get_data())) as package:
            database = self.folder / 'cover.anki2'
            database.write_bytes(package.read('collection.anki2'))
        with contextlib.closing(sqlite3.connect(database)) as db:
            notes = [fields.split('\x1f') for (fields,) in db.execute('SELECT flds FROM notes ORDER BY id')]
            count = db.execute('SELECT count(*) FROM cards').fetchone()[0]
            model = json.loads(db.execute('SELECT models FROM col').fetchone()[0])[str(anki_export.OCCLUSION_MODEL_ID)]
        self.assertEqual((model['originalStockKind'], count), (6, 4))
        self.assertIn('{{c1::image-occlusion:rect:left=.1:top=.2:width=.2:height=.05:oi=1}}', notes[0][0])
        self.assertNotIn(':oi=1', notes[1][0])
        self.assertTrue(notes[0][1].startswith('<img src="'))
        self.assertEqual((notes[0][2], notes[1][3]), ('Heart', 'Extra'))

    def test_cards_without_places_picture_or_package_are_refused(self):
        file_id = self.source('scheme.pdf', scheme())['file_id']
        for card in (self.card(file_id, boxes=[]), self.card(file_id, image=None)):
            self.assertError(self.client.post('/api/anki/export', json={'cards': [card], 'deck_name': 'x'}), 'err_anki_card_invalid')
        self.assertError(self.client.post('/api/anki/export', json={'cards': [self.card(file_id)], 'deck_name': 'x', 'format': 'csv'}), 'err_anki_occlusion_csv')


if __name__ == '__main__':
    unittest.main()
