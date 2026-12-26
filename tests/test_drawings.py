import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from PIL import Image

from app.services import ffmpeg
from app.services.audio import AudioConverter
from app.services.document import DocumentConverter
from app.services.image import ImageConverter
from app.services.web import browser, drawing
from app.utils.exceptions import ConversionError

SVG = '''<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY kolor "#0000ff">]><!-- <svg width="1"> --><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" height="50mm" viewBox="0 0 200 100">
<rect width="100" height="100" fill="&kolor;"/><image xlink:href="http://127.0.0.1:9/x.png" width="9" height="9"/><image href="#a" width="1" height="1"/><script>x()</script></svg>'''


def layered(path, depth=8, merged=1):
    resource = b'8BIM' + struct.pack('>H', 1057) + b'\0\0' + struct.pack('>I', 5) + struct.pack('>IB', 1, merged) + b'\0'
    planes = b''.join(bytes([value] * (depth // 8)) * 2400 for value in (200, 60, 30))
    path.write_bytes(b'8BPS' + struct.pack('>H6xHIIHH', 1, 3, 40, 60, depth, 3) + bytes(4) + struct.pack('>I', len(resource)) + resource + bytes(4) + b'\0\0' + planes)
    return str(path)


class DrawingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / 'rysunek.svg'
        self.source.write_text(SVG, encoding='utf-8')

    def change(self, output, path=None, **options):
        converter = DocumentConverter()
        made = converter.convert(str(path or self.source), str(self.folder / f'wynik.{output}'), output, options)
        return made, [note['code'] for note in converter.notes]

    def check_picture(self, size, **options):
        made, notes = self.change('png', **options)
        with Image.open(made) as image:
            self.assertEqual(image.size, size)
            self.assertEqual(image.getpixel((size[0] // 4, size[1] // 2)), (0, 0, 255, 255))
            self.assertEqual(image.getpixel((size[0] * 3 // 4, size[1] // 2))[3], 0)
        return notes

    def test_simple_way_without_a_browser(self):
        with mock.patch.object(browser, 'browser_path', return_value=None):
            self.assertEqual(self.check_picture((1024, 512), drawing_size='small'), ['note_drawing_simple', 'note_page_files'])

    @unittest.skipUnless(browser.browser_path(), 'needs Chrome or Edge')
    def test_the_browser_draws_every_size(self):
        self.assertEqual(self.check_picture((2048, 1024)), ['note_page_files'])
        with Image.open(self.change('jpg', drawing_size='small')[0]) as image:
            self.assertEqual((image.size, image.mode), ((1024, 512), 'RGB'))
            self.assertTrue(all(value > 250 for value in image.getpixel((800, 256))))
        with pymupdf.open(self.change('pdf')[0]) as doc:
            self.assertEqual((doc.page_count, round(doc[0].rect.width / doc[0].rect.height, 1)), (1, 2.0))

    def test_sizes_are_read_from_the_drawing(self):
        for head, size in (
            ('width="10cm" height="5cm"', (378, 189)), ('viewBox="0 0 30 60"', (30, 60)), ('width="100%" height="100%" viewBox="0,0,30,60"', (30, 60)), ('width="60" viewBox="0 0 30 60"', (60, 120)), ('', (300, 150)),
        ):
            with self.subTest(head=head):
                self.assertEqual(tuple(map(round, drawing.natural_size(f'<svg xmlns="x" {head}>'))), size)

    def test_nothing_outside_and_no_entity_bombs(self):
        text, outside = drawing.alone(SVG)
        self.assertEqual((outside, 'ENTITY' in text, '127.0.0.1' in text, 'href="#a"' in text), (1, False, False, True))
        bomb = '<!DOCTYPE svg [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><svg>&b;</svg>'
        self.assertEqual(drawing.alone(bomb)[0], '<svg>&b;</svg>')
        wide = f'<!DOCTYPE svg [<!ENTITY a "{"a" * 300}">]><svg>{"&a;" * 50}</svg>'
        with mock.patch.object(drawing, 'MAX_FILE', 10000), self.assertRaises(ConversionError) as caught:
            drawing.alone(wide)
        self.assertEqual(caught.exception.code, 'err_document_too_large')

    def test_damaged_drawing(self):
        self.source.write_text('nic', encoding='utf-8')
        with self.assertRaises(ConversionError) as caught:
            self.change('png')
        self.assertEqual(caught.exception.code, 'err_drawing_damaged')


class PictureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def picture(self, path, output='png'):
        return ImageConverter().convert(path, str(self.folder / f'obraz.{output}'), output)

    def test_layers_become_one_picture(self):
        for depth in (8, 16):
            for output in ('png', 'gif', 'tiff', 'jpg'):
                with self.subTest(depth=depth, output=output), Image.open(self.picture(layered(self.folder / 'a.psd', depth), output)) as image:
                    self.assertEqual((image.size, getattr(image, 'n_frames', 1)), ((60, 40), 1))
                    self.assertTrue(all(abs(one - two) < 12 for one, two in zip(image.convert('RGB').getpixel((5, 5)), (200, 60, 30))))
        self.assertTrue(self.picture(layered(self.folder / 'a.psd'), 'pdf'))

    def test_only_layers_are_explained(self):
        with self.assertRaises(ConversionError) as caught:
            self.picture(layered(self.folder / 'a.psd', merged=0))
        self.assertEqual(caught.exception.code, 'err_psd_layers')

    def test_avif(self):
        path = self.folder / 'a.avif'
        Image.new('RGB', (64, 48), (200, 60, 30)).save(path)
        with Image.open(self.picture(str(path), 'jpg')) as image:
            self.assertEqual((image.size, image.format), ((64, 48), 'JPEG'))


class OpusTest(unittest.TestCase):
    def test_every_layout_and_rate(self):
        with tempfile.TemporaryDirectory() as folder:
            for layout, rate in (('mono', 44100), ('stereo', 48000), ('5.1(side)', 48000)):
                source, target = str(Path(folder, 'a.wav')), str(Path(folder, 'a.opus'))
                ffmpeg.run(['-f', 'lavfi', '-i', f'anullsrc=channel_layout={layout}:sample_rate={rate}', '-t', '1', '-y', source], 1, lambda _share: None, lambda: False)
                with self.subTest(layout=layout):
                    self.assertEqual(AudioConverter().convert(source, target, 'opus', {'sample_rate': 44100}), target)
                    self.assertEqual(ffmpeg.probe(target)['audio']['codec'], 'opus')


if __name__ == '__main__':
    unittest.main()
