"""Owner reports, public contact settings, delivery availability and real coupons."""
import datetime as dt
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import CarryCartApp
from test_carrycart import Client


class OwnerOperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.environment=patch.dict(os.environ,{'CARRYCART_DATA_DIR':self.temp.name,'RPF_OWNER_LOGIN_CODE':'24681357'})
        self.environment.start();self.addCleanup(self.environment.stop)
        self.app=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)
        self.owner=Client(self.app);self.customer=Client(self.app)
        self.assertEqual(self.owner.post('/api/auth/owner-code',{'code':'24681357'})[0],200)
        self.assertEqual(self.customer.post('/api/auth/signup',{'name':'Customer One','email':'customer@example.com','password':'customer-pass-123'})[0],200)
        status,product=self.owner.post('/api/owner/products',{'title':'Market Mango','description':'Fresh fruit','category':'Produce','owner_label':'Local seller','price_jmd':1000,'stock':1000,'image_url':''})
        self.assertEqual(status,201,product);self.pid=product['id']

    def order(self,**overrides):
        data={'items':[{'product_id':self.pid,'quantity':2}],'service':'marketplace','fulfillment':'delivery','address':'Fictional Lane, Kingston'}
        data.update(overrides)
        return self.customer.post('/api/orders',data)

    def coupon(self,code='SAVE',kind='fixed',value=300,**other):
        status,payload=self.owner.post('/api/owner/coupons',{'code':code,'kind':kind,'value':value,**other})
        self.assertEqual(status,201,payload)
        return payload['coupon']

    def test_reports_use_real_paid_order_totals_and_complete_utc_date_series(self):
        today=dt.datetime.now(dt.timezone.utc).date()
        orders=[]
        for fulfillment in ('delivery','pickup','pickup','delivery'):
            status,order=self.order(fulfillment=fulfillment)
            self.assertEqual(status,201,order);orders.append(order)
        with self.app._conn() as db:
            for order,age,paid in zip(orders,(0,0,1,31),(True,False,True,True)):
                db.execute('UPDATE orders SET created_at=?,payment_status=?,status=? WHERE id=?',
                    ((today-dt.timedelta(days=age)).isoformat()+'T12:00:00+00:00','paid' if paid else 'unpaid','delivered',order['order_id']))
        status,report=self.owner.get('/api/owner/reports?period=today')
        self.assertEqual(status,200,report)
        self.assertEqual(report['timezone'],'UTC')
        self.assertEqual(report['totals']['orders'],2)
        self.assertEqual(report['totals']['paid_revenue_jmd'],orders[0]['total'])
        self.assertEqual((report['totals']['deliveries'],report['totals']['pickups']),(1,1))
        self.assertEqual(report['daily'][0]['date'],today.isoformat())
        for period in ('7','30'):
            status,report=self.owner.get('/api/owner/reports?period='+period)
            self.assertEqual(status,200)
            self.assertEqual(len(report['daily']),int(period))
            self.assertEqual(report['totals']['orders'],3)
            self.assertEqual(report['totals']['paid_revenue_jmd'],orders[0]['total']+orders[2]['total'])
            self.assertEqual(sum(row['orders'] for row in report['daily']),report['totals']['orders'])
            self.assertEqual(sum(row['paid_revenue_jmd'] for row in report['daily']),report['totals']['paid_revenue_jmd'])
        self.assertEqual(self.owner.get('/api/owner/reports?period=365')[0],400)
        self.assertEqual(Client(self.app).get('/api/owner/reports')[0],401)
        self.assertEqual(self.customer.get('/api/owner/reports')[0],403)

    def test_contacts_are_optional_validated_public_and_owner_only(self):
        settings=self.customer.get('/api/config')[1]['settings']
        self.assertEqual(settings['business_contact_email'],'');self.assertEqual(settings['business_contact_phone'],'')
        self.assertEqual(self.owner.patch('/api/owner/settings',{'business_contact_email':'hello@example.com','business_contact_phone':'+1 (876) 555-0123'})[0],200)
        settings=Client(self.app).get('/api/config')[1]['settings']
        self.assertEqual(settings['business_contact_email'],'hello@example.com')
        self.assertEqual(settings['business_contact_phone'],'+1 (876) 555-0123')
        for invalid in ({'business_contact_email':'not-an-email'},{'business_contact_phone':'javascript:alert(1)'},{'business_contact_phone':'123'},{'delivery_enabled':'false'}):
            self.assertEqual(self.owner.patch('/api/owner/settings',invalid)[0],400)
        self.assertEqual(self.customer.patch('/api/owner/settings',{'business_contact_email':'other@example.com'})[0],403)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'business_contact_email':'','business_contact_phone':''})[0],200)

    def test_delivery_switch_blocks_only_new_delivery_orders(self):
        status,existing=self.order();self.assertEqual(status,201,existing)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'delivery_enabled':False})[0],200)
        self.assertEqual(self.order()[0],403)
        self.assertEqual(self.order(service='shop_for_me',budget=2500,funding='company')[0],403)
        self.assertEqual(self.order(fulfillment='pickup')[0],201)
        status,history=self.customer.get('/api/orders/'+str(existing['order_id']))
        self.assertEqual(status,200);self.assertEqual(history['order']['status'],existing['status'])
        self.assertEqual(history['order']['total'],existing['total'])
        self.assertEqual(self.owner.patch('/api/owner/settings',{'delivery_enabled':True})[0],200)
        self.assertEqual(self.order()[0],201)

    def test_fixed_coupon_preview_and_checkout_reprice_on_server_and_snapshot_amount(self):
        coupon=self.coupon(code='save300')
        self.assertEqual(coupon['code'],'SAVE300');self.assertIs(coupon['active'],True)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'tax_rate':'10','flat_delivery_fee':400,'shop_service_fee':100})[0],200)
        status,preview=self.customer.post('/api/coupons/validate',{'code':' save300 ','items':[{'product_id':self.pid,'quantity':2}]})
        self.assertEqual((status,preview['subtotal_jmd'],preview['discount_jmd']),(200,2000,300))
        status,order=self.order(coupon_code='save300',discount_jmd=999999,total=1)
        self.assertEqual(status,201,order)
        self.assertEqual((order['subtotal'],order['discount_jmd'],order['delivery_fee'],order['tax'],order['total']),(2000,300,400,210,2310))
        self.assertEqual(self.owner.patch('/api/owner/coupons/'+str(coupon['id']),{'active':False})[0],200)
        self.assertEqual(self.order(coupon_code='SAVE300')[0],409)
        saved=self.customer.get('/api/orders/'+str(order['order_id']))[1]['order']
        self.assertEqual((saved['coupon_code'],saved['discount_jmd'],saved['total']),('SAVE300',300,2310))

    def test_percentage_rounding_fixed_caps_and_fees_remain_unchanged(self):
        self.assertEqual(self.owner.patch('/api/owner/products/'+str(self.pid),{'price_jmd':101})[0],200)
        self.coupon(code='HALF',kind='percent',value=50)
        status,order=self.order(items=[{'product_id':self.pid,'quantity':1}],coupon_code='half',fulfillment='pickup')
        self.assertEqual((status,order['discount_jmd'],order['total']),(201,51,50))
        self.coupon(code='ALL',value=10000)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'flat_delivery_fee':400,'shop_service_fee':100})[0],200)
        status,order=self.order(service='shop_for_me',budget=1000,funding='company',items=[{'product_id':self.pid,'quantity':1}],coupon_code='ALL')
        self.assertEqual((status,order['discount_jmd'],order['delivery_fee'],order['service_fee'],order['total']),(201,101,400,100,500))

    def test_coupon_management_validates_scope_minimums_and_immutable_definitions(self):
        coupon=self.coupon(code='MINIMUM',min_subtotal_jmd=3000)
        self.assertEqual(self.order(coupon_code='MINIMUM')[0],409)
        self.assertEqual(self.order(coupon_code='UNKNOWN')[0],409)
        self.assertEqual(self.owner.post('/api/owner/coupons',{'code':'minimum','kind':'fixed','value':1})[0],409)
        for data in ({'code':'bad code','kind':'fixed','value':1},{'code':'BAD','kind':'percent','value':101},{'code':'BAD','kind':'fixed','value':True},{'code':'BAD','kind':'fixed','value':1,'active':1}):
            self.assertEqual(self.owner.post('/api/owner/coupons',data)[0],400)
        self.assertEqual(self.owner.patch('/api/owner/coupons/'+str(coupon['id']),{'value':900})[0],400)
        self.assertEqual(self.customer.get('/api/owner/coupons')[0],403)
        self.assertEqual(Client(self.app).get('/api/owner/coupons')[0],401)
        self.assertEqual(self.customer.post('/api/owner/coupons',{'code':'HACK','kind':'fixed','value':1})[0],403)
        self.assertEqual(self.owner.post('/api/coupons/validate',{'code':'MINIMUM','items':[{'product_id':self.pid,'quantity':4}]})[0],403)
        self.assertEqual(self.owner.patch('/api/owner/coupons/'+str(coupon['id']),{'active':False})[0],200)
        self.assertEqual(self.owner.patch('/api/owner/coupons/'+str(coupon['id']),{'active':True})[0],200)
        self.assertEqual(self.order(coupon_code='minimum',items=[{'product_id':self.pid,'quantity':3}])[0],201)

    def test_additive_order_migration_keeps_customers_orders_and_existing_totals(self):
        status,order=self.order();self.assertEqual(status,201,order)
        with self.app._conn() as db:
            owner_id=db.execute("SELECT id FROM users WHERE role='owner'").fetchone()[0]
            customer_count=db.execute("SELECT COUNT(*) FROM users WHERE role='customer'").fetchone()[0]
            db.execute('ALTER TABLE orders DROP COLUMN coupon_code')
            db.execute('ALTER TABLE orders DROP COLUMN discount_jmd')
        migrated=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)
        with migrated._conn() as db:
            stored=db.execute('SELECT * FROM orders WHERE id=?',(order['order_id'],)).fetchone()
            self.assertEqual((stored['coupon_code'],stored['discount_jmd'],stored['total']),('',0,order['total']))
            self.assertEqual(db.execute("SELECT id FROM users WHERE role='owner'").fetchone()[0],owner_id)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM users WHERE role='customer'").fetchone()[0],customer_count)

    def test_remember_me_changes_only_customer_driver_cookie_persistence(self):
        self.assertEqual(self.owner.post('/api/owner/drivers',{'name':'Driver One','email':'driver@example.com','password':'driver-pass-123'})[0],201)
        def request(path,data):
            body=json.dumps(data).encode();recorded={}
            def start(status,headers):recorded.update(status=int(status.split()[0]),headers=headers)
            payload=json.loads(b''.join(self.app({'REQUEST_METHOD':'POST','PATH_INFO':path,'CONTENT_TYPE':'application/json','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body)},start)))
            return recorded['status'],payload,recorded['headers']
        for role,password in (('customer','customer-pass-123'),('driver','driver-pass-123')):
            for remember in (False,True,None):
                with self.subTest(role=role,remember=remember):
                    data={'role':role,'email':role+'@example.com','password':password}
                    if remember is not None:data['remember']=remember
                    status,payload,headers=request('/api/auth/login',data)
                    self.assertEqual(status,200,payload)
                    cookie=next(value for name,value in headers if name=='Set-Cookie' and value.startswith('sid='))
                    self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Lax',cookie)
                    self.assertEqual('Max-Age=604800' in cookie,remember is not False)
                    self.assertNotIn('Expires=',cookie)
        self.assertEqual(request('/api/auth/login',{'role':'customer','email':'customer@example.com','password':'customer-pass-123','remember':'false'})[0],400)
        status,payload,headers=request('/api/auth/owner-code',{'code':'24681357','remember':False})
        self.assertEqual(status,200,payload)
        cookie=next(value for name,value in headers if name=='Set-Cookie' and value.startswith('sid='))
        self.assertIn('Max-Age=604800',cookie)

    def test_public_deals_expose_only_active_coupon_definitions(self):
        self.coupon(code='PUBLIC',kind='percent',value=10,min_subtotal_jmd=1000)
        self.coupon(code='ARCHIVED',active=False)
        status,payload=Client(self.app).get('/api/coupons')
        self.assertEqual(status,200,payload)
        self.assertEqual(payload['coupons'],[{'code':'PUBLIC','kind':'percent','value':10,'min_subtotal_jmd':1000}])

    def test_overview_delivery_metric_counts_orders_beyond_the_recent_list(self):
        status,order=self.order();self.assertEqual(status,201,order)
        with self.app._conn() as db:
            db.execute("UPDATE orders SET status='out_for_delivery' WHERE id=?",(order['order_id'],))
            columns=[row[1] for row in db.execute('PRAGMA table_info(orders)') if row[1]!='id']
            names=','.join(columns)
            for _ in range(150):db.execute('INSERT INTO orders('+names+') SELECT '+names+' FROM orders WHERE id=?',(order['order_id'],))
        overview=self.owner.get('/api/owner/overview')[1]
        self.assertEqual(overview['out_for_delivery'],151)
        self.assertEqual(overview['active_drivers'],0)
        self.assertEqual(len(self.owner.get('/api/orders')[1]['orders']),150)

    def test_shopping_shortage_caps_snapshot_discount_to_remaining_merchandise(self):
        status,cheap=self.owner.post('/api/owner/products',{'title':'Small Guava','description':'Small fruit','category':'Produce','owner_label':'Local seller','price_jmd':100,'stock':10,'image_url':''})
        self.assertEqual(status,201,cheap)
        self.coupon(code='LARGE',value=1500)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'tax_rate':'10','flat_delivery_fee':200,'assignment_method':'direct','out_of_stock_policy':'customer'})[0],200)
        status,order=self.order(service='shop_for_me',budget=2000,funding='company',coupon_code='LARGE',items=[{'product_id':self.pid,'quantity':1},{'product_id':cheap['id'],'quantity':1}])
        self.assertEqual(status,201,order)
        self.assertEqual((order['discount_jmd'],order['tax'],order['total']),(1100,20,220))
        status,driver=self.owner.post('/api/owner/drivers',{'name':'Driver One','email':'driver@example.com','password':'driver-pass-123'})
        self.assertEqual(status,201,driver);driver_client=Client(self.app)
        self.assertEqual(driver_client.post('/api/auth/login',{'role':'driver','email':'driver@example.com','password':'driver-pass-123'})[0],200)
        oid=order['order_id']
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/approve',{'approved':True})[0],200)
        self.assertEqual(self.owner.post(f'/api/owner/orders/{oid}/assign',{'driver_id':driver['id']})[0],200)
        self.assertEqual(driver_client.post(f'/api/driver/orders/{oid}/status',{'status':'shopping'})[0],200)
        status,issue=driver_client.post(f'/api/driver/orders/{oid}/issue',{'product_id':self.pid,'note':'Unavailable'})
        self.assertEqual(status,201,issue)
        self.assertEqual(self.customer.post(f'/api/orders/{oid}/issues/{issue["issue_id"]}',{'resolution':'skip'})[0],200)
        saved=self.customer.get(f'/api/orders/{oid}')[1]['order']
        self.assertEqual((saved['subtotal'],saved['discount_jmd'],saved['tax'],saved['total']),(100,100,20,220))

    def test_original_design_logo_flag_preserves_custom_art_and_is_owner_only(self):
        logo='/media/public/'+'a'*40+'.png';icon='/media/public/'+'b'*40+'.png'
        self.assertEqual(self.owner.patch('/api/owner/settings',{'logo_url':logo,'app_icon_url':icon})[0],200)
        with self.app._conn() as db:
            owner_id=db.execute("SELECT id FROM users WHERE role='owner'").fetchone()[0]
            # An existing deployment has custom art but no newly introduced flag.
            db.execute("DELETE FROM settings WHERE name='use_original_design_logos'")
        migrated=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)
        public=Client(migrated).get('/api/config')[1]['settings']
        self.assertIs(public['use_original_design_logos'],True)
        self.assertEqual((public['logo_url'],public['app_icon_url']),(logo,icon))
        with migrated._conn() as db:self.assertEqual(db.execute("SELECT id FROM users WHERE role='owner'").fetchone()[0],owner_id)
        for invalid in ('true',1,None):
            self.assertEqual(self.owner.patch('/api/owner/settings',{'use_original_design_logos':invalid})[0],400)
        self.assertEqual(self.customer.patch('/api/owner/settings',{'use_original_design_logos':False})[0],403)
        self.assertEqual(Client(migrated).patch('/api/owner/settings',{'use_original_design_logos':False})[0],401)
        self.assertEqual(self.owner.patch('/api/owner/settings',{'use_original_design_logos':False})[0],200)
        restarted=CarryCartApp(root=self.temp.name,demo_enabled=False,production=False)
        public=Client(restarted).get('/api/config')[1]['settings']
        self.assertIs(public['use_original_design_logos'],False)
        self.assertEqual((public['logo_url'],public['app_icon_url']),(logo,icon))
        self.assertEqual(self.customer.get('/api/me')[1]['user']['role'],'customer')


if __name__=='__main__':unittest.main()
