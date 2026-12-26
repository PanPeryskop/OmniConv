import os
import unittest
from unittest import mock

import cv2
import numpy

from app.services.ocr import OCRService

LINES = ('Raport z pomiarow wody', 'Druga linia tekstu', 'Trzecia linia tekstu', 'Czwarta linia tekstu', 'Piata linia tekstu')


def sheet(over=()):
    picture = numpy.full((900, 1200, 3), 255, numpy.uint8)
    for number, text in enumerate(LINES):
        strip = numpy.full((90, 1000, 3), 255, numpy.uint8)
        cv2.putText(strip, text, (20, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 3, cv2.LINE_AA)
        picture[60 + number * 150:150 + number * 150, 100:1100] = cv2.rotate(strip, cv2.ROTATE_180) if number in over else strip
    return picture


@unittest.skipUnless(os.environ.get('PE_SKIP_RAPID') is None, 'real RapidOCR disabled')
class TurnedLineTests(unittest.TestCase):
    def read(self, picture, labels=None):
        engine = OCRService()._get_rapid()
        classifier = engine._load_cls_model()
        real = classifier.postprocess_op
        with mock.patch.object(classifier, 'postprocess_op', (lambda found: [(label, 0.97) for label in (labels * len(found))[:len(found)]]) if labels else real):
            return engine(picture).txts

    def test_a_good_line_called_upside_down_is_read_as_it_lies(self):
        self.assertEqual(self.read(sheet(), ['180', '0', '0', '0', '0']), LINES)

    def test_one_line_that_lies_upside_down_is_still_read(self):
        self.assertEqual(sorted(self.read(sheet(over=(2,)))), sorted(LINES))

    def test_a_whole_page_upside_down_is_still_read(self):
        self.assertEqual(sorted(self.read(cv2.rotate(sheet(), cv2.ROTATE_180))), sorted(LINES))


if __name__ == '__main__':
    unittest.main()
