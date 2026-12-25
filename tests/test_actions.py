import re
import unittest

from app import create_app
from app.services.abilities import ABILITIES
from app.services.formats import INPUTS, OUTPUTS, TRANSLATE, TRANSLATE_ONLY
from tests.test_frontend import LANGUAGES, STATIC, read


def actions():
    text = read(STATIC / 'js' / 'actions.js')
    rows = re.findall(r"^\s+\{ id: '(\w+)', url: '([^']+)'(.*)\}", text, re.M)
    return {name: (url, re.findall(r"'(\w+)'", rest.partition('needs:')[2].partition(']')[0])) for name, url, rest in rows}


def texts(language):
    text = read(STATIC / 'js' / 'actions-strings.js')
    part = text[text.index(f"I18n.extend('{language}'"):]
    return dict(re.findall(r"^\s+(\w+): '(.+)'", part[:part.index('\n});')], re.M))


class ActionTest(unittest.TestCase):
    def test_every_action_has_a_name_and_words_in_every_language(self):
        wanted = {f'action_{name}{ending}' for name in actions() for ending in ('', '_words')}
        for language in LANGUAGES:
            self.assertEqual(wanted - set(texts(language)), set(), language)
            self.assertEqual(set(texts(language)), set(texts('en')), language)

    def test_every_action_opens_a_page_that_knows_it(self):
        client = create_app().test_client()
        pages = {}
        formats = {name for names in OUTPUTS.values() for name in names} | {TRANSLATE}
        for name, (url, _needs) in actions().items():
            with self.subTest(action=name):
                path, _, query = url.partition('?')
                if path not in pages:
                    pages[path] = client.get(path)
                self.assertEqual(pages[path].status_code, 200)
                key, _, value = query.partition('&')[0].partition('=')
                if key == 'format':
                    self.assertIn(value, formats)
                if key == 'tool':
                    known = pages[path].get_data(as_text=True) + read(STATIC / 'js' / 'pdf-tools-view.js')
                    self.assertRegex(known, rf"data-tools?=\"[^\"]*\b{value}\b|'{value}'")

    def test_needs_are_known_abilities(self):
        for name, (_url, needs) in actions().items():
            self.assertEqual(set(needs) - set(ABILITIES), set(), name)

    def test_the_page_knows_every_input_format(self):
        page = create_app().test_client().get('/').get_data(as_text=True)
        for group in {**INPUTS, **TRANSLATE_ONLY}:
            self.assertIn(f'&#34;{group}&#34;', page)


if __name__ == '__main__':
    unittest.main()
