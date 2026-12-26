import io
import struct
import tempfile
import unittest
from pathlib import Path

import pillow_heif
from PIL import Image, PngImagePlugin

from app.services.image import ORIENTATION
from app.services.sending.core import Found
from app.services.sending.picture_clean import clean_picture
from app.services.sending.pictures import KINDS, look, strip
from tests import check_files as files

XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description exif:GPSLatitude="52,13N"><dc:creator><rdf:li>Autorka Zxmp</rdf:li></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>'
SECRETS = (b'Kowalski', b'SECRETMAKERNOTE1', b'SN-998877', b'Zxmp', b'X100', b'babci')


def exif():
    return b'Exif\0\0' + files.tiff_block()


def written(kind, **saving):
    target = io.BytesIO()
    files.photo().save(target, kind, **saving)
    return target.getvalue()


def with_position(data):
    first = struct.unpack_from('<I', data, 4)[0]
    count = struct.unpack_from('<H', data, first)[0]
    entries = data[first + 2:first + 2 + count * 12]
    gps, main = len(data), len(data) + 102
    folder = struct.pack('<H', 4) + struct.pack('<HHI4s', 1, 2, 2, b'N') + struct.pack('<HHII', 2, 5, 3, gps + 54) + struct.pack('<HHI4s', 3, 2, 2, b'E') + struct.pack('<HHII', 4, 5, 3, gps + 78) + bytes(4)
    values = struct.pack('<12I', 52, 1, 13, 1, 47, 1, 21, 1, 0, 1, 42, 1)
    whole = struct.pack('<H', count + 1) + entries + struct.pack('<HHII', 0x8825, 4, 1, gps) + bytes(4)
    return data[:4] + struct.pack('<I', main) + data[8:] + folder + values + whole


def samples():
    text = PngImagePlugin.PngInfo()
    text.add_text('Author', 'Jan Kowalski')
    text.add_itxt('XML:com.adobe.xmp', XMP.decode())
    tiff = io.BytesIO()
    details = Image.Exif()
    details[315], details[271], details[ORIENTATION] = 'Jan Kowalski', 'Model X100', 6
    files.photo().save(tiff, 'TIFF', exif=details)
    heic = io.BytesIO()
    pillow_heif.from_pillow(files.photo()).save(heic, exif=files.tiff_block(orientation=1), xmp=XMP, quality=60)
    return {
        'jpg': files.jpeg(xmp=XMP), 'png': written('PNG', exif=exif(), pnginfo=text), 'webp': written('WEBP', exif=exif(), xmp=XMP), 'tiff': with_position(tiff.getvalue()),
        'heic': heic.getvalue(), 'gif': written('GIF', comment=b'zdjecie Jan Kowalski'),
    }


def kinds(data):
    found = Found()
    look(data, found, thumbs=True)
    return {entry['kind']: entry for entry in found.listed()}


class SendingPicturesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def clean(self, data, chosen=KINDS):
        path, target = self.folder / 'a.bin', self.folder / 'b.bin'
        path.write_bytes(data)
        result = clean_picture(str(path), str(target), chosen)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual((result['left'], result['still']), ({}, []))
        return target.read_bytes()

    def test_every_kind_of_picture_loses_its_details_and_keeps_its_pixels(self):
        for kind, data in samples().items():
            with self.subTest(kind=kind):
                before = kinds(data)
                self.assertIn('metadata', before)
                if kind != 'gif':
                    self.assertEqual(before['gps']['items'][0].get('quote'), '52.22972, 21.01167')
                cleaned = self.clean(data)
                self.assertEqual(kinds(cleaned), {})
                for secret in SECRETS:
                    self.assertNotIn(secret, cleaned)

    def test_the_turn_of_a_photo_stays(self):
        for kind in ('jpg', 'png', 'webp', 'tiff'):
            with self.subTest(kind=kind), Image.open(io.BytesIO(self.clean(samples()[kind]))) as image:
                self.assertEqual(image.getexif().get(ORIENTATION), 6)

    def test_only_the_position_can_be_removed(self):
        for kind, data in samples().items():
            if kind == 'gif':
                continue
            with self.subTest(kind=kind):
                left = kinds(self.clean(data, ('gps',)))
                self.assertNotIn('gps', left)
                self.assertIn('Jan Kowalski', [item['quote'] for item in left['metadata']['items']])

    def test_a_small_picture_that_shows_something_else_is_named(self):
        self.assertNotIn('warning', kinds(files.jpeg())['thumbnail'])
        self.assertEqual(kinds(files.jpeg(other_thumbnail=True))['thumbnail']['warning'], 'thumbnail_other')

    def test_a_film_behind_the_photo_is_found(self):
        data = files.jpeg(behind=b'\0\0\0\x18ftypmp42' + b'tajnyfilm' * 40)
        self.assertEqual(kinds(data)['extra']['items'][0]['label'], 'film')
        self.assertNotIn(b'tajnyfilm', self.clean(data))

    def test_a_plain_picture_has_nothing_to_list(self):
        for kind in ('JPEG', 'PNG', 'WEBP', 'GIF', 'TIFF'):
            with self.subTest(kind=kind):
                self.assertEqual(kinds(written(kind)), {})

    def test_a_broken_picture_is_refused_or_left_readable(self):
        data = files.jpeg(xmp=XMP)
        for end in range(40, len(data), 1511):
            try:
                strip(data[:end], KINDS)
            except Exception as error:
                self.assertEqual(getattr(error, 'code', repr(error)), 'err_image_damaged')


if __name__ == '__main__':
    unittest.main()
