import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy
import pymupdf

from app.services.pile import borders, facts, order, paper, reading
from app.services.steps.core import Context
from tests import pile_files as files


def pages_of(pdf, folder, name='pile.pdf'):
    path = Path(folder) / name
    path.write_bytes(pdf)
    return reading.read_pages(str(path), Context(folder))


def typed(*lines, size=(595, 842)):
    return reading.PageRead(0, size, lines=[reading.Line(text, (0.1, top, 0.1 + min(0.8, len(text) * 0.012), top + height)) for top, height, text in lines])


class PaperTests(unittest.TestCase):
    def test_empty_sheets_and_written_sheets_are_told_apart(self):
        sheets = files.pile()
        with pymupdf.open(stream=files.scan_pdf(sheets), filetype='pdf') as document:
            for page, sheet in zip(document, sheets):
                look = paper.look_at(page)
                with self.subTest(page=page.number + 1, blank=sheet.blank):
                    self.assertEqual(look.empty, sheet.blank in ('white', 'dirt', 'holes'))
                    self.assertEqual(look.doubtful, sheet.blank == 'behind')

    def test_a_lone_page_number_or_a_pale_note_is_not_an_empty_sheet(self):
        for sheet, strength in ((files.Sheet('', '', '- 13 -'), 1), (files.note()[0], 0.1), (files.letter()[0], 0.08)):
            ink = 255 - files.drawn(files.written(sheet)).astype(float)
            picture = cv2.imencode('.png', numpy.clip(250 - ink * strength, 0, 255).astype('uint8'))[1].tobytes()
            with self.subTest(strength=strength), pymupdf.open() as document:
                page = document.new_page(width=595, height=842)
                page.insert_image(page.rect, stream=picture)
                self.assertFalse(paper.look_at(page).empty)

    def test_paper_formats(self):
        for size, name in (((595, 842), 'A4'), ((842, 595), 'A4'), ((420, 595), 'A5'), ((612, 792), 'Letter'), ((226, 600), 'strip'), ((500, 640), '')):
            self.assertEqual(paper.format_of(*size), name)


class ReadingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def test_pages_with_text_are_read_and_turned_without_ocr(self):
        sheets = files.pile()
        with mock.patch.object(reading, 'scanned_lines', side_effect=AssertionError) as ocr:
            pages = pages_of(files.text_pdf(sheets), self.folder)
        self.assertFalse(ocr.called)
        self.assertEqual([page.blank for page in pages], [bool(sheet.blank) for sheet in sheets])
        self.assertEqual([page.turn for page in pages], [0 if sheet.blank else -sheet.turn % 360 for sheet in sheets])

    def test_a_scan_with_a_line_added_by_an_app_is_still_read_by_ocr(self):
        with pymupdf.open(stream=files.scan_pdf([files.letter()[0]]), filetype='pdf') as document:
            document[0].insert_text((200, 830), 'Scanned with Example Scanner')
            self.assertIsNone(reading.typed_lines(document[0]))

    def test_a_page_that_keeps_failing_is_kept_as_unread(self):
        with mock.patch.object(reading, 'read_page', side_effect=RuntimeError('broken')) as read:
            pages = pages_of(files.text_pdf([files.letter()[0]]), self.folder)
        self.assertEqual(read.call_count, reading.TRIES)
        self.assertTrue(pages[0].unread)
        self.assertFalse(pages[0].blank)

    def test_text_from_the_other_side_does_not_count(self):
        clear, poor = [('Dokument', None, 0.98)] * 3, [('uinsm aqui', None, 0.81)] * 3
        with pymupdf.open(stream=files.scan_pdf([files.Sheet('', blank='white')]), filetype='pdf') as document:
            with mock.patch.object(reading, 'look_at', return_value=paper.Look(0, 0, 90)):
                for here, there, blank in ((poor, clear, True), (clear, poor, False)):
                    with mock.patch.object(reading, 'scanned_lines', side_effect=[(here, 0, []), (there, 0, [])]), mock.patch.object(reading, 'upright', return_value=(0, 0, 1, 1)):
                        self.assertEqual(reading.read_page(document[0], None, self.folder)['blank'], blank)

    def test_boxes_follow_the_turn(self):
        self.assertEqual(reading.upright((0, 0, 100, 50), (200, 100), 0), (0, 0, 0.5, 0.5))
        self.assertEqual(reading.upright((0, 0, 100, 50), (200, 100), 180), (0.5, 0.5, 1, 1))
        self.assertEqual(reading.upright((0, 0, 100, 50), (200, 100), 90), (0.5, 0, 1, 0.5))
        self.assertEqual(reading.upright((0, 0, 100, 50), (200, 100), 270), (0, 0.5, 0.5, 1))


