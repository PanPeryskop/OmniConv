import tempfile
import unittest
import zipfile
from pathlib import Path

from lxml import etree
from pptx import Presentation

from app.services.translation import pptx_file
from app.services.translation.drawing import a, style_of
from app.services.translation.package import TYPES
from tests.fakes.translation_files import slides_file
from tests.translation_case import broken, longer, lost, moved, upper

COMMENTS = '<p:cmLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cm authorId="0" idx="1"><p:pos x="1" y="1"/><p:text>Sprawdź kwotę</p:text></p:cm></p:cmLst>'
DIAGRAM = (
    '<dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><dgm:ptLst><dgm:pt modelId="1">'
    '<dgm:t><a:bodyPr/><a:p><a:r><a:t>Krok pierwszy</a:t></a:r></a:p></dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>'
)


def letters(path):
    found = {}
    with zipfile.ZipFile(path) as package:
        for name in package.namelist():
            if name.endswith('.xml') and name.startswith('ppt/'):
                for number, paragraph in enumerate(etree.fromstring(package.read(name)).iter(a('p'))):
                    found[name, number] = [(letter, style_of(run.find(a('rPr')))) for run in paragraph.findall(a('r')) for letter in run.find(a('t')).text or '']
    return found


def with_parts(path, target):
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(target, 'w') as made:
        for name in source.namelist():
            data = source.read(name)
            if name == 'ppt/slides/_rels/slide1.xml.rels':
                base = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                data = data.replace(b'</Relationships>', f'<Relationship Id="rId90" Type="{base}comments" Target="../comments/comment1.xml"/><Relationship Id="rId91" Type="{base}diagramData" Target="../diagrams/data1.xml"/></Relationships>'.encode())
            if name == TYPES:
                data = data.replace(b'</Types>', b'<Override PartName="/ppt/comments/comment1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.comments+xml"/>'
                                    b'<Override PartName="/ppt/diagrams/data1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml"/></Types>')
            made.writestr(name, data)
        made.writestr('ppt/comments/comment1.xml', COMMENTS)
        made.writestr('ppt/diagrams/data1.xml', DIAGRAM)
    return target


class SlidesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.folder = Path(cls.temporary.name)
        cls.source = slides_file(str(cls.folder / 'a.pptx'))

    def make(self, change, source=None, marked=False, **options):
        target = str(self.folder / 'b.pptx')
        content = pptx_file.extract(source or self.source, options)
        for segment in content.segments:
            segment.target, segment.marked = change(segment.source), marked
        return target, content, pptx_file.apply(source or self.source, content.segments, target, {'target': 'de', **options})

    def test_the_same_text_changes_nothing(self):
        before = Path(self.source).read_bytes()
        target, _content, notes = self.make(lambda text: text)
        self.assertEqual((letters(target), notes, Path(self.source).read_bytes()), (letters(self.source), [], before))

    def test_every_letter_keeps_its_look(self):
        target, content, _notes = self.make(upper)
        first, second = letters(self.source), letters(target)
        self.assertEqual({key: [(letter.upper(), look) for letter, look in row] for key, row in first.items() if 'Layout' not in key[0] and 'Master' not in key[0]},
                         {key: row for key, row in second.items() if 'Layout' not in key[0] and 'Master' not in key[0]})
        self.assertIn(('note_translate_charts', 1), content.notes)
        texts = [segment.text for segment in content.segments]
        for text in ('Przypomnij o kaucji', 'Opłaty miesięczne', 'Kwota', 'Czynsz podstawowy 1'):
            self.assertIn(text, texts)
        self.assertEqual([segment.place for segment in content.segments][::9][:2], ['1. Umowa najmu lokalu na rok 2026', '2. Koszty i opłaty'])

    def test_links_and_line_breaks_are_never_lost(self):
        for change in (longer, moved, lost, broken):
            target, _content, _notes = self.make(change)
            deck = Presentation(target)
            links = [run.hyperlink.address for paragraph in deck.slides[0].placeholders[1].text_frame.paragraphs for run in paragraph.runs if run.hyperlink.address]
            self.assertEqual(set(links), {'https://example.com/regulamin'}, change)
            self.assertIn('\v', deck.slides[2].shapes[0].shapes[0].text_frame.text)

    def test_longer_text_is_made_smaller_and_told(self):
        target, _content, notes = self.make(lambda text: f'{text} {text}')
        body = Presentation(target).slides[0].placeholders[1].text_frame._txBody
        self.assertLess(int(body.bodyPr.find(a('normAutofit')).get('fontScale')), 100000)
        target, _content, notes = self.make(lambda text: ' '.join([text] * 9))
        self.assertEqual(notes, [('note_translate_tight', '1, 2, 3')])
        body = Presentation(target).slides[0].placeholders[1].text_frame._txBody
        self.assertGreaterEqual(int(body.bodyPr.find(a('normAutofit')).get('fontScale')), 70000)

    def test_an_unchecked_text_is_marked(self):
        target, _content, _notes = self.make(upper, marked=True)
        run = Presentation(target).slides[0].shapes.title.text_frame.paragraphs[0].runs[0]
        self.assertEqual([etree.QName(node).localname for node in run._r.rPr], ['solidFill', 'highlight'])

    def test_comments_and_diagrams_are_translated(self):
        source = with_parts(self.source, str(self.folder / 'c.pptx'))
        target, _content, _notes = self.make(upper, source)
        with zipfile.ZipFile(target) as package:
            self.assertIn('SPRAWDŹ KWOTĘ', package.read('ppt/comments/comment1.xml').decode())
            self.assertIn('KROK PIERWSZY', package.read('ppt/diagrams/data1.xml').decode())
        target, _content, _notes = self.make(upper, source, comments=False)
        with zipfile.ZipFile(target) as package:
            self.assertIn('Sprawdź kwotę', package.read('ppt/comments/comment1.xml').decode())


if __name__ == '__main__':
    unittest.main()
