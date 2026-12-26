import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document
from docx.shared import Pt
from lxml import etree

from app.services.translation import docx_file
from app.services.translation.tagged import core
from app.services.translation.word_parts import q
from tests.fakes.translation_files import add, run, word_file
from tests.translation_case import broken, letters, longer, lost, moved, objects, upper


class DocxTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = str(self.folder / 'source.docx')

    def make(self, doc):
        doc.save(self.source)
        return self.source

    def translated(self, change, name='out.docx', **options):
        content = docx_file.extract(self.source, options)
        for segment in content.segments:
            head, middle, tail = core(segment.source)
            segment.target = head + change(middle) + tail
        target = str(self.folder / name)
        docx_file.apply(self.source, content.segments, target, {'target': 'en', **options})
        return target, content

    def root(self, path, name='word/document.xml'):
        with zipfile.ZipFile(path) as package:
            return etree.fromstring(package.read(name))


class WholeDocumentTest(DocxTest):
    def setUp(self):
        super().setUp()
        word_file(self.source)

    def test_the_same_text_gives_the_same_document(self):
        before = Path(self.source).read_bytes()
        target, content = self.translated(lambda text: text)
        self.assertGreater(len(content.segments), 18)
        self.assertEqual(letters(target), letters(self.source))
        self.assertEqual(objects(target), objects(self.source))
        self.assertEqual(Path(self.source).read_bytes(), before)

    def test_every_letter_keeps_its_look_and_link(self):
        target, _content = self.translated(upper)
        before, after = letters(self.source), letters(target)
        self.assertEqual({key: [(letter.upper(), look, link) for letter, look, link in row] for key, row in before.items()},
                         {key: [(letter.upper(), look, link) for letter, look, link in row] for key, row in after.items()})
        text = ''.join(row[0] for row in after['word/document.xml', 4])
        self.assertIn('NAJEMCA ZAPŁACI 1 250,50', ''.join(''.join(letter for letter, *_ in row) for row in after.values()))
        self.assertTrue(text)

    def test_no_object_is_ever_lost(self):
        wanted = objects(self.source)
        for change in (longer, moved, lost, broken, lambda text: '', lambda text: '</1><7/><7/> x <2>'):
            with self.subTest(change=change):
                self.assertEqual(objects(self.translated(change)[0]), wanted)

    def test_an_unchecked_text_is_marked(self):
        content = docx_file.extract(self.source)
        content.segments[2].target, content.segments[2].marked = 'General provisions', True
        target = str(self.folder / 'out.docx')
        docx_file.apply(self.source, content.segments, target, {'target': 'en'})
        found = [''.join(node.itertext()) for node in self.root(target).iter(q('r')) if node.find(f'{q("rPr")}/{q("highlight")}') is not None]
        self.assertEqual(found, ['General provisions', 'podstawowy'])

    def test_both_languages_in_one_document(self):
        for form in ('below', 'beside'):
            with self.subTest(form=form):
                target, _content = self.translated(upper, form=form)
                text = '\n'.join(''.join(node.text or '' for node in paragraph.iter(q('t'))) for paragraph in self.root(target).iter(q('p')))
                self.assertIn('Opłata nowa obowiązuje od lutego.\nOPŁATA NOWA OBOWIĄZUJE OD LUTEGO.', text)
                root = self.root(target)
                for name in ('footnoteReference', 'bookmarkStart', 'commentReference', 'docPr'):
                    marks = [node for node in root.iter() if etree.QName(node).localname == name]
                    before = [node for node in self.root(self.source).iter() if etree.QName(node).localname == name]
                    self.assertEqual(len(marks), len(before), name)
                Document(target)
                headings = [paragraph for paragraph in Document(target).element.body.iter(q('p')) if (paragraph.find(f'{q("pPr")}/{q("pStyle")}')) is not None
                            and paragraph.find(f'{q("pPr")}/{q("pStyle")}').get(q('val')) == 'Heading1']
                self.assertEqual(len(headings), 2)

    def test_comments_can_be_left_alone(self):
        content = docx_file.extract(self.source, {'comments': False})
        self.assertNotIn('comment', {segment.kind for segment in content.segments})


class ChangesTest(DocxTest):
    AUTHOR = 'w:author="A" w:date="2026-01-01T00:00:00Z"'

    def setUp(self):
        super().setUp()
        doc = Document()
        paragraph = doc.add_paragraph('Opłata ')
        add(paragraph, f'<w:del w:id="21" {self.AUTHOR}><w:r><w:delText xml:space="preserve">stara </w:delText></w:r></w:del>', f'<w:ins w:id="22" {self.AUTHOR}>{run("nowa ")}</w:ins>', run('obowiązuje.'))
        first = doc.add_paragraph('Pierwsza część ')
        first._p.get_or_add_pPr().append(etree.fromstring(f'<w:rPr xmlns:w="{docx_file.W}"><w:del w:id="23" {self.AUTHOR}/></w:rPr>'))
        doc.add_paragraph('druga część')
        self.make(doc)

    def test_changes_are_accepted_or_rejected(self):
        for changes, wanted in (('accept', ['Opłata nowa obowiązuje.', 'Pierwsza część druga część']), ('reject', ['Opłata stara obowiązuje.', 'Pierwsza część ', 'druga część'])):
            with self.subTest(changes=changes):
                target, content = self.translated(upper, changes=changes)
                self.assertEqual([segment.text for segment in content.segments], wanted)
                self.assertEqual([paragraph.text for paragraph in Document(target).paragraphs], [text.upper() for text in wanted])
                self.assertIn(('note_translate_changes', 3), content.notes)
                self.assertFalse(list(self.root(target).iter(q('ins'), q('del'), q('delText'))))


class LongDocumentTest(DocxTest):
    def test_three_hundred_pages_fit_in_memory(self):
        import psutil
        doc = Document()
        doc.styles['Normal'].font.size = Pt(11)
        for number in range(3000):
            paragraph = doc.add_paragraph(f'Punkt {number}. ' + 'Najemca zapłaci czynsz do końca miesiąca. ' * 8)
            paragraph.add_run('Ważne.').bold = True
        self.make(doc)
        process = psutil.Process()
        before = process.memory_info().rss
        self.translated(upper)
        self.assertLess(process.memory_info().rss - before, 500_000_000)


if __name__ == '__main__':
    unittest.main()