class FactsTests(unittest.TestCase):
    def number(self, text, top=0.93):
        return facts.page_number([reading.Line(text, (0.4, top, 0.6, top + 0.02))])[:2]

    def test_page_numbers(self):
        for text, found in (('Strona 1 z 3', (1, 3)), ('1/3', (1, 3)), ('Page 2 of 5', (2, 5)), ('Seite 2 von 2', (2, 2)), ('Página 3 de 4', (3, 4)), ('- 7 -', (7, 0)), ('Strona 4', (4, 0)), ('5/3', (0, 0)), ('12.05.2026', (0, 0)), ('Razem 14', (0, 0))):
            with self.subTest(text=text):
                self.assertEqual(self.number(text), found)
        self.assertEqual(self.number('1/3', 0.5), (0, 0))

    def test_dates_in_four_languages(self):
        for text in ('3 lutego 2026', '03.02.2026', '2026-02-03', 'February 3, 2026', '3. Februar 2026', '3 de febrero de 2026'):
            with self.subTest(text=text):
                self.assertEqual([day for day, _ in facts.dates_in(text)], ['2026-02-03'])
        self.assertEqual(list(facts.dates_in('31.02.2026')), [])

    def test_a_page_tells_its_title_date_number_and_ending(self):
        found = facts.facts_of(typed((0.05, 0.015, 'Drukarnia Zmyślona Sp. z o.o.'), (0.12, 0.015, 'Data wystawienia: 12.01.2026'), (0.2, 0.03, 'Faktura VAT nr FV/101/2026'), (0.5, 0.015, 'Papier 10 szt.'), (0.6, 0.015, 'Z poważaniem'), (0.95, 0.015, 'Strona 1 z 2')))
        self.assertEqual((found.title, found.day, found.number, found.total), ('Faktura VAT nr FV/101/2026', '2026-01-12', 1, 2))
        self.assertTrue(found.kind and found.letterhead and found.opening and found.closing)
        self.assertIn('fv/101/2026', found.numbers)


class BorderTests(unittest.TestCase):
    def between(self, old, new):
        pages = [reading.PageRead(index, (595, 842)) for index in (0, 1)]
        return borders.border(*pages, [facts.Facts(**old), facts.Facts(**new)])

    def test_sheet_two_goes_on_after_a_first_sheet_without_a_number(self):
        self.assertFalse(self.between({'last': 'Koniec.'}, {'number': 2, 'title': 'Rozdział', 'big': True}).cut)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def cut(self, sheets):
        pages = pages_of(files.text_pdf(sheets), self.folder)
        known = borders.know(pages)
        return pages, known, borders.borders_of(pages, known)

    def test_two_piles_are_cut_into_their_documents(self):
        for sheets in (files.pile(), files.other_pile()):
            pages, _, found = self.cut(sheets)
            self.assertEqual(borders.groups_of(pages, found), files.truth(sheets))

    def test_every_border_gives_its_reason(self):
        _, _, found = self.cut(files.pile())
        reasons = {item.after: item.reasons for item in found}
        self.assertEqual(reasons[2][0], {'code': 'page_first', 'number': 1, 'total': 5})
        self.assertEqual(reasons[4][0], {'code': 'page_next', 'number': 2, 'total': 5})
        self.assertTrue(all(item.reasons for item in found if item.cut))

    def test_an_unread_page_does_not_disappear(self):
        pages, _, _ = self.cut(files.letter())
        pages[1].unread, pages[1].lines = True, []
        self.assertEqual(sum(borders.groups_of(pages, borders.borders_of(pages, borders.know(pages))), []), [0, 1])

    def suggested(self, sheets):
        pages, known, _ = self.cut(sheets)
        return order.suggestions(pages, known)

    def test_a_pile_in_good_order_gets_no_suggestion(self):
        self.assertEqual(self.suggested(files.pile()), [])
        self.assertEqual(self.suggested(files.other_pile()), [])

    def test_backs_scanned_in_a_second_pass_are_suggested_between_the_fronts(self):
        good = files.lease() + files.statement() + [files.Sheet('', blank='white')]
        good = good if len(good) % 2 == 0 else good + [files.Sheet('', blank='white')]
        for kind, backs in (('backs', good[1::2]), ('backs_reversed', good[1::2][::-1])):
            mixed = good[::2] + backs
            with self.subTest(kind=kind):
                found, = self.suggested(mixed)
                self.assertEqual(found['kind'], kind)
                self.assertEqual([mixed[index].body for index in found['order']], [sheet.body for sheet in good])
                self.assertEqual([len(group) for group in found['groups']], [len(files.lease()), len(files.statement())])

    def test_a_whole_pile_scanned_backwards_is_noticed(self):
        found, = self.suggested((files.lease() + files.statement())[::-1])
        self.assertEqual((found['kind'], [len(group) for group in found['groups']]), ('reversed', [5, 8]))

    def test_mixed_pages_of_one_document_are_sorted_only_as_a_suggestion(self):
        one, two, three, *rest = files.lease()
        found, = self.suggested(files.note() + [one, three, two, *rest] + files.receipt())
        self.assertEqual((found['kind'], found['order'], found['groups']), ('sorted', [0, 1, 3, 2, 4, 5, 6], [[0], [1, 3, 2, 4, 5], [6]]))
