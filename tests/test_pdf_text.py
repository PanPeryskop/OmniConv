import os
import unittest

import pymupdf

from app.services import pdf_text

FONTS = [path for path in (
    'C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/times.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
) if os.path.isfile(path)]
TEXT = 'Ala ma kota - (zażółć gęślą); 5 + 5 = 10'


class WrittenTextTest(unittest.TestCase):
    def test_written_text_can_be_found_and_copied(self):
        fonts = [pymupdf.Font(fontfile=path) for path in FONTS] + [pymupdf.Font('helv')]
        for font in fonts:
            with self.subTest(font=font.name), pymupdf.open() as doc:
                for _ in range(2):
                    page = doc.new_page()
                    writer = pymupdf.TextWriter(page.rect)
                    writer.append((40, 60), TEXT, font=font, fontsize=11)
                    pdf_text.write(writer, page, font)
                with pymupdf.open('pdf', doc.tobytes(garbage=3)) as saved:
                    for page in saved:
                        self.assertEqual(page.get_text().strip(), TEXT)
                        self.assertTrue(page.search_for('kota - (zaż'))

    @unittest.skipUnless(len(FONTS) > 1, 'needs two system fonts')
    def test_two_fonts_in_one_writer(self):
        first, second = (pymupdf.Font(fontfile=path) for path in FONTS[:2])
        with pymupdf.open() as doc:
            page = doc.new_page()
            writer = pymupdf.TextWriter(page.rect)
            writer.append((40, 60), '(a - b)', font=first, fontsize=11)
            writer.append((40, 90), '(c - d)', font=second, fontsize=11)
            pdf_text.write(writer, page, first, second)
            self.assertEqual(page.get_text().split('\n')[:2], ['(a - b)', '(c - d)'])


if __name__ == '__main__':
    unittest.main()
