"""Focused integration tests against the actual WSGI API and temporary SQLite DBs."""
import io
import json
import os
import tempfile
import unittest
from urllib.parse import urlsplit
from http.cookies import SimpleCookie
from pathlib import Path
from wsgiref.util import setup_testing_defaults
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import CarryCartApp, ApiError

class Client:
    def __init__(self, app):self.app=app;self.cookies={};self.csrf=None
    def request(self, method, path, data=None, *, raw=None, csrf=True):
        body=raw if raw is not None else json.dumps(data or {}).encode()
        env={};setup_testing_defaults(env)
        parsed=urlsplit(path)
        env.update(REQUEST_METHOD=method,PATH_INFO=parsed.path,QUERY_STRING=parsed.query,CONTENT_LENGTH=str(len(body)),CONTENT_TYPE='image/png' if raw else 'application/json',HTTP_HOST='localhost:8000',SERVER_NAME='localhost',REMOTE_ADDR='127.0.0.1', **{'wsgi.input':io.BytesIO(body)})
        if self.cookies:env['HTTP_COOKIE']='; '.join(f'{k}={v}' for k,v in self.cookies.items())
        if csrf and self.csrf:env['HTTP_X_CSRF_TOKEN']=self.csrf
        recorded={}
        def start(status, headers):recorded.update(status=int(status.split()[0]),headers=headers)
        chunks=b''.join(self.app(env,start))
        for name,val in recorded['headers']:
            if name.lower()=='set-cookie':
                c=SimpleCookie();c.load(val)
                for k,m in c.items():
                    if m['max-age']=='0':self.cookies.pop(k,None)
                    else:self.cookies[k]=m.value
        ct=dict((k.lower(),v) for k,v in recorded['headers']).get('content-type','')
        out=json.loads(chunks) if 'application/json' in ct else chunks
        if isinstance(out,dict) and 'csrf' in out:self.csrf=out['csrf']
        return recorded['status'],out
    def get(self,path):return self.request('GET',path)
    def post(self,path,data=None,**kw):return self.request('POST',path,data,**kw)
    def patch(self,path,data):return self.request('PATCH',path,data)
    def login(self,role,email,pwd='correcthorse123',code='24681357'):
        if role=='owner':
            return self.post('/api/auth/owner-code',{'code':code})
        return self.post('/api/auth/login',{'role':role,'email':email,'password':pwd})

