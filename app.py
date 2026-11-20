#!/usr/bin/env python3
"""RPF — dependency-free Python WSGI + SQLite application.
Run `python app.py init` then `python app.py create-owner` and `python app.py run`.
"""
import argparse
import base64
import datetime as dt
import contextlib
import decimal
import getpass
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
import math
from dataclasses import dataclass
from http import cookies
from pathlib import Path
from wsgiref.simple_server import make_server, WSGIServer, WSGIRequestHandler
from socketserver import ThreadingMixIn

BASE = Path(__file__).resolve().parent
D = decimal.Decimal
ROUND = decimal.ROUND_HALF_UP
EMAIL_RX = re.compile(r'^[^\s@]{1,100}@[^\s@]{1,200}\.[^\s@]{2,}$')
STATES = ('awaiting_approval','preparing_pickup','ready_for_pickup','collected','awaiting_assignment','offered','assigned','en_route_pickup','shopping','picked_up','out_for_delivery','delivered','cancel_requested','cancelled')
SETTINGS_DEFAULT = {
    'business_name':'RPF EATS', 'tagline':'Local finds, delivered.',
    'store_message':'Discover the good stuff right in your community.',
    'primary_color':'#376b56', 'accent_color':'#df9868', 'background_color':'#fffaf1',
    'logo_url':'', 'app_icon_url':'', 'cover_url':'', 'photo_layout':[], 'use_original_design_logos':True,
    'tax_rate':'0', 'delivery_method':'flat', 'flat_delivery_fee':0, 'shop_service_fee':0,
    'distance_base_fee':0, 'distance_per_km':0, 'store_lat':None, 'store_lng':None,
    'shop_for_me_enabled':True, 'shop_funding_company':True, 'shop_funding_customer':True,
    'approval_marketplace':False,
    'delivery_enabled':True, 'business_contact_email':'', 'business_contact_phone':'',
    'assignment_method':'offer', 'proof_method':'pin',
    'gps_enabled':False, 'receipt_required':True, 'out_of_stock_policy':'customer',
    'public_driver_signup':False,
}
SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 password_hash TEXT NOT NULL, owner_code_hash TEXT, role TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, csrf TEXT NOT NULL,
 expires_at INTEGER NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS owner_code_attempts (
 id INTEGER PRIMARY KEY CHECK(id=1), failures INTEGER NOT NULL DEFAULT 0,
 window_start INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS products (
 id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
 category TEXT NOT NULL, owner_label TEXT NOT NULL, price_jmd INTEGER NOT NULL,
 stock INTEGER NOT NULL, image_url TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
 id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, driver_id INTEGER,
 service TEXT NOT NULL, fulfillment TEXT NOT NULL, status TEXT NOT NULL,
 approval TEXT NOT NULL, assignment_response TEXT,
 funding TEXT, payment_status TEXT NOT NULL DEFAULT 'unpaid',
 address TEXT, destination_lat REAL, destination_lng REAL, notes TEXT,
 subtotal INTEGER NOT NULL, delivery_fee INTEGER NOT NULL, service_fee INTEGER NOT NULL DEFAULT 0, tax INTEGER NOT NULL, total INTEGER NOT NULL, applied_tax_rate TEXT NOT NULL DEFAULT '0',
 coupon_code TEXT NOT NULL DEFAULT '', discount_jmd INTEGER NOT NULL DEFAULT 0,
 budget INTEGER, approved_budget INTEGER, actual_spend INTEGER, requested_budget INTEGER,
 cancel_reason TEXT, cost_decision TEXT, work_started_at TEXT, previous_status TEXT,
 proof_salt TEXT NOT NULL, proof_image TEXT, receipt_image TEXT,
 driver_lat REAL, driver_lng REAL, driver_location_at TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(customer_id) REFERENCES users(id), FOREIGN KEY(driver_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS order_items (
 id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
 title TEXT NOT NULL, quantity INTEGER NOT NULL, unit_price INTEGER NOT NULL, total INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'active', FOREIGN KEY(order_id) REFERENCES orders(id), FOREIGN KEY(product_id) REFERENCES products(id)
);
CREATE TABLE IF NOT EXISTS order_events (
 id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, actor_id INTEGER,
 event TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL,
 FOREIGN KEY(order_id) REFERENCES orders(id)
);
CREATE TABLE IF NOT EXISTS shopping_issues (
 id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
 note TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', required_role TEXT NOT NULL,
 resolution TEXT, replacement_product_id INTEGER, resolved_by INTEGER,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(order_id) REFERENCES orders(id)
);
CREATE TABLE IF NOT EXISTS driver_applications (
 id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL,
 password_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coupons (
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
 value INTEGER NOT NULL, min_subtotal_jmd INTEGER NOT NULL DEFAULT 0,
 active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
'''

def now(): return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
def hash_password(p):
    salt=secrets.token_bytes(16)
    dk=hashlib.pbkdf2_hmac('sha256',p.encode(),salt,210000)
    return 'pbkdf2_sha256$210000$'+salt.hex()+'$'+dk.hex()
def verify_password(p,encoded):
    try:
        alg,iterations,salt,expect=encoded.split('$')
        if alg!='pbkdf2_sha256': return False
        result=hashlib.pbkdf2_hmac('sha256',p.encode(),bytes.fromhex(salt),int(iterations))
        return hmac.compare_digest(result,bytes.fromhex(expect))
    except (ValueError,TypeError):return False

def jmd(v,name='amount',minimum=0,maximum=100_000_000):
    if isinstance(v,bool) or not isinstance(v,int) or not minimum<=v<=maximum: raise ApiError(400,f'{name} must be a whole J$ amount between {minimum} and {maximum}.')
    return v

def positive_int(v,name,maxval=100):
    if isinstance(v,bool) or not isinstance(v,int) or not 1<=v<=maxval: raise ApiError(400,f'{name} must be between 1 and {maxval}.')
    return v

def coord(v,is_lat):
    if isinstance(v,bool) or v is None:raise ApiError(400,'Valid delivery coordinates are required for distance-based pricing.')
    try: x=float(v)
    except (TypeError,ValueError):raise ApiError(400,'Invalid coordinates.')
    if not (-90<=x<=90 if is_lat else -180<=x<=180): raise ApiError(400,'Invalid coordinates.')
    return x

def distance_km(lat1,lng1,lat2,lng2):
    import math
    rad=math.pi/180
    a=math.sin((lat2-lat1)*rad/2)**2+math.cos(lat1*rad)*math.cos(lat2*rad)*math.sin((lng2-lng1)*rad/2)**2
    return 6371*2*math.asin(min(1,math.sqrt(a)))

def road_distance_km(lat1,lng1,lat2,lng2):
    """Look up a driving route on an operator-specified OSRM-compatible API.
    No fabricated straight-line road prices when a routing service is unavailable.
    """
    base=os.environ.get('ROUTING_API_URL','').rstrip('/')
    if not base or not base.startswith('https://'):
        raise ApiError(409,'Distance pricing is unavailable until the owner configures an HTTPS routing provider.')
    path=f'{lng1:.6f},{lat1:.6f};{lng2:.6f},{lat2:.6f}'
    url=base+'/route/v1/driving/'+path+'?overview=false&steps=false'
    try:
        with urllib.request.urlopen(url,timeout=6) as response:
            data=json.load(response)
        routes=data.get('routes',[])
        meters=routes[0]['distance'] if data.get('code')=='Ok' and routes else None
        if isinstance(meters,bool) or not isinstance(meters,(float,int)) or not math.isfinite(meters) or not 0<=meters<=500_000:
            raise ValueError('Invalid route distance')
        return meters/1000
    except (ValueError,IndexError,KeyError,OSError,TimeoutError,urllib.error.URLError) as exc:
        raise ApiError(409,'Driving route could not be verified. Please try again later or choose a pickup order.') from exc

def round_money(value):return int(D(str(value)).quantize(D('1'),rounding=ROUND))
def humanize_status(value):return str(value).replace('_',' ').title()

class ApiError(Exception):
    def __init__(self,status,message):self.status=status;self.message=message

class ThreadingWSGIServer(ThreadingMixIn,WSGIServer):daemon_threads=True

@dataclass
class Identity:
    id:int
    name:str
    email:str
    role:str
    demo:bool
    csrf:str

class CarryCartApp:
    def __init__(self,root=BASE, demo_enabled=None, production=None):
        self.root=Path(root).resolve()
        self.instance=Path(os.environ['CARRYCART_DATA_DIR']).expanduser().resolve() if os.environ.get('CARRYCART_DATA_DIR') else self.root/'instance'
        self.instance.mkdir(parents=True,exist_ok=True)
        self.production=production if production is not None else os.environ.get('APP_ENV','development')=='production'
        self.demo_enabled=(os.environ.get('DEMO_ENABLED','1')=='1') if demo_enabled is None else demo_enabled
        if self.production:self.demo_enabled=False
        self.dbpath=self.instance/'carrycart.sqlite3';self.demopath=self.instance/'carrycart_demo.sqlite3'
        self.secret=self._secret()
        self.failed_logins={}
        self._init_db(self.dbpath)
        self._configure_private_owner()
        if self.demo_enabled:
            self._init_db(self.demopath)
            self._seed_demo()

    def _secret(self):
        val=os.environ.get('APP_SECRET')
        if val:
            if len(val)<32:raise RuntimeError('APP_SECRET must be at least 32 characters.')
            return val.encode()
        if self.production:raise RuntimeError('APP_SECRET environment variable is required in production.')
        path=self.instance/'secret.key'
        if not path.exists():
            path.write_text(secrets.token_urlsafe(48))
            try:path.chmod(0o600)
            except OSError:pass
        return path.read_text().encode()

    @contextlib.contextmanager
    def _conn(self,demo=False):
        con=sqlite3.connect(self.demopath if demo else self.dbpath,timeout=15)
        try:
            con.row_factory=sqlite3.Row
            con.execute('PRAGMA foreign_keys=ON')
            con.execute('PRAGMA busy_timeout=15000')
            with con:
                yield con
        finally:
            con.close()

    def _init_db(self,path):
        with contextlib.closing(sqlite3.connect(path)) as conn, conn:
            conn.executescript(SCHEMA)
            conn.execute('PRAGMA journal_mode=WAL')
            # Backward-compatible additions for earlier development databases.
            columns={r[1] for r in conn.execute('PRAGMA table_info(orders)')}
            for col in ('requested_budget','previous_status','service_fee','applied_tax_rate'):
                if col not in columns:conn.execute(f'ALTER TABLE orders ADD COLUMN {col} '+('TEXT' if col=='previous_status' else 'INTEGER NOT NULL DEFAULT 0' if col=='service_fee' else "TEXT NOT NULL DEFAULT '0'" if col=='applied_tax_rate' else 'INTEGER'))
            for col,definition in (('coupon_code',"TEXT NOT NULL DEFAULT ''"),('discount_jmd','INTEGER NOT NULL DEFAULT 0')):
                if col not in columns:conn.execute(f'ALTER TABLE orders ADD COLUMN {col} {definition}')
            item_cols={r[1] for r in conn.execute('PRAGMA table_info(order_items)')}
            if 'status' not in item_cols:conn.execute("ALTER TABLE order_items ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
            for k,v in SETTINGS_DEFAULT.items():
                conn.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(k,json.dumps(v)))
            # Update only the previous built-in brand names; keep owner-customized names.
            for old_brand in ('CarryCart', 'RPF'):
                conn.execute('UPDATE settings SET value=? WHERE name=? AND value=?',
                             (json.dumps('RPF EATS'),'business_name',json.dumps(old_brand)))

    def _seed_demo(self):
        with self._conn(True) as db:
            if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:return
            for role,name,email in [('owner','Demo Owner','owner@carrycart.demo'),('driver','Demo Driver','driver@carrycart.demo'),('customer','Demo Customer','customer@carrycart.demo')]:
                db.execute('INSERT INTO users(email,name,password_hash,owner_code_hash,role,created_at) VALUES(?,?,?,?,?,?)',
                    (email,name,hash_password(secrets.token_urlsafe(24)),hash_password(secrets.token_urlsafe(20)) if role=='owner' else None,role,now()))
            samples=[('Fresh Pineapple','Sweet, ripe local pineapple','Produce','Island Farmers',850,'pineapple.svg'),
                ('Jamaican Blue Mountain Coffee','Rich, locally roasted ground coffee','Pantry','Mountain Roast',3400,'coffee.svg'),
                ('Scotch Bonnet Pepper Basket','A colorful basket of fresh peppers','Produce','Pepper Patch',950,'peppers.svg'),
                ('Handmade Market Tote','Reusable cotton canvas market bag','Home & Lifestyle','Made in JA',1800,'tote.svg'),
                ('Fresh Baked Coco Bread','Soft, warm island favorite','Bakery','Corner Bakehouse',350,'bread.svg'),
                ('Natural Coconut Oil','Cold pressed, 250 ml glass bottle','Health & Beauty','Island Naturals',1550,'coconut.svg')]
            for title,desc,category,seller,price,photo in samples:
                db.execute('INSERT INTO products(title,description,category,owner_label,price_jmd,stock,image_url,created_at) VALUES(?,?,?,?,?,?,?,?)',
                           (title,desc,category,seller,price,50,'/static/images/'+photo,now()))
            db.execute('UPDATE settings SET value=? WHERE name=?',(json.dumps('Find something you love, right here in Jamaica.'),'store_message'))

    def _configure_private_owner(self):
        """Provision one private Owner using a hashed code supplied only by Railway."""
        code=os.environ.get('RPF_OWNER_LOGIN_CODE')
        if not code:
            return
        if not re.fullmatch(r'[0-9]{8}',code):
            raise RuntimeError('RPF_OWNER_LOGIN_CODE must contain exactly eight digits.')
        with self._conn() as db:
            owner=db.execute('SELECT id,owner_code_hash FROM users WHERE role=? ORDER BY id LIMIT 1',('owner',)).fetchone()
            if owner:
                if not verify_password(code,owner['owner_code_hash']):
                    db.execute('UPDATE users SET owner_code_hash=?,password_hash=?,active=1 WHERE id=?',
                               (hash_password(code),hash_password(secrets.token_urlsafe(40)),owner['id']))
                    db.execute('DELETE FROM sessions WHERE user_id=?',(owner['id'],))
            else:
                db.execute('INSERT INTO users(email,name,password_hash,owner_code_hash,role,created_at) VALUES(?,?,?,?,?,?)',
                           ('owner@rpf-eats.invalid','RPF EATS Owner',hash_password(secrets.token_urlsafe(40)),
                            hash_password(code),'owner',now()))

    def _owner_code_login(self,env):
        """Global SQLite lockout resists remote guesses across workers and restarts."""
        data=self._read_json(env)
        candidate=data.get('code')
        current=int(time.time())
        error=None
        result=None
        with self._conn() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT failures,window_start,locked_until FROM owner_code_attempts WHERE id=1').fetchone()
            if row and row['locked_until']>current:
                error=ApiError(429,'Too many Owner code attempts. Try again in 15 minutes.')
            elif not os.environ.get('RPF_OWNER_LOGIN_CODE'):
                error=ApiError(503,'Owner sign-in is not configured.')
            else:
                owner=db.execute('SELECT * FROM users WHERE role=? AND active=1 ORDER BY id LIMIT 1',('owner',)).fetchone()
                valid=(isinstance(candidate,str) and bool(re.fullmatch(r'[0-9]{8}',candidate))
                       and owner is not None and verify_password(candidate,owner['owner_code_hash']))
                if valid:
                    db.execute('DELETE FROM owner_code_attempts WHERE id=1')
                    result=self._new_session(db,owner,False)
                else:
                    failures=(row['failures'] if row and current-row['window_start']<900 else 0)+1
                    start=(row['window_start'] if row and current-row['window_start']<900 else current)
                    blocked=current+900 if failures>=5 else 0
                    db.execute('INSERT INTO owner_code_attempts(id,failures,window_start,locked_until) VALUES(1,?,?,?) '
                               'ON CONFLICT(id) DO UPDATE SET failures=excluded.failures,window_start=excluded.window_start,locked_until=excluded.locked_until',
                               (failures,start,blocked))
                    error=ApiError(429,'Too many Owner code attempts. Try again in 15 minutes.') if blocked else ApiError(401,'Invalid Owner code.')
        if error:
            raise error
        return result

    def create_owner(self,email,name,password,code):
        self._check_email(email); self._check_name(name)
        if len(password)<10:raise ApiError(400,'Owner password must contain at least 10 characters.')
        if len(code)<7:raise ApiError(400,'Owner access code must contain at least 7 characters.')
        with self._conn() as db:
            if db.execute('SELECT 1 FROM users WHERE role="owner"').fetchone():raise ApiError(409,'An owner already exists. No public owner registration is allowed.')
            db.execute('INSERT INTO users(email,name,password_hash,owner_code_hash,role,created_at) VALUES(?,?,?,?,?,?)',
                       (email.lower().strip(),name.strip(),hash_password(password),hash_password(code),'owner',now()))

    def _settings(self,db):return {r['name']:json.loads(r['value']) for r in db.execute('SELECT * FROM settings')}
    def _check_email(self,x):
        if not isinstance(x,str) or not EMAIL_RX.fullmatch(x.strip()):raise ApiError(400,'Enter a valid email address.')
    def _check_name(self,x):
        if not isinstance(x,str) or not 2<=len(x.strip())<=100:raise ApiError(400,'Name must contain 2–100 characters.')
    def _as_dict(self,row):return dict(row) if row is not None else None
    def _event(self,db,orderid,actor,event,note=''):
        db.execute('INSERT INTO order_events(order_id,actor_id,event,note,created_at) VALUES(?,?,?,?,?)',
                   (orderid,actor,event,str(note)[:500],now()))

    def __call__(self,environ,start_response):
        try:
            status,data,headers=self.dispatch(environ)
        except ApiError as ex:
            status,data,headers=ex.status,{'error':ex.message},[]
        except (sqlite3.IntegrityError,) as ex:
            status,data,headers=409,{'error':'A duplicate or conflicting record was detected.'},[]
        except Exception as ex:
            print('ERROR',repr(ex),file=sys.stderr)
            status,data,headers=500,{'error':'Unexpected server error. Please try again.'},[]
        if isinstance(data,(dict,list)):
            payload=json.dumps(data,default=str,ensure_ascii=False).encode('utf-8')
            ct='application/json; charset=utf-8'
        elif isinstance(data,bytes):
            payload=data;ct='application/octet-stream'
        else:
            payload=str(data).encode('utf-8');ct='text/html; charset=utf-8'
        alreadyct=any(a.lower()=='content-type' for a,b in headers)
        final=[('Content-Length',str(len(payload))),('X-Content-Type-Options','nosniff'),('Referrer-Policy','strict-origin-when-cross-origin'),('X-Frame-Options','DENY'),
          ('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-src https://www.openstreetmap.org; object-src 'none'; base-uri 'self'; form-action 'self'")]
        if self.production:final.append(('Strict-Transport-Security','max-age=31536000; includeSubDomains'))
        if not alreadyct:final.append(('Content-Type',ct))
        if not any(k.lower()=='cache-control' for k,v in headers):final.append(('Cache-Control','no-store'))
        final+=headers
        names={200:'OK',201:'Created',302:'Found',204:'No Content',400:'Bad Request',401:'Unauthorized',403:'Forbidden',404:'Not Found',405:'Method Not Allowed',409:'Conflict',413:'Content Too Large',415:'Unsupported Media Type',429:'Too Many Requests',500:'Internal Server Error'}
        start_response(f'{status} {names.get(status,"OK")}',final)
        return [payload]

    def _read_json(self,env,maxsize=1_000_000):
        if 'application/json' not in env.get('CONTENT_TYPE',''):raise ApiError(415,'JSON content type required.')
        try:size=int(env.get('CONTENT_LENGTH') or '0')
        except ValueError:raise ApiError(400,'Invalid request size.')
        if size>maxsize:raise ApiError(413,'Request too large.')
        raw=env['wsgi.input'].read(size if size else maxsize+1)
        if len(raw)>maxsize:raise ApiError(413,'Request too large.')
        try:data=json.loads(raw)
        except (ValueError,UnicodeDecodeError):raise ApiError(400,'Invalid JSON.')
        if not isinstance(data,dict):raise ApiError(400,'Expected a JSON object.')
        return data

    def _read_image(self,env):
        try:size=int(env.get('CONTENT_LENGTH') or '0')
        except ValueError:raise ApiError(400,'Invalid upload size.')
        if size<=0 or size>5_000_000:raise ApiError(413,'Images must be between 1 byte and 5 MB.')
        content=env['wsgi.input'].read(size)
        if len(content)!=size:raise ApiError(400,'Incomplete image upload.')
        ext=None
        if content.startswith(b'\xff\xd8\xff'):ext='jpg'
        elif content.startswith(b'\x89PNG\r\n\x1a\n'):ext='png'
        elif content.startswith(b'RIFF') and content[8:12]==b'WEBP':ext='webp'
        if not ext:raise ApiError(415,'Only JPEG, PNG, or WebP images are supported.')
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS=24_000_000
            with Image.open(io.BytesIO(content)) as im:
                if im.width>6000 or im.height>6000 or im.format not in ('JPEG','PNG','WEBP'):
                    raise ValueError('Unsupported or oversized image')
                if {'JPEG':'jpg','PNG':'png','WEBP':'webp'}[im.format]!=ext:
                    raise ValueError('Image signature does not match format')
                im.verify()
        except Exception as ex:
            raise ApiError(415,'The upload is not a valid JPEG, PNG, or WebP image (maximum 6000 × 6000 pixels).') from ex
        return content,ext

    def _save_image(self,db_demo,content,ext,kind):
        path=self.instance/('demo_uploads' if db_demo else 'uploads')/kind
        path.mkdir(parents=True,exist_ok=True)
        name=secrets.token_hex(20)+'.'+ext
        (path/name).write_bytes(content)
        return f'/media/{kind}/{name}'

    def _cookies(self,env):
        jar=cookies.SimpleCookie()
        try:jar.load(env.get('HTTP_COOKIE',''))
        except cookies.CookieError:pass
        return jar
    def _identity(self,env):
        jar=self._cookies(env)
        candidates=[('demo_sid',True),('sid',False)] if self.demo_enabled else [('sid',False)]
        for ck,is_demo in candidates:
            if ck not in jar:continue
            token=jar[ck].value
            if not re.fullmatch(r'[0-9a-f]{64}',token):continue
            with self._conn(is_demo) as db:
                r=db.execute('SELECT u.id,u.name,u.email,u.role,u.active,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=? AND expires_at>?',
                             (hashlib.sha256(token.encode()).hexdigest(),int(time.time()))).fetchone()
            if r and r['active']:return Identity(r['id'],r['name'],r['email'],r['role'],is_demo,r['csrf'])
        return None
    def _cookie_header(self,name,value,delete=False,persistent=True):
        flags='Path=/; HttpOnly; SameSite=Lax'+('; Secure' if self.production else '')
        if delete:flags+='; Max-Age=0'
        elif persistent:flags+='; Max-Age=604800'
        return ('Set-Cookie',f'{name}={value}; {flags}')

    def _new_session(self,db,user,demo,remember=True):
        token=secrets.token_hex(32);csrf=secrets.token_urlsafe(32)
        db.execute('INSERT INTO sessions(token_hash,user_id,csrf,expires_at) VALUES(?,?,?,?)',
                   (hashlib.sha256(token.encode()).hexdigest(),user['id'],csrf,int(time.time())+604800))
        return (200,{'ok':True,'user':{'id':user['id'],'name':user['name'],'email':user['email'],'role':user['role'],'demo':demo},'csrf':csrf},
                [self._cookie_header('demo_sid' if demo else 'sid',token,persistent=remember),self._cookie_header('sid' if demo else 'demo_sid','',True)])

    def _require(self,ident,roles):
        if ident is None:raise ApiError(401,'Please sign in first.')
        if ident.role not in roles:raise ApiError(403,'Your account does not have permission for this action.')
        return ident
    def _csrf(self,env,ident):
        if ident is None:raise ApiError(401,'Please sign in first.')
        if not hmac.compare_digest(env.get('HTTP_X_CSRF_TOKEN',''),ident.csrf):raise ApiError(403,'Invalid session token. Refresh and try again.')
    def _origin(self,env):
        origin=env.get('HTTP_ORIGIN','')
        if origin:
            # Railway terminates TLS before WSGI. Production origins must still
            # be HTTPS; do not trust client-supplied forwarded host/proto headers.
            scheme='https' if self.production else env.get('wsgi.url_scheme','http')
            host=env.get('HTTP_HOST',env.get('SERVER_NAME',''))
            def origin_key(value):
                parsed=urllib.parse.urlsplit(value)
                if (parsed.scheme not in ('http','https') or not parsed.hostname or
                    parsed.username is not None or parsed.password is not None or
                    parsed.path or parsed.query or parsed.fragment):
                    raise ValueError('Invalid origin')
                port=parsed.port if parsed.port is not None else (443 if parsed.scheme=='https' else 80)
                return (parsed.scheme,parsed.hostname.lower(),port)
            try:
                matches=origin_key(origin)==origin_key(scheme+'://'+host)
            except ValueError:
                matches=False
            if not matches:raise ApiError(403,'Cross-site requests are not permitted.')

    def _items(self,db,oid):return [dict(r) for r in db.execute('SELECT product_id,title,quantity,unit_price,total,status FROM order_items WHERE order_id=?',(oid,))]
    def _order_view(self,db,row,ident):
        obj=dict(row)
        if obj['status'] not in ('delivered','collected','cancelled','cancel_requested') and ident.role=='customer' and obj['customer_id']==ident.id:
            obj['delivery_pin']=self._pin(obj)
        else:obj['delivery_pin']=None
        settings=self._settings(db)
        if not settings['gps_enabled'] or obj['status'] in ('delivered','collected','cancelled'):
            obj['driver_lat']=obj['driver_lng']=obj['driver_location_at']=None
        if ident.role=='driver':
            obj.pop('delivery_pin',None)
        obj['items']=self._items(db,obj['id'])
        obj['shopping_issues']=[dict(r) for r in db.execute('SELECT id,product_id,note,status,required_role,resolution,replacement_product_id,created_at,updated_at FROM shopping_issues WHERE order_id=? ORDER BY id',(obj['id'],))]
        obj['history']=[dict(r) for r in db.execute('SELECT event,note,created_at FROM order_events WHERE order_id=? ORDER BY id',(obj['id'],))]
        obj['receipt_image']=f'/api/orders/{obj["id"]}/receipt' if row['receipt_image'] else None
        obj['proof_image']=f'/api/orders/{obj["id"]}/proof' if row['proof_image'] else None
        return obj
    def _pin(self,row):
        digest=hmac.new(self.secret,f'{row["id"]}:{row["proof_salt"]}'.encode(),hashlib.sha256).digest()
        return f'{int.from_bytes(digest[:4],"big")%1000000:06d}'

    def _app_icon_png(self,size):
        """Render the owner-selected logo as a safe square PNG for PWA and Android builds."""
        from PIL import Image, ImageDraw, ImageOps
        with self._conn() as db:
            settings=self._settings(db)
        source=settings.get('app_icon_url') or settings.get('logo_url') or ''
        canvas=Image.new('RGBA',(size,size),settings.get('primary_color','#376b56'))
        name=source.split('/')[-1]
        if source.startswith('/media/public/') and re.fullmatch(r'[0-9a-f]{40}\.(jpg|png|webp)',name):
            file=self.instance/'uploads'/'public'/name
            if file.is_file():
                try:
                    with Image.open(file) as opened:
                        uploaded=ImageOps.contain(opened.convert('RGBA'),(int(size*.86),int(size*.86)),method=Image.Resampling.LANCZOS)
                    canvas.alpha_composite(uploaded,((size-uploaded.width)//2,(size-uploaded.height)//2))
                except (OSError,ValueError):
                    source=''
            else:
                source=''
        else:
            source=''
        if not source:
            draw=ImageDraw.Draw(canvas)
            pad=max(1,size//5)
            draw.rounded_rectangle((pad,pad,size-pad,size-pad),radius=max(2,size//10),outline='white',width=max(2,size//24))
            draw.text((size//2,size//2),'RE',anchor='mm',fill='white',stroke_width=max(1,size//75),stroke_fill='white')
        output=io.BytesIO()
        canvas.convert('RGB').save(output,format='PNG')
        return output.getvalue()

    def _file(self,path,content_type='text/html; charset=utf-8',public=False):
        if not path.is_file():raise ApiError(404,'File not found.')
        return 200,path.read_bytes(),[('Content-Type',content_type),('Cache-Control','public, max-age=3600' if public else 'no-store')]

    def _coupon_view(self,row):
        value=dict(row);value['active']=bool(value['active']);return value

    def _coupon_discount(self,db,code,subtotal):
        if code is None:code=''
        if not isinstance(code,str):raise ApiError(400,'Enter a valid coupon code.')
        code=code.strip().upper()
        if not code:return '',0
        if not re.fullmatch(r'[A-Z0-9_-]{3,24}',code):raise ApiError(400,'Coupon codes contain 3–24 letters, numbers, hyphens or underscores.')
        coupon=db.execute('SELECT * FROM coupons WHERE code=? AND active=1',(code,)).fetchone()
        if not coupon:raise ApiError(409,'This coupon is not available.')
        if subtotal<coupon['min_subtotal_jmd']:raise ApiError(409,f'This coupon requires an item subtotal of at least J${coupon["min_subtotal_jmd"]}.')
        amount=coupon['value'] if coupon['kind']=='fixed' else round_money(D(subtotal)*D(coupon['value'])/D(100))
        return coupon['code'],min(subtotal,amount)

    def _cart_quantities(self,raw):
        if not isinstance(raw,list) or not 1<=len(raw)<=50:raise ApiError(400,'Add 1–50 products to your order.')
        amounts={}
        for item in raw:
            if not isinstance(item,dict):raise ApiError(400,'Invalid cart item.')
            pid=positive_int(item.get('product_id'),'Product ID',10**9)
            qty=positive_int(item.get('quantity'),'Quantity',25)
            amounts[pid]=amounts.get(pid,0)+qty
            if amounts[pid]>25:raise ApiError(400,'Maximum quantity per product is 25.')
        return amounts

    def _price_items(self,db,amounts):
        keys=list(amounts)
        products={r['id']:r for r in db.execute('SELECT * FROM products WHERE id IN ('+','.join('?' for _ in keys)+')',keys)}
        if len(products)!=len(keys):raise ApiError(400,'Some products are no longer available.')
        subtotal=0;lines=[]
        for pid,qty in amounts.items():
            product=products[pid]
            if not product['active'] or product['stock']<qty:raise ApiError(409,f'{product["title"]}: insufficient stock.')
            amount=product['price_jmd']*qty;subtotal+=amount
            lines.append((pid,product['title'],qty,product['price_jmd'],amount))
        return subtotal,lines

    def _owner_reports(self,db,period):
        if period not in ('today','7','30'):raise ApiError(400,'Choose today, 7 or 30 days.')
        today=dt.datetime.now(dt.timezone.utc).date()
        days=1 if period=='today' else int(period)
        start=today-dt.timedelta(days=days-1);end=today+dt.timedelta(days=1)
        fields=('orders','paid_revenue_jmd','deliveries','pickups','completed','cancelled')
        rows=db.execute('''SELECT date(created_at) AS date, COUNT(*) AS orders,
            COALESCE(SUM(CASE WHEN payment_status='paid' AND status!='cancelled' THEN total ELSE 0 END),0) AS paid_revenue_jmd,
            SUM(CASE WHEN fulfillment='delivery' THEN 1 ELSE 0 END) AS deliveries,
            SUM(CASE WHEN fulfillment='pickup' THEN 1 ELSE 0 END) AS pickups,
            SUM(CASE WHEN status IN ('delivered','collected') THEN 1 ELSE 0 END) AS completed,
            SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END) AS cancelled
            FROM orders WHERE julianday(created_at)>=julianday(?) AND julianday(created_at)<julianday(?)
            GROUP BY date(created_at)''',(start.isoformat(),end.isoformat())).fetchall()
        by_day={row['date']:row for row in rows}
        totals={key:sum(int(row[key] or 0) for row in rows) for key in fields}
        daily=[]
        for offset in range(days):
            day=(start+dt.timedelta(days=offset)).isoformat();row=by_day.get(day)
            daily.append({'date':day,**{key:int(row[key] or 0) if row else 0 for key in fields[:4]}})
        return {'period':period,'start_date':start.isoformat(),'end_date':today.isoformat(),'timezone':'UTC','totals':totals,'daily':daily}

    def _app_updates(self):
        # Store publication is an explicit deployment decision, never inferred
        # from the presence of a download or from owner/customer settings.
        def store_url(value,store):
            try:
                url=urllib.parse.urlsplit(value.strip())
                if (url.scheme!='https' or url.username is not None or url.password is not None or
                    url.port not in (None,443) or url.fragment):return None
                if store=='google':
                    query=urllib.parse.parse_qs(url.query,keep_blank_values=True)
                    if (url.hostname!='play.google.com' or url.path!='/store/apps/details' or
                        query.get('id')!=['com.carrycart.mobile']):return None
                    return 'https://play.google.com/store/apps/details?id=com.carrycart.mobile'
                if url.hostname!='apps.apple.com':return None
                app_id=re.fullmatch(r'/(?:[a-z]{2}/)?app/(?:[^/]+/)?id([1-9][0-9]*)',url.path)
                if not app_id:return None
                return 'https://apps.apple.com/app/id'+app_id[1]
            except (ValueError,AttributeError):
                return None
        google=store_url(os.environ.get('RPF_GOOGLE_PLAY_URL',''),'google')
        apple=store_url(os.environ.get('RPF_APP_STORE_URL',''),'apple')
        published=os.environ.get('RPF_STORES_PUBLISHED','').strip().lower() in ('1','true')
        return {'enabled':bool(published and google and apple),'google_play_url':google,'app_store_url':apple}

    def dispatch(self,env):
        method=env.get('REQUEST_METHOD','GET').upper();path=urllib.parse.unquote(env.get('PATH_INFO','/'))
        if method=='GET' and path in ('/','/index.html'):
            return self._file(self.root/'static'/'index.html')
        # Redirect earlier APK URLs to the renamed RPF EATS test APK.
        if method=='GET' and path in ('/static/CarryCart-Android-Test.apk','/static/RPF-Android-Test.apk'):
            return 302,b'',[('Location','/static/RPF-EATS-Android-Test.apk'),('Cache-Control','no-store')]
        if method=='GET' and path.startswith('/static/'):
            rel=path.removeprefix('/static/')
            root=(self.root/'static').resolve();file=(root/rel).resolve()
            if not file.is_relative_to(root):raise ApiError(403,'Forbidden.')
            current_app_file=rel=='android-update.json' or file.suffix.lower() in ('.js','.css','.apk')
            return self._file(file,mimetypes.guess_type(file.name)[0] or 'application/octet-stream',public=not current_app_file)
        if method=='GET' and path=='/manifest.webmanifest':
            with self._conn() as db:
                settings=self._settings(db)
            fingerprint=hashlib.sha256((settings.get('app_icon_url') or settings.get('logo_url') or 'default').encode()).hexdigest()[:12]
            manifest={
                'name': settings['business_name']+' — '+settings['tagline'],
                'short_name':settings['business_name'][:24],
                'description':'Shop local, choose pickup or delivery.',
                'start_url':'/','scope':'/','display':'standalone',
                'background_color':settings['background_color'],'theme_color':settings['primary_color'],
                'icons':[{'src':f'/app-icon/{size}.png?v={fingerprint}','sizes':f'{size}x{size}',
                          'type':'image/png','purpose':'any maskable'} for size in (192,512)]
            }
            return 200,manifest,[('Content-Type','application/manifest+json'),('Cache-Control','no-store')]
        match_icon=re.fullmatch(r'/app-icon/(192|512)\.png',path)
        if method=='GET' and match_icon:
            return 200,self._app_icon_png(int(match_icon[1])),[('Content-Type','image/png'),('Cache-Control','no-store')]
        if method=='GET' and path=='/sw.js':return self._file(self.root/'static'/'sw.js','text/javascript')
        if method=='GET' and path=='/api/health':return 200,{'status':'ok'},[]
        if method=='GET' and path=='/api/app-updates':return 200,self._app_updates(),[]
        ident=self._identity(env)
        if method not in ('GET','HEAD'):
            self._origin(env)
            if path not in ('/api/auth/signup','/api/auth/login','/api/auth/owner-code','/api/demo/login','/api/driver/apply'):
                self._csrf(env,ident)
        if path=='/api/config' and method=='GET':
            with self._conn(ident.demo if ident else False) as db:
                return 200,{'settings':self._settings(db),'demo_available':self.demo_enabled,'production':self.production},[]
        if path=='/api/me' and method=='GET':
            return 200,{'user':{'id':ident.id,'name':ident.name,'email':ident.email,'role':ident.role,'demo':ident.demo} if ident else None,'csrf':ident.csrf if ident else None},[]
        if path=='/api/auth/signup' and method=='POST':
            if ident and ident.demo:raise ApiError(403,'Leave the demo before registering a real customer account.')
            data=self._read_json(env);self._check_name(data.get('name'));self._check_email(data.get('email'))
            password=data.get('password')
            if not isinstance(password,str) or len(password)<8:raise ApiError(400,'Password must have at least 8 characters.')
            with self._conn() as db:
                cur=db.execute('INSERT INTO users(email,name,password_hash,role,created_at) VALUES(?,?,?,?,?)',
                               (data['email'].strip().lower(),data['name'].strip(),hash_password(password),'customer',now()))
                r=db.execute('SELECT * FROM users WHERE id=?',(cur.lastrowid,)).fetchone()
                return self._new_session(db,r,False)
        if path=='/api/auth/owner-code' and method=='POST':
            return self._owner_code_login(env)
        if path=='/api/auth/login' and method=='POST':
            d=self._read_json(env)
            role=d.get('role');email=str(d.get('email','')).strip().lower();pwd=d.get('password','')
            if role not in ('customer','driver') or not isinstance(pwd,str):raise ApiError(400,'Invalid sign-in details.')
            remember=d.get('remember',True)
            if type(remember) is not bool:raise ApiError(400,'Remember me must be true or false.')
            key=(env.get('REMOTE_ADDR','unknown'),email)
            n,since=self.failed_logins.get(key,(0,0))
            if n>=8 and time.time()-since<600:raise ApiError(429,'Too many attempts. Try again later.')
            with self._conn() as db:
                user=db.execute('SELECT * FROM users WHERE email=? AND role=? AND active=1',(email,role)).fetchone()
                valid=bool(user and verify_password(pwd,user['password_hash']))
                if not valid:
                    self.failed_logins[key]=(n+1,time.time())
                    raise ApiError(401,'Incorrect login details.')
                self.failed_logins.pop(key,None)
                return self._new_session(db,user,False,remember=remember)
        if path=='/api/demo/login' and method=='POST':
            if not self.demo_enabled:raise ApiError(403,'Demo mode is disabled.')
            data=self._read_json(env);role=data.get('role')
            if role not in ('customer','driver','owner'):raise ApiError(400,'Unknown demo role.')
            with self._conn(True) as db:
                user=db.execute('SELECT * FROM users WHERE role=?',(role,)).fetchone()
                return self._new_session(db,user,True)
        if path=='/api/auth/logout' and method=='POST':
            with self._conn(ident.demo) as db:
                ck='demo_sid' if ident.demo else 'sid'
                jar=self._cookies(env)
                if ck in jar:db.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(jar[ck].value.encode()).hexdigest(),))
            return 200,{'ok':True},[self._cookie_header('sid','',True),self._cookie_header('demo_sid','',True)]
        if path=='/api/products' and method=='GET':
            args=urllib.parse.parse_qs(env.get('QUERY_STRING',''))
            with self._conn(ident.demo if ident else False) as db:
                query='SELECT * FROM products WHERE active=1 AND stock>0';params=[]
                if 'q' in args and args['q'][0].strip():
                    query+=' AND (title LIKE ? OR description LIKE ? OR category LIKE ?)';q='%'+args['q'][0][:100]+'%';params+=[q,q,q]
                if 'category' in args and args['category'][0].strip():query+=' AND category=?';params.append(args['category'][0][:80])
                query+=' ORDER BY id DESC LIMIT 200'
                return 200,{'products':[dict(r) for r in db.execute(query,params)]},[]
        if path=='/api/coupons' and method=='GET':
            with self._conn(ident.demo if ident else False) as db:
                return 200,{'coupons':[dict(row) for row in db.execute('SELECT code,kind,value,min_subtotal_jmd FROM coupons WHERE active=1 ORDER BY id DESC')]},[]
        if path=='/api/coupons/validate' and method=='POST':
            self._require(ident,('customer',));data=self._read_json(env)
            amounts=self._cart_quantities(data.get('items'))
            with self._conn(ident.demo) as db:
                subtotal,_=self._price_items(db,amounts)
                code,discount=self._coupon_discount(db,data.get('code'),subtotal)
                if not code:raise ApiError(400,'Enter a coupon code.')
                return 200,{'code':code,'subtotal_jmd':subtotal,'discount_jmd':discount},[]
        if path=='/api/orders' and method=='POST':
            self._require(ident,('customer',));return self._place_order(ident,self._read_json(env))
        if path=='/api/orders' and method=='GET':
            self._require(ident,('customer','owner','driver'))
            with self._conn(ident.demo) as db:
                sql='SELECT o.*,u.name AS customer_name,d.name AS driver_name FROM orders o JOIN users u ON u.id=o.customer_id LEFT JOIN users d ON d.id=o.driver_id'
                where=' WHERE o.customer_id=?' if ident.role=='customer' else ' WHERE o.driver_id=?' if ident.role=='driver' else ''
                rows=db.execute(sql+where+' ORDER BY o.id DESC LIMIT 150',(ident.id,) if where else ()).fetchall()
                return 200,{'orders':[self._order_view(db,r,ident) for r in rows]},[]
        m=re.fullmatch(r'/api/orders/(\d+)(?:/(receipt|proof|cancel))?',path)
        if m:
            self._require(ident,('customer','owner','driver'))
            oid=int(m[1]);child=m[2]
            with self._conn(ident.demo) as db:
                row=self._order_for(db,oid,ident)
                if not child and method=='GET':return 200,{'order':self._order_view(db,row,ident)},[]
                if child=='cancel' and method=='POST':
                    self._require(ident,('customer',))
                    if row['customer_id']!=ident.id:raise ApiError(403,'Not your order.')
                    if row['status'] in ('delivered','collected','cancelled'):raise ApiError(409,'This order is already closed.')
                    d=self._read_json(env);reason=str(d.get('reason',''))[:300]
                    if row['work_started_at']:
                        db.execute('UPDATE orders SET status="cancel_requested",previous_status=?,cancel_reason=?,updated_at=? WHERE id=?',(row['status'],reason,now(),oid))
                        self._event(db,oid,ident.id,'Cancellation requested',reason)
                        return 200,{'message':'Your cancellation request was sent to the owner.'},[]
                    self._cancel(db,row,ident.id,'Cancelled by customer')
                    return 200,{'message':'Order cancelled. No cancellation fee.'},[]
                if child in ('receipt','proof') and method=='GET':
                    fname=row['receipt_image' if child=='receipt' else 'proof_image']
                    if not fname:raise ApiError(404,'Image not available.')
                    root=self.instance/('demo_uploads' if ident.demo else 'uploads')
                    file=(root/fname.lstrip('/')).resolve()
                    if not file.is_relative_to(root.resolve()):raise ApiError(403,'Forbidden.')
                    return self._file(file,mimetypes.guess_type(file.name)[0] or 'image/jpeg')
        # A Shop for Me customer authorizes a proposed new budget; only the
        # owner can increase the actual approved spending limit.
        m=re.fullmatch(r'/api/orders/(\d+)/budget',path)
        if m and method=='POST':
            self._require(ident,('customer',))
            d=self._read_json(env);oid=int(m[1])
            with self._conn(ident.demo) as db:
                row=self._order_for(db,oid,ident)
                if row['service']!='shop_for_me' or row['approved_budget'] is None or row['status'] in ('cancelled','delivered','cancel_requested'):
                    raise ApiError(409,'A budget increase is not available for this order.')
                new=jmd(d.get('requested_budget'),'New shopping budget')
                if new<=row['approved_budget']:raise ApiError(400,'The requested budget must exceed the approved limit.')
                db.execute('UPDATE orders SET requested_budget=?,updated_at=? WHERE id=?',(new,now(),oid))
                self._event(db,oid,ident.id,'Budget increase requested',f'Customer authorized up to J${new}')
                return 200,{'message':'Owner approval is required before the higher limit can be used.'},[]
        # Only the role specified in the owner policy can resolve a reported
        # shortage; any replacement must itself be listed and in stock.
        m=re.fullmatch(r'/api/orders/(\d+)/issues/(\d+)',path)
        if m and method=='POST':
            self._require(ident,('customer','owner'))
            d=self._read_json(env);oid=int(m[1]);issue_id=int(m[2])
            with self._conn(ident.demo) as db:
                row=self._order_for(db,oid,ident)
                issue=db.execute('SELECT * FROM shopping_issues WHERE id=? AND order_id=?',(issue_id,oid)).fetchone()
                if not issue or issue['status']!='pending' or row['status']!='shopping':raise ApiError(409,'Shopping issue is not open.')
                if issue['required_role']!=ident.role:raise ApiError(403,'Another role must approve this shopping decision.')
                self._resolve_issue(db,row,issue,ident.id,d.get('resolution'),d.get('replacement_product_id'))
                return 200,{'message':'Shopping issue resolved. Totals updated if necessary.'},[]
        if path=='/api/owner/reports' and method=='GET':
            self._require(ident,('owner',))
            params=urllib.parse.parse_qs(env.get('QUERY_STRING',''))
            with self._conn(ident.demo) as db:return 200,self._owner_reports(db,params.get('period',['7'])[0]),[]
        if path=='/api/owner/coupons' and method in ('GET','POST'):
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:
                if method=='GET':return 200,{'coupons':[self._coupon_view(row) for row in db.execute('SELECT * FROM coupons ORDER BY id DESC')]},[]
                data=self._read_json(env);code=data.get('code')
                if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_-]{3,24}',code.strip()):raise ApiError(400,'Coupon codes contain 3–24 letters, numbers, hyphens or underscores.')
                code=code.strip().upper();kind=data.get('kind');value=data.get('value')
                if kind not in ('fixed','percent'):raise ApiError(400,'Choose a fixed J$ or percentage discount.')
                jmd(value,'Discount',1,100 if kind=='percent' else 100_000_000)
                minimum=jmd(data.get('min_subtotal_jmd',0),'Minimum item subtotal')
                active=data.get('active',True)
                if type(active) is not bool:raise ApiError(400,'active must be true or false.')
                if db.execute('SELECT 1 FROM coupons WHERE code=?',(code,)).fetchone():raise ApiError(409,'That coupon code already exists.')
                created=db.execute('INSERT INTO coupons(code,kind,value,min_subtotal_jmd,active,created_at) VALUES(?,?,?,?,?,?)',(code,kind,value,minimum,int(active),now()))
                return 201,{'coupon':self._coupon_view(db.execute('SELECT * FROM coupons WHERE id=?',(created.lastrowid,)).fetchone())},[]
        coupon_route=re.fullmatch(r'/api/owner/coupons/(\d+)',path)
        if coupon_route and method=='PATCH':
            self._require(ident,('owner',));data=self._read_json(env)
            if set(data)!={'active'} or type(data['active']) is not bool:raise ApiError(400,'Only coupon activation or archiving can be changed.')
            with self._conn(ident.demo) as db:
                changed=db.execute('UPDATE coupons SET active=? WHERE id=?',(int(data['active']),int(coupon_route[1])))
                if not changed.rowcount:raise ApiError(404,'Coupon not found.')
                return 200,{'coupon':self._coupon_view(db.execute('SELECT * FROM coupons WHERE id=?',(int(coupon_route[1]),)).fetchone())},[]
        if path=='/api/owner/overview' and method=='GET':
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:
                customer_count=db.execute("SELECT COUNT(*) FROM users WHERE role='customer'").fetchone()[0]
                newest=[dict(r) for r in db.execute(
                    "SELECT id,name,email,active,created_at FROM users WHERE role='customer' ORDER BY id DESC LIMIT 6")]
                total_orders=db.execute('SELECT COUNT(*) FROM orders').fetchone()[0]
                needs_review=db.execute("SELECT COUNT(*) FROM orders WHERE status IN ('awaiting_approval','cancel_requested') OR requested_budget IS NOT NULL").fetchone()[0]
                in_progress=db.execute("SELECT COUNT(*) FROM orders WHERE status NOT IN ('delivered','cancelled','collected')").fetchone()[0]
                completed=db.execute("SELECT COUNT(*) FROM orders WHERE status IN ('delivered','collected')").fetchone()[0]
                out_for_delivery=db.execute("SELECT COUNT(*) FROM orders WHERE status='out_for_delivery'").fetchone()[0]
                active_drivers=db.execute("SELECT COUNT(*) FROM users WHERE role='driver' AND active=1").fetchone()[0]
                shop_total=db.execute("SELECT COUNT(*) FROM orders WHERE service='shop_for_me'").fetchone()[0]
                shop_review=db.execute("""SELECT COUNT(*) FROM orders WHERE service='shop_for_me'
                    AND (status IN ('awaiting_approval','cancel_requested') OR requested_budget IS NOT NULL)""").fetchone()[0]
                return 200,{'customers':customer_count,'recent_signups':newest,'orders':total_orders,
                    'needs_review':needs_review,'in_progress':in_progress,'completed':completed,
                    'out_for_delivery':out_for_delivery,'active_drivers':active_drivers,
                    'shop_for_me':shop_total,'shop_for_me_review':shop_review},[]
        if path=='/api/owner/customers' and method=='GET':
            self._require(ident,('owner',))
            params=urllib.parse.parse_qs(env.get('QUERY_STRING',''))
            try:page=int(params.get('page',['1'])[0])
            except ValueError:raise ApiError(400,'Invalid customer page.')
            if not 1<=page<=1000000:raise ApiError(400,'Invalid customer page.')
            query=params.get('q',[''])[0].strip()[:100]
            clause="u.role='customer'"
            args=[]
            if query:
                literal=query.lower().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
                clause+=" AND (LOWER(u.name) LIKE ? ESCAPE '\\' OR LOWER(u.email) LIKE ? ESCAPE '\\')"
                args.extend(['%'+literal+'%']*2)
            per_page=40
            with self._conn(ident.demo) as db:
                total=db.execute('SELECT COUNT(*) FROM users u WHERE '+clause,args).fetchone()[0]
                rows=db.execute("""SELECT u.id,u.name,u.email,u.active,u.created_at,
                    COUNT(o.id) AS order_count,
                    COALESCE(SUM(CASE WHEN o.service='shop_for_me' THEN 1 ELSE 0 END),0) AS shop_for_me_count
                    FROM users u LEFT JOIN orders o ON o.customer_id=u.id
                    WHERE """+clause+""" GROUP BY u.id ORDER BY u.id DESC LIMIT ? OFFSET ?""",
                    args+[per_page,(page-1)*per_page]).fetchall()
                return 200,{'customers':[dict(r) for r in rows],'total':total,'page':page,
                             'per_page':per_page,'pages':max(1,(total+per_page-1)//per_page)},[]
        customer_orders=re.fullmatch(r'/api/owner/customers/(\d+)/orders',path)
        if customer_orders and method=='GET':
            self._require(ident,('owner',))
            cid=int(customer_orders[1])
            params=urllib.parse.parse_qs(env.get('QUERY_STRING',''))
            try:page=int(params.get('page',['1'])[0])
            except ValueError:raise ApiError(400,'Invalid order page.')
            if not 1<=page<=1000000:raise ApiError(400,'Invalid order page.')
            with self._conn(ident.demo) as db:
                customer=db.execute("SELECT id,name,email,active,created_at FROM users WHERE id=? AND role='customer'",(cid,)).fetchone()
                if not customer:raise ApiError(404,'Customer not found.')
                total=db.execute('SELECT COUNT(*) FROM orders WHERE customer_id=?',(cid,)).fetchone()[0]
                rows=db.execute("""SELECT o.*,u.name AS customer_name,d.name AS driver_name
                    FROM orders o JOIN users u ON u.id=o.customer_id
                    LEFT JOIN users d ON d.id=o.driver_id
                    WHERE o.customer_id=? ORDER BY o.id DESC LIMIT 20 OFFSET ?""",(cid,(page-1)*20)).fetchall()
                return 200,{'customer':dict(customer),'orders':[self._order_view(db,r,ident) for r in rows],
                            'total':total,'page':page,'pages':max(1,(total+19)//20)},[]
        if path=='/api/owner/shop-for-me' and method=='GET':
            self._require(ident,('owner',))
            params=urllib.parse.parse_qs(env.get('QUERY_STRING',''))
            try:page=int(params.get('page',['1'])[0])
            except ValueError:raise ApiError(400,'Invalid Shop for Me page.')
            if not 1<=page<=1000000:raise ApiError(400,'Invalid Shop for Me page.')
            group=params.get('status',['all'])[0]
            filters={
                'all':"o.service='shop_for_me'",
                'review':"o.service='shop_for_me' AND (o.status IN ('awaiting_approval','cancel_requested') OR o.requested_budget IS NOT NULL)",
                'active':"o.service='shop_for_me' AND o.status NOT IN ('delivered','collected','cancelled')",
                'completed':"o.service='shop_for_me' AND o.status IN ('delivered','collected','cancelled')",
            }
            if group not in filters:raise ApiError(400,'Invalid Shop for Me filter.')
            where=filters[group]
            with self._conn(ident.demo) as db:
                total=db.execute('SELECT COUNT(*) FROM orders o WHERE '+where).fetchone()[0]
                rows=db.execute("""SELECT o.*,u.name AS customer_name,d.name AS driver_name
                    FROM orders o JOIN users u ON u.id=o.customer_id LEFT JOIN users d ON d.id=o.driver_id
                    WHERE """+where+""" ORDER BY o.id DESC LIMIT 25 OFFSET ?""",((page-1)*25,)).fetchall()
                return 200,{'orders':[self._order_view(db,r,ident) for r in rows],'total':total,
                            'page':page,'pages':max(1,(total+24)//25),'status':group},[]
        if path=='/api/owner/products' and method=='GET':
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:return 200,{'products':[dict(r) for r in db.execute('SELECT * FROM products ORDER BY id DESC')]},[]
        if path=='/api/owner/products' and method=='POST':
            self._require(ident,('owner',));d=self._validate_product(self._read_json(env))
            with self._conn(ident.demo) as db:
                keys=list(d)
                cur=db.execute('INSERT INTO products ('+','.join(keys)+',created_at) VALUES ('+','.join('?' for _ in keys)+',?)',list(d.values())+[now()])
                return 201,{'id':cur.lastrowid},[]
        m=re.fullmatch(r'/api/owner/products/(\d+)',path)
        if m and method in ('PATCH','DELETE'):
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:
                oid=int(m[1])
                old=db.execute('SELECT * FROM products WHERE id=?',(oid,)).fetchone()
                if not old:raise ApiError(404,'Product not found.')
                if method=='DELETE':db.execute('UPDATE products SET active=0 WHERE id=?',(oid,));return 200,{'ok':True},[]
                new=self._validate_product(self._read_json(env),dict(old))
                db.execute('UPDATE products SET '+','.join(k+'=?' for k in new)+' WHERE id=?',list(new.values())+[oid])
                return 200,{'ok':True},[]
        if path=='/api/owner/upload' and method=='POST':
            self._require(ident,('owner',))
            content,ext=self._read_image(env)
            return 201,{'url':self._save_image(ident.demo,content,ext,'public')},[]
        if path.startswith('/media/public/') and method=='GET':
            filename=path.split('/')[-1]
            if not re.fullmatch(r'[0-9a-f]{40}\.(jpg|png|webp)',filename):raise ApiError(404,'Invalid file.')
            root=self.instance/('demo_uploads' if ident and ident.demo else 'uploads')/'public'
            return self._file(root/filename,mimetypes.guess_type(filename)[0],public=True)
        if path=='/api/owner/settings' and method=='PATCH':
            self._require(ident,('owner',))
            data=self._validate_settings(self._read_json(env))
            with self._conn(ident.demo) as db:
                for k,v in data.items():db.execute('UPDATE settings SET value=? WHERE name=?',(json.dumps(v),k))
                return 200,{'settings':self._settings(db)},[]
        if path=='/api/owner/drivers' and method=='GET':
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:return 200,{'drivers':[dict(r) for r in db.execute('SELECT id,name,email,active,created_at FROM users WHERE role="driver" ORDER BY id DESC')]},[]
        if path=='/api/owner/drivers' and method=='POST':
            self._require(ident,('owner',));d=self._read_json(env)
            self._check_name(d.get('name'));self._check_email(d.get('email'))
            pwd=d.get('password')
            if not isinstance(pwd,str) or len(pwd)<8:raise ApiError(400,'Driver password must contain at least 8 characters.')
            with self._conn(ident.demo) as db:
                r=db.execute('INSERT INTO users(email,name,password_hash,role,created_at) VALUES(?,?,?,?,?)',
                             (d['email'].strip().lower(),d['name'].strip(),hash_password(pwd),'driver',now()))
                return 201,{'id':r.lastrowid},[]
        m=re.fullmatch(r'/api/owner/drivers/(\d+)',path)
        if m and method=='PATCH':
            self._require(ident,('owner',));d=self._read_json(env)
            if type(d.get('active')) is not bool:raise ApiError(400,'active must be true or false.')
            with self._conn(ident.demo) as db:
                cur=db.execute('UPDATE users SET active=? WHERE id=? AND role="driver"',(int(d['active']),int(m[1])))
                if not cur.rowcount:raise ApiError(404,'Driver not found.')
                return 200,{'ok':True},[]
        m=re.fullmatch(r'/api/owner/orders/(\d+)/(approve|assign|cancellation|payment|spend|pickup|budget)',path)
        if m and method=='POST':
            self._require(ident,('owner',))
            oid=int(m[1]);verb=m[2];d=self._read_json(env)
            with self._conn(ident.demo) as db:
                row=db.execute('SELECT * FROM orders WHERE id=?',(oid,)).fetchone()
                if not row:raise ApiError(404,'Order not found.')
                if verb=='approve':
                    if row['status']!='awaiting_approval':raise ApiError(409,'Order is not awaiting approval.')
                    approved=d.get('approved') is True
                    if approved:
                        budget=row['budget'] if row['service']=='shop_for_me' else None
                        status='preparing_pickup' if row['fulfillment']=='pickup' else 'awaiting_assignment'
                        db.execute('UPDATE orders SET approval="approved",approved_budget=?,status=?,updated_at=? WHERE id=?',(budget,status,now(),oid))
                    else:self._cancel(db,row,ident.id,'Owner declined request')
                    self._event(db,oid,ident.id,'Approved' if approved else 'Declined')
                elif verb=='assign':
                    if row['fulfillment']!='delivery' or row['status']!='awaiting_assignment':raise ApiError(409,'Delivery order must be approved and awaiting assignment.')
                    driver_id=positive_int(d.get('driver_id'),'Driver ID',10**9)
                    drv=db.execute('SELECT * FROM users WHERE id=? AND role="driver" AND active=1',(driver_id,)).fetchone()
                    if not drv:raise ApiError(400,'Choose an active company driver.')
                    mode=self._settings(db)['assignment_method'];status='offered' if mode=='offer' else 'assigned'
                    db.execute('UPDATE orders SET driver_id=?,assignment_response=?,status=?,updated_at=? WHERE id=?',(driver_id,'pending' if mode=='offer' else 'direct',status,now(),oid))
                    self._event(db,oid,ident.id,'Driver '+('offered job' if mode=='offer' else 'assigned'),drv['name'])
                elif verb=='cancellation':
                    if row['status']!='cancel_requested':raise ApiError(409,'No cancellation request is pending.')
                    if d.get('approved') is True:
                        decision=str(d.get('cost_decision','')).strip()[:400]
                        if row['service']=='shop_for_me' and row['actual_spend'] is not None and not decision:
                            raise ApiError(400,'Record the decision about already-purchased items.')
                        self._cancel(db,row,ident.id,'Owner approved cancellation',decision)
                    else:
                        restored=row['previous_status'] or ('shopping' if row['service']=='shop_for_me' else 'en_route_pickup')
                        db.execute('UPDATE orders SET status=?,previous_status=NULL,cancel_reason=NULL,updated_at=? WHERE id=?',(restored,now(),oid))
                        self._event(db,oid,ident.id,'Cancellation declined','Order resumed')
                elif verb=='payment':
                    if row['status'] not in ('delivered','collected'):raise ApiError(409,'Order handoff must be completed first.')
                    if d.get('paid') is not True:raise ApiError(400,'Confirm payment received.')
                    db.execute('UPDATE orders SET payment_status="paid",updated_at=? WHERE id=?',(now(),oid))
                    self._event(db,oid,ident.id,'Payment recorded','Paid in person; not processed by RPF')
                elif verb=='pickup':
                    if row['fulfillment']!='pickup':raise ApiError(400,'Only pickup orders can use this action.')
                    status=d.get('status')
                    valid={'preparing_pickup':'ready_for_pickup','ready_for_pickup':'collected'}
                    if valid.get(row['status'])!=status:raise ApiError(409,'Invalid pickup status transition.')
                    started=row['work_started_at'] or now()
                    db.execute('UPDATE orders SET status=?,work_started_at=?,updated_at=? WHERE id=?',(status,started,now(),oid))
                    self._event(db,oid,ident.id,humanize_status(status))
                elif verb=='budget':
                    if row['service']!='shop_for_me' or row['requested_budget'] is None:
                        raise ApiError(409,'No customer-authorized budget request is pending.')
                    approved=d.get('approved') is True
                    if approved:
                        db.execute('UPDATE orders SET budget=?,approved_budget=?,requested_budget=NULL,updated_at=? WHERE id=?',(row['requested_budget'],row['requested_budget'],now(),oid))
                    else:
                        db.execute('UPDATE orders SET requested_budget=NULL,updated_at=? WHERE id=?',(now(),oid))
                    self._event(db,oid,ident.id,'Budget increase '+('approved' if approved else 'declined'),f'J${row["requested_budget"]}')
                else:
                    if row['service']!='shop_for_me':raise ApiError(400,'Not a Shop for Me order.')
                    spent=jmd(d.get('actual_spend'),'Actual spend')
                    if row['approved_budget'] is None or spent>row['approved_budget']:raise ApiError(409,'Actual spending exceeds the owner-approved budget.')
                    db.execute('UPDATE orders SET actual_spend=?,updated_at=? WHERE id=?',(spent,now(),oid))
                    self._event(db,oid,ident.id,'Shopping amount recorded',f'J${spent}')
                return 200,{'ok':True},[]
        m=re.fullmatch(r'/api/driver/orders/(\d+)/issue',path)
        if m and method=='POST':
            self._require(ident,('driver',))
            d=self._read_json(env);oid=int(m[1])
            pid=positive_int(d.get('product_id'),'Product ID',10**9)
            note=str(d.get('note') or '').strip()[:300]
            with self._conn(ident.demo) as db:
                row=db.execute('SELECT * FROM orders WHERE id=? AND driver_id=? AND service="shop_for_me" AND status="shopping"',(oid,ident.id)).fetchone()
                if not row:raise ApiError(409,'Shortages can only be reported while shopping an assigned Shop for Me order.')
                line=db.execute('SELECT * FROM order_items WHERE order_id=? AND product_id=? AND status IN ("active","replaced")',(oid,pid)).fetchone()
                if not line:raise ApiError(400,'Choose an active item in the shopping order.')
                if db.execute('SELECT 1 FROM shopping_issues WHERE order_id=? AND product_id=? AND status="pending"',(oid,pid)).fetchone():raise ApiError(409,'A shortage is already waiting for review.')
                policy=self._settings(db)['out_of_stock_policy']
                required_role='customer' if policy=='customer' else 'owner'
                r=db.execute('INSERT INTO shopping_issues(order_id,product_id,note,required_role,created_at,updated_at) VALUES(?,?,?,?,?,?)',(oid,pid,note,required_role,now(),now()))
                issue=db.execute('SELECT * FROM shopping_issues WHERE id=?',(r.lastrowid,)).fetchone()
                if policy=='skip':
                    self._resolve_issue(db,row,issue,ident.id,'skip',None)
                    return 200,{'message':'Unavailable item skipped under the owner policy.'},[]
                self._event(db,oid,ident.id,'Shopping item unavailable',f'{line["title"]}: '+note)
                return 201,{'message':f'Waiting for {required_role} decision.','issue_id':issue['id']},[]
        m=re.fullmatch(r'/api/driver/orders/(\d+)/(respond|status|location|receipt|proof)',path)
        if m and method=='POST':
            self._require(ident,('driver',));oid=int(m[1]);verb=m[2]
            with self._conn(ident.demo) as db:
                row=db.execute('SELECT * FROM orders WHERE id=? AND driver_id=?',(oid,ident.id)).fetchone()
                if not row:raise ApiError(403,'Job not assigned to you.')
                settings=self._settings(db)
                if verb=='respond':
                    d=self._read_json(env)
                    if row['status']!='offered':raise ApiError(409,'No open job offer.')
                    if d.get('accept') is True:
                        db.execute('UPDATE orders SET status="assigned",assignment_response="accepted",updated_at=? WHERE id=?',(now(),oid))
                        self._event(db,oid,ident.id,'Job accepted')
                    else:
                        db.execute('UPDATE orders SET driver_id=NULL,status="awaiting_assignment",assignment_response="declined",updated_at=? WHERE id=?',(now(),oid))
                        self._event(db,oid,ident.id,'Job declined','Owner can reassign')
                    return 200,{'ok':True},[]
                if verb=='status':
                    d=self._read_json(env);status=d.get('status')
                    if row['status']=='cancel_requested':raise ApiError(409,'Cancellation decision pending.')
                    nexts={'assigned':['shopping' if row['service']=='shop_for_me' else 'en_route_pickup'],
                           'en_route_pickup':['picked_up'],'shopping':['picked_up'],'picked_up':['out_for_delivery'],'out_for_delivery':['delivered']}
                    if status not in nexts.get(row['status'],[]):raise ApiError(409,'Invalid order status transition.')
                    if status=='picked_up' and row['service']=='shop_for_me':
                        if db.execute('SELECT 1 FROM shopping_issues WHERE order_id=? AND status="pending"',(oid,)).fetchone():raise ApiError(409,'Resolve all unavailable-item issues before finishing shopping.')
                        if settings['receipt_required'] and not row['receipt_image']:raise ApiError(409,'A store receipt must be uploaded first.')
                        if row['approved_budget'] is None:raise ApiError(409,'Shopping budget is not approved.')
                    if status=='delivered':
                        mode=settings['proof_method']
                        if mode in ('pin','both') and str(d.get('pin',''))!=self._pin(row):raise ApiError(400,'Customer delivery PIN is incorrect.')
                        if mode in ('photo','both') and not row['proof_image']:raise ApiError(409,'Delivery photo is required.')
                    started=row['work_started_at'] or (now() if status in ('shopping','en_route_pickup') else None)
                    db.execute('UPDATE orders SET status=?,work_started_at=?,updated_at=? WHERE id=?',(status,started,now(),oid))
                    self._event(db,oid,ident.id,status.replace('_',' ').title())
                    return 200,{'ok':True},[]
                if verb=='location':
                    if not settings['gps_enabled']:raise ApiError(403,'Live tracking is disabled by the owner.')
                    if row['status'] not in ('assigned','en_route_pickup','shopping','picked_up','out_for_delivery'):raise ApiError(409,'Location tracking is only allowed during active jobs.')
                    d=self._read_json(env);lat=coord(d.get('lat'),True);lng=coord(d.get('lng'),False)
                    db.execute('UPDATE orders SET driver_lat=?,driver_lng=?,driver_location_at=? WHERE id=?',(lat,lng,now(),oid))
                    return 200,{'ok':True},[]
                if verb in ('receipt','proof'):
                    if row['status'] in ('cancelled','delivered'):raise ApiError(409,'Job is closed.')
                    if verb=='receipt' and (row['service']!='shop_for_me' or row['status'] not in ('assigned','shopping')):raise ApiError(409,'Receipts can only be uploaded for active Shop for Me shopping jobs.')
                    if verb=='proof' and row['status'] not in ('assigned','shopping','en_route_pickup','picked_up','out_for_delivery'):raise ApiError(409,'Proof photos can only be uploaded for active jobs.')
                    img,ext=self._read_image(env);name=self._save_image(ident.demo,img,ext,verb)
                    key='receipt_image' if verb=='receipt' else 'proof_image'
                    db.execute(f'UPDATE orders SET {key}=?,updated_at=? WHERE id=?',(name.removeprefix('/media/'),now(),oid))
                    self._event(db,oid,ident.id,verb.title()+' photo uploaded')
                    return 201,{'ok':True},[]
        if path=='/api/owner/applications' and method=='GET':
            self._require(ident,('owner',))
            with self._conn(ident.demo) as db:return 200,{'applications':[dict(r) for r in db.execute('SELECT id,email,name,status,created_at FROM driver_applications ORDER BY id DESC')]},[]
        if path=='/api/driver/apply' and method=='POST':
            if ident:raise ApiError(400,'Sign out before applying.')
            d=self._read_json(env);self._check_name(d.get('name'));self._check_email(d.get('email'))
            pwd=d.get('password')
            if not isinstance(pwd,str) or len(pwd)<8:raise ApiError(400,'Password must contain at least 8 characters.')
            with self._conn() as db:
                if not self._settings(db)['public_driver_signup']:raise ApiError(403,'Public driver applications are disabled.')
                db.execute('INSERT INTO driver_applications(email,name,password_hash,created_at) VALUES(?,?,?,?)',
                           (d['email'].lower().strip(),d['name'].strip(),hash_password(pwd),now()))
                return 201,{'message':'Application submitted for owner review.'},[]
        m=re.fullmatch(r'/api/owner/applications/(\d+)',path)
        if m and method=='POST':
            self._require(ident,('owner',));d=self._read_json(env)
            with self._conn(ident.demo) as db:
                app=db.execute('SELECT * FROM driver_applications WHERE id=? AND status="pending"',(int(m[1]),)).fetchone()
                if not app:raise ApiError(404,'Pending application not found.')
                approved=d.get('approved') is True
                if approved:
                    db.execute('INSERT INTO users(email,name,password_hash,role,created_at) VALUES(?,?,?,?,?)',(app['email'],app['name'],app['password_hash'],'driver',now()))
                db.execute('UPDATE driver_applications SET status=? WHERE id=?',('approved' if approved else 'rejected',app['id']))
                return 200,{'ok':True},[]
        raise ApiError(404,'Page or endpoint not found.')

    def _order_for(self,db,oid,ident):
        row=db.execute('SELECT o.*,u.name AS customer_name,d.name AS driver_name FROM orders o JOIN users u ON u.id=o.customer_id LEFT JOIN users d ON d.id=o.driver_id WHERE o.id=?',(oid,)).fetchone()
        if not row:raise ApiError(404,'Order not found.')
        if ident.role=='customer' and row['customer_id']!=ident.id:raise ApiError(403,'Not your order.')
        if ident.role=='driver' and row['driver_id']!=ident.id:raise ApiError(403,'Not your job.')
        return row

    def _resolve_issue(self,db,row,issue,actor,resolution,replacement_id):
        if resolution not in ('skip','replace'):raise ApiError(400,'Choose skip or an available RPF replacement.')
        line=db.execute('SELECT * FROM order_items WHERE order_id=? AND product_id=? AND status IN ("active","replaced")',(row['id'],issue['product_id'])).fetchone()
        if not line:raise ApiError(409,'Original order item is no longer active.')
        active=db.execute('SELECT COUNT(*) FROM order_items WHERE order_id=? AND status IN ("active","replaced")',(row['id'],)).fetchone()[0]
        if resolution=='skip' and active<=1:raise ApiError(409,'Cannot skip the final item. Ask the owner to review cancellation of the shopping order.')
        qty=line['quantity'];new_amount=0;new_name='skipped'
        if resolution=='replace':
            pid=positive_int(replacement_id,'Replacement product ID',10**9)
            if pid==line['product_id']:raise ApiError(400,'Replacement must be a different listed product.')
            product=db.execute('SELECT * FROM products WHERE id=? AND active=1 AND stock>=?',(pid,qty)).fetchone()
            if not product:raise ApiError(409,'Replacement product is not available in the required quantity.')
            new_amount=product['price_jmd']*qty;new_name=product['title']
        revised=row['subtotal']-line['total']+new_amount
        if revised<0 or row['approved_budget'] is None or revised>row['approved_budget']:
            raise ApiError(409,'Replacement exceeds the approved shopping budget. Customer must request an increase and owner must approve before spending.')
        db.execute('UPDATE products SET stock=stock+? WHERE id=?',(qty,line['product_id']))
        if resolution=='replace':
            db.execute('UPDATE products SET stock=stock-? WHERE id=?',(qty,pid))
            db.execute('UPDATE order_items SET product_id=?,title=?,unit_price=?,total=?,status="replaced" WHERE id=?',(pid,product['title'],product['price_jmd'],new_amount,line['id']))
        else:db.execute('UPDATE order_items SET total=0,status="skipped" WHERE id=?',(line['id'],))
        # Keep the placed-order discount snapshot when shopping changes; it can
        # never exceed the remaining merchandise subtotal.
        discount=min(revised,row['discount_jmd'])
        tax=round_money(D(revised-discount+row['delivery_fee'])*D(str(row['applied_tax_rate']))/D(100))
        total=revised-discount+row['delivery_fee']+row['service_fee']+tax
        db.execute('UPDATE orders SET subtotal=?,discount_jmd=?,tax=?,total=?,updated_at=? WHERE id=?',(revised,discount,tax,total,now(),row['id']))
        db.execute('UPDATE shopping_issues SET status="resolved",resolution=?,replacement_product_id=?,resolved_by=?,updated_at=? WHERE id=?',(resolution,pid if resolution=='replace' else None,actor,now(),issue['id']))
        self._event(db,row['id'],actor,'Shopping shortage resolved',f'{line["title"]}: {resolution} → {new_name}; revised total J${total}')

    def _cancel(self,db,row,actor,reason,decision=''):
        # Items are returned to listed stock only when work has not started.
        if not row['work_started_at']:
            for item in db.execute('SELECT product_id,quantity FROM order_items WHERE order_id=?',(row['id'],)):
                db.execute('UPDATE products SET stock=stock+? WHERE id=?',(item['quantity'],item['product_id']))
        db.execute('UPDATE orders SET status="cancelled",approval="declined",cost_decision=?,updated_at=? WHERE id=?',(decision,now(),row['id']))
        self._event(db,row['id'],actor,reason,decision)

    def _place_order(self,ident,data):
        amounts=self._cart_quantities(data.get('items'))
        service=data.get('service','marketplace')
        if service not in ('marketplace','shop_for_me'):raise ApiError(400,'Unknown service.')
        fulfillment='delivery' if service=='shop_for_me' else data.get('fulfillment')
        if fulfillment not in ('pickup','delivery'):raise ApiError(400,'Select pickup or delivery.')
        address=str(data.get('address') or '').strip()[:300]
        if fulfillment=='delivery' and len(address)<8:raise ApiError(400,'Enter a delivery address (at least 8 characters).')
        notes=str(data.get('notes') or '').strip()[:500]
        with self._conn(ident.demo) as db:
            db.execute('BEGIN IMMEDIATE')
            settings=self._settings(db)
            if fulfillment=='delivery' and not settings['delivery_enabled']:raise ApiError(403,'Delivery is currently unavailable. You can choose pickup for a marketplace order.')
            if service=='shop_for_me' and not settings['shop_for_me_enabled']:raise ApiError(403,'Shop for Me is currently unavailable.')
            subtotal,lines=self._price_items(db,amounts)
            coupon_code,discount=self._coupon_discount(db,data.get('coupon_code'),subtotal)
            budget=None;funding=None
            if service=='shop_for_me':
                budget=jmd(data.get('budget'),'Shopping budget',subtotal)
                funding=data.get('funding')
                if funding not in ('company','customer'):raise ApiError(400,'Select a Shop for Me funding option.')
                if not settings['shop_funding_'+funding]:raise ApiError(403,'That funding option is currently disabled.')
            distance_lat=distance_lng=None
            fee=0
            if fulfillment=='delivery':
                if settings['delivery_method']=='flat':fee=settings['flat_delivery_fee']
                else:
                    if settings['store_lat'] is None or settings['store_lng'] is None:raise ApiError(409,'Owner must configure store coordinates before distance-based delivery is available.')
                    distance_lat=coord(data.get('lat'),True);distance_lng=coord(data.get('lng'),False)
                    km=road_distance_km(settings['store_lat'],settings['store_lng'],distance_lat,distance_lng)
                    fee=round_money(D(settings['distance_base_fee'])+D(str(km))*D(settings['distance_per_km']))
            service_fee=settings['shop_service_fee'] if service=='shop_for_me' else 0
            tax=round_money(D(subtotal-discount+fee)*D(str(settings['tax_rate']))/D(100))
            total=subtotal-discount+fee+service_fee+tax
            approval_required=service=='shop_for_me' or settings['approval_marketplace']
            status='awaiting_approval' if approval_required else ('preparing_pickup' if fulfillment=='pickup' else 'awaiting_assignment')
            approval='pending' if approval_required else 'approved'
            stamp=now()
            cur=db.execute('''INSERT INTO orders(customer_id,service,fulfillment,status,approval,funding,address,destination_lat,destination_lng,notes,subtotal,delivery_fee,service_fee,tax,total,applied_tax_rate,budget,approved_budget,proof_salt,created_at,updated_at,coupon_code,discount_jmd)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                           (ident.id,service,fulfillment,status,approval,funding,address,distance_lat,distance_lng,notes,subtotal,fee,service_fee,tax,total,str(settings['tax_rate']),budget,None if approval_required else budget,secrets.token_hex(12),stamp,stamp,coupon_code,discount))
            oid=cur.lastrowid
            for pid,title,qty,price,amount in lines:
                db.execute('INSERT INTO order_items(order_id,product_id,title,quantity,unit_price,total) VALUES(?,?,?,?,?,?)',(oid,pid,title,qty,price,amount))
                db.execute('UPDATE products SET stock=stock-? WHERE id=?',(qty,pid))
            self._event(db,oid,ident.id,'Order placed',f'{service} / {fulfillment}')
            return 201,{'order_id':oid,'status':status,'subtotal':subtotal,'coupon_code':coupon_code,'discount_jmd':discount,'delivery_fee':fee,'service_fee':service_fee,'tax':tax,'total':total,'message':'Payment is made in person at handoff. No payment has been processed.'},[]

    def _public_image_url(self,url):
        return bool(re.fullmatch(r'/media/public/[0-9a-f]{40}\.(jpg|png|webp)',url) or re.fullmatch(r'/static/images/[A-Za-z0-9_-]+\.svg',url))

    def _validate_product(self,d,existing=None):
        if existing: d={**existing,**d}
        for k in ('title','description','category','owner_label'):
            if not isinstance(d.get(k),str) or not 1<=len(d[k].strip())<= (160 if k=='description' else 80):raise ApiError(400,f'Invalid {k}.')
        jmd(d.get('price_jmd'),'Price',0);jmd(d.get('stock'),'Stock',0,1_000_000)
        url=d.get('image_url','')
        if not isinstance(url,str) or len(url)>300 or (url and not self._public_image_url(url)):raise ApiError(400,'Upload a valid product image first.')
        if type(d.get('active',1)) not in (int,bool):raise ApiError(400,'Invalid visibility.')
        keys=('title','description','category','owner_label','price_jmd','stock','image_url','active')
        return {k:d.get(k, '' if k=='image_url' else 1 if k=='active' else None) for k in keys}

    def _validate_settings(self,d):
        if not d:raise ApiError(400,'No settings supplied.')
        allowed=set(SETTINGS_DEFAULT)
        if any(k not in allowed for k in d):raise ApiError(400,'Unknown setting.')
        for k,v in d.items():
            if k in ('business_name','tagline','store_message'):
                if not isinstance(v,str) or len(v)>350 or len(v.strip())<1:raise ApiError(400,f'Invalid {k}.')
            elif k=='business_contact_email':
                if not isinstance(v,str) or len(v)>254:raise ApiError(400,'Enter a valid public contact email.')
                v=v.strip()
                if v:self._check_email(v)
                d[k]=v
            elif k=='business_contact_phone':
                if (not isinstance(v,str) or len(v)>40 or
                    (v.strip() and (not re.fullmatch(r'\+?[0-9 ()-]+',v.strip()) or not 7<=len(re.sub(r'\D','',v))<=15))):
                    raise ApiError(400,'Enter a public contact phone number containing 7–15 digits.')
                d[k]=v.strip()
            elif k in ('primary_color','accent_color','background_color'):
                if not isinstance(v,str) or not re.fullmatch('#[0-9a-fA-F]{6}',v):raise ApiError(400,'Choose a valid hex color.')
            elif k in ('logo_url','app_icon_url','cover_url'):
                if not isinstance(v,str) or (v and not self._public_image_url(v)):raise ApiError(400,'Invalid image URL.')
            elif k=='photo_layout':
                if not isinstance(v,list) or len(v)>12:raise ApiError(400,'Maximum 12 storefront photos.')
                for item in v:
                    if not isinstance(item,dict) or set(item)!={'url','x','y','w'}:raise ApiError(400,'Invalid photo layout.')
                    if not isinstance(item['url'],str) or not self._public_image_url(item['url']):raise ApiError(400,'Invalid layout image.')
                    for field in ('x','y','w'):
                        if type(item[field]) not in (int,float) or not 0<=item[field]<=100:raise ApiError(400,'Invalid photo position.')
                    if item['w']<10 or item['x']+item['w']>100:raise ApiError(400,'Photo width exceeds layout.')
            elif k in ('tax_rate',):
                try:val=D(str(v))
                except decimal.InvalidOperation:raise ApiError(400,'Invalid tax rate.')
                if not D(0)<=val<=D(35):raise ApiError(400,'Tax rate must be 0–35%.')
                d[k]=str(val)
            elif k in ('flat_delivery_fee','distance_base_fee','distance_per_km','shop_service_fee'):jmd(v,k)
            elif k in ('store_lat','store_lng'):
                if v is not None:d[k]=coord(v,k=='store_lat')
            elif k=='delivery_method':
                if v not in ('flat','distance'):raise ApiError(400,'Choose flat or distance-based delivery.')
            elif k=='assignment_method':
                if v not in ('offer','direct'):raise ApiError(400,'Choose offer or direct assignment.')
            elif k=='proof_method':
                if v not in ('photo','pin','both'):raise ApiError(400,'Choose photo, PIN or both.')
            elif k=='out_of_stock_policy':
                if v not in ('customer','skip','owner'):raise ApiError(400,'Choose a valid out-of-stock policy.')
            elif type(v) is not bool:raise ApiError(400,f'{k} must be true or false.')
        return d


# WSGI entry point for Gunicorn and other compatible production hosts.
_wsgi_app=None
def application(environ,start_response):
    global _wsgi_app
    if _wsgi_app is None:_wsgi_app=CarryCartApp()
    return _wsgi_app(environ,start_response)

def main():
    parser=argparse.ArgumentParser(description='RPF marketplace server')
    parser.add_argument('command',nargs='?',default='run',choices=['run','init','create-owner'])
    parser.add_argument('--host',default=os.environ.get('HOST','127.0.0.1'))
    parser.add_argument('--port',default=int(os.environ.get('PORT','8000')),type=int)
    args=parser.parse_args();app=CarryCartApp()
    if args.command=='init':print('RPF database initialized:',app.dbpath);return
    if args.command=='create-owner':
        print('Owner creation is private; the public website cannot create owner accounts.')
        try:
            app.create_owner(input('Owner email: ').strip(),input('Owner name: ').strip(),getpass.getpass('Owner password (10+ characters): '),getpass.getpass('Owner access code (7+ characters): '))
        except ApiError as e:print('Error:',e.message);sys.exit(1)
        print('Owner account created successfully.');return
    print(f'RPF running on http://{args.host}:{args.port} (production={app.production},demo={app.demo_enabled})')
    with make_server(args.host,args.port,app,server_class=ThreadingWSGIServer,handler_class=WSGIRequestHandler) as httpd:
        httpd.serve_forever()

if __name__=='__main__':main()
