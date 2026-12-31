"""Live configuration may only be changed through IAM-authenticated direct invocations."""
import base64, hashlib, hmac, json, os, re, time
from contextlib import contextmanager
import payment8
from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb

@contextmanager
def connection(token):
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            yield Storage(pool,token)

def settings(token):
    with connection(token) as db:
        rows=db.execute("SELECT proof FROM p8_meta WHERE id='store_v1'u;")[0].rows
    if not rows: return None
    raw=rows[0].proof
    return json.loads(key_boxes(token)[0].decrypt(raw[:12],raw[12:],b'store-v1'))

def configure(event,context):
    token=context.token['access_token']
    rub=event['rub']
    if type(rub)!=int or not 0<=rub<=100000: raise ValueError()
    prev=settings(token)
    if event.get('price_only') is True:
        if not prev or not prev['open'] or rub<1 or prev['price']!=event.get('expected_kopeks'):
            raise ValueError('Store changed')
        cfg=dict(prev,price=rub*100)
    elif rub==0:
        if not prev: return {'open':False}
        cfg=dict(prev,open=False)
    else:
        sid=event['secret_id']
        if not re.fullmatch('[a-z0-9]{20}',sid): raise ValueError()
        shop,_=payment8.client(token,sid)
        if prev and prev['shop']!=shop: raise ValueError()
        admin=event.get('admin_hash') or (prev or {}).get('admin')
        if not re.fullmatch('[a-f0-9]{64}',admin): raise ValueError()
        cfg=dict(sid=sid,shop=shop,price=rub*100,admin=admin,open=True)
    iv=os.urandom(12)
    proof=iv+key_boxes(token)[0].encrypt(iv,json.dumps(cfg).encode(),b'store-v1')
    with connection(token) as db:
        db.execute("DECLARE $p AS String; UPSERT INTO p8_meta(id,proof) VALUES ('store_v1'u,$p);",p=proof)
    return dict(open=cfg['open'],rub=rub)

COOKIE='__Host-p8admin'
LIFETIME=30*86400

def session(data,context,cookie,headers):
    from http.cookies import SimpleCookie
    token=context.token['access_token']
    action=data['action']
    jar=SimpleCookie()
    try: jar.load(cookie or '')
    except Exception: jar.clear()
    old=jar[COOKIE].value if COOKIE in jar else ''
    def set_cookie(value,age):
        headers['Set-Cookie']=f'{COOKIE}={value}; Path=/; Secure; HttpOnly; SameSite=None; Partitioned; Max-Age={age}'
    def sid(value):
        return 'admin30_'+hashlib.sha256(value.encode()).hexdigest()
    valid=bool(re.fullmatch('[a-f0-9]{64}',old))
    if action=='logout':
        if valid:
            with connection(token) as db:
                db.execute('DECLARE $id AS Utf8; DELETE FROM p8_meta WHERE id=$id;',id=sid(old))
        set_cookie('',0)
        return {'ok':True}
    if action=='login' and data.get('remember') is not True:
        return live(data,context)
    if action not in ('login','resume') and data.get('key'):
        return live(data,context)
    if action!='login' and not valid: return {'error':'denied'}
    cfg=settings(token)
    if not cfg: return {'error':'denied'}
    now=int(time.time())
    if action=='login':
        if not password_ok(data,cfg): return {'error':'denied'}
        value=os.urandom(32).hex()
        proof=str(now+LIFETIME).encode()+b'.'+hashlib.sha256((value+cfg['admin']).encode()).digest()
        with connection(token) as db:
            db.execute('DECLARE $id AS Utf8; DECLARE $p AS String; UPSERT INTO p8_meta(id,proof) VALUES ($id,$p);',id=sid(value),p=proof)
            if valid: db.execute('DECLARE $id AS Utf8; DELETE FROM p8_meta WHERE id=$id;',id=sid(old))
        set_cookie(value,LIFETIME)
        return {'ok':True}
    with connection(token) as db:
        rows=db.execute('DECLARE $id AS Utf8; SELECT proof FROM p8_meta WHERE id=$id;',id=sid(old))[0].rows
        if not rows: return {'error':'denied'}
        expiry,proof=rows[0].proof.split(b'.',1)
        if int(expiry)<=now or not hmac.compare_digest(proof,hashlib.sha256((old+cfg['admin']).encode()).digest()):
            db.execute('DECLARE $id AS Utf8; DELETE FROM p8_meta WHERE id=$id;',id=sid(old))
            return {'error':'denied'}
    if action=='resume': return {'ok':True,'expires':int(expiry)}
    return live(data,context,authenticated=cfg)

