import re
import unittest
from pathlib import Path

from app import create_app

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'app' / 'static'
TEMPLATES = ROOT / 'app' / 'templates'
LANGUAGES = ('en', 'pl', 'de', 'es')
USED_ONLY_WHERE_LOADED = {('jobs.js', 'OmniSteps'), ('tools.js', 'OmniCleanPreview'), ('tools.js', 'OmniLecture')}
SERVER_ONLY_CODES = {'err_access_code', 'err_access_host', 'err_access_origin', 'err_access_lan_off'}
PLURAL = re.compile(r'_(one|few|many|other)$')
PAGES = ('/', '/compress', '/youtube', '/sharepoint', '/pdf', '/chat', '/anki', '/recordings', '/recipes', '/glossaries', '/scan', '/listen', '/repair', '/compare', '/table', '/forms', '/invoices', '/check', '/photo', '/letters', '/pile', '/pile/x', '/review/x', '/share', '/jobs', '/dashboard', '/settings', '/about', '/api/docs')


def read(path):
    return path.read_text(encoding='utf-8')


def dictionary(language):
    return dict(re.findall(r'^\s*"([a-z0-9_]+)":\s*"((?:[^"\\]|\\.)*)"', read(STATIC / 'js' / 'i18n' / f'{language}.js'), re.M))


def own_scripts():
    return [path for path in (STATIC / 'js').glob('*.js')]


class TranslationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.texts = {language: dictionary(language) for language in LANGUAGES}

    def test_every_language_has_the_same_keys(self):
        bases = {language: {PLURAL.sub('', key) for key in texts} for language, texts in self.texts.items()}
        for language in LANGUAGES[1:]:
            self.assertEqual(bases['en'] ^ bases[language], set(), language)

    def test_dictionaries_have_no_missing_commas(self):
        for language in LANGUAGES:
            text = read(STATIC / 'js' / 'i18n' / f'{language}.js')
            self.assertEqual(re.findall(r'^\s*"([a-z0-9_]+)": "(?:[^"\\]|\\.)*"[ \t]*\n(?=\s*")', text, re.M), [], language)

    def test_every_script_dictionary_has_all_languages(self):
        for path in own_scripts():
            found = set(re.findall(r"I18n\.extend\('(\w\w)'", read(path))) | set(re.findall(r'^\s+(en|pl|de|es): \{', read(path), re.M))
            if found:
                self.assertEqual(found, set(LANGUAGES), path.name)

    def test_no_text_is_written_twice(self):
        for path in own_scripts():
            for part in re.split(r"^I18n\.extend\(", read(path), flags=re.M)[1:]:
                keys = re.findall(r'^    ([a-z0-9_]+):', part, re.M)
                with self.subTest(file=path.name, language=part[1:3]):
                    self.assertEqual(sorted({key for key in keys if keys.count(key) > 1}), [])

    def test_placeholders_match(self):
        for language in LANGUAGES[1:]:
            for key, text in self.texts[language].items():
                source = self.texts['en'].get(key)
                if source is None or PLURAL.search(key):
                    continue
                self.assertEqual(set(re.findall(r'\{\w+\}', source)), set(re.findall(r'\{\w+\}', text)), f'{language}:{key}')

    def test_used_keys_exist(self):
        everything = ''.join(read(path) for path in own_scripts())
        local = set(re.findall(r'^\s+([a-z0-9_]+): [\'"`]', everything, re.M))
        known = set(self.texts['en']) | local
        known |= {PLURAL.sub('', key) for key in known}
        used = set()
        for path in TEMPLATES.rglob('*.html'):
            text = read(path)
            used |= set(re.findall(r'data-i18n(?:-aria|-title|-alt)?="([a-z0-9_]+)"', text))
            used |= set(re.findall(r'\bt\(\'([a-z0-9_]+)\'[,)]', text))
        used |= set(re.findall(r'(?<![\w.])t\(\'([a-z0-9_]+)\'[,)]', everything))
        used |= set(re.findall(r'i18n\.(?:set|html)\([^;\n]*?\'([a-z0-9]+_[a-z0-9_]+)\'', everything))
        self.assertEqual(sorted(used - known), [])

    def test_server_error_codes_are_translated(self):
        codes = set()
        for path in (ROOT / 'app').rglob('*.py'):
            codes |= set(re.findall(r'[\'"](err_[a-z0-9_]+)[\'"]', read(path)))
        scripts = ''.join(read(path) for path in own_scripts())
        local = set(re.findall(r'^\s+(err_[a-z0-9_]+): [\'"`]', scripts, re.M))
        local |= {PLURAL.sub('', key) for key in local}
        self.assertEqual(sorted(codes - set(self.texts['en']) - local - SERVER_ONLY_CODES), [])


    def test_every_step_option_and_value_has_a_text(self):
        from app.services.steps import STEPS
        known = set(re.findall(r'^\s+([a-z0-9_]+): \'', read(STATIC / 'js' / 'steps-strings.js'), re.M))
        wanted = set()
        for step in STEPS.values():
            if step.hidden:
                continue
            wanted |= {f'step_{step.id}', f'step_{step.id}_desc'}
            for name, rule in step.options.items():
                wanted.add(f'opt_{step.id}_{name}' if f'opt_{step.id}_{name}' in known else f'opt_{name}')
                if name not in ('format', 'count') and rule['type'] == 'choice' and rule.get('kind') != 'language':
                    wanted |= {f'val_{name}_{value}' for value in rule['values']}
        self.assertEqual(sorted(wanted - known), [])


