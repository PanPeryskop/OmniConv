import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from app.services.anki_source import SUPPORTED_FORMATS
from app.services.formats import outputs_for
from app.services.video_downloader import ERROR_RULES

FOLDER = Path(__file__).resolve().parents[1] / 'extensions' / 'firefox'
LANGUAGES = ('en', 'pl', 'de', 'es')
HARNESS = """
const fs = require('fs');
const calls = [];
let stored = {};
let allowed = true;
globalThis.browser = {
    runtime: { getURL: path => path },
    i18n: { getMessage: key => key, getUILanguage: () => 'en' },
    storage: { local: { get: async () => ({ settings: stored }), set: async () => {} }, managed: { get: async () => ({}) } },
    permissions: { contains: async () => allowed },
    cookies: { getAll: async () => [{ name: 'a', value: 'b', domain: '.x.com', path: '/', secure: true }] }
};
globalThis.fetch = async (url, init) => {
    calls.push({ url, headers: init.headers });
    return { ok: false, status: 401, json: async () => ({ success: false, error: { code: 'err_access_code', message: 'x' } }) };
};
const OC = new Function(fs.readFileSync(process.argv[1], 'utf8') + '; return OC;')();
(async () => {
    const all = Object.keys(OC.TYPE_BY_EXT).concat([...OC.CARD_EXT]);
    const out = { targets: OC.TARGETS, byExtension: Object.fromEntries(all.map(ext => [ext, OC.targetsFor(ext)])), readable: all.filter(OC.isReadable), cookies: {}, media: OC.mediaErrorText('auth', 'English'), other: OC.mediaErrorText('unknown', 'Details') };
    for (const serverUrl of ['http://127.0.0.1:5000', 'http://localhost:5000', 'https://conv.example', 'http://192.168.1.5:5000', 'http://127.0.0.1.evil.com']) {
        stored = { serverUrl, browserCookies: true };
        out.cookies[serverUrl] = !!(await OC.loginCookies('https://x.com/', null));
    }
    allowed = false;
    stored = { serverUrl: 'http://127.0.0.1:5000', browserCookies: true };
    out.withoutConsent = await OC.loginCookies('https://x.com/', null);
    out.failure = OC.codeError({ code: 'err_pdf_password', message: 'English' }).message;
    stored = { serverUrl: 'http://192.168.1.5:5000', accessCode: 'ABCD2345' };
    try { await OC.api('/api/jobs'); } catch (error) { out.error = { message: error.message, code: error.code }; }
    out.headers = calls[0].headers;
    console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js is needed')
class ExtensionCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(['node', '-e', HARNESS, str(FOLDER / 'shared.js')], capture_output=True, text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise AssertionError(result.stderr)
        cls.result = json.loads(result.stdout)

    def test_login_cookies_go_only_to_safe_servers(self):
        self.assertEqual(self.result['cookies'], {
            'http://127.0.0.1:5000': True, 'http://localhost:5000': True, 'https://conv.example': True,
            'http://192.168.1.5:5000': False, 'http://127.0.0.1.evil.com': False,
        })

    def test_cookies_need_a_separate_consent(self):
        manifest = json.loads((FOLDER / 'manifest.json').read_text(encoding='utf-8'))
        self.assertNotIn('cookies', manifest['permissions'])
        self.assertIn('cookies', manifest['optional_permissions'])
        self.assertIsNone(self.result['withoutConsent'])

    def test_failed_conversion_is_explained_in_the_chosen_language(self):
        self.assertEqual(self.result['failure'], 'errPassword')

    def test_access_code_is_sent_and_explained(self):
        self.assertEqual(self.result['headers']['X-OmniConv-Code'], 'ABCD2345')
        self.assertEqual(self.result['error'], {'message': 'errAccessCode', 'code': 'err_access_code'})

    def test_media_errors_are_translated(self):
        self.assertEqual((self.result['media'], self.result['other']), ('errMediaAuth', 'Details'))
        known = json.loads((FOLDER / '_locales/en/messages.json').read_text(encoding='utf-8'))
        code = (FOLDER / 'shared.js').read_text(encoding='utf-8')
        texts = dict(re.findall(r'(\w+): "(err\w+)"', code[code.index('MEDIA_ERRORS = {'):].split('}')[0]))
        self.assertEqual(set(texts), {rule[0] for rule in ERROR_RULES} | {'no_captions'})
        self.assertLessEqual(set(texts.values()), set(known))

    def test_offered_formats_exist_on_the_server(self):
        samples = {'image': 'a.png', 'audio': 'a.flac', 'video': 'a.mov'}
        for kind, name in samples.items():
            available = {item.lower() for item in outputs_for(name)} | {name.rsplit('.', 1)[1]}
            self.assertLessEqual(set(self.result['targets'][kind]), available, kind)
        for extension, targets in self.result['byExtension'].items():
            if extension != 'txt':
                self.assertTrue(targets, extension)
                self.assertLessEqual(set(targets), {item.lower() for item in outputs_for(f'a.{extension}')}, extension)

    def test_every_readable_file_of_the_app_is_offered(self):
        self.assertEqual(set(self.result['readable']), set(SUPPORTED_FORMATS))


class ExtensionTextsTest(unittest.TestCase):
    def test_languages_have_the_same_keys(self):
        texts = {lang: json.loads((FOLDER / '_locales' / lang / 'messages.json').read_text(encoding='utf-8')) for lang in LANGUAGES}
        for lang in LANGUAGES[1:]:
            self.assertEqual(set(texts[lang]), set(texts['en']), lang)

    def test_used_texts_exist(self):
        known = json.loads((FOLDER / '_locales/en/messages.json').read_text(encoding='utf-8'))
        used = set()
        for path in FOLDER.glob('*.html'):
            used |= set(re.findall(r'data-i18n(?:-title|-placeholder)?="(\w+)"', path.read_text(encoding='utf-8')))
        for path in FOLDER.glob('*.js'):
            used |= set(re.findall(r"\bOC\.t\([\"'](\w+)[\"']", path.read_text(encoding='utf-8')))
        self.assertEqual(used - set(known), set())


if __name__ == '__main__':
    unittest.main()
