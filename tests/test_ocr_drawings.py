import cv2

from app.services.pages import Document, text
from app.services.pages.write_docx import write_docx
from tests.test_ocr_document import PageCase, line, region

LABELS = [('Oszczędności', 420, 210), ('duże', 330, 300), ('małe', 560, 300), ('wysokie', 260, 420), ('niskie', 620, 420)]


class DrawingTests(PageCase):
    def tree(self):
        for x in (330, 640):
            cv2.line(self.picture, (480, 250), (x, 400), (0, 0, 0), 3)
            cv2.rectangle(self.picture, (x - 100, 400), (x + 100, 460), (0, 0, 0), 3)
        items = [line(words, x, y, 120, 26) for words, x, y in LABELS]
        regions = [region('image', 200, 190, 800, 480), region('figure_title', 290, 530, 610, 580), region('text', 90, 790, 1010, 840)]
        return [*items, line('Rysunek 4', 300, 540, 200), line('Text under it', 100, 800, 900)], regions

    def drawn(self, items, regions):
        from app.services.ocr import build
        return build.build_page(1, items, regions, self.picture, self.frame, self.store, lambda picture, box: [], drawn=True)

    def test_a_tree_stays_one_picture_with_its_labels(self):
        page = self.drawn(*self.tree())
        self.assertEqual([block.kind for block in page.blocks], ['picture', 'caption', 'paragraph'])
        self.assertEqual(page.blocks[0].text, 'Oszczędności · duże · małe · wysokie · niskie')

    def test_every_kind_of_file_keeps_the_labels(self):
        document = Document([self.drawn(*self.tree())])
        self.assertIn('Oszczędności · duże', text.as_text(document)[0])
        self.assertTrue('alt="Oszczędności · duże' in text.as_html(document, self.store)[0])
        path = self.folder / 'made.docx'
        write_docx(document, self.store, path)
        from docx import Document as WordDocument
        word = WordDocument(path)
        self.assertEqual((len(word.inline_shapes), any('duże' in paragraph.text for paragraph in word.paragraphs)), (1, False))
        self.assertIn('duże', word.inline_shapes[0]._inline.docPr.get('descr'))

    def test_a_translated_page_still_gets_the_words(self):
        self.assertIn('Oszczędności', '\n'.join(words for kind, words in self.kinds(self.page(*self.tree())) if kind != 'picture'))

    def test_a_photo_and_a_block_of_text_keep_their_words(self):
        items, regions = self.tree()
        self.picture[190:480, 200:800] = (150, 120, 40)
        self.assertIn('paragraph', [block.kind for block in self.drawn(items, regions).blocks[:2]])
        self.picture[:] = 255
        self.assertIn('paragraph', [block.kind for block in self.drawn(items, regions).blocks[:2]])
