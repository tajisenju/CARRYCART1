"""Customer/password and private Owner code-only authentication."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp
from test_carrycart import Client

TEST_OWNER_CODE = "24681357"  # Test fixture, never a production secret.


class OwnerCodeLoginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment = patch.dict(os.environ, {"RPF_OWNER_LOGIN_CODE": TEST_OWNER_CODE})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.app = CarryCartApp(root=self.temp.name, demo_enabled=False, production=False)

    def test_private_owner_provisioned_and_code_only(self):
        with self.app._conn() as db:
            owners = db.execute("SELECT * FROM users WHERE role='owner'").fetchall()
        self.assertEqual(len(owners), 1)
        self.assertNotIn(TEST_OWNER_CODE, str(dict(owners[0])))
        client = Client(self.app)
        code, payload = client.post("/api/auth/owner-code", {"code": TEST_OWNER_CODE})
        self.assertEqual(code, 200, payload)
        self.assertEqual(payload["user"]["role"], "owner")
        code, me = client.get("/api/me")
        self.assertEqual(code, 200)
        self.assertEqual(me["user"]["role"], "owner")
        status, products = client.get("/api/owner/products")
        self.assertEqual(status, 200)
        self.assertIn("products", products)

    def test_public_owner_password_login_is_forbidden(self):
        client = Client(self.app)
        status, _ = client.post("/api/auth/login", {
            "role": "owner", "email": "owner@rpf-eats.invalid",
            "password": "anything", "owner_code": TEST_OWNER_CODE,
        })
        self.assertEqual(status, 400)

    def test_customers_still_register_and_sign_in_with_email_password(self):
        client = Client(self.app)
        status, payload = client.post("/api/auth/signup", {
            "name": "Jane Customer", "email": "jane@example.com", "password": "customer-secret-123",
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["user"]["role"], "customer")
        client = Client(self.app)
        status, payload = client.post("/api/auth/login", {
            "role": "customer", "email": "jane@example.com", "password": "customer-secret-123",
        })
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["user"]["role"], "customer")

    def test_lockout_persists_across_restart_and_expires(self):
        attacker = Client(self.app)
        for attempt in range(5):
            status, _ = attacker.post("/api/auth/owner-code", {"code": "00000000"})
            self.assertEqual(status, 429 if attempt == 4 else 401)
        valid = Client(self.app)
        self.assertEqual(valid.post("/api/auth/owner-code", {"code": TEST_OWNER_CODE})[0], 429)
        second_app = CarryCartApp(root=self.temp.name, demo_enabled=False, production=False)
        self.assertEqual(Client(second_app).post("/api/auth/owner-code", {"code": TEST_OWNER_CODE})[0], 429)
        with second_app._conn() as db:
            db.execute("UPDATE owner_code_attempts SET locked_until=0, window_start=0, failures=0 WHERE id=1")
        self.assertEqual(Client(second_app).post("/api/auth/owner-code", {"code": TEST_OWNER_CODE})[0], 200)

    def test_existing_owner_can_migrate_without_changing_account_id(self):
        with self.app._conn() as db:
            original = db.execute("SELECT id FROM users WHERE role='owner'").fetchone()[0]
            db.execute("UPDATE users SET owner_code_hash='old-password-hash' WHERE id=?", (original,))
        self.app._configure_private_owner()
        with self.app._conn() as db:
            owner = db.execute("SELECT id,owner_code_hash FROM users WHERE role='owner'").fetchone()
        self.assertEqual(owner["id"], original)
        self.assertNotIn(TEST_OWNER_CODE, owner["owner_code_hash"])
        self.assertEqual(Client(self.app).post("/api/auth/owner-code", {"code": TEST_OWNER_CODE})[0], 200)


if __name__ == "__main__":
    unittest.main()
