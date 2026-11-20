"""Release configuration guardrails."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import CarryCartApp


class ProductionConfigTests(unittest.TestCase):
    def test_android_updates_and_apks_are_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'static').mkdir()
            for name,data in [('android-update.json',b'{"version_code":4}'),('RPF-EATS-Android-Test.apk',b'PK-test')]:
                (root/'static'/name).write_bytes(data)
            app=CarryCartApp(root=root,demo_enabled=False,production=False)
            for path in ('/static/android-update.json','/static/RPF-EATS-Android-Test.apk'):
                status,_,headers=app.dispatch({'REQUEST_METHOD':'GET','PATH_INFO':path})
                self.assertEqual(status,200)
                self.assertEqual(dict(headers)['Cache-Control'],'no-store')

    def test_old_apk_download_links_redirect_to_rpf_eats(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=CarryCartApp(root=tmp,demo_enabled=False,production=False)
            status,body,headers=app.dispatch({
                'REQUEST_METHOD':'GET','PATH_INFO':'/static/CarryCart-Android-Test.apk'
            })
            self.assertEqual(status,302)
            self.assertEqual(dict(headers)['Location'],'/static/RPF-EATS-Android-Test.apk')
            status2,_,headers2=app.dispatch({
                'REQUEST_METHOD':'GET','PATH_INFO':'/static/RPF-Android-Test.apk'
            })
            self.assertEqual(status2,302)
            self.assertEqual(dict(headers2)['Location'],'/static/RPF-EATS-Android-Test.apk')

    def test_owner_sign_in_assets_are_fresh(self):
        root=Path(__file__).resolve().parents[1]
        html=(root/'static/index.html').read_text(encoding='utf-8')
        js=(root/'static/app.js').read_text(encoding='utf-8')
        self.assertIn('/static/app.js?v=rpf-original-designs-20261120',html)
        self.assertIn("m.type==='login'&&m.role==='owner'",js)
        self.assertIn("get('owner')==='1'",js)
        with tempfile.TemporaryDirectory() as tmp:
            app=CarryCartApp(root=root,demo_enabled=False,production=False)
            status,_,headers=app.dispatch({'REQUEST_METHOD':'GET','PATH_INFO':'/static/app.js'})
            self.assertEqual(status,200)
            self.assertEqual(dict(headers)['Cache-Control'],'no-store')

    def test_android_app_label_is_rpf_eats(self):
        root=Path(__file__).resolve().parents[1]
        text=(root/'android-wrapper/app/src/main/AndroidManifest.xml').read_text(encoding='utf-8')
        self.assertIn('android:label="RPF EATS"',text)

    def test_production_uses_persistent_volume_and_disables_demo(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'application'
            data = Path(temp) / 'persistent-volume'
            root.mkdir()
            with patch.dict(os.environ, {
                'CARRYCART_DATA_DIR': str(data),
                'APP_ENV': 'production',
                'APP_SECRET': 'different-private-test-secret-at-least-32-chars',
                'DEMO_ENABLED': '1',
            }):
                application = CarryCartApp(root=root)
                self.assertEqual(application.instance, data)
                self.assertTrue(application.dbpath.is_file())
                self.assertFalse(application.demo_enabled)
                self.assertFalse(application.demopath.exists())
                status, payload, _ = application.dispatch({
                    'REQUEST_METHOD': 'GET', 'PATH_INFO': '/api/health'
                })
                self.assertEqual((status, payload), (200, {'status': 'ok'}))


if __name__ == '__main__':
    unittest.main()
