"""Private RC2 storage adapter. Inputs are sealed by the server, never by the client."""
import hashlib, time, uuid, urllib.request, urllib.error
import ydb

DB='/ru-central1/b1gcsf6be08s16g1ku68/etnhjlp1qi95kfs0aljv'
ENDPOINT='grpcs://ydb.serverless.yandexcloud.net:2135'
BUCKET='https://storage.yandexcloud.net/balansum-persona-audio/'
class Storage:
    def __init__(self,pool,token):
        self.pool,self.token=pool,token

    def execute(self,sql,**params):
        def run(session):
            prepared=session.prepare(sql)
            return session.transaction(ydb.SerializableReadWrite()).execute(
                prepared,{'$'+k:v for k,v in params.items()},commit_tx=True)
        return self.pool.retry_operation_sync(run)

    def obj(self,method,key,data=None):
        import re
        if not re.fullmatch('persona8/[a-f0-9]{32}/[a-f0-9]{32}',key):
            raise ValueError('Object outside Persona 8')
        req=urllib.request.Request(BUCKET+key,data=data,method=method,headers={
            'Authorization':'Bearer '+self.token,'Content-Type':'application/octet-stream',
            'Cache-Control':'private, no-store'})
        with urllib.request.urlopen(req,timeout=12) as res:
            return res.read(4000001)

    def draft(self,oid,payload,consent):
        now=int(time.time()*1000)
        self.execute("""
        DECLARE $oid AS Utf8; DECLARE $payload AS String; DECLARE $consent AS String;
        DECLARE $now AS Int64; DECLARE $deadline AS Int64;
        INSERT INTO p8_orders (id,status,created,deadline,revision,payload,consent)
        VALUES ($oid,'draft'u,$now,$deadline,0,$payload,$consent);
        """,oid=oid,payload=payload,consent=consent,now=now,deadline=now+86400000)

    def add_clip(self,oid,field,encrypted):
        if not 28<len(encrypted)<=4000000: raise ValueError('Clip size')
        key='persona8/'+hashlib.sha256(oid.encode()).hexdigest()[:32]+'/'+uuid.uuid4().hex
        digest=hashlib.sha256(encrypted).hexdigest()
        self.obj('PUT',key,encrypted)
        if self.obj('GET',key)!=encrypted: raise ValueError('Audio mismatch')
        self.execute("""
        DECLARE $oid AS Utf8; DECLARE $field AS Utf8; DECLARE $key AS Utf8;
        DECLARE $digest AS Utf8; DECLARE $size AS Uint64; DECLARE $now AS Int64;
        INSERT INTO p8_clips (oid,field_id,created,object_key,cipher_sha256,size_bytes)
        SELECT id,$field,$now,$key,$digest,$size FROM p8_orders
        WHERE id=$oid AND status='draft'u AND deadline>$now;
        """,oid=oid,field=field,key=key,digest=digest,size=len(encrypted),now=int(time.time()*1000))
        return key

    def read_clip(self,oid,field):
        row=self.execute("""
        DECLARE $oid AS Utf8; DECLARE $field AS Utf8;
        SELECT object_key,cipher_sha256,size_bytes FROM p8_clips
        WHERE oid=$oid AND field_id=$field;
        """,oid=oid,field=field)[0].rows[0]
        if not row.object_key.startswith('persona8/'+hashlib.sha256(oid.encode()).hexdigest()[:32]+'/'):
            raise ValueError('Wrong order')
        data=self.obj('GET',row.object_key)
        if len(data)!=row.size_bytes or hashlib.sha256(data).hexdigest()!=row.cipher_sha256:
            raise ValueError('Audio mismatch')
        return data

def key_boxes(token):
    import json, re
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    req=urllib.request.Request(
        'https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/e6qf8gh6vfq086tdr17j/payload',
        headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req,timeout=8) as response:
        entries=json.load(response)['entries']
    values={e['key']:e.get('textValue','') for e in entries}
    keys=[values.get(k,'') for k in ('DATA_KEY','CONTACT_KEY')]
    if not all(re.fullmatch('[0-9a-fA-F]{64}',k) for k in keys) or keys[0].lower()==keys[1].lower():
        raise ValueError('Invalid encryption configuration')
    return tuple(AESGCM(bytes.fromhex(k)) for k in keys)

def probe(token,audio=True):
    import io, wave, os
    box,contact=key_boxes(token)
    iv=os.urandom(12)
    sample=contact.encrypt(iv,b'synthetic',b'p8-contact-test')
    if contact.decrypt(iv,sample,b'p8-contact-test')!=b'synthetic':
        raise ValueError('Contact mismatch')
    oid='probe-'+uuid.uuid4().hex
    def seal(label,data):
        nonce=os.urandom(12)
        return nonce+box.encrypt(nonce,data,(oid+label).encode())
    def unseal(label,data):
        return box.decrypt(data[:12],data[12:],(oid+label).encode())
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=20,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            key=None
            try:
                db.draft(oid,seal(':draft',b'{"episode":"sample"}'),seal(':legal',b'{"synthetic":true}'))
                row=db.execute('DECLARE $id AS Utf8; SELECT payload FROM p8_orders WHERE id=$id;',id=oid)[0].rows[0]
                if unseal(':draft',row.payload)!=b'{"episode":"sample"}': raise ValueError('Brief mismatch')
                print('P8 draft verified',flush=True)
                if audio:
                    buf=io.BytesIO()
                    with wave.open(buf,'wb') as w:
                        w.setparams((1,2,8000,0,'NONE','NONE'))
                        w.writeframes(bytes(16000))
                    key=db.add_clip(oid,'episode',seal(':episode',buf.getvalue()))
                    if unseal(':episode',db.read_clip(oid,'episode'))!=buf.getvalue(): raise ValueError('WAV mismatch')
                    db.obj('DELETE',key)
                    key=None
                    print('P8 audio verified',flush=True)
            finally:
                db.execute("""DECLARE $id AS Utf8;
                DELETE FROM p8_clips WHERE oid=$id;
                DELETE FROM p8_orders WHERE id=$id;""",id=oid)
                if key: db.obj('DELETE',key)
            return {'draft':True,'audio':audio,'cleaned':True}
