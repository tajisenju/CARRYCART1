"""Editing archived products must preserve visibility and existing order lines."""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp
from test_carrycart import Client


class CatalogVisibilityTests(unittest.TestCase):
    def test_archived_product_edit_keeps_it_hidden_and_preserves_order_history(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{'CARRYCART_DATA_DIR':temp,'RPF_OWNER_LOGIN_CODE':'24681357'}):
            app=CarryCartApp(root=temp,demo_enabled=False,production=False)
            owner=Client(app)
            self.assertEqual(owner.post('/api/auth/owner-code',{'code':'24681357'})[0],200)
            status,created=owner.post('/api/owner/products',{'title':'Market Mango','description':'Fresh fruit','category':'Produce','owner_label':'Local seller','price_jmd':150,'stock':10,'image_url':''})
            self.assertEqual(status,201,created)
            product_id=created['id']
            customer=Client(app)
            self.assertEqual(customer.post('/api/auth/signup',{'name':'Test Customer','email':'customer@example.com','password':'customer-pass-123'})[0],200)
            status,order=customer.post('/api/orders',{'items':[{'product_id':product_id,'quantity':2}],'service':'marketplace','fulfillment':'pickup'})
            self.assertEqual(status,201,order)
            self.assertEqual(owner.request('DELETE',f'/api/owner/products/{product_id}',{})[0],200)
            self.assertEqual(owner.patch(f'/api/owner/products/{product_id}',{'title':'Renamed Mango'})[0],200)
            self.assertEqual(customer.get('/api/products')[1]['products'],[])
            archived=next(row for row in owner.get('/api/owner/products')[1]['products'] if row['id']==product_id)
            self.assertEqual(archived['active'],0)
            self.assertEqual(archived['title'],'Renamed Mango')
            history=customer.get(f'/api/orders/{order["order_id"]}')[1]['order']
            self.assertEqual(history['items'][0]['title'],'Market Mango')
            self.assertEqual(history['items'][0]['quantity'],2)
            self.assertEqual(history['subtotal'],300)


if __name__=='__main__':unittest.main()
