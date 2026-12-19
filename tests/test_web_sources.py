import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app import create_app
from app.services import anki_source, captions, markdown_doc
from app.services.document import DocumentConverter
from app.services.video_downloader import DownloadError, VideoDownloaderService

ARTICLE = '''# Fotosynteza

Wstęp z **chlorofilem** w liściach.

## Faza jasna

Zachodzi w tylakoidach.

- rozkład wody
- powstaje ATP

## Faza ciemna

| Etap | Wynik |
| --- | --- |
| Karboksylacja | PGA |
'''
VTT = '''WEBVTT

00:00:01.000 --> 00:00:03.000 align:start
<c>Pierwsze</c> zdanie &amp; reszta.

00:00:03.000 --> 00:00:05.000
Pierwsze zdanie &amp; reszta.

01:00:20.500 --> 01:00:22.000
Koniec.
'''


def track(ext='json3', url='https://x/y'):
    return [{'ext': 'ttml', 'url': 'https://x/z'}, {'ext': ext, 'url': url}]


class MarkdownSourceTest(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.md'
            path.write_text(text, encoding='utf-8')
            return anki_source.extract(str(path), anki_source.source_kind('a.MARKDOWN'))

    def test_headings_become_chapters_and_marks_disappear(self):
        material = self.read(ARTICLE)
        self.assertEqual([chapter['title'] for chapter in material['chapters']], ['', 'Faza jasna', 'Faza ciemna'])
        text = '\n'.join(segment['text'] for segment in material['segments'])
        self.assertNotIn('#', text)
        self.assertNotIn('---', text)
        self.assertIn('- rozkład wody', text)
        self.assertIn('Karboksylacja', text)
        self.assertEqual([phrase['text'] for phrase in material['segments'][0]['bold']], ['chlorofilem'])

    def test_formulas_from_a_page_stay_whole(self):
        text = markdown_doc.plain_text('wzór \\\\(\\\\frac{a}{b}\\\\, a\\*b &lt; x\\_1\\\\)')
        self.assertEqual(text.strip(), 'wzór \\(\\frac{a}{b}\\, a*b < x_1\\)')

    def test_text_without_headings_has_no_chapters(self):
        self.assertEqual(self.read('Zwykły tekst o niczym ważnym.')['chapters'], [])

    def test_epub_has_a_chapter_for_every_heading(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / 'a.md', Path(folder) / 'a.epub'
            source.write_text(ARTICLE, encoding='utf-8')
            DocumentConverter().convert(str(source), str(target), 'epub')
            with zipfile.ZipFile(target) as book:
                parts = [book.read(name).decode('utf-8') for name in book.namelist() if 'part_' in name]
                package = next(book.read(name).decode('utf-8') for name in book.namelist() if name.endswith('.opf'))
        self.assertEqual(len(parts), 3)
        self.assertIn('Zachodzi w tylakoidach', parts[1])
        self.assertIn('<dc:title>Fotosynteza</dc:title>', package)


class CaptionsTest(unittest.TestCase):
    def test_captions_in_the_spoken_language_win(self):
        info = {'language': 'pl', 'subtitles': {'en': track(url='en'), 'live_chat': track(url='chat')}, 'automatic_captions': {'de': track(url='de'), 'pl': track(url='pl-auto')}}
        self.assertEqual(captions.pick_track(info)['url'], 'pl-auto')
        info['subtitles']['pl-PL'] = track('vtt', 'pl')
        self.assertEqual(captions.pick_track(info)['url'], 'pl')

    def test_original_automatic_captions_win_over_translations(self):
        info = {'automatic_captions': {'aa': track(url='aa'), 'pl-orig': track(url='orig'), 'pl': track(url='pl')}}
        self.assertEqual(captions.pick_track(info)['url'], 'orig')
        dubbed = {'language': 'pl', 'automatic_captions': {'en-US-orig': track(url='dubbed'), 'pl-orig': track(url='orig'), 'pl': track(url='translated')}}
        self.assertEqual(captions.pick_track(dubbed)['url'], 'orig')
        self.assertIsNone(captions.pick_track({'subtitles': {'pl': [{'ext': 'vtt', 'url': 'a', 'protocol': 'm3u8_native'}]}}))

    def test_timed_text_is_read_once(self):
        self.assertEqual(captions.read_cues(VTT, 'vtt'), [[1.0, 'Pierwsze zdanie & reszta.'], [3620.5, 'Koniec.']])
        events = {'events': [{'tStartMs': 500, 'segs': [{'utf8': 'Ala '}, {'utf8': 'ma'}]}, {'tStartMs': 900, 'segs': [{'utf8': '\n'}]}, {'tStartMs': 2000, 'segs': [{'utf8': 'kota'}]}]}
        self.assertEqual(captions.read_cues(json.dumps(events), 'json3'), [[0.5, 'Ala ma kota']])

    def test_marks_at_the_start_of_a_sentence_stay(self):
        for line in ('1945. Wojna się skończyła.', '3. punkt', '- no cóż', '+ plus', '3.5 tony', 'a_b *c* # <d>'):
            self.assertIn(line, markdown_doc.plain_text(captions.as_markdown('T', [[0.0, line]], [])))

    def test_video_chapters_split_the_text(self):
        cues = [[0, 'Cześć <b>wszystkim</b>.'], [70, 'Druga *część*.'], [200, 'Koniec.']]
        chapters = [{'start_time': 0, 'title': '<Untitled Chapter 1>'}, {'start_time': 60, 'title': 'Temat # 1'}]
        text = captions.as_markdown('Film', cues, chapters)
        plain = markdown_doc.plain_text(text)
        self.assertEqual(markdown_doc.outline(text)['headings'], [(1, 'Film'), (2, 'Film'), (2, 'Temat # 1')])
        self.assertIn('Cześć <b>wszystkim</b>.', plain)
        self.assertIn('Druga *część*.\n\nKoniec.', plain)


class VideoSourceTest(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def ask(self, **result):
        with mock.patch.object(VideoDownloaderService, 'get_captions', **result):
            return self.client.post('/api/youtube/captions', json={'url': 'https://www.youtube.com/watch?v=abc'}, environ_base={'REMOTE_ADDR': '127.0.0.1'})

    def test_captions_become_a_source(self):
        cues = [[0, 'Dzisiaj mówimy o mitozie.'], [90, 'Profaza jest pierwsza.']]
        body = self.ask(return_value={'title': 'Wykład: mitoza / 1', 'cues': cues, 'chapters': []}).get_json()['data']
        self.assertEqual((body['filename'], body['status'], body['title'], body['cues']), ('Wykład mitoza 1.md', 'ready', 'Wykład: mitoza / 1', cues))
        again = self.client.get(f"/api/anki/sources/{body['file_id']}", environ_base={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(again.get_json()['data']['file_id'], body['file_id'])

    def test_missing_captions_are_named(self):
        response = self.ask(side_effect=DownloadError('This video has no captions.', category='no_captions'))
        self.assertEqual((response.status_code, response.get_json()['category']), (400, 'no_captions'))

    def test_local_addresses_are_refused(self):
        response = self.client.post('/api/youtube/captions', json={'url': 'http://127.0.0.1/video'}, environ_base={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual(response.get_json()['category'], 'invalid_url')

    def test_markdown_file_can_be_a_source(self):
        response = self.client.post('/api/anki/sources', data={'file': (io.BytesIO(ARTICLE.encode()), 'Strona.md')}, environ_base={'REMOTE_ADDR': '127.0.0.1'})
        self.assertEqual([chapter['title'] for chapter in response.get_json()['data']['chapters']], ['', 'Faza jasna', 'Faza ciemna'])


if __name__ == '__main__':
    unittest.main()
