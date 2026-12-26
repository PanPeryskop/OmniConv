import io
import json
import re
import unittest
import zipfile
from unittest import mock

import pymupdf
from docx import Document

from app.services.gathering import citing, references, sources
from tests.test_anki import OFFLINE_URL
from tests.test_gathering import SheetTest
from tests.test_library import LibraryCase

PAPER = 'Przegląd Badań, tom 12, nr 3, 2021, s. 45-58\nDOI: 10.1234/pb.2021.45.\n\nPróba losowa w bada-\nniach społecznych\n\nAnna KOWALSKA1, J.-P. Nowak2\n\nStreszczenie. Opisujemy dobór 100 osób z 1999 roku.\n\nLiteratura\nInny A., Cudza praca, 1987, doi: 10.9999/cudze\n'
EMPTY = {'kind': 'other', 'authors': [], 'editors': [], **dict.fromkeys(('title', 'container', 'publisher', 'place', 'edition', 'year', 'volume', 'issue', 'pages'), '')}
GOOD = {**EMPTY, 'kind': 'article', 'title': 'Próba losowa w badaniach społecznych', 'authors': [{'given': 'Anna', 'family': 'KOWALSKA'}, {'given': 'J.-P.', 'family': 'Nowak'}], 'container': 'Przegląd Badań', 'year': '2021', 'volume': '12', 'issue': '3', 'pages': '45-58'}


def people(*names):
    return [dict(zip(('given', 'family'), name.split('|'))) for name in names]


def entry(number, **record):
    return {'id': number, 'chosen': True, 'record': {**sources.blank(), **record}}


def said(style, language, *entries):
    return [''.join(f'*{text}*' if slanted else text for text, slanted in line['runs']) for line in citing.lines_of(entries, style, language)]


ARTICLE = {'kind': 'article', 'title': 'Random samples', 'authors': people('Anna Maria|Kowalska', 'Jan|Nowak'), 'container': 'Journal of Tests', 'year': '2021', 'volume': '12', 'issue': '3', 'pages': '45–58', 'doi': '10.1234/jt.45'}
BOOK = {'kind': 'book', 'title': 'Statystyka', 'authors': people('Ewa|Żak'), 'edition': '2', 'place': 'Warszawa', 'publisher': 'PWN', 'year': '2015', 'isbn': '9788301181529'}
CHAPTER = {'kind': 'chapter', 'title': 'Errors', 'authors': people('Tom|Adams'), 'editors': people('Eve|Brown', 'Ian|Clark'), 'container': 'Handbook of Tests', 'publisher': 'Acme Press', 'year': '2010', 'pages': '10–20'}


