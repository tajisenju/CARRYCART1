"""Production HTTPS, same-origin WebView sessions and CSRF contract."""
import io
import json
import os
import tempfile
import time
import unittest
from http.cookies import SimpleCookie
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from app import CarryCartApp


class ProductionTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment = patch.dict(os.environ, {
            'APP_SECRET': 'production-transport-test-secret-at-least-32-characters',
            'RPF_OWNER_LOGIN_CODE': '24681357',
            'CARRYCART_DATA_DIR': self.temp.name,
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.app = CarryCartApp(root=self.temp.name, production=True)
        self.cookie = ''
        self.csrf = ''

    def request(self, method, path, data=None, *, origin='https://shop.example', csrf=True, extra=None):
        body = json.dumps(data or {}).encode()
        env = {}
        setup_testing_defaults(env)
        env.update(REQUEST_METHOD=method, PATH_INFO=path, HTTP_HOST='shop.example',
                   CONTENT_LENGTH=str(len(body)), CONTENT_TYPE='application/json',
                   HTTP_COOKIE=self.cookie, REMOTE_ADDR='127.0.0.1',
                   **{'wsgi.input': io.BytesIO(body)})
        # The external client is HTTPS even when the reverse proxy uses HTTP.
        if origin is not None:
            env['HTTP_ORIGIN'] = origin
        if csrf:
            env['HTTP_X_CSRF_TOKEN'] = self.csrf
        if extra:
            env.update(extra)
        recorded = {}
        def start(status, headers):
            recorded.update(status=int(status.split()[0]), headers=headers)
        payload = json.loads(b''.join(self.app(env, start)))
        if 'csrf' in payload:
            self.csrf = payload['csrf'] or ''
        for name, value in recorded['headers']:
            if name.lower() == 'set-cookie':
                cookie = SimpleCookie()
                cookie.load(value)
                if 'sid' in cookie and cookie['sid']['max-age'] != '0':
                    self.cookie = 'sid=' + cookie['sid'].value
        return recorded['status'], payload, recorded['headers']

    def login(self):
        status, payload, headers = self.request('POST', '/api/auth/owner-code', {'code':'24681357'})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload['user']['role'], 'owner')
        return headers

    def test_https_code_only_login_sets_secure_first_party_cookie_and_survives_restart(self):
        headers = self.login()
        session = next(value for name, value in headers if name == 'Set-Cookie' and value.startswith('sid='))
        self.assertIn('; Secure', session)
        self.assertIn('; HttpOnly', session)
        self.assertIn('; SameSite=Lax', session)
        self.assertIn('; Path=/', session)
        self.assertNotIn('Domain=', session)
        self.assertIn('; Max-Age=604800', session)
        self.app = CarryCartApp(root=self.temp.name, production=True)
        status, payload, _ = self.request('GET', '/api/me', origin=None)
        self.assertEqual(status, 200)
        self.assertEqual(payload['user']['role'], 'owner')
        self.assertTrue(payload['csrf'])
        status, payload, _ = self.request('PATCH', '/api/owner/settings', {'tagline':'Still connected'})
        self.assertEqual(status, 200, payload)

    def test_csrf_rejection_is_json_and_does_not_mutate_settings(self):
        self.login()
        for csrf in (False, True):
            if csrf:
                self.csrf = 'stale-token'
            status, payload, headers = self.request('PATCH', '/api/owner/settings', {'business_name':'Wrong'}, csrf=csrf)
            self.assertEqual(status, 403)
            self.assertEqual(payload['error'], 'Invalid session token. Refresh and try again.')
            self.assertIn(('Content-Type','application/json; charset=utf-8'), headers)
        _, config, _ = self.request('GET', '/api/config')
        self.assertEqual(config['settings']['business_name'], 'RPF EATS')

    def test_expired_session_requires_sign_in_and_never_erases_owner(self):
        self.login()
        with self.app._conn() as db:
            db.execute('UPDATE sessions SET expires_at=?', (int(time.time()) - 1,))
        status, payload, _ = self.request('GET', '/api/me')
        self.assertEqual(status, 200)
        self.assertIsNone(payload['user'])
        self.assertIsNone(payload['csrf'])
        self.assertEqual(self.request('GET', '/api/owner/overview')[0], 401)
        self.login()

    def test_origin_accepts_https_default_port_and_case_without_cors(self):
        for origin in ('https://shop.example', 'https://SHOP.EXAMPLE:443'):
            status, payload, headers = self.request('POST', '/api/auth/owner-code', {'code':'24681357'}, origin=origin)
            self.assertEqual(status, 200, payload)
            self.assertFalse(any(name.lower().startswith('access-control-') for name, _ in headers))
            self.assertIn(('Cache-Control', 'no-store'), headers)
            self.assertIn(('Strict-Transport-Security', 'max-age=31536000; includeSubDomains'), headers)

    def test_origin_rejects_foreign_http_null_malformed_and_forwarded_spoof(self):
        origins = ('http://shop.example', 'https://other.example', 'null',
                   'https://shop.example:444', 'https://user@shop.example',
                   'https://shop.example/path', 'https://shop.example:invalid')
        for origin in origins:
            with self.subTest(origin=origin):
                status, payload, _ = self.request('POST', '/api/auth/owner-code', {'code':'24681357'}, origin=origin,
                    extra={'HTTP_X_FORWARDED_HOST':'other.example', 'HTTP_X_FORWARDED_PROTO':'http'})
                self.assertEqual(status, 403, payload)
                self.assertEqual(payload['error'], 'Cross-site requests are not permitted.')

    def test_fetch_without_origin_still_requires_session_and_csrf(self):
        self.login()
        status, payload, _ = self.request('PATCH', '/api/owner/settings', {'tagline':'Native client'}, origin=None)
        self.assertEqual(status, 200, payload)
        self.assertEqual(self.request('PATCH', '/api/owner/settings', {'tagline':'Blocked'}, origin=None, csrf=False)[0], 403)


if __name__ == '__main__':
    unittest.main()