def brightness(color):
    parts = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    red, green, blue = (part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first, second):
    low, high = sorted((brightness(first), brightness(second)))
    return (high + 0.05) / (low + 0.05)


class ColorTest(unittest.TestCase):
    APP, EXTENSION = 'app/static/css/styles.css', 'extensions/firefox/styles.css'

    @staticmethod
    def colors(path, block):
        css = Path(path).read_text(encoding='utf-8')
        body = css[css.index(block):]
        return dict(re.findall(r'(--[\w-]+): (#[0-9a-f]{6});', body[:body.index('}')]))

    def test_words_are_readable_in_both_themes(self):
        words = {
            self.APP: ('--bg-tertiary', ('--text-primary', '--text-secondary', '--text-tertiary', '--text-muted', '--color-success', '--color-warning', '--color-error', '--color-info')),
            self.EXTENSION: ('--surface', ('--text', '--muted', '--ok', '--warn', '--err')),
        }
        for path, (back, names) in words.items():
            for block in ('[data-theme="dark"] {', '[data-theme="light"] {'):
                colors = self.colors(path, block)
                for name in names:
                    with self.subTest(path=path, block=block, name=name):
                        self.assertGreaterEqual(contrast(colors[name], colors[back]), 4.5)

    def test_a_chosen_option_keeps_its_colors_under_the_mouse(self):
        self.assertIn('.choice:hover:not(:disabled, .active, .swatch)', Path('app/static/css/pdf-tools.css').read_text(encoding='utf-8'))
        self.assertIn('.pill:hover:not(:disabled, .solid)', Path(self.EXTENSION).read_text(encoding='utf-8'))


class PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = create_app()
        app.config['TESTING'] = True
        cls.client = app.test_client()

    def test_pages_load_every_module_they_use(self):
        scripts = {path.name: read(path) for path in own_scripts()}
        homes = {name: file for file, text in scripts.items() for name in re.findall(r'^const (Omni\w+)|^window\.(Omni\w+) =', text, re.M) for name in name if name}
        for address in PAGES:
            page = self.client.get(address).get_data(as_text=True)
            loaded = {name for name in re.findall(r'js/([\w-]+\.js)', page) if name in scripts}
            for file in loaded:
                used = {name for name in re.findall(r'(?<![\w.?])(Omni\w+)\.', scripts[file]) if name in homes}
                missing = {name for name in used if homes[name] not in loaded and (file, name) not in USED_ONLY_WHERE_LOADED}
                self.assertEqual(missing, set(), f'{address}: {file}')

    def test_pages_render_without_outside_resources(self):
        for page in PAGES:
            with self.subTest(page=page):
                response = self.client.get(page)
                self.assertEqual(response.status_code, 200)
                html = response.get_data(as_text=True)
                self.assertEqual(re.findall(r'<(?:script|link)[^>]+(?:src|href)="(?:https?:)?//[^"]+"', html), [])

    def test_static_files_exist(self):
        for page in PAGES:
            html = self.client.get(page).get_data(as_text=True)
            for path in set(re.findall(r'(?:src|href)="(/static/[^"\']+)"', html)):
                with self.subTest(page=page, path=path):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    response.close()

    def test_every_language_file_is_served(self):
        found = re.findall(r'(?:pl|de): "(/static/js/i18n/[^"]+)"', self.client.get('/').get_data(as_text=True))
        self.assertEqual(len(found), 2)
        for path in found:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(response.mimetype, ('text/javascript', 'application/javascript'))
            response.close()

    def test_inline_handlers_have_functions(self):
        scripts = ''.join(read(path) for path in own_scripts()) + ''.join(read(path) for path in TEMPLATES.rglob('*.html'))
        for path in TEMPLATES.rglob('*.html'):
            for name in re.findall(r'on(?:click|change|input)="([A-Za-z]\w*)\(', read(path)):
                with self.subTest(template=path.name, name=name):
                    self.assertRegex(scripts, rf'(function {name}\b|window\.{name}\s*=|const {name}\s*=)')

    def test_service_worker_covers_the_whole_app(self):
        response = self.client.get('/sw.js')
        self.assertEqual(response.status_code, 200)
        self.assertIn('javascript', response.mimetype)
        response.close()


if __name__ == '__main__':
    unittest.main()