class StyleTest(unittest.TestCase):
    def assert_said(self, record, style, language, wanted):
        self.assertEqual(said(style, language, entry(0, **record)), [wanted])

    def test_article(self):
        self.assert_said(ARTICLE, 'apa', 'en', 'Kowalska, A. M., & Nowak, J. (2021). Random samples. *Journal of Tests*, *12*(3), 45–58. https://doi.org/10.1234/jt.45')
        self.assert_said(ARTICLE, 'iso', 'pl', 'Kowalska A. M., Nowak J., Random samples, „Journal of Tests”, 2021, t. 12, nr 3, s. 45–58, https://doi.org/10.1234/jt.45')
        self.assert_said(ARTICLE, 'mla', 'en', 'Kowalska, Anna Maria, and Jan Nowak. “Random samples.” *Journal of Tests*, vol. 12, no. 3, 2021, pp. 45–58, https://doi.org/10.1234/jt.45.')
        self.assert_said(ARTICLE, 'ieee', 'en', '[1] A. M. Kowalska and J. Nowak, “Random samples,” *Journal of Tests*, vol. 12, no. 3, pp. 45–58, 2021, doi: 10.1234/jt.45.')

    def test_book(self):
        self.assert_said(BOOK, 'apa', 'pl', 'Żak, E. (2015). *Statystyka* (wyd. 2). PWN.')
        self.assert_said(BOOK, 'iso', 'pl', 'Żak E., *Statystyka*, wyd. 2, Warszawa: PWN, 2015, ISBN 9788301181529.')
        self.assert_said(BOOK, 'mla', 'en', 'Żak, Ewa. *Statystyka*. 2nd ed., PWN, 2015.')
        self.assert_said(BOOK, 'ieee', 'en', '[1] E. Żak, *Statystyka*, 2nd ed., Warszawa: PWN, 2015.')

    def test_chapter(self):
        self.assert_said(CHAPTER, 'apa', 'en', 'Adams, T. (2010). Errors. In E. Brown & I. Clark (Eds.), *Handbook of Tests* (pp. 10–20). Acme Press.')
        self.assert_said(CHAPTER, 'iso', 'pl', 'Adams T., Errors, w: E. Brown, I. Clark (red.), *Handbook of Tests*, Acme Press, 2010, s. 10–20.')
        self.assert_said(CHAPTER, 'mla', 'en', 'Adams, Tom. “Errors.” *Handbook of Tests*, edited by Eve Brown and Ian Clark, Acme Press, 2010, pp. 10–20.')
        self.assert_said(CHAPTER, 'ieee', 'en', '[1] T. Adams, “Errors,” in *Handbook of Tests*, E. Brown and I. Clark, Eds., Acme Press, 2010, pp. 10–20.')

    def test_preprint_and_thesis(self):
        self.assert_said({'title': 'Attention', 'authors': people('A.|Vaswani'), 'year': '2017', 'arxiv': '1706.03762'}, 'apa', 'en', 'Vaswani, A. (2017). *Attention* (arXiv:1706.03762). arXiv. https://arxiv.org/abs/1706.03762')
        thesis = {'kind': 'thesis', 'title': 'Mosty', 'authors': people('Ola|Lis'), 'publisher': 'Politechnika Łódzka', 'year': '2020'}
        self.assert_said(thesis, 'apa', 'pl', 'Lis, O. (2020). *Mosty* [Praca dyplomowa, Politechnika Łódzka].')
        self.assert_said(thesis, 'mla', 'pl', 'Lis, Ola. *Mosty*. 2020. Politechnika Łódzka, Praca dyplomowa.')

    def test_many_authors(self):
        crowd = people(*(f'A.|Name{number:02}' for number in range(22)))
        apa = said('apa', 'en', entry(0, title='X', year='2020', authors=crowd))[0]
        self.assertIn('Name18, A., . . . Name21, A. (2020)', apa)
        self.assertNotIn('Name19', apa)
        self.assertTrue(said('iso', 'pl', entry(0, title='X', year='2020', authors=crowd))[0].startswith('Name00 A. i in., '))
        self.assertTrue(said('ieee', 'en', entry(0, title='X', year='2020', authors=crowd))[0].startswith('[1] A. Name00 et al., '))

    def test_order_follows_the_polish_alphabet_and_years_get_letters(self):
        names = ['Żak', 'Zając', 'Łoś', 'Lis', 'Ćma', 'Czapla']
        lines = said('apa', 'pl', *(entry(number, title='T', authors=people(f'A.|{name}'), year='2020') for number, name in enumerate(names)))
        self.assertEqual([line.split(',')[0] for line in lines], ['Czapla', 'Ćma', 'Lis', 'Łoś', 'Zając', 'Żak'])
        twice = said('apa', 'en', entry(0, title='B', authors=people('A.|Lis'), year='2020'), entry(1, title='A', authors=people('A.|Lis'), year='2020'))
        self.assertEqual(twice, ['Lis, A. (2020a). *A.*', 'Lis, A. (2020b). *B.*'])

    def test_what_is_missing_leaves_no_traces(self):
        for style in citing.STYLES:
            for language in citing.LANGUAGES:
                for record in (ARTICLE, BOOK, CHAPTER, {'kind': 'thesis', 'title': 'T'}, {'kind': 'web', 'title': 'T', 'url': 'https://example.org/a'}):
                    for left_out in (None, *(name for name, value in record.items() if value and name not in ('kind', 'title'))):
                        kept = {name: value for name, value in record.items() if name != left_out}
                        line = said(style, language, entry(0, **kept))[0].replace('*', '')
                        self.assertIsNone(re.search(r'None|, ,|  |\(\)|\(, |,\.|\.\.|: ,|^, |“”', line.replace('. . .', '')), (style, language, left_out, line))

    def test_files_for_other_programs(self):
        tex = citing.bibtex([entry(0, **{**ARTICLE, 'title': 'R&D: 50% of {x}_1'}), entry(1, **ARTICLE), entry(2, **ARTICLE)])
        self.assertIn(r'title = {{R\&D: 50\% of \{x\}\_1}}', tex)
        self.assertIn('pages = {45--58}', tex)
        self.assertEqual(re.findall(r'@article\{(\w+),', tex), ['kowalska2021', 'kowalska2021random', 'kowalska2021random2'])
        ris = citing.ris([entry(0, **CHAPTER)])
        for line in ('TY  - CHAP', 'AU  - Adams, Tom', 'ED  - Brown, Eve', 'T2  - Handbook of Tests', 'SP  - 10', 'EP  - 20', 'ER  - '):
            self.assertIn(f'{line}\r\n', ris + '\r\n')


