import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from app.services.sending.pdf_clean import clean_pdf
from app.services.sending.pdf_look import look_pdf
from app.utils.exceptions import CodedError
from tests import check_files as files


def raw(path):
    with pymupdf.open(path) as doc:
        return b'\n'.join([Path(path).read_bytes(), *(doc.xref_object(x).encode() + (doc.xref_stream(x) or b'' if doc.xref_is_stream(x) else b'') for x in range(1, doc.xref_length()))])


def words(path):
    with pymupdf.open(path) as doc:
        return [' '.join(''.join(chr(char[0]) for span in page.get_texttrace() for char in span['chars']).split()) for page in doc]


class SendingPdfTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, data, name='plik.pdf'):
        path = self.folder / name
        path.write_bytes(data)
        return str(path)

    def look(self, path, password=None):
        found = look_pdf(path, password)[0]
        return {entry['kind']: entry for entry in found.listed()}, found

    def clean(self, path, *kinds, password=None, **ways):
        before = Path(path).read_bytes()
        target = str(self.folder / 'czysty.pdf')
        result = clean_pdf(path, target, {**dict.fromkeys(kinds, 'remove'), **ways}, password)
        self.assertEqual(Path(path).read_bytes(), before)
        return target, result

    def assertClean(self, result):
        self.assertEqual((result['left'], result['still'], result['changed_pages']), ({}, [], []))

    def quotes(self, entry):
        return [item['quote'] for item in entry['items']]

    def test_an_ordinary_document_lists_only_its_details(self):
        kinds, found = self.look(self.file(files.pdf_like_word()))
        self.assertEqual(list(kinds), ['metadata'])
        self.assertEqual({item['label'] for item in kinds['metadata']['items']}, {'author', 'program', 'created', 'modified'})
        self.assertEqual((found.warnings, found.unchecked), ([], []))

    def test_details_leave_without_a_change_of_the_look(self):
        target, result = self.clean(self.file(files.pdf_like_word()), 'metadata')
        self.assertClean(result)
        self.assertEqual(self.look(target)[0], {})
        with pymupdf.open(target) as doc:
            self.assertEqual(len(doc[0].get_links()), 1)

    def test_text_under_a_box_a_picture_a_note_and_a_thick_line_is_found(self):
        kinds, _found = self.look(self.file(files.pdf_covered()))
        self.assertEqual(set(kinds), {'covered', 'behind_picture', 'comments'})
        self.assertEqual({item['quote'].strip(',') for item in kinds['covered']['items']}, {'Kowalski', 'Zmyslona', 'tajna9000'})
        self.assertEqual(self.quotes(kinds['behind_picture']), ['3456'])
        self.assertEqual([entry['kind'] for entry in kinds.values() if entry['chosen']], ['covered'])
        self.assertEqual(kinds['comments']['count'], 1)
        self.assertIn('Wymyslin', self.quotes(kinds['comments'])[0])

    def test_covered_text_is_really_gone_and_its_neighbours_stay(self):
        path = self.file(files.pdf_covered())
        target, result = self.clean(path, 'covered', 'behind_picture')
        self.assertClean(result)
        text = words(target)[0]
        for gone in ('Kowalski', '3456', 'Zmyslona', 'tajna9000'):
            self.assertNotIn(gone, text)
            self.assertNotIn(gone.encode(), raw(target))
        self.assertNotIn(b'Recenzentka', raw(target))
        for kept in ('Wiersz nad spodem gjpq gjpq gjpq gjpq gjpq gjpq gjpq', 'Pracownik: Jan', 'stanowisko: kierowca.', 'Wiersz pod spodem ABCDEFGH IJKLMNOP RSTUWXYZ', '7890, bank: Zielony', '7, Wymyslin'):
            self.assertIn(kept, text)

    def test_text_behind_a_picture_stays_when_only_the_boxes_are_chosen(self):
        target, result = self.clean(self.file(files.pdf_covered()), 'covered')
        self.assertClean(result)
        self.assertIn('3456', words(target)[0])
        self.assertNotIn('Kowalski', words(target)[0])
        self.assertEqual(self.quotes(self.look(target)[0]['behind_picture']), ['3456'])

    def test_a_scan_stays_searchable_when_a_box_on_it_is_removed(self):
        for below in (False, True):
            with self.subTest(below=below):
                path = self.file(files.pdf_scan(boxed=True, below=below))
                kinds, _found = self.look(path)
                self.assertEqual([(kind, entry['chosen']) for kind, entry in kinds.items()], [('covered', True)])
                target, result = self.clean(path, 'covered')
                self.assertClean(result)
                before, after = words(path)[0], words(target)[0]
                self.assertGreater(len(after), 0.95 * len(before))
                self.assertLess(len(after), len(before))

    def test_a_name_leaves_the_text_layer_when_the_box_is_a_little_beside_it(self):
        for below in (False, True):
            for top, bottom in ((194, 210), (200, 214), (190, 205)):
                with self.subTest(below=below, top=top):
                    with pymupdf.open(stream=files.pdf_scan(below=below)) as doc:
                        doc[0].draw_rect((154, top, 207, bottom), fill=(0, 0, 0), color=None)
                        path = self.file(doc.tobytes())
                    self.assertEqual(self.quotes(self.look(path)[0]['covered']), ['Kowalski,'])
                    target, result = self.clean(path, 'covered')
                    self.assertClean(result)
                    self.assertEqual(words(target)[0].count('Kowalski'), 39)

    def tagged(self, doc, **texts):
        xref, root = doc.get_new_xref(), doc.get_new_xref()
        doc.update_object(xref, f'<</Type/StructElem/S/Figure/P {root} 0 R>>')
        for key, text in texts.items():
            doc.xref_set_key(xref, key, pymupdf.get_pdf_str(text))
        doc.update_object(root, f'<</Type/StructTreeRoot/K {xref} 0 R>>')
        doc.xref_set_key(doc.pdf_catalog(), 'StructTreeRoot', f'{root} 0 R')
        return xref

    def tag(self, path, key='Alt'):
        with pymupdf.open(path) as doc:
            return next((doc.xref_get_key(xref, key)[1] for xref in range(1, doc.xref_length()) if doc.xref_get_key(xref, 'S')[1] == '/Figure'), None)

    def test_a_link_to_a_file_on_the_computer_loses_its_path(self):
        area = pymupdf.Rect(60, 90, 200, 105)
        with pymupdf.open() as doc:
            page = doc.new_page()
            files.put(page, 72, 100, 'Zobacz zalacznik i strone')
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': area, 'uri': 'file:///C:/Users/jkowal/Moje%20pisma/x.pdf'})
            page.insert_link({'kind': pymupdf.LINK_LAUNCH, 'from': area, 'file': 'D:/jkowal/program.exe'})
            page.insert_link({'kind': pymupdf.LINK_GOTOR, 'from': area, 'file': 'C:/Users/jkowal/z.pdf', 'page': 0, 'to': pymupdf.Point(0, 0)})
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': area, 'uri': 'https://example.com/a'})
            page.insert_link({'kind': pymupdf.LINK_GOTOR, 'from': area, 'file': 'obok.pdf', 'page': 0, 'to': pymupdf.Point(0, 0)})
            action = doc.get_new_xref()
            doc.update_object(action, '<</S/GoToR/F(/C/Users/jkowal/w.pdf)/D[0/Fit]>>')
            page.insert_link({'kind': pymupdf.LINK_URI, 'from': area, 'uri': 'https://example.com/b'})
            doc.xref_set_key(page.annot_xrefs()[-1][0], 'A', f'{action} 0 R')
            path = self.file(doc.tobytes())
        entry = self.look(path)[0]['paths']
        self.assertTrue(entry['chosen'])
        self.assertEqual(set(self.quotes(entry)), {'file:///C:/Users/jkowal/Moje pisma/x.pdf', 'D:/jkowal/program.exe', 'C:/Users/jkowal/z.pdf', '/C/Users/jkowal/w.pdf'})
        self.assertEqual((entry['items'][0]['page'], len(entry['items'][0]['box'])), (0, 4))
        self.assertAlmostEqual(entry['items'][0]['box'][1], 90 / 842, 2)
        target, result = self.clean(path, 'paths')
        self.assertClean(result)
        self.assertNotIn(b'jkowal', raw(target))
        self.assertIn(b'https://example.com/a', raw(target))
        self.assertIn(b'obok.pdf', raw(target))
        self.assertEqual(words(target), ['Zobacz zalacznik i strone'])

    def test_text_too_small_to_read_is_found_and_small_print_is_not(self):
        with pymupdf.open() as doc, pymupdf.open() as other:
            page = doc.new_page()
            files.put(page, 72, 100, 'Drobny druk umowy ill i 1', 4)
            files.put(page, 72, 120, 'malenkie', 0.5)
            files.put(page, 72, 140, 'zmniejszone', 12, morph=(pymupdf.Point(72, 140), pymupdf.Matrix(0.05, 0.05)))
            files.put(other.new_page(width=500, height=500), 20, 100, 'pomniejszonywzor', 20)
            page.show_pdf_page(pymupdf.Rect(300, 300, 320, 320), other)
            path = self.file(doc.tobytes())
        kinds, _found = self.look(path)
        self.assertEqual(set(self.quotes(kinds['invisible'])), {'malenkie', 'zmniejszone', 'pomniejszonywzor'})
        target, result = self.clean(path, 'invisible')
        self.assertClean(result)
        self.assertEqual(words(target), ['Drobny druk umowy ill i 1'])

    def test_a_description_of_a_picture_loses_only_paths_and_removed_words(self):
        for before, after, kind in (
            ('C:/Users/jkowal/mapa.png', 'mapa.png', 'paths'), ('Wykres sprzedazy w 2025 roku', 'Wykres sprzedazy w 2025 roku', 'covered'), ('Podpis: Jan Kowalski, kierowca', 'Podpis: Jan ███, kierowca', 'covered'),
        ):
            with self.subTest(before=before), pymupdf.open(stream=files.pdf_covered()) as doc:
                self.tagged(doc, Alt=before, ActualText=before)
                path = self.file(doc.tobytes())
                self.assertEqual('paths' in self.look(path)[0], kind == 'paths')
                target, result = self.clean(path, kind)
                self.assertClean(result)
                self.assertEqual((self.tag(target), self.tag(target, 'ActualText')), (after, after))

    def test_a_removed_word_leaves_bookmarks_and_the_title_too(self):
        with pymupdf.open(stream=files.pdf_covered()) as doc:
            doc.set_toc([[1, 'Umowa: Jan KOWALSKI', 1], [2, 'Stanowisko: kierowca', 1], [1, 'Załącznik – Zmyslona 7', 1]])
            doc.set_metadata({'title': 'Teczka Kowalski ąę', 'author': 'Biuro'})
            path = self.file(doc.tobytes())
        target, result = self.clean(path, 'covered')
        self.assertClean(result)
        with pymupdf.open(target) as doc:
            self.assertEqual([title for _level, title, _page in doc.get_toc()], ['Umowa: Jan ███', 'Stanowisko: kierowca', 'Załącznik – ███ 7'])
            self.assertEqual((doc.metadata['title'], doc.metadata['author']), ('Teczka ███ ąę', 'Biuro'))

    def test_a_word_left_in_a_bookmark_is_told(self):
        with pymupdf.open(stream=files.pdf_covered()) as doc:
            doc.set_toc([[1, 'Umowa ąę Kowalski', 1]])
            path = self.file(doc.tobytes())
        with mock.patch('app.services.sending.pdf_clean.clear_traces'):
            self.assertEqual(self.clean(path, 'covered')[1]['still'], ['Kowalski'])

    def test_the_box_of_a_note_stays_when_its_text_and_the_comments_go(self):
        target, result = self.clean(self.file(files.pdf_covered()), 'covered', 'comments')
        self.assertClean(result)
        with pymupdf.open(target) as doc:
            self.assertEqual([annot.type[1] for annot in doc[0].annots()], ['Square'])

    def test_removing_comments_does_not_uncover_the_text_under_a_note(self):
        path = self.file(files.pdf_covered())
        target, result = self.clean(path, 'comments')
        self.assertClean(result)
        self.assertIn('Zmyslona', self.quotes(self.look(target)[0]['covered']))

    def test_invisible_text_is_found_and_removed_on_a_turned_page(self):
        path = self.file(files.pdf_invisible())
        kinds, _found = self.look(path)
        self.assertEqual(set(kinds), {'invisible', 'off_page'})
        self.assertEqual(self.quotes(kinds['invisible']), ['bialeslowo na bialym', 'trybtrzeci niewidoczny', 'szarenaszarym'])
        self.assertEqual(self.quotes(kinds['off_page']), ['pozastrona notatka'])
        target, result = self.clean(path, 'invisible', 'off_page')
        self.assertClean(result)
        self.assertEqual(words(target), ['Widoczny tekst umowy Koniec umowy'])
        with pymupdf.open(target) as doc:
            self.assertEqual(doc[0].rotation, 90)

    def test_the_text_layer_of_a_scan_is_not_an_alarm(self):
        for below in (False, True):
            with self.subTest(below=below):
                kinds, found = self.look(self.file(files.pdf_scan(below=below)))
                self.assertEqual(kinds, {})
                self.assertEqual([note['code'] for note in found.unchecked], ['unseen_scan'])

    def test_a_box_on_a_scan_hides_nothing_until_the_pixels_are_gone(self):
        path = self.file(files.pdf_scan(boxed=True))
        kinds, _found = self.look(path)
        self.assertEqual(list(kinds), ['covered'])
        target, result = self.clean(path, 'covered')
        self.assertClean(result)
        with pymupdf.open(path) as before, pymupdf.open(target) as after:
            old, new = (pymupdf.Pixmap(doc, doc[0].get_images()[0][0]) for doc in (before, after))
            x, y = int(225 / 595 * new.width), int(207 / 842 * new.height)
            block = {new.pixel(x + dx, y + dy) for dx in range(-100, 100, 3) for dy in range(-6, 6, 2)}
            self.assertEqual(len(block), 1)
            self.assertGreater(len({old.pixel(x + dx, y + dy) for dx in range(-100, 100, 3) for dy in range(-6, 6, 2)}), 20)
            self.assertIn('Jan Kowalski', after[0].get_text())

    def test_a_box_on_a_scan_without_text_is_found_too(self):
        with pymupdf.open(stream=files.pdf_scan()) as doc:
            page = doc[0]
            page.add_redact_annot(page.rect)
            page.apply_redactions(images=0, graphics=0)
            page.draw_rect((150, 200, 300, 214), fill=(0, 0, 0), color=None)
            path = self.file(doc.tobytes())
        self.assertEqual(self.look(path)[0]['covered']['items'][0]['label'], 'under_image')
        self.assertClean(self.clean(path, 'covered')[1])

    def test_a_hidden_layer_is_emptied_and_the_visible_one_stays(self):
        path = self.file(files.pdf_layers())
        kinds, _found = self.look(path)
        self.assertEqual(list(kinds), ['layers'])
        self.assertIn('marzawewnetrzna 45 procent', self.quotes(kinds['layers']))
        target, result = self.clean(path, 'layers')
        self.assertClean(result)
        with pymupdf.open(target) as doc:
            for xref in doc.get_ocgs():
                doc.set_layer(-1, on=[xref])
            everything = pymupdf.open(stream=doc.tobytes())
        self.assertEqual(everything[0].get_text().split('\n')[:3], ['Cena dla klienta: 900', 'Opis na widocznej warstwie', 'Koniec'])
        self.assertNotIn(b'wewnetrzna', raw(target))

    def test_comments_files_scripts_fields_and_positions(self):
        path = self.file(files.pdf_busy())
        kinds, _found = self.look(path)
        self.assertEqual(set(kinds), {'metadata', 'gps', 'paths', 'comments', 'attachments', 'actions', 'fields'})
        self.assertEqual((kinds['comments']['count'], kinds['attachments']['count'], kinds['fields']['count'], kinds['actions']['count']), (2, 2, 2, 2))
        self.assertIn('52.22972, 21.01167', self.quotes(kinds['gps']))
        target, result = self.clean(path, 'metadata', 'gps', 'comments', 'attachments', 'actions', fields='flat')
        self.assertClean(result)
        self.assertEqual(self.look(target)[0], {})
        data = raw(target)
        for gone in (b'uwagarecenzenta', b'Recenzentka', b'tajnykosztorys', b'zawartosczalacznika', b'app.alert', b'notepad', b'Zxmp', b'Kowalski'):
            self.assertNotIn(gone, data)
        with pymupdf.open(target) as doc:
            self.assertIn('Zenobia', doc[0].get_text())
            self.assertEqual(len(doc[0].get_images()), 1)

    def test_fields_can_be_emptied(self):
        target, result = self.clean(self.file(files.pdf_busy()), fields='clear')
        self.assertClean(result)
        self.assertNotIn(b'Zenobia', raw(target))
        with pymupdf.open(target) as doc:
            self.assertEqual([widget.field_value for widget in doc[0].widgets()], ['', ''])

    def test_an_earlier_version_is_shown_and_never_copied(self):
        path = str(self.folder / 'wersje.pdf')
        files.pdf_versions(path)
        kinds, _found = self.look(path)
        self.assertEqual(kinds['versions']['count'], 1)
        self.assertEqual(self.quotes(kinds['versions']), ['poprzedniawersja rabat 40 procent'])
        target, result = self.clean(path, 'versions')
        self.assertClean(result)
        self.assertEqual(self.look(target)[0], {})

    def test_a_locked_file_asks_and_stays_locked(self):
        with pymupdf.open(stream=files.pdf_like_word()) as doc:
            path = self.file(doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='tajne', owner_pw='tajne'))
        for password, code in ((None, 'err_pdf_password'), ('zle', 'err_pdf_wrong_password')):
            with self.assertRaises(CodedError) as caught:
                self.look(path, password)
            self.assertEqual(caught.exception.code, code)
        self.assertEqual(list(self.look(path, 'tajne')[0]), ['metadata'])
        target, result = self.clean(path, 'metadata', password='tajne')
        self.assertClean(result)
        with pymupdf.open(target) as doc:
            self.assertTrue(doc.needs_pass)

    def test_a_word_still_seen_elsewhere_is_named(self):
        with pymupdf.open(stream=files.pdf_covered()) as doc:
            files.put(doc.new_page(), 72, 100, 'Podpisano: Kowalski,')
            path = self.file(doc.tobytes())
        self.assertIn('Kowalski', self.clean(path, 'covered')[1]['visible'])


if __name__ == '__main__':
    unittest.main()
