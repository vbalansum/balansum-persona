"""Private Persona 8 integration endpoint. Synthetic data only."""
import preview8

def handler(event, context):
    if event == {'action':'storage_test'}:
        try:
            from storage8 import probe
            return probe(context.token['access_token'])
        except Exception as exc:
            import traceback
            return {'failure':type(exc).__name__,'code':str(getattr(exc,'code',''))[:8],
                    'lines':[e.lineno for e in traceback.extract_tb(exc.__traceback__) if e.filename.endswith('storage8.py')]}
    if isinstance(event,dict) and event.get('action') in ('preview_save','preview_read','preview_remove'):
        try:
            return preview_order(event,context)
        except Exception as exc:
            return {'failure':type(exc).__name__}
    return preview8.handler(event,context)

def preview_order(event,context):
    import hashlib, json, os, re, secrets, time
    from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb
    action=event['action']
    token=context.token['access_token']
    denied={'error':'not_found'}
    if action=='preview_save':
        form=event.get('form')
        if not isinstance(form,dict) or set(form)!={'phone','contact_method','contact_details','choices','fields'}:
            return {'error':'invalid'}
        if len(json.dumps(form).encode())>200000 or not preview8.handler(dict(form,action='validate'),context).get('valid'):
            return {'error':'invalid'}
        oid='preview-'+secrets.token_hex(16)
        owner=secrets.token_hex(32)
    else:
        oid,owner=event.get('id',''),event.get('owner','')
        if not re.fullmatch('preview-[0-9a-f]{32}',oid) or not re.fullmatch('[0-9a-f]{64}',owner):
            return denied
    digest=hashlib.sha256(owner.encode()).hexdigest()
    now=int(time.time()*1000)
    args=dict(id=oid,owner=digest)
    header='DECLARE $id AS Utf8; DECLARE $owner AS Utf8; '
    match="id=$id AND owner_hash=$owner AND status='preview'u"
    def seal(box,label,value):
        iv=os.urandom(12)
        return iv+box.encrypt(iv,json.dumps(value).encode(),(oid+label).encode())
    def unseal(box,label,data):
        return json.loads(box.decrypt(data[:12],data[12:],(oid+label).encode()))
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=20,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            if action=='preview_remove':
                db.execute(header+"""
                    DELETE FROM p8_identities WHERE oid IN (SELECT id FROM p8_orders WHERE """+match+""");
                    DELETE FROM p8_orders WHERE """+match+';',**args)
                return {'ok':True}
            box,contact=key_boxes(token)
            if action=='preview_save':
                answers={k:form[k] for k in ('choices','fields')}
                identity={k:v for k,v in form.items() if k not in answers}
                db.execute(header+"""
                    DECLARE $now AS Int64; DECLARE $until AS Int64;
                    DECLARE $body AS String; DECLARE $identity AS String;
                    INSERT INTO p8_orders (id,owner_hash,status,created,deadline,revision,payload)
                    VALUES ($id,$owner,'preview'u,$now,$until,1,$body);
                    INSERT INTO p8_identities (oid,cipher) VALUES ($id,$identity);
                """,**args,now=now,until=now+3600000,body=seal(box,':brief',answers),
                    identity=seal(contact,':identity',identity))
                return {'id':oid,'owner':owner}
            rows=db.execute(header+"""DECLARE $now AS Int64;
                SELECT o.payload AS payload, i.cipher AS cipher FROM p8_orders AS o
                INNER JOIN p8_identities AS i ON o.id=i.oid
                WHERE o.id=$id AND o.owner_hash=$owner AND o.status='preview'u AND o.deadline>$now;
            """,**args,now=now)[0].rows
            if not rows: return denied
            return {'form':{**unseal(box,':brief',rows[0].payload),
                            **unseal(contact,':identity',rows[0].cipher)}}
