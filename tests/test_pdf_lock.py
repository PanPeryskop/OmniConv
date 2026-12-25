import os
import tempfile
import threading
import unittest
from unittest import mock

import pymupdf

from app.utils import pdf_lock


class PdfLockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pdf_lock.install()

    def test_waits_for_the_work_of_another_thread(self):
        document = pymupdf.open()
        document.new_page().insert_text((50, 50), 'hello')
        read = threading.Event()

        def work():
            document[0].get_text()
            read.set()

        with pdf_lock.pdf_lock:
            thread = threading.Thread(target=work)
            thread.start()
            self.assertFalse(read.wait(0.2))
        self.assertTrue(read.wait(2))
        thread.join()

    def test_damaged_file_can_be_removed_while_its_error_is_handled(self):
        handle, path = tempfile.mkstemp('.pdf')
        with os.fdopen(handle, 'wb') as file:
            file.write(b'not really a file')
        try:
            pymupdf.open(path)
        except pymupdf.FileDataError:
            os.remove(path)
        self.assertFalse(os.path.exists(path))

    def test_a_font_can_be_closed_after_python_cleared_the_module(self):
        font = pymupdf.Font('helv')
        with mock.patch.object(pdf_lock, 'pdf_lock', None):
            font.__del__()

    def test_installs_once(self):
        before = pymupdf.Page.get_text
        pdf_lock.install()
        self.assertIs(pymupdf.Page.get_text, before)

    def test_many_threads_read_and_write(self):
        errors = []

        def work():
            try:
                for _ in range(20):
                    document = pymupdf.open()
                    page = document.new_page()
                    page.insert_text((50, 50), 'hello world')
                    page.draw_rect((10, 10, 40, 40), fill=(1, 0, 0))
                    copy = pymupdf.open(stream=document.tobytes(), filetype='pdf')
                    self.assertIn('hello', copy[0].get_text())
                    copy[0].get_pixmap()
            except Exception as error:
                errors.append(error)

        threads = [threading.Thread(target=work) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