class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._owner_env=patch.dict(os.environ,{'RPF_OWNER_LOGIN_CODE':'24681357'})
        self._owner_env.start()
        self.addCleanup(self._owner_env.stop)
        self.app=CarryCartApp(root=self.tmp.name,demo_enabled=False,production=False)
        self.owner=Client(self.app)
        self.assertEqual(self.owner.login('owner','owner@example.com')[0],200)
        self.alice=Client(self.app)
        self.assertEqual(self.alice.post('/api/auth/signup',{'email':'alice@example.com','name':'Alice Smith','password':'password123'})[0],200)
        self.bob=Client(self.app)
        self.assertEqual(self.bob.post('/api/auth/signup',{'email':'bob@example.com','name':'Bob Jones','password':'password123'})[0],200)
        self._create_product()
    def _create_product(self,price=1000,stock=30):
        status,data=self.owner.post('/api/owner/products',dict(title='Local Mangoes',description='Sweet and fresh',category='Produce',owner_label='Market Stall',price_jmd=price,stock=stock,image_url=''))
        self.assertEqual(status,201,data);self.pid=data['id']
    def _order(self,customer=None,**overrides):
        data={'items':[{'product_id':self.pid,'quantity':2}],'service':'marketplace','fulfillment':'delivery','address':'Fictional Lane, Kingston, Jamaica'}
        data.update(overrides)
        return (customer or self.alice).post('/api/orders',data)
    def _driver(self):
        status,data=self.owner.post('/api/owner/drivers',{'name':'Driver Person','email':'driver@example.com','password':'driverpasswd'})
        self.assertEqual(status,201,data);drv=Client(self.app);self.assertEqual(drv.login('driver','driver@example.com','driverpasswd')[0],200)
        return data['id'],drv
    def test_customer_permissions_and_isolation(self):
        self.assertEqual(self.alice.post('/api/owner/drivers',{'name':'Other','email':'x@y.net','password':'password123'})[0],403)
        self.assertEqual(self.bob.patch('/api/owner/settings',{'gps_enabled':True})[0],403)
        st,d=self._order();self.assertEqual(st,201,d)
        self.assertEqual(self.bob.get(f'/api/orders/{d["order_id"]}')[0],403)
        self.assertEqual(self.bob.get('/api/orders')[1]['orders'],[])
        st,d=self.bob.post(f'/api/orders/{d["order_id"]}/cancel',{'reason':'Not mine'})
        self.assertEqual(st,403)
        self.assertEqual(self.owner.get('/api/orders')[0],200)
    def test_pickup_checkout_server_pricing_tax_and_status(self):
        self.assertEqual(self.owner.patch('/api/owner/settings',{'tax_rate':'12.5','flat_delivery_fee':600})[0],200)
        st,pick=self._order(fulfillment='pickup',total=1,subtotal=1,tax=-2)
        self.assertEqual(st,201,pick);self.assertEqual((pick['subtotal'],pick['delivery_fee'],pick['tax'],pick['total']),(2000,0,250,2250))
        self.assertEqual(pick['status'],'preparing_pickup')
        oid=pick['order_id'];self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':1})[0],409)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/payment',{'paid':True})[0],409)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/pickup',{'status':'ready_for_pickup'})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/pickup',{'status':'collected'})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/payment',{'paid':True})[0],200)
        st,delivery=self._order();self.assertEqual(st,201,delivery)
        self.assertEqual((delivery['subtotal'],delivery['delivery_fee'],delivery['tax'],delivery['total']),(2000,600,325,2925))
    def test_shop_for_me_budget_delivery_only_owner_approval(self):
        self.owner.patch('/api/owner/settings',{'shop_service_fee':300})
        st,d=self._order(service='shop_for_me',fulfillment='pickup',budget=2500,funding='company')
        self.assertEqual(st,201,d);oid=d['order_id'];self.assertEqual(d['status'],'awaiting_approval')
        self.assertEqual(d['service_fee'],300)
        self.assertEqual(d['total'],2300)
        st,o=self.alice.get(f'/api/orders/{oid}');self.assertEqual(o['order']['fulfillment'],'delivery')
        self.assertEqual(o['order']['approved_budget'],None)
        self.assertEqual(self.alice.post(f'/api/owner/orders/{oid}/approve',{'approved':True})[0],403)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/approve',{'approved':True})[0],200)
        self.assertEqual(self.alice.post(f'/api/orders/{oid}/budget',{'requested_budget':4000})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/budget',{'approved':True})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/spend',{'actual_spend':4001})[0],409)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/spend',{'actual_spend':3500})[0],200)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'shop_for_me_enabled':False})[0],200)
        self.assertEqual(self._order(service='shop_for_me',budget=2500,funding='company')[0],403)
    def test_delivery_flow_offer_customer_pin_and_proof(self):
        driver_id,drv=self._driver();st,d=self._order();self.assertEqual(st,201,d);oid=d['order_id']
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver_id})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/respond',{'accept':True})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'en_route_pickup'})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'picked_up'})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'out_for_delivery'})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'delivered','pin':'000000'})[0],400)
        pin=self.alice.get(f'/api/orders/{oid}')[1]['order']['delivery_pin']
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'delivered','pin':pin})[0],200)
        self.assertIsNone(self.alice.get(f'/api/orders/{oid}')[1]['order']['delivery_pin'])
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/location',{'lat':18,'lng':-76})[0],403)
    def test_driver_assignment_restrictions(self):
        driver_id,drv=self._driver();st,d=self._order();oid=d['order_id'];self.assertEqual(st,201)
        self.assertEqual(drv.get(f'/api/orders/{oid}')[0],403)
        self.assertEqual(self.alice.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver_id})[0],403)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'assignment_method':'direct','gps_enabled':True})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver_id})[0],200)
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/location',{'lat':18.0,'lng':-76.0})[0],200)
        self.assertEqual(self.alice.get(f'/api/orders/{oid}')[1]['order']['driver_lat'],18.0)
        self.assertEqual(self.bob.get(f'/api/orders/{oid}')[0],403)
    def test_cancel_before_and_after_start_and_restore_status(self):
        drv_id,drv=self._driver();_,data=self._order();oid=data['order_id'];self.assertEqual(self.alice.post(f'/api/orders/{oid}/cancel',{'reason':'Changed my mind'})[0],200)
        self.assertEqual(self.alice.get(f'/api/orders/{oid}')[1]['order']['status'],'cancelled')
        with self.app._conn() as db:self.assertEqual(db.execute('SELECT stock FROM products WHERE id=?',(self.pid,)).fetchone()[0],30)
        _,data=self._order();oid=data['order_id'];self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':drv_id});drv.post(f'/api/driver/orders/{oid}/respond',{'accept':True});drv.post(f'/api/driver/orders/{oid}/status',{'status':'en_route_pickup'});drv.post(f'/api/driver/orders/{oid}/status',{'status':'picked_up'})
        self.assertEqual(self.alice.post(f'/api/orders/{oid}/cancel',{'reason':'Late'})[0],200)
        self.assertEqual(self.alice.get(f'/api/orders/{oid}')[1]['order']['status'],'cancel_requested')
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/cancellation',{'approved':False})[0],200)
        self.assertEqual(self.alice.get(f'/api/orders/{oid}')[1]['order']['status'],'picked_up')
    def test_no_demo_in_production_and_isolation(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ,{'APP_SECRET':'y'*40}):
            prod=CarryCartApp(root=tmp.name,demo_enabled=True,production=True)
        c=Client(prod);self.assertFalse(prod.demo_enabled);self.assertEqual(c.post('/api/demo/login',{'role':'owner'})[0],403)
        with self.assertRaises(ApiError):prod.create_owner('a@b.co','Owner','longpass123','123')
        dem=CarryCartApp(root=self.tmp.name,demo_enabled=True,production=False)
        dc=Client(dem);self.assertEqual(dc.post('/api/demo/login',{'role':'owner'})[0],200)
        self.assertTrue(dc.get('/api/products')[1]['products'])
        self.assertEqual(self.owner.get('/api/products')[1]['products'][0]['title'],'Local Mangoes')
        self.assertNotIn('Local Mangoes',[p['title'] for p in dc.get('/api/products')[1]['products']])
        _,added=dc.post('/api/owner/products',{'title':'Fictional Item','description':'Demo only','category':'Produce','owner_label':'Demo','price_jmd':500,'stock':10,'image_url':''})
        self.assertIsNone(added.get('error'))
        self.assertNotIn('Fictional Item',[p['title'] for p in self.owner.get('/api/products')[1]['products']])
    def test_out_of_stock_requires_customer_approval_and_updates_totals(self):
        driver_id,drv=self._driver()
        _,new=self.owner.post('/api/owner/products',dict(title='Local Guavas',description='Fresh fruit',category='Produce',owner_label='Market Stall',price_jmd=700,stock=20,image_url=''))
        self.owner.patch('/api/owner/settings',{'assignment_method':'direct','out_of_stock_policy':'customer','tax_rate':'10'})
        _,order=self._order(service='shop_for_me',budget=2500,funding='customer')
        oid=order['order_id']
        self.owner.post(f'/api/owner/orders/{oid}/approve',{'approved':True})
        self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver_id})
        drv.post(f'/api/driver/orders/{oid}/status',{'status':'shopping'})
        status,r=drv.post(f'/api/driver/orders/{oid}/issue',{'product_id':self.pid,'note':'Not at the stall'})
        self.assertEqual(status,201,r)
        issue_id=r['issue_id']
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/status',{'status':'picked_up'})[0],409)
        self.assertEqual(self.owner.post(f'/api/orders/{oid}/issues/{issue_id}',{'resolution':'replace','replacement_product_id':new['id']})[0],403)
        self.assertEqual(self.alice.post(f'/api/orders/{oid}/issues/{issue_id}',{'resolution':'replace','replacement_product_id':new['id']})[0],200)
        _,data=self.alice.get(f'/api/orders/{oid}')
        item=data['order']['items'][0]
        self.assertEqual((item['title'],item['status'],item['total']),('Local Guavas','replaced',1400))
        self.assertEqual((data['order']['subtotal'],data['order']['tax'],data['order']['total']),(1400,140,1540))
        self.assertEqual(data['order']['shopping_issues'][0]['status'],'resolved')
        with self.app._conn() as db:
            self.assertEqual(db.execute('SELECT stock FROM products WHERE id=?',(self.pid,)).fetchone()[0],30)
            self.assertEqual(db.execute('SELECT stock FROM products WHERE id=?',(new['id'],)).fetchone()[0],18)

    def test_owner_skip_policy_cannot_skip_only_item(self):
        driver_id,drv=self._driver()
        self.owner.patch('/api/owner/settings',{'assignment_method':'direct','out_of_stock_policy':'skip'})
        _,order=self._order(service='shop_for_me',budget=2500,funding='company')
        oid=order['order_id']
        self.owner.post(f'/api/owner/orders/{oid}/approve',{'approved':True})
        self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver_id})
        drv.post(f'/api/driver/orders/{oid}/status',{'status':'shopping'})
        self.assertEqual(drv.post(f'/api/driver/orders/{oid}/issue',{'product_id':self.pid,'note':'Sold out'})[0],409)

    def test_distance_mode_refuses_fake_route(self):
        self.owner.patch('/api/owner/settings',{'delivery_method':'distance','store_lat':17.99,'store_lng':-76.8,'distance_base_fee':150,'distance_per_km':100})
        with patch.dict(os.environ,{'ROUTING_API_URL':''}):
            self.assertEqual(self._order(lat=18.0,lng=-76.7)[0],409)
    def test_csrf_protection_and_shopping_receipts(self):
        self.assertEqual(self.alice.request('POST','/api/orders',{'items':[]},csrf=False)[0],403)
        drid,driver=self._driver();self.owner.patch('/api/owner/settings',{'assignment_method':'direct'})
        _,d=self._order(service='shop_for_me',budget=3000,funding='customer');oid=d['order_id']
        self.owner.post(f'/api/owner/orders/{oid}/approve',{'approved':True});self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':drid});driver.post(f'/api/driver/orders/{oid}/status',{'status':'shopping'})
        self.assertEqual(driver.post(f'/api/driver/orders/{oid}/status',{'status':'picked_up'})[0],409)
        self.assertEqual(self.bob.get(f'/api/orders/{oid}/receipt')[0],403)
        from PIL import Image
        image_bytes=io.BytesIO()
        Image.new('RGB',(2,2),(230,245,220)).save(image_bytes,format='PNG')
        self.assertEqual(driver.post(f'/api/driver/orders/{oid}/receipt',raw=b'\x89PNG\r\n\x1a\nimagebytes')[0],415)
        self.assertEqual(driver.post(f'/api/driver/orders/{oid}/receipt',raw=image_bytes.getvalue())[0],201)
        self.assertEqual(driver.post(f'/api/driver/orders/{oid}/status',{'status':'picked_up'})[0],200)
        self.assertEqual(self.alice.get(f'/api/orders/{oid}/receipt')[0],200)

if __name__=='__main__':unittest.main()