class ReadingTest(unittest.TestCase):
    def material(self, text):
        return {'segments': [{'text': text, 'page': 1, 'unit': 1}]}

    def test_only_what_the_file_says_is_kept(self):
        head = sources.head_of(self.material(PAPER))
        record, lost = sources.verified(GOOD, head)
        self.assertEqual({**record, 'authors': [person['family'] for person in record['authors']]}, {**GOOD, 'pages': '45–58', 'authors': ['Kowalska', 'Nowak']})
        self.assertEqual(lost, [])
        invented = {**GOOD, 'publisher': 'Wydawnictwo Obce', 'year': '2020', 'volume': '13', 'pages': '1-9', 'edition': '4', 'authors': [*GOOD['authors'], {'given': 'Jan', 'family': 'Obcy'}, {'given': 'Anna', 'family': 'Nowak'}]}
        record, lost = sources.verified(invented, head)
        self.assertEqual([record[name] for name in ('publisher', 'year', 'volume', 'pages', 'edition')], [''] * 5)
        self.assertEqual((len(record['authors']), lost), (2, ['authors']))
        self.assertEqual(sources.verified({**GOOD, 'volume': '100'}, head)[0]['volume'], '')

    def test_an_edition_can_be_written_in_words(self):
        for text, number, wanted in (('Wydanie trzecie', '3', '3'), ('Wyd. III, Gdańsk', '3', '3'), ('2nd edition', '2', '2'), ('Wydanie II', '3', ''), ('Rozdział 3', '3', ''), ('Wydanie 1', '1', '')):
            self.assertEqual(sources.edition_said(number, text), wanted, text)

    def test_numbers_come_from_this_work_and_not_from_the_cited_ones(self):
        self.assertEqual(sources.numbers_in(sources.head_of(self.material(PAPER)))['doi'], '10.1234/pb.2021.45')
        self.assertEqual(sources.numbers_in('zobacz 10.1111/a1 oraz 10.2222/b2')['doi'], '')
        self.assertEqual(sources.numbers_in('(https://doi.org/10.1016/S0140-6736(05)67729-6)')['doi'], '10.1016/S0140-6736(05)67729-6')
        self.assertEqual(sources.numbers_in('ISBN 978-83-01-18152-9, ISBN 978-83-01-18152-8')['isbn'], '9788301181529')
        self.assertEqual(sources.numbers_in('ISBN 978-83-01-18152-1 tel. 978-83-01-18152-9')['isbn'], '')
        self.assertEqual(sources.numbers_in('arXiv:1706.03762v5 [cs.CL]')['arxiv'], '1706.03762')

    def test_the_same_work_is_found(self):
        first, second = {**sources.blank(), **ARTICLE}, {**sources.blank(), **ARTICLE, 'doi': '', 'title': 'RANDOM  samples'}
        self.assertTrue(citing.same_work(first, second))
        self.assertFalse(citing.same_work(first, {**second, 'year': '2019'}))
        self.assertFalse(citing.same_work(first, {**second, 'doi': '10.1/x'}))

    def test_typed_details_are_cleaned(self):
        made = references.record_of({'kind': 'x', 'title': ' A\n b ', 'doi': 'https://doi.org/10.1/A', 'arxiv': 'arXiv: 1706.03762', 'pages': '1 - 9', 'url': 'javascript:alert(1)', 'authors': [{'family': 'Lis', 'given': 5}, {'family': ''}, 7], 'year': 3})
        self.assertEqual([made[name] for name in ('kind', 'title', 'doi', 'arxiv', 'pages', 'url', 'year', 'authors')], ['other', 'A b', '10.1/A', '1706.03762', '1–9', '', '', [{'given': '', 'family': 'Lis'}]])


def paper_pdf(title='', author=''):
    with pymupdf.open() as document:
        document.new_page().insert_htmlbox((50, 50, 550, 750), ''.join(f'<p>{line}</p>' for line in PAPER.replace('bada-\nniach', 'badaniach').splitlines() if line))
        document.set_metadata({'title': title, 'author': author})
        return document.tobytes()


