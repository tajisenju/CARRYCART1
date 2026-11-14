"""Owner dashboard, customer signup visibility, Shop for Me management and access controls."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp, hash_password, now
from test_carrycart import Client


class OwnerDashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {'RPF_OWNER_LOGIN_CODE': '24681357'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = CarryCartApp(root=self.temp.name, demo_enabled=False, production=False)
        self.owner = Client(self.app)
        status, response = self.owner.post('/api/auth/owner-code', {'code': '24681357'})
        self.assertEqual(status, 200, response)
        self.customer = Client(self.app)
        status, response = self.customer.post('/api/auth/signup', {
            'name': 'New Customer', 'email': 'signup@example.com', 'password': 'customer-password-123'
        })
        self.assertEqual(status, 200, response)
        self.customer_id = response['user']['id']
        status, response = self.owner.post('/api/owner/products', {
            'title': 'Market Groceries', 'description': 'Local market groceries',
            'category': 'Food', 'owner_label': 'RPF EATS',
            'price_jmd': 750, 'stock': 100, 'image_url': ''
        })
        self.assertEqual(status, 201, response)
        self.product_id = response['id']

    def shop_request(self):
        status, response = self.customer.post('/api/orders', {
            'items': [{'product_id': self.product_id, 'quantity': 1}],
            'service': 'shop_for_me', 'fulfillment': 'delivery',
            'address': 'Fictional Place, Kingston, Jamaica',
            'budget': 1000, 'funding': 'company'
        })
        self.assertEqual(status, 201, response)
        return response['order_id']

    def test_owner_dashboard_sees_every_new_signup_and_shop_request(self):
        oid = self.shop_request()
        status, summary = self.owner.get('/api/owner/overview')
        self.assertEqual(status, 200)
        self.assertEqual(summary['customers'], 1)
        self.assertEqual(summary['orders'], 1)
        self.assertEqual(summary['shop_for_me'], 1)
        self.assertEqual(summary['shop_for_me_review'], 1)
        self.assertEqual(summary['recent_signups'][0]['email'], 'signup@example.com')
        self.assertNotIn('password_hash', summary['recent_signups'][0])
        status, queue = self.owner.get('/api/owner/shop-for-me?status=review')
        self.assertEqual(status, 200)
        self.assertEqual([order['id'] for order in queue['orders']], [oid])
        self.assertEqual(queue['total'], 1)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/approve', {'approved': True})[0], 200)
        status, queue = self.owner.get('/api/owner/shop-for-me?status=review')
        self.assertEqual((status, queue['total']), (200, 0))
        status, queue = self.owner.get('/api/owner/shop-for-me?status=active')
        self.assertEqual((status, queue['total']), (200, 1))

    def test_customer_directory_paginated_search_and_details(self):
        # One API signup plus 45 existing registrations to validate all pages,
        # without hashing a new password for each test fixture.
        password = hash_password('test-password')
        with self.app._conn() as db:
            db.executemany('INSERT INTO users(email,name,password_hash,role,created_at) VALUES(?,?,?,?,?)', [
                (f'member{i:02d}@example.com', f'Member {i:02d}', password, 'customer', now())
                for i in range(45)
            ])
        status, page1 = self.owner.get('/api/owner/customers?page=1')
        self.assertEqual(status, 200)
        self.assertEqual((page1['total'],page1['pages'],len(page1['customers'])), (46,2,40))
        status, page2 = self.owner.get('/api/owner/customers?page=2')
        self.assertEqual((status,len(page2['customers'])), (200,6))
        ids = [c['id'] for c in page1['customers']+page2['customers']]
        self.assertEqual(len(set(ids)),46)
        self.assertIn(self.customer_id,ids)
        self.assertFalse(any('password_hash' in c or 'owner_code_hash' in c for c in page1['customers']))
        status, matched = self.owner.get('/api/owner/customers?q=signup%40example.com')
        self.assertEqual((status,matched['total']), (200,1))
        self.assertEqual(matched['customers'][0]['id'],self.customer_id)
        self.shop_request()
        status, details = self.owner.get(f'/api/owner/customers/{self.customer_id}/orders')
        self.assertEqual(status,200)
        self.assertEqual(details['customer']['name'],'New Customer')
        self.assertEqual(details['total'],1)
        self.assertEqual(details['orders'][0]['service'],'shop_for_me')

    def test_private_owner_only_api_and_invalid_filters(self):
        guest=Client(self.app)
        for route in ('/api/owner/overview','/api/owner/customers','/api/owner/shop-for-me',
                      f'/api/owner/customers/{self.customer_id}/orders'):
            self.assertEqual(guest.get(route)[0],401,route)
            self.assertEqual(self.customer.get(route)[0],403,route)
        self.assertEqual(self.owner.get('/api/owner/customers?page=0')[0],400)
        self.assertEqual(self.owner.get('/api/owner/customers?page=abc')[0],400)
        self.assertEqual(self.owner.get('/api/owner/shop-for-me?status=unknown')[0],400)
        self.assertEqual(self.owner.get('/api/owner/shop-for-me?page=-1')[0],400)
        self.assertEqual(self.owner.get('/api/owner/customers/99999/orders')[0],404)

    def test_customer_has_only_own_orders_while_owner_sees_all(self):
        other=Client(self.app)
        _, info=other.post('/api/auth/signup',{'name':'Another Customer',
                    'email':'other@example.com','password':'test-password-123'})
        self.shop_request()
        self.assertEqual(self.customer.get('/api/orders')[1]['orders'][0]['customer_id'],self.customer_id)
        self.assertEqual(other.get('/api/orders')[1]['orders'],[])
        summary=self.owner.get('/api/owner/overview')[1]
        self.assertEqual(summary['customers'],2)
        self.assertEqual(self.owner.get(f"/api/owner/customers/{info['user']['id']}/orders")[1]['total'],0)


if __name__=='__main__':
    unittest.main()
