"""Updates stay disabled until both official stores are explicitly published."""
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp


GOOGLE='https://play.google.com/store/apps/details?id=com.carrycart.mobile'
APPLE='https://apps.apple.com/us/app/rpf-eats/id1234567890'


class AppUpdatesPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment=patch.dict(os.environ,{
            'CARRYCART_DATA_DIR':self.temp.name,
            'RPF_GOOGLE_PLAY_URL':'','RPF_APP_STORE_URL':'','RPF_STORES_PUBLISHED':'',
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.app=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)

    def status(self,**config):
        with patch.dict(os.environ,config):
            recorded={}
            def start(status,headers):recorded.update(status=status,headers=dict(headers))
            body=b''.join(self.app({'REQUEST_METHOD':'GET','PATH_INFO':'/api/app-updates','wsgi.input':io.BytesIO()},start))
        self.assertEqual(recorded['status'],'200 OK')
        self.assertEqual(recorded['headers']['Cache-Control'],'no-store')
        return json.loads(body)

    def test_default_is_public_but_disabled(self):
        self.assertEqual(self.status(),{'enabled':False,'google_play_url':None,'app_store_url':None})

    def test_both_valid_store_urls_without_explicit_publication_stay_disabled(self):
        status=self.status(RPF_GOOGLE_PLAY_URL=GOOGLE,RPF_APP_STORE_URL=APPLE)
        self.assertFalse(status['enabled'])
        self.assertEqual(status['google_play_url'],GOOGLE)
        self.assertEqual(status['app_store_url'],'https://apps.apple.com/app/id1234567890')

    def test_one_missing_store_stays_disabled_even_with_publication_flag(self):
        self.assertFalse(self.status(RPF_GOOGLE_PLAY_URL=GOOGLE,RPF_STORES_PUBLISHED='1')['enabled'])
        self.assertFalse(self.status(RPF_APP_STORE_URL=APPLE,RPF_STORES_PUBLISHED='1')['enabled'])
        self.assertFalse(self.status(RPF_STORES_PUBLISHED='1')['enabled'])

    def test_both_valid_urls_and_only_explicit_true_flags_enable(self):
        for flag in ('1','true',' TRUE '):
            with self.subTest(flag=flag):
                self.assertTrue(self.status(RPF_GOOGLE_PLAY_URL=GOOGLE,RPF_APP_STORE_URL=APPLE,RPF_STORES_PUBLISHED=flag)['enabled'])
        for flag in ('','0','false','yes','published'):
            with self.subTest(flag=flag):
                self.assertFalse(self.status(RPF_GOOGLE_PLAY_URL=GOOGLE,RPF_APP_STORE_URL=APPLE,RPF_STORES_PUBLISHED=flag)['enabled'])

    def test_google_url_must_be_the_exact_official_package_listing(self):
        invalid=(
            'http://play.google.com/store/apps/details?id=com.carrycart.mobile',
            'https://play.google.com.evil.test/store/apps/details?id=com.carrycart.mobile',
            'https://user@play.google.com/store/apps/details?id=com.carrycart.mobile',
            'https://play.google.com/store/apps/details?id=com.other.app',
            GOOGLE+'&id=com.other.app',
            'https://play.google.com:444/store/apps/details?id=com.carrycart.mobile',
            'https://play.google.com/store/apps/details/com.carrycart.mobile',
        )
        for url in invalid:
            with self.subTest(url=url):
                status=self.status(RPF_GOOGLE_PLAY_URL=url,RPF_APP_STORE_URL=APPLE,RPF_STORES_PUBLISHED='1')
                self.assertFalse(status['enabled'])
                self.assertIsNone(status['google_play_url'])

    def test_apple_url_must_be_an_official_numeric_app_listing(self):
        invalid=(
            'http://apps.apple.com/us/app/rpf-eats/id1234567890',
            'https://apps.apple.com.evil.test/us/app/rpf-eats/id1234567890',
            'https://user@apps.apple.com/us/app/rpf-eats/id1234567890',
            'https://apps.apple.com/us/app/rpf-eats/idnotanumber',
            'https://apps.apple.com/us/app/rpf-eats/id0',
            'https://apps.apple.com/us/app/rpf-eats/id1234567890/extra',
            'https://apps.apple.com:invalid/us/app/rpf-eats/id1234567890',
        )
        for url in invalid:
            with self.subTest(url=url):
                status=self.status(RPF_GOOGLE_PLAY_URL=GOOGLE,RPF_APP_STORE_URL=url,RPF_STORES_PUBLISHED='true')
                self.assertFalse(status['enabled'])
                self.assertIsNone(status['app_store_url'])


if __name__=='__main__':unittest.main()