def novel():
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as book:
        book.writestr('mimetype', 'application/epub+zip')
        book.writestr('META-INF/container.xml', '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="b.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        book.writestr('b.opf', '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Lalka</dc:title><dc:creator>Bolesław Prus</dc:creator><dc:publisher>Wolne Lektury</dc:publisher><dc:date>1890-01-01</dc:date></metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
        book.writestr('a.xhtml', '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>W początkach roku 1878 świat polityczny zajmował się pokojem.</p></body></html>')
    return data.getvalue()


class BibliographyTest(LibraryCase):
    gather = SheetTest.gather

    def cite(self, found, **data):
        return self.call('post', f'/api/library/gathered/{found["id"]}/cite', ui_language='pl', **data)

    def test_from_files_to_a_finished_list(self):
        found = self.gather([json.dumps(GOOD)], [('artykul.pdf', paper_pdf())], kind='refs')
        self.assertEqual(found['body']['state'], 'done')
        shown = self.cite(found)
        self.assertEqual(shown['lines'][0]['runs'][0][0], 'Kowalska, A. i Nowak, J.-P. (2021). Próba losowa w badaniach społecznych. ')
        self.assertEqual(shown['entries'][0]['lacking'], [])
        self.assertEqual(self.cite(found, style='ieee', language='en')['style'], 'ieee')
        record = {**shown['entries'][0]['record'], 'title': 'Nowy tytuł'}
        self.assertIn('Nowy tytuł', json.dumps(self.cite(found, entry={'id': 0, 'record': record}), ensure_ascii=False))
        for file_format, start in (('docx', b'PK'), ('bib', b'@article{kowalska2021nowy'), ('ris', b'TY  - JOUR')):
            made = self.call('post', f'/api/library/gathered/{found["id"]}/print', format=file_format, ui_language='pl')
            data = self.client.get(made['download_url']).data
            self.assertTrue(data.startswith(start), file_format)
            if file_format == 'docx':
                self.assertIn('[1] A. Kowalska and J.-P. Nowak, “Nowy tytuł,”', '\n'.join(paragraph.text for paragraph in Document(io.BytesIO(data)).paragraphs))
        with mock.patch.dict('os.environ', {'LMSTUDIO_API_URL': OFFLINE_URL}):
            started = self.call('post', f'/api/library/gathered/{found["id"]}/again')
            self.wait(f'/api/anki/jobs/{started["job_id"]}')
        again = self.call('get', f'/api/library/gathered/{found["id"]}')['body']
        self.assertEqual((again['entries'][0]['record']['title'], again['style']), ('Nowy tytuł', 'ieee'))
        self.assertFalse(self.cite(found, entry={'id': 0, 'chosen': False})['lines'])
        self.call('post', f'/api/library/gathered/{found["id"]}/print', 400, format='bib')

    def test_without_the_model_the_file_itself_still_says_something(self):
        found = self.gather(None, [('artykul.pdf', paper_pdf('Próba losowa w badaniach społecznych', 'Anna Kowalska; J.-P. Nowak')), ('inny.pdf', paper_pdf('Microsoft Word - szkic3', 'uzytkownik')), ('lalka.epub', novel())], kind='refs')
        first, second, third = found['body']['entries']
        self.assertEqual((first['record']['title'], len(first['record']['authors']), first['record']['doi']), ('Próba losowa w badaniach społecznych', 2, '10.1234/pb.2021.45'))
        self.assertEqual((second['record']['title'], second['record']['authors'], second['chosen']), ('', [], False))
        self.assertEqual([third['record'][name] for name in ('kind', 'title', 'publisher', 'year')], ['book', 'Lalka', 'Wolne Lektury', '1890'])

    def test_one_bad_answer_does_not_stop_the_rest(self):
        found = self.gather(['nothing'] * 4, [('artykul.pdf', paper_pdf('Próba losowa w badaniach społecznych', ''))], kind='refs')
        self.assertEqual((found['body']['state'], found['body']['lost'], found['body']['entries'][0]['record']['doi']), ('done', 1, '10.1234/pb.2021.45'))

    def test_a_forgotten_file_leaves_the_list(self):
        found = self.gather([json.dumps(GOOD)], [('artykul.pdf', paper_pdf())], kind='refs')
        self.assertEqual(references.without_files(found['body'], set())['entries'], [])


if __name__ == '__main__':
    unittest.main()
