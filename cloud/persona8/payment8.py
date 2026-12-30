"""Persona 8, invite-only YooKassa checkout."""
import hmac, os, base64, hashlib, json, re, time, urllib.request, urllib.parse, uuid

DEFAULT_RUB = 100
RETURN_URL = 'https://balansum.ru/persona-demo-8#p8return'
API = 'https://api.yookassa.ru/v3/'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def request(url,headers,body=None):
    req=urllib.request.Request(url,headers=headers,data=body)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=12) as res:
        return json.load(res)

def client(token,secret_id,*,sandbox=False):
    payload=request('https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/'+secret_id+'/payload',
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
    if sandbox:
        if me.get('test') is not True: raise ValueError('TEST_REQUIRED')
    elif me.get('test') is True: raise ValueError('TEST_STORE')
    elif me.get('test') is not False: raise ValueError('MODE_MISSING')
    if 'account_id' not in me: raise ValueError('ACCOUNT_MISSING')
    if str(me['account_id'])!=shop: raise ValueError('ACCOUNT_MISMATCH')
    return shop,ask

def amount(price):
    return {'value':f'{price//100}.{price%100:02d}','currency':'RUB'}

def receipt_code(row):
    return hmac.new(row.attempt.encode(),('p8-receipt-v1:'+row.id).encode(),'sha256').hexdigest()

def receipt_status(data,token):
    from live8 import connection, settings
    oid,code=data.get('id',''),data.get('receipt','')
    if not re.fullmatch('(?:live8|demo8)-[0-9a-f]{32}',oid) or not re.fullmatch('[0-9a-f]{64}',code):
        raise ValueError()
    with connection(token) as db:
        rows=db.execute("""DECLARE $id AS Utf8;
            SELECT id,attempt,status,started,price,pilot FROM p8_orders WHERE id=$id;""",id=oid)[0].rows
        if not rows or not rows[0].attempt or not hmac.compare_digest(receipt_code(rows[0]),code):
            raise ValueError()
        row=rows[0]
        if not row.started or time.time()*1000>row.started+86400000:
            return dict(status='expired')
        state=row.status
        sandbox=oid.startswith('demo8-')
        if sandbox:
            from storage8 import key_boxes
            records=db.execute("DECLARE $id AS Utf8; SELECT proof FROM p8_meta WHERE id=$id;",id='sandbox_'+row.pilot)[0].rows
            if not records: raise ValueError()
            raw=records[0].proof
            if hashlib.sha256(raw).hexdigest()!=row.pilot: raise ValueError()
            sid,shop,price,_,mode=json.loads(key_boxes(token)[0].decrypt(raw[:12],raw[12:],AAD))
            if mode!='sandbox' or price!=row.price: raise ValueError()
            cfg=dict(sid=sid,shop=shop)
        if state=='pilot_pending':
            if not sandbox: cfg=settings(token)
            shop,ask=client(token,cfg['sid'],sandbox=sandbox)
            if shop!=cfg['shop']: raise ValueError()
            state=checkout(db,oid,'payment_status',shop,ask,row.price,row.pilot,row.started+7200000,sandbox=sandbox)['status']
        return dict(status=state,id=oid,price=row.price,sandbox=sandbox)

def create_body(row,*,sandbox=False):
    return dict(amount=amount(row.price),capture=True,
                confirmation=dict(type='redirect',return_url=('https://balansum.ru/persona-start?v=8.7'+('&sandbox=1' if sandbox else '')+'#p8return=')+row.id+'.'+receipt_code(row) if row.id.startswith('live8-') or sandbox else RETURN_URL),
                metadata=dict(order_id=row.id,attempt=row.attempt),
                description='Персональная аудиопрактика')

def verify(row,p,shop,*,sandbox=False):
    pid=p['id']
    if str(uuid.UUID(pid))!=pid or (row.provider and row.provider!=pid): raise ValueError()
    if p.get('test') is not sandbox or str(p['recipient']['account_id'])!=shop: raise ValueError()
    if p['metadata'].get('order_id')!=row.id or p['metadata'].get('attempt')!=row.attempt: raise ValueError()
    if p['amount']!=amount(row.price): raise ValueError()
    state=p['status']
    if state not in ('pending','waiting_for_capture','succeeded','canceled'): raise ValueError()
    if not isinstance(p['paid'],bool) or (state!='waiting_for_capture' and p['paid']!=(state=='succeeded')): raise ValueError()
    url=(p.get('confirmation') or {}).get('confirmation_url')
    if url:
        u=urllib.parse.urlsplit(url)
        if u.scheme!='https' or u.netloc not in ('yoomoney.ru','yookassa.ru') or '\\' in url: raise ValueError()
    return {'succeeded':'pilot_paid','canceled':'pilot_canceled'}.get(state,'pilot_pending'),url if state=='pending' else None

def checkout(db,oid,action,shop,ask,price,invite,expires,*,sandbox=False):
    if sandbox and not oid.startswith('demo8-'): raise ValueError()
    def get():
        rows=db.execute("""DECLARE $id AS Utf8;
            SELECT id,status,attempt,provider,price,started,deadline,pilot FROM p8_orders WHERE id=$id;""",id=oid)[0].rows
        if not rows: raise ValueError()
        return rows[0]
    now=int(time.time()*1000)
    row=get()
    if row.pilot!=invite or row.price!=price: raise ValueError()
    if action=='checkout' and row.status=='pilot_ready':
        if now>=expires or now>=row.deadline: return dict(status='expired')
        attempt=str(uuid.uuid4())
        db.execute("""DECLARE $id AS Utf8; DECLARE $a AS Utf8; DECLARE $now AS Int64; DECLARE $price AS Int64; DECLARE $invite AS Utf8;
            $orders=SELECT id FROM p8_orders WHERE id=$id AND status='pilot_ready'u AND deadline>$now;
            INSERT INTO p8_unique_keys(kind,key_hash,oid) SELECT 'pilot_attempt'u,$a,id FROM $orders;
            INSERT INTO p8_unique_keys(kind,key_hash,oid) SELECT 'pilot_invite'u,$invite,id FROM $orders;
            UPDATE p8_orders SET pilot=$invite,status='pilot_pending'u,attempt=$a,price=$price,started=$now
            WHERE id=$id AND status='pilot_ready'u AND deadline>$now;""",id=oid,a=attempt,now=now,price=price,invite=invite)
        row=get()
    if row.pilot!=invite or row.price!=price: raise ValueError()
    if row.status in ('pilot_paid','pilot_canceled'): return dict(status=row.status)
    if row.status!='pilot_pending': raise ValueError()
    if row.provider:
        p=ask('payments/'+str(uuid.UUID(row.provider)))
    else:
        if now>=expires or now-row.started>=72000000: return dict(status='review')
        if action!='checkout': return dict(status='retry')
        p=ask('payments',row.attempt,create_body(row,sandbox=sandbox))
    state,link=verify(row,p,shop,sandbox=sandbox)
    db.execute("""DECLARE $id AS Utf8; DECLARE $a AS Utf8; DECLARE $pid AS Utf8;
        DECLARE $state AS Utf8; DECLARE $now AS Int64;
        INSERT INTO p8_unique_keys(kind,key_hash,oid)
        SELECT 'pilot_provider'u,$pid,id FROM p8_orders
        WHERE id=$id AND attempt=$a AND provider IS NULL AND status='pilot_pending'u;
        UPDATE p8_orders SET status=$state,provider=$pid,checked=$now,paid_at=IF($state='pilot_paid'u,$now,paid_at)
        WHERE id=$id AND attempt=$a AND status='pilot_pending'u AND (provider IS NULL OR provider=$pid);""",
        id=oid,a=row.attempt,pid=p['id'],state=state,now=now)
    current=get()
    if current.provider!=p['id']: raise ValueError()
    return dict(status=current.status,url=link if current.status=='pilot_pending' else None)


AAD=b'p8:yookassa:invitation:1'

def issue(data,context):
    from storage8 import key_boxes
    token=context.token['access_token']
    sid=data['secret_id']
    rub=data.get('rub',DEFAULT_RUB)
    if type(rub)!=int or not 1<=rub<=100000 or not re.fullmatch('[a-z0-9]{20}',sid): raise ValueError()
    sandbox=data.get('sandbox') is True
    shop,_=client(token,sid,sandbox=sandbox)
    box,_=key_boxes(token)
    nonce=os.urandom(12)
    value=json.dumps([sid,shop,rub*100,int(time.time()*1000)+7200000]+(['sandbox'] if sandbox else [])).encode()
    return {'invite':(nonce+box.encrypt(nonce,value,AAD)).hex(),'rub':rub}

def handle(data,context):
    from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb
    if data.get('action')=='payment_status' and 'receipt' in data:
        return receipt_status(data,context.token['access_token'])
    invite=data.get('invite','')
    if not re.fullmatch('[0-9a-f]{100,400}',invite): raise ValueError()
    token=context.token['access_token']
    box,_=key_boxes(token)
    raw=bytes.fromhex(invite)
    parts=json.loads(box.decrypt(raw[:12],raw[12:],AAD))
    sid,shop,price,expires=parts[:4]
    live=len(parts)==5 and parts[4]=='live8'
    sandbox=len(parts)==5 and parts[4]=='sandbox'
    if sandbox and data['action']=='checkout' and expires<=time.time()*1000: return dict(status='expired')
    if live and data['action']!='payment_status':
        from live8 import settings
        cfg=settings(token)
        if not cfg or not cfg['open'] or [cfg['sid'],cfg['shop'],cfg['price']]!=parts[:3]:
            return dict(status='closed')
    if data['action']=='quote':
        if expires<=time.time()*1000: return dict(status='expired')
        return dict(status='available',price=price,live=live,sandbox=sandbox)
    owner=data.get('request','')
    if not re.fullmatch('[a-f0-9]{64}',owner): raise ValueError()
    oid=('live8-' if live else 'demo8-')+hashlib.sha256(owner.encode()).hexdigest()[:32]
    if oid!=data.get('id'): raise ValueError()
    digest=hashlib.sha256(raw).hexdigest()
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            current,ask=client(token,sid,sandbox=sandbox)
            if current!=shop: raise ValueError()
            if sandbox and data['action']=='checkout':
                db.execute("DECLARE $id AS Utf8; DECLARE $p AS String; UPSERT INTO p8_meta(id,proof) VALUES ($id,$p);",id='sandbox_'+digest,p=raw)
            result=checkout(db,oid,data['action'],shop,ask,price,digest,expires,sandbox=sandbox)
            if data['action']=='payment_status':
                result.update(id=oid,price=price,sandbox=sandbox)
            return result

def selftest():
    from types import SimpleNamespace
    row=SimpleNamespace(price=10000,provider=None,id='example',attempt='attempt')
    body=create_body(row)
    assert body['amount']=={'value':'100.00','currency':'RUB'}
    assert set(body)=={'amount','capture','confirmation','metadata','description'}
    p=dict(id=str(uuid.uuid4()),test=False,recipient={'account_id':'1'},metadata=body['metadata'],
           amount=body['amount'],status='succeeded',paid=True)
    assert verify(row,p,'1')==('pilot_paid',None)
    for change in (dict(test=True),dict(amount=amount(890000)),dict(recipient={'account_id':'2'}),
                   dict(metadata={}),dict(paid=False),dict(confirmation={'confirmation_url':'https://example.org'})):
        try: verify(row,dict(p,**change),'1')
        except ValueError: continue
        raise AssertionError('unverified')
    assert verify(row,dict(p,status='canceled',paid=False),'1')[0]=='pilot_canceled'
    assert verify(row,dict(p,status='pending',paid=False),'1')[0]=='pilot_pending'
