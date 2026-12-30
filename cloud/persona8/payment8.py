"""Persona 8, isolated YooKassa checkout. No live payments."""
import base64, hashlib, json, re, time, urllib.request, urllib.parse, uuid

SECRET_ID = None
PRICE = 890000
RETURN_URL = 'https://balansum.ru/persona-demo-8#payment'
API = 'https://api.yookassa.ru/v3/'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def request(url,headers,body=None):
    req=urllib.request.Request(url,headers=headers,data=body)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=12) as res:
        return json.load(res)

def client(token):
    payload=request('https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/'+SECRET_ID+'/payload',
                    {'Authorization':'Bearer '+token})
    keys={e['key']:e.get('textValue','') for e in payload['entries']}
    shop,secret=keys['SHOP_ID'],keys['SECRET_KEY']
    if not shop.isdigit() or not secret: raise ValueError()
    auth='Basic '+base64.b64encode((shop+':'+secret).encode()).decode()
    def ask(path,attempt=None,body=None):
        headers={'Authorization':auth}
        if body is not None:
            headers.update({'Content-Type':'application/json','Idempotence-Key':attempt})
        return request(API+path,headers,json.dumps(body).encode() if body is not None else None)
    me=ask('me')
    if me.get('test') is not True or str(me.get('account_id'))!=shop: raise ValueError()
    return shop,ask

def amount(price):
    return {'value':f'{price//100}.{price%100:02d}','currency':'RUB'}

def create_body(row):
    return dict(amount=amount(row.price),capture=True,
                confirmation=dict(type='redirect',return_url=RETURN_URL),
                metadata=dict(order_id=row.id,attempt=row.attempt),
                description='Персональная аудиопрактика')

def verify(row,p,shop):
    pid=p['id']
    if str(uuid.UUID(pid))!=pid or (row.provider and row.provider!=pid): raise ValueError()
    if p.get('test') is not True or str(p['recipient']['account_id'])!=shop: raise ValueError()
    if p['metadata'].get('order_id')!=row.id or p['metadata'].get('attempt')!=row.attempt: raise ValueError()
    if p['amount']!=amount(row.price) or row.price!=PRICE: raise ValueError()
    state=p['status']
    if state not in ('pending','waiting_for_capture','succeeded','canceled'): raise ValueError()
    if not isinstance(p['paid'],bool) or (state!='waiting_for_capture' and p['paid']!=(state=='succeeded')): raise ValueError()
    url=(p.get('confirmation') or {}).get('confirmation_url')
    if url:
        u=urllib.parse.urlsplit(url)
        if u.scheme!='https' or u.netloc not in ('yoomoney.ru','yookassa.ru') or '\\' in url: raise ValueError()
    return {'succeeded':'test_paid','canceled':'test_canceled'}.get(state,'test_pending'),url if state=='pending' else None

def checkout(db,oid,action,shop,ask):
    def get():
        rows=db.execute("""DECLARE $id AS Utf8;
            SELECT id,status,attempt,provider,price,started,deadline FROM p8_orders WHERE id=$id;""",id=oid)[0].rows
        if not rows: raise ValueError()
        return rows[0]
    now=int(time.time()*1000)
    row=get()
    if action=='checkout' and row.status=='demo_saved':
        attempt=str(uuid.uuid4())
        db.execute("""DECLARE $id AS Utf8; DECLARE $a AS Utf8; DECLARE $now AS Int64; DECLARE $price AS Int64;
            $orders=SELECT id FROM p8_orders WHERE id=$id AND status='demo_saved'u AND deadline>$now;
            INSERT INTO p8_unique_keys(kind,key_hash,oid) SELECT 'test_attempt'u,$a,id FROM $orders;
            UPDATE p8_orders SET status='test_pending'u,attempt=$a,price=$price,started=$now
            WHERE id=$id AND status='demo_saved'u AND deadline>$now;""",id=oid,a=attempt,now=now,price=PRICE)
        row=get()
    if row.status in ('test_paid','test_canceled'): return dict(status=row.status)
    if row.status!='test_pending' or row.price!=PRICE: raise ValueError()
    if row.provider:
        p=ask('payments/'+str(uuid.UUID(row.provider)))
    else:
        if now-row.started>=72000000: return dict(status='review')
        if action!='checkout': return dict(status='retry')
        p=ask('payments',row.attempt,create_body(row))
    state,link=verify(row,p,shop)
    db.execute("""DECLARE $id AS Utf8; DECLARE $a AS Utf8; DECLARE $pid AS Utf8;
        DECLARE $state AS Utf8; DECLARE $now AS Int64;
        INSERT INTO p8_unique_keys(kind,key_hash,oid)
        SELECT 'test_provider'u,$pid,id FROM p8_orders
        WHERE id=$id AND attempt=$a AND provider IS NULL AND status='test_pending'u;
        UPDATE p8_orders SET status=$state,provider=$pid,checked=$now
        WHERE id=$id AND attempt=$a AND status='test_pending'u AND (provider IS NULL OR provider=$pid);""",
        id=oid,a=row.attempt,pid=p['id'],state=state,now=now)
    current=get()
    if current.provider!=p['id']: raise ValueError()
    return dict(status=current.status,url=link if current.status=='test_pending' else None)

def handle(data,context):
    if not SECRET_ID: return {'status':'disabled'}
    raw=data.get('request','')
    if not re.fullmatch('[a-f0-9]{64}',raw): raise ValueError()
    oid='demo8-'+hashlib.sha256(raw.encode()).hexdigest()[:32]
    if oid!=data.get('id'): raise ValueError()
    from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb
    token=context.token['access_token']
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            return checkout(db,oid,data['action'],*client(token))