def password_ok(data,cfg):
    key=data.get('key','')
    return isinstance(key,str) and bool(key) and hmac.compare_digest(hashlib.sha256(key.encode()).hexdigest(),cfg['admin'])

def live(data,context,*,authenticated=None):
    token=context.token['access_token']
    cfg=authenticated or settings(token)
    if not cfg: return dict(status='closed')
    if data['action']=='store':
        if not cfg['open']: return dict(status='closed')
        iv=os.urandom(12)
        value=json.dumps([cfg['sid'],cfg['shop'],cfg['price'],int(time.time()*1000)+7200000,'live8']).encode()
        raw=iv+key_boxes(token)[0].encrypt(iv,value,payment8.AAD)
        return dict(status='available',price=cfg['price'],invite=raw.hex())
    if authenticated is None and not password_ok(data,cfg):
        return {'error':'denied'}
    if data['action']=='login': return {'ok':True}
    with connection(token) as db:
        if data['action']=='admin/list':
            rows=db.execute("""SELECT id,price,paid_at FROM p8_orders WHERE status='pilot_paid'u
                AND StartsWith(id,'live8-'u) ORDER BY paid_at DESC LIMIT 100;""")[0].rows
            return {'rows':[dict(id=r.id,price=r.price,created=r.paid_at,status='paid') for r in rows]}
        oid=data['id']
        if not re.fullmatch('live8-[a-f0-9]{32}',oid): raise ValueError()
        rows=db.execute("""DECLARE $id AS Utf8;
            SELECT o.payload AS payload,i.cipher AS cipher FROM p8_orders AS o INNER JOIN p8_identities AS i
            ON o.id=i.oid WHERE o.id=$id AND o.status='pilot_paid'u;""",id=oid)[0].rows
        if not rows: return {'error':'unavailable'}
        box,contact=key_boxes(token)
        def decode(k,label,v):
            return k.decrypt(v[:12],v[12:],(oid+':'+label).encode())
        person=json.loads(decode(contact,'identity',rows[0].cipher))
        answers=json.loads(decode(box,'answers',rows[0].payload))
        clips=[r.field_id for r in db.execute("DECLARE $id AS Utf8; SELECT field_id FROM p8_clips WHERE oid=$id;",id=oid)[0].rows]
        if data['action']=='admin/audio':
            field=data['field']
            if field not in clips: raise ValueError()
            raw=decode(box,'clip:'+field,db.read_clip(oid,field))
            return dict(type=answers['mime'][field],data=base64.b64encode(raw).decode())
        return dict(id=oid,status='paid',clips=clips,manual=answers.get('manual',False),
                    d=dict(person,choice=answers['choices'],text={k:v.get('text','') for k,v in answers['fields'].items()}))

def maintain(context):
    token=context.token['access_token']
    cfg=settings(token)
    now=int(time.time()*1000)
    count=0
    with connection(token) as db:
        rows=db.execute("""SELECT id,price,pilot,started FROM p8_orders WHERE status='pilot_pending'u
            AND StartsWith(id,'live8-'u) AND provider IS NOT NULL ORDER BY checked LIMIT 4;""")[0].rows
        if rows and cfg:
            shop,ask=payment8.client(token,cfg['sid'])
            if shop!=cfg['shop']: raise ValueError()
            for row in rows:
                payment8.checkout(db,row.id,'payment_status',shop,ask,row.price,row.pilot,row.started+7200000)
                count+=1
        expired=db.execute("""DECLARE $cut AS Int64; DECLARE $old AS Int64;
            SELECT c.oid AS oid,c.field_id AS field_id,c.object_key AS object_key FROM p8_clips AS c
            INNER JOIN p8_orders AS o ON o.id=c.oid WHERE StartsWith(c.oid,'live8-'u) AND
            (c.created<$old OR (c.created<$cut AND o.status IN ('draft'u,'pilot_ready'u,'pilot_canceled'u))) LIMIT 12;""",
            cut=now-23*3600000,old=now-719*3600000)[0].rows
        for c in expired:
            if not c.object_key.startswith('persona8/'+hashlib.sha256(c.oid.encode()).hexdigest()[:32]+'/'): raise ValueError()
            db.obj('DELETE',c.object_key)
            db.execute("DECLARE $id AS Utf8; DECLARE $f AS Utf8; DELETE FROM p8_clips WHERE oid=$id AND field_id=$f;",id=c.oid,f=c.field_id)
    return dict(checked=count,removed=len(expired))
