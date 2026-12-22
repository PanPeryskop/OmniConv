import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from app.services.settings import settings
from app.utils import network
from app.utils.firefox_extension import newest_signed
from app.utils.network import access, extensions, lan_server
from app.utils.remote import RemoteAddressError, check_remote_url
from tests.test_anki import AppCase

EXTENSION = 'moz-extension://0b1c2d3e-aaaa-bbbb-cccc-000000000000'
OTHER_EXTENSION = 'moz-extension://0b1c2d3e-aaaa-bbbb-cccc-000000000001'
CHROME_EXTENSION = 'chrome-extension://abcdefghijklmnopabcdefghijklmnop'
PHONE = {'REMOTE_ADDR': '192.168.1.50', 'HTTP_HOST': '192.168.1.10:5000'}


class AccessTest(AppCase):
    def setUp(self):
        super().setUp()
        settings.update(lan_access=False, tailnet_access=False, extensions=[])
        extensions.waiting = None
        access._failures.clear()
        self.addCleanup(settings.update, lan_access=False, tailnet_access=False)
        self.addCleanup(access._failures.clear)
        self.phone = self.app.test_client()

    def code_of(self, response):
        return response.get_json()['error']['code']

    def test_unknown_host_name_is_rejected(self):
        response = self.client.get('/api/jobs', headers={'Host': 'evil.example'})
        self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_host'))

    def test_extra_host_still_needs_the_code(self):
        with mock.patch.dict(os.environ, {'OMNICONV_ALLOWED_HOSTS': 'conv.example'}):
            response = self.client.get('/api/jobs', headers={'Host': 'conv.example'})
        self.assertEqual((response.status_code, self.code_of(response)), (401, 'err_access_code'))

    def test_other_sites_cannot_send_requests(self):
        for headers in ({'Origin': 'https://evil.example'}, {'Origin': 'null'}, {'Sec-Fetch-Site': 'cross-site'}):
            with self.subTest(headers):
                response = self.client.post('/api/settings', json={'retention_hours': 1}, headers=headers)
                self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_origin'))

    def ask(self, origin, method='get', path='/api/jobs', **options):
        return getattr(self.client, method)(path, headers={'Origin': origin, **options.pop('headers', {})}, **options)

    def test_own_page_can_send_requests(self):
        self.assertEqual(self.ask('http://localhost', 'post', '/api/settings', json={'retention_hours': 24}).status_code, 200)

    def test_every_extension_waits_for_permission(self):
        state = lambda: self.client.get('/api/settings/extensions').get_json()['data']
        answer = lambda allow: self.client.post('/api/settings/extensions', json={'allow': allow}).get_json()['data']['extensions']
        response = self.ask(EXTENSION)
        self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_extension'))
        self.assertEqual(state(), {'allowed': 0, 'waiting': True})
        self.assertEqual(answer(False), {'allowed': 0, 'waiting': False})
        self.assertEqual(self.ask(EXTENSION).status_code, 403)
        self.assertEqual(answer(True), {'allowed': 1, 'waiting': False})
        self.assertEqual(self.ask(EXTENSION).status_code, 200)
        self.assertEqual(self.ask(OTHER_EXTENSION).status_code, 403)
        with_code = {'X-OmniConv-Code': settings.get('access_code')}
        self.assertEqual(self.ask(OTHER_EXTENSION, headers=with_code).status_code, 200)
        self.assertEqual(self.client.post('/api/settings/extensions', json={}).get_json()['data']['extensions']['allowed'], 0)

    def test_chrome_extension_follows_the_same_rules(self):
        waiting = self.ask(CHROME_EXTENSION)
        self.assertEqual((waiting.status_code, waiting.headers.get('Access-Control-Allow-Origin')), (403, None))
        settings.update(extensions=[CHROME_EXTENSION])
        allowed = self.ask(CHROME_EXTENSION, 'post', '/api/access')
        self.assertEqual((allowed.status_code, allowed.headers.get('Access-Control-Allow-Origin')), (200, CHROME_EXTENSION))
        self.assertEqual(self.code_of(self.ask(CHROME_EXTENSION, path='/api/settings')), 'err_access_local_only')
        settings.update(extensions=[])

    def test_extension_cannot_reach_settings_or_the_code(self):
        settings.update(extensions=[EXTENSION])
        for method, path in (('get', '/api/network'), ('post', '/api/network'), ('get', '/api/settings'), ('post', '/api/settings'),
                             ('post', '/api/settings/extensions'), ('delete', '/api/data'), ('post', '/connect')):
            with self.subTest(f'{method} {path}'):
                self.assertEqual(self.code_of(self.ask(EXTENSION, method, path)), 'err_access_local_only')

    def test_code_is_shown_only_to_the_own_page_on_this_computer(self):
        settings.update(lan_access=True)
        self.assertEqual(self.client.post('/api/network', json={}).get_json()['data']['code'], settings.get('access_code'))
        self.assertIsNone(self.client.get('/api/network').get_json()['data']['code'])
        self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=PHONE)
        self.assertIsNone(self.phone.get('/api/network', environ_overrides=PHONE).get_json()['data']['code'])
        self.assertEqual(self.phone.post('/api/network', json={}, environ_overrides=PHONE).status_code, 403)

    def test_newest_signed_extension_is_offered(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(self.app.config, BASE_DIR=Path(folder)):
            self.assertIsNone(self.client.get('/api/settings').get_json()['data']['extension_version'])
            self.assertEqual(self.client.get('/omniconv.xpi').status_code, 404)
            built = Path(folder) / 'extensions' / 'firefox' / 'web-ext-artifacts'
            built.mkdir(parents=True)
            for version, signed in (('1.9.0', True), ('1.10.0', True), ('2.0.0', False)):
                with zipfile.ZipFile(built / f'x-{version}.xpi', 'w') as archive:
                    archive.writestr('manifest.json', json.dumps({'version': version}))
                    if signed:
                        archive.writestr('META-INF/mozilla.rsa', 'x')
            (built / 'broken.xpi').write_bytes(b'not a zip')
            self.assertEqual(newest_signed(folder)[1].name, 'x-1.10.0.xpi')
            self.assertEqual(self.client.get('/api/settings').get_json()['data']['extension_version'], '1.10.0')
            response = self.client.get('/omniconv.xpi')
            self.assertEqual((response.mimetype, response.headers.get('Content-Disposition', '').split(';')[0]), ('application/x-xpinstall', 'inline'))
            response.close()

    def test_chrome_folder_is_named_only_on_this_computer(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(self.app.config, BASE_DIR=Path(folder)):
            place = Path(folder) / 'extension' / 'chrome'
            self.assertIsNone(self.client.get('/api/settings').get_json()['data']['chrome_folder'])
            place.mkdir(parents=True)
            (place / 'manifest.json').write_text('{}')
            self.assertEqual(self.client.get('/api/settings').get_json()['data']['chrome_folder'], str(place))
            settings.update(lan_access=True)
            self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=PHONE)
            self.assertIsNone((self.phone.get('/api/settings', environ_overrides=PHONE).get_json()['data'] or {}).get('chrome_folder'))

    def test_other_devices_are_blocked_by_default(self):
        response = self.phone.get('/api/jobs', environ_overrides=PHONE)
        self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_lan_off'))

    def test_proxy_is_never_treated_as_local(self):
        response = self.client.get('/api/jobs', headers={'X-Forwarded-For': '8.8.8.8'})
        self.assertEqual(response.status_code, 403)

    def test_phone_connects_with_the_code(self):
        settings.update(lan_access=True)
        page = self.phone.get('/pdf?file=1', environ_overrides=PHONE)
        self.assertEqual(page.status_code, 302)
        self.assertIn('/connect?next=', page.headers['Location'])
        self.assertEqual(self.phone.get('/api/jobs', environ_overrides=PHONE).status_code, 401)
        wrong = self.phone.post('/connect', data={'code': 'WRONG'}, environ_overrides=PHONE)
        self.assertEqual(wrong.status_code, 401)
        good = self.phone.post('/connect', data={'code': settings.get('access_code').lower(), 'next': '/pdf'}, environ_overrides=PHONE)
        self.assertEqual((good.status_code, good.headers['Location']), (302, '/pdf'))
        self.assertIn('HttpOnly', good.headers['Set-Cookie'])
        self.assertNotIn('Secure', good.headers['Set-Cookie'])
        self.assertEqual(self.phone.get('/api/jobs', environ_overrides=PHONE).status_code, 200)

    def test_code_in_the_address_is_ignored(self):
        settings.update(lan_access=True)
        page = self.phone.get('/connect', query_string={'code': settings.get('access_code')}, environ_overrides=PHONE)
        self.assertEqual((page.status_code, page.headers.get('Set-Cookie', '').count('oc_access')), (200, 0))

    def test_access_ends_after_thirty_days_without_use(self):
        now, day = network.time.time(), 24 * 3600
        issued = lambda days: mock.patch.object(network.time, 'time', return_value=now + days * day)
        token = access.token()
        self.assertTrue(access.check_cookie(token))
        for bad in ('', 'x', '1.x', token[:-1], f'{int(now) + 5}.{token.partition(".")[2]}'):
            self.assertFalse(access.check_cookie(bad), bad)
        with issued(29):
            self.assertTrue(access.check_cookie(token))
        with issued(31):
            self.assertFalse(access.check_cookie(token))
        settings.update(lan_access=True)
        self.phone.set_cookie('oc_access', token, domain='192.168.1.10')
        self.assertNotIn('oc_access', self.phone.get('/api/jobs', environ_overrides=PHONE).headers.get('Set-Cookie', ''))
        with issued(2):
            self.assertIn('oc_access', self.phone.get('/api/jobs', environ_overrides=PHONE).headers['Set-Cookie'])

    def test_cookie_is_secure_over_https_and_each_visitor_is_counted(self):
        settings.update(lan_access=True)
        send = lambda visitor, code: self.phone.post('/connect', data={'code': code}, headers={
            'Host': 'conv.example', 'X-Forwarded-Proto': 'https', 'X-Forwarded-For': f'9.9.9.9, {visitor}'})
        with mock.patch.dict(os.environ, {'OMNICONV_ALLOWED_HOSTS': 'conv.example'}):
            for _ in range(network.MAX_CODE_FAILURES):
                send('8.8.8.8', 'WRONG')
            self.assertEqual(send('8.8.8.8', settings.get('access_code')).status_code, 429)
            good = send('8.8.4.4', settings.get('access_code'))
        self.assertEqual(good.status_code, 302)
        self.assertIn('Secure', good.headers['Set-Cookie'])

    def test_changing_the_code_signs_devices_out(self):
        settings.update(lan_access=True)
        self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=PHONE)
        with mock.patch.object(lan_server, 'start', return_value=True):
            self.assertEqual(self.client.post('/api/network', json={'rotate': True}).status_code, 200)
        self.assertEqual(self.phone.get('/api/jobs', environ_overrides=PHONE).status_code, 401)

    def test_code_header_for_the_extension(self):
        settings.update(lan_access=True)
        headers = {'X-OmniConv-Code': settings.get('access_code')}
        self.assertEqual(self.phone.get('/api/jobs', headers=headers, environ_overrides=PHONE).status_code, 200)

    def test_guessing_is_limited(self):
        settings.update(lan_access=True)
        for _ in range(network.MAX_CODE_FAILURES):
            self.phone.post('/connect', data={'code': 'WRONG'}, environ_overrides=PHONE)
        response = self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=PHONE)
        self.assertEqual(response.status_code, 429)

    def test_next_address_cannot_lead_outside(self):
        for target in ('https://evil.example', '//evil.example', '/\\evil.example'):
            response = self.client.get('/connect', query_string={'next': target})
            self.assertEqual(response.headers['Location'], '/')

    def test_phone_cannot_change_settings(self):
        settings.update(lan_access=True)
        self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=PHONE)
        origin = {'Origin': 'http://192.168.1.10:5000'}
        for path, body in (('/api/network', {'enabled': False}), ('/api/settings', {'retention_hours': 1}), ('/api/settings/open-results', {}), ('/api/settings/adopt', {}), ('/api/settings/extensions', {}), ('/api/speech/model', {}), ('/api/search/model', {})):
            response = self.phone.post(path, json=body, headers=origin, environ_overrides=PHONE)
            self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_local_only'), path)

    def test_own_address_of_the_computer_is_not_localhost(self):
        settings.update(lan_access=True)
        own = {'REMOTE_ADDR': '192.168.1.10', 'HTTP_HOST': '192.168.1.10:5000', 'SERVER_NAME': '192.168.1.10'}
        self.phone.post('/connect', data={'code': settings.get('access_code')}, environ_overrides=own)
        page = self.phone.get('/settings', environ_overrides=own).get_data(as_text=True)
        self.assertIn('id="settingsRemoteNote"', page)
        self.assertNotIn('settings-area is-local', page)
        self.assertEqual(self.phone.get('/api/settings/models', environ_overrides=own).status_code, 403)
        self.assertFalse(self.phone.get('/api/speech/status', environ_overrides=own).get_json()['data']['can_download'])
        self.assertIn('settings-area is-local', self.client.get('/settings').get_data(as_text=True))
        self.assertTrue(self.client.get('/api/speech/status').get_json()['data']['can_download'])

    def test_settings_are_checked_and_saved(self):
        self.assertEqual(self.client.post('/api/settings', json={'retention_hours': 5}).status_code, 400)
        self.assertEqual(self.client.post('/api/settings', json={'retention_hours': 72}).get_json()['data']['retention_hours'], 72)
        self.assertEqual(self.app.config['RESULT_RETENTION_HOURS'], 72.0)
        self.client.post('/api/settings', json={'retention_hours': 24})

    def test_tailscale_devices_connect_without_the_code(self):
        settings.update(tailnet_access=True)
        tailnet = {'REMOTE_ADDR': '100.64.0.2', 'HTTP_HOST': '100.64.0.1:5000', 'SERVER_NAME': '100.64.0.1'}
        own = mock.patch.object(network.tailnet_address, 'get', return_value='100.64.0.1')
        own.start()
        self.addCleanup(own.stop)
        self.assertEqual(self.phone.get('/api/jobs', environ_overrides=tailnet).status_code, 200)
        other_adapter = {**tailnet, 'HTTP_HOST': '192.168.1.10:5000', 'SERVER_NAME': '192.168.1.10'}
        self.assertEqual(self.phone.get('/api/jobs', environ_overrides=other_adapter).status_code, 403)
        with mock.patch.object(network.tailnet_server, 'start'):
            self.assertFalse(self.client.post('/api/network', json={'tailnet': False}).get_json()['data']['tailnet']['enabled'])
            self.assertEqual(self.phone.get('/api/jobs', environ_overrides=tailnet).status_code, 403)
            self.assertTrue(self.client.post('/api/network', json={'tailnet': True}).get_json()['data']['tailnet']['enabled'])
        self.assertEqual(self.phone.get('/connect?next=/pdf', environ_overrides=tailnet).headers['Location'], '/pdf')
        response = self.phone.post('/api/settings', json={'retention_hours': 1}, environ_overrides=tailnet)
        self.assertEqual((response.status_code, self.code_of(response)), (403, 'err_access_local_only'))

    def test_provider_addresses_are_not_taken_for_tailscale(self):
        answer = lambda *addresses: [(0, 0, 0, '', (address, 0)) for address in addresses]
        for addresses, owned, expected in (
            (['192.168.1.5', '100.72.1.1'], False, None), (['100.72.1.1'], True, '100.72.1.1'),
            (['100.72.1.1', 'fd7a:115c:a1e0::1'], False, '100.72.1.1'), (['192.168.1.5'], True, None),
        ):
            with self.subTest(addresses), mock.patch('socket.getaddrinfo', return_value=answer(*addresses)), \
                    mock.patch.object(network, 'tailscale_owns', return_value=owned):
                self.assertEqual(network.tailnet_ip(), expected)

    def test_tailscale_is_asked_again_until_it_answers(self):
        network.ask_tailscale.cache_clear()
        self.addCleanup(network.ask_tailscale.cache_clear)
        replies = [network.subprocess.TimeoutExpired('tailscale', 5), mock.Mock(stdout=''), mock.Mock(stdout='100.72.1.1\n')]
        with mock.patch.object(network.subprocess, 'run', side_effect=replies) as run:
            self.assertEqual([network.tailscale_owns('100.72.1.1') for _ in range(4)], [False, False, True, True])
        self.assertEqual(run.call_count, 3)

    def test_https_address_from_tailscale_is_shown(self):
        site = lambda host, proxy: {f'{host}': {'Handlers': {'/': {'Proxy': proxy}}}}
        status = {'Web': {**site('pc.example.ts.net:443', 'http://127.0.0.1:5000'), **site('pc.example.ts.net:8443', 'http://localhost:7000'), **site('other.example.ts.net:443', 'http://127.0.0.1:9000')}}
        with mock.patch('socket.gethostname', return_value='PC'):
            for output, expected in (
                (json.dumps(status), {5000: 'https://pc.example.ts.net', 7000: 'https://pc.example.ts.net:8443'}), ('{}', {}), ('null', {}), ('not json', {}),
            ):
                with self.subTest(output[:20]), mock.patch.object(network, 'run_tailscale', return_value=output):
                    self.assertEqual(network.secure_addresses(), expected)
            with mock.patch.object(network, 'run_tailscale', side_effect=FileNotFoundError):
                self.assertEqual(network.secure_addresses(), {})
        settings.update(tailnet_access=True)
        with mock.patch.object(network.tailnet_sites, 'get', return_value={80: 'https://pc.example.ts.net'}):
            self.assertEqual(self.client.get('/api/network').get_json()['data']['install_url'], 'https://pc.example.ts.net')

    def test_tailscale_serve_connects_without_the_code(self):
        settings.update(tailnet_access=True)
        with mock.patch('socket.gethostname', return_value='PC'):
            serve = {'Host': 'pc.example.ts.net', 'X-Forwarded-For': '100.64.0.2'}
            self.assertEqual(self.phone.get('/api/jobs', headers=serve).status_code, 200)
            for headers in (
                {**serve, 'Tailscale-Funnel-Request': '?1'},
                {**serve, 'X-Forwarded-For': '8.8.8.8'},
                {'Host': 'pc.example.ts.net'},
                {'Host': 'other.example.ts.net', 'X-Forwarded-For': '100.64.0.2'},
            ):
                with self.subTest(headers):
                    self.assertIn(self.phone.get('/api/jobs', headers=headers).status_code, (401, 403))

    def test_extensions_need_no_permission_through_the_tailscale_site(self):
        settings.update(tailnet_access=True)
        with mock.patch('socket.gethostname', return_value='PC'), mock.patch.object(network.tailnet_address, 'get', return_value='100.64.0.1'):
            serve = {'Host': 'pc.example.ts.net', 'X-Forwarded-For': '100.64.0.2', 'X-Forwarded-Proto': 'https', 'Origin': OTHER_EXTENSION}
            self.assertEqual(self.phone.post('/api/access', headers=serve).status_code, 200)
            self.assertIsNone(extensions.waiting)
            self.assertEqual(self.code_of(self.phone.post('/api/settings', json={}, headers=serve)), 'err_access_local_only')
            self.assertIn(self.phone.post('/api/access', headers={**serve, 'Tailscale-Funnel-Request': '?1'}).status_code, (401, 403))
            direct = {'REMOTE_ADDR': '100.64.0.2', 'HTTP_HOST': '100.64.0.1:5000', 'SERVER_NAME': '100.64.0.1'}
            for place in ({'environ_overrides': direct}, {}):
                response = (self.phone if place else self.client).post('/api/access', headers={'Origin': OTHER_EXTENSION}, **place)
                self.assertEqual(self.code_of(response), 'err_access_extension')

    def test_private_addresses_are_refused(self):
        for url in ('http://127.0.0.1/a', 'http://[::1]/a', 'http://169.254.169.254/', 'http://192.168.0.1/', 'http://2130706433/',
                    'http://[::ffff:127.0.0.1]/', 'file:///etc/passwd', 'ftp://example.com/a', 'http://127.0.0.1:99999/'):
            with self.subTest(url), self.assertRaises(RemoteAddressError):
                check_remote_url(url)


if __name__ == '__main__':
    unittest.main()
