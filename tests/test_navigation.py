import re
import unittest
from pathlib import Path

from app import create_app
from app.navigation import SECTIONS, section_of
from app.services.settings import START_PAGES

OUTSIDE = {'/about', '/settings', '/start', '/batch', '/glossaries', '/share', '/connect', '/offline'}
PAGES = [page for section in SECTIONS for listed in section.pages for page in (listed, *listed.inside)]


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()

    def test_every_page_has_a_place_in_the_menu(self):
        views = {rule.rule for rule in self.app.url_map.iter_rules() if rule.endpoint.startswith('views.') and not rule.arguments and '.' not in rule.rule}
        self.assertEqual({path for path in views - OUTSIDE if not section_of(path)}, set())

    def test_every_page_opens_with_one_marked_tab_and_section(self):
        for page in PAGES:
            with self.subTest(page.path):
                response = self.client.get(page.path)
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(re.findall(r'class="nav-link active"', html)), 1)
                self.assertEqual(html.count('aria-current="page"'), int(len(section_of(page.path).pages) > 1))

    def test_a_pile_in_progress_belongs_to_scans(self):
        self.assertEqual(section_of('/pile/abc').name, 'nav_documents')
        self.assertIsNone(section_of('/piles'))

    def test_every_name_exists_in_every_language(self):
        keys = {key for page in PAGES for key in (page.name, page.label)} | {section.name for section in SECTIONS}
        for file in Path('app/static/js/i18n').glob('*.js'):
            known = set(re.findall(r'"(\w+)":', file.read_text('utf-8')))
            self.assertEqual(keys - known, set(), file.name)

    def test_start_pages_are_in_the_menu(self):
        self.assertEqual({path for path in START_PAGES if not section_of(path)}, set())


if __name__ == '__main__':
    unittest.main()
