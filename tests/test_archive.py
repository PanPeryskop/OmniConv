import gzip
import io
import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.services import archive
from app.services.archive import ArchiveError, extract_archive


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.target = os.path.join(self.temporary.name, 'uploads')
        os.makedirs(self.target)

    def save(self, name, data):
        path = os.path.join(self.temporary.name, name)
        with open(path, 'wb') as handle:
            handle.write(data)
        return path

    def zip_file(self, members, name='files.zip'):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as out:
            for member, data in members:
                out.writestr(member, data)
        return self.save(name, buffer.getvalue())

    def tar_file(self, members, mode, name):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode=mode) as out:
            for member, data in members:
                info = tarfile.TarInfo(member)
                info.size = len(data)
                out.addfile(info, io.BytesIO(data))
        return self.save(name, buffer.getvalue())

    def unpack(self, path):
        return extract_archive(path, os.path.basename(path), self.target)

    def assert_code(self, code, path):
        with self.assertRaises(ArchiveError) as caught:
            self.unpack(path)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(os.listdir(self.target), [])

    def test_pages_and_subtitles_next_to_other_files_are_passed_over(self):
        path = self.zip_file([('film.srt', b'1'), ('strona.html', b'<p>a</p>'), ('a.md', b'# a')])
        files, skipped = extract_archive(path, 'files.zip', self.target)
        self.assertEqual(([item['name'] for item in files], skipped), (['a.md'], ['film.srt', 'strona.html']))

    def test_members_cannot_leave_the_folder(self):
        members = [('../../evil.png', b'a'), ('C:\\Windows\\evil.jpg', b'b'), ('/abs/evil.mp3', b'c')]
        for path in (self.zip_file(members), self.tar_file(members, 'w:gz', 'files.tar.gz')):
            files, _ = self.unpack(path)
            self.assertEqual([item['name'] for item in files], ['evil.png', 'evil.jpg', 'evil.mp3'])
            for item in files:
                self.assertEqual(os.path.dirname(item['path']), self.target)
        self.assertEqual(set(os.listdir(self.temporary.name)), {'uploads', 'files.zip', 'files.tar.gz'})

    def test_links_in_tar_are_ignored(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as out:
            link = tarfile.TarInfo('secret.png')
            link.type = tarfile.SYMTYPE
            link.linkname = '/etc/passwd'
            out.addfile(link)
        files, _ = self.unpack(self.save('links.tar', buffer.getvalue()))
        self.assertEqual(files, [])

    def test_unknown_and_hidden_files_are_skipped(self):
        files, skipped = self.unpack(self.zip_file([
            ('a.png', b'a'), ('setup.exe', b'b'), ('.hidden.png', b'c'), ('__MACOSX/a.png', b'd')]))
        self.assertEqual([item['name'] for item in files], ['a.png'])
        self.assertEqual(skipped, ['setup.exe'])

    def test_single_gzip_file(self):
        files, _ = self.unpack(self.save('notes.md.gz', gzip.compress(b'# text')))
        self.assertEqual(files[0]['name'], 'notes.md')
        with open(files[0]['path'], 'rb') as handle:
            self.assertEqual(handle.read(), b'# text')

    def test_bomb_is_stopped_and_cleaned_up(self):
        with mock.patch.object(archive, 'RATIO_FREE_BYTES', 1024 * 1024):
            self.assert_code('err_archive_too_large', self.zip_file([('ok.png', b'x'), ('bomb.png', b'\0' * 8 * 1024 * 1024)]))

    def test_skipped_members_count_towards_the_ratio(self):
        with mock.patch.object(archive, 'RATIO_FREE_BYTES', 1024 * 1024):
            members = [('a.md', b'text'), ('skipped.bin', b'\0' * 8 * 1024 * 1024)]
            self.assert_code('err_archive_too_large', self.tar_file(members, 'w:gz', 'bomb.tar.gz'))
            self.assertEqual(self.unpack(self.tar_file(members, 'w', 'plain.tar'))[1], ['skipped.bin'])

    def test_total_size_and_file_count_are_limited(self):
        with mock.patch.object(archive, 'MAX_TOTAL_BYTES', 10):
            self.assert_code('err_archive_too_large', self.zip_file([('a.png', b'123456'), ('b.png', b'123456')]))
        with mock.patch.object(archive, 'MAX_FILES', 2):
            self.assert_code('err_archive_too_large', self.zip_file([(f'{i}.png', b'1') for i in range(3)]))

    def test_damaged_and_unknown_archives(self):
        data = gzip.compress(os.urandom(4000))
        self.assert_code('err_archive_damaged', self.save('cut.md.gz', data[:2000]))
        broken = bytearray(Path(self.zip_file([('a.md', os.urandom(4000) + b'text' * 4000)])).read_bytes())
        for position in range(60, 2000):
            broken[position] ^= 0x5A
        self.assert_code('err_archive_damaged', self.save('broken.zip', bytes(broken)))
        self.assert_code('err_archive_unsupported', self.save('file.rar', b'Rar!' + b'0' * 100))


if __name__ == '__main__':
    unittest.main()
