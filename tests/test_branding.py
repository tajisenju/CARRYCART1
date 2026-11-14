"""Owner Studio app-branding API and dynamic Android/PWA icon tests."""
import io
import os
from unittest.mock import patch
import json
import tempfile
import unittest

from PIL import Image
from app import CarryCartApp
from test_carrycart import Client


class BrandingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self._owner_env=patch.dict(os.environ,{"RPF_OWNER_LOGIN_CODE":"24681357"})
        self._owner_env.start()
        self.addCleanup(self._owner_env.stop)
        self.app = CarryCartApp(root=self.temp.name, demo_enabled=False, production=False)
        self.owner = Client(self.app)
        status, _ = self.owner.login("owner", "owner@example.com")
        self.assertEqual(status, 200)

    @staticmethod
    def png():
        out = io.BytesIO()
        Image.new("RGB", (256, 256), (240, 30, 40)).save(out, "PNG")
        return out.getvalue()

    def test_branding_publish_changes_manifest_and_square_app_icon(self):
        status, uploaded = self.owner.post("/api/owner/upload", raw=self.png())
        self.assertEqual(status, 201)
        source = uploaded["url"]
        status, updated = self.owner.patch("/api/owner/settings", {
            "business_name": "RPF EATS Custom", "logo_url": source, "app_icon_url": source
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["settings"]["app_icon_url"], source)
        guest = Client(self.app)
        status, manifest = guest.get("/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(manifest)["short_name"], "RPF EATS Custom")
        self.assertTrue(json.loads(manifest)["icons"][0]["src"].startswith("/app-icon/192.png?v="))
        status, image = guest.get("/app-icon/512.png")
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(image)) as result:
            self.assertEqual(result.size, (512, 512))
            self.assertEqual(result.format, "PNG")
            self.assertEqual(result.getpixel((256, 256)), (240, 30, 40))

    def test_logo_fallback_and_default_icon(self):
        guest = Client(self.app)
        status, raw = guest.get("/app-icon/192.png")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        status, photo = self.owner.post("/api/owner/upload", raw=self.png())
        self.assertEqual(status, 201)
        self.assertEqual(self.owner.patch("/api/owner/settings", {"logo_url": photo["url"]})[0], 200)
        status, icon = guest.get("/app-icon/192.png")
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(icon)) as rendered:
            self.assertEqual(rendered.getpixel((96, 96)), (240, 30, 40))

    def test_existing_default_brand_is_renamed_without_touching_custom_names(self):
        import json
        with self.app._conn() as db:
            db.execute("UPDATE settings SET value=? WHERE name='business_name'",(json.dumps('CarryCart'),))
        self.app._init_db(self.app.dbpath)
        with self.app._conn() as db:
            self.assertEqual(self.app._settings(db)['business_name'], 'RPF EATS')
            db.execute("UPDATE settings SET value=? WHERE name='business_name'",(json.dumps('My Own Brand'),))
        self.app._init_db(self.app.dbpath)
        with self.app._conn() as db:
            self.assertEqual(self.app._settings(db)['business_name'], 'My Own Brand')

    def test_invalid_or_foreign_icon_url_rejected(self):
        self.assertEqual(self.owner.patch("/api/owner/settings", {"app_icon_url": "https://other.example/icon.png"})[0], 400)
        self.assertEqual(self.owner.patch("/api/owner/settings", {"app_icon_url": "/media/public/../../a.png"})[0], 400)

    def test_branding_changes_are_owner_only(self):
        guest = Client(self.app)
        code, _ = guest.patch("/api/owner/settings", {"app_icon_url": ""})
        self.assertIn(code, (401, 403))
        code, _ = guest.post("/api/owner/upload", raw=self.png())
        self.assertIn(code, (401, 403))


if __name__ == "__main__":
    unittest.main()
