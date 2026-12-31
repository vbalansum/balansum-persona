"""Private Persona 8 integration endpoint. HTTP actions are explicitly allowlisted."""
import preview8

def handler(event, context):
    if isinstance(event,dict) and 'httpMethod' in event:
        return bridge(event,context)
    if isinstance(event,dict) and event.get('action')=='store_config':
        import live8
        return live8.configure(event,context)
    if isinstance(event,dict) and (event.get('action')=='live_maintenance' or
            (event.get('messages') and event['messages'][0].get('event_metadata',{}).get('event_type')=='yandex.cloud.events.serverless.triggers.TimerMessage')):
        import live8
        result=live8.maintain(context)
        try: retry_leads8(context)
        except Exception as exc: print('Lead queue',type(exc).__name__)
        try: result['daily']=daily8(context)
        except Exception as exc: print('Daily report',type(exc).__name__)
        return result
    if isinstance(event,dict) and event.get('action')=='analytics_check':
        import live8
        with live8.connection(context.token['access_token']) as db:
            if not db.execute("SELECT proof FROM p8_meta WHERE id='pv_since_v1'u;")[0].rows:
                db.execute("DECLARE $p AS String; INSERT INTO p8_meta(id,proof) VALUES ('pv_since_v1'u,$p);",p=dt.datetime.now(MSK).date().isoformat().encode())
            return dict(ok=len(report8(db,'7')['daily'])==7)
    if isinstance(event,dict) and event.get('action')=='inspect_demo':
        return inspect_demo(event,context)
    if isinstance(event,dict) and event.get('action')=='issue_payment':
        from payment8 import issue
        return issue(event,context)
    if event=={'action':'issue_preview'}:
        return {'ticket':ticket(context)}
    if event == {'action':'storage_test'}:
        try:
            from storage8 import probe
            storage_test(context.token['access_token'])
            import live8
            live8.settings(context.token['access_token'])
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

import base64, json, os, re, time, uuid

def ticket(context, supplied=None):
    from storage8 import key_boxes
    box,_=key_boxes(context.token['access_token'])
    aad=b'persona8:tilda:preview:v1'
    if supplied is None:
        iv=os.urandom(12)
        return (iv+box.encrypt(iv,str(int(time.time())+7200).encode(),aad)).hex()
    raw=bytes.fromhex(supplied)
    return int(box.decrypt(raw[:12],raw[12:],aad))>time.time()

def bridge(event,context):
    headers={'Access-Control-Allow-Origin':'https://balansum.ru','Access-Control-Allow-Credentials':'true',
             'Access-Control-Allow-Headers':'Content-Type,X-P8-Test',
             'Access-Control-Allow-Methods':'POST, OPTIONS','Cache-Control':'no-store',
             'Content-Type':'application/json'}
    def reply(status,data):
        return dict(statusCode=status,headers=headers,body=json.dumps(data))
    h={k.lower():v for k,v in event.get('headers',{}).items()}
    if h.get('origin')!='https://balansum.ru': return reply(403,{})
    if event['httpMethod']=='OPTIONS': return reply(200,{})
    if event['httpMethod']!='POST': return reply(405,{})
    if h.get('content-type','').split(';')[0].lower()=='text/plain':
        try:
            raw=event['body']
            if event.get('isBase64Encoded'): raw=base64.b64decode(raw,validate=True)
            if len(raw)>2900000: return reply(413,{})
            data=json.loads(raw)
            if data.get('action')=='lead8' and len(raw)<2048:
                ip=event.get('requestContext',{}).get('identity',{}).get('sourceIp','')
                return reply(200,lead8(data,context,ip or 'shared'))
            if data.get('action')=='metrics8':
                return reply(200,track8(data,context))
            if data.get('action')=='admin/analytics':
                import live8
                auth=live8.session({'action':'login','key':data['key']} if data.get('key') else {'action':'resume'},context,h.get('cookie',''),headers)
                if auth.get('ok') is not True: return reply(200,{'error':'denied'})
                with live8.connection(context.token['access_token']) as db:
                    return reply(200,report8(db,data['period']))
            if data.get('action') in ('store','login','resume','logout','admin/list','admin/item','admin/audio'):
                import live8
                if data['action']=='store': return reply(200,live8.live(data,context))
                return reply(200,live8.session(data,context,h.get('cookie',''),headers))
            if data.get('action') in ('quote','checkout','payment_status'):
                from payment8 import handle
                return reply(200,handle(data,context))
            if data.get('action')=='live_submit':
                if not data.get('invite'): return reply(403,{})
                import hashlib
                ip=event.get('requestContext',{}).get('identity',{}).get('sourceIp','')
                data.pop('_ip',None)
                if ip: data['_ip']=hashlib.sha256(ip.encode()).hexdigest()
            elif data.get('action')!='demo_submit': return reply(400,{})
            result=check_brief(data,context,True)
            return reply(200,result)
        except (ValueError,TypeError,KeyError,AttributeError): return reply(422,{'error':'invalid'})
        except Exception as exc:
            print('demo_submit',type(exc).__name__)
            return reply(500,{'error':'storage'})
    try:
        cap=h.get('x-p8-test','')
        if not re.fullmatch('[a-f0-9]{76}',cap) or not ticket(context,cap): return reply(403,{})
    except Exception: return reply(403,{})
    try:
        body=event['body']
        if event.get('isBase64Encoded'): body=base64.b64decode(body,validate=True)
        if len(body)>2900000: return reply(413,{})
        data=json.loads(body)
        if not isinstance(data,dict) or data.get('action')!='check_brief': return reply(400,{})
        return reply(200,check_brief(data,context))
    except (ValueError,TypeError,KeyError,AttributeError): return reply(422,{'error':'invalid'})
    except Exception: return reply(500,{'error':'storage'})

def check_brief(data,context,persist=False):
    from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb
    import rules_v2 as rules
    consent=data['consent']
    clips=data['clips']
    if not isinstance(clips,dict) or len(clips)>12 or not all(consent.get(k) is True for k in ('privacy','personal','adult','offer')):
        raise ValueError()
    if clips and consent.get('audio') is not True: raise ValueError()
    identity=data['identity']
    if set(identity)!={'name','phone','method','contact'} or not 1<=len(identity['name'].strip())<=100: raise ValueError()
    rules.phone(identity['phone'])
    rules.contact(identity['method'],identity['contact'],identity['phone'])
    fields=data['fields']
    if any(set(v)-{'text'} for v in fields.values()): raise ValueError()
    token=context.token['access_token']
    box,contact=key_boxes(token)
    live=data.get('action')=='live_submit'
    ip=data.pop('_ip',None)
    pilot=None
    if persist and data.get('invite'):
        import hashlib
        from payment8 import handle
        quote=handle(dict(action='quote',invite=data['invite']),context)
        if quote.get('live')!=live: raise ValueError()
        if live and (consent.get('live') is not True or consent.get('demo') is not False): raise ValueError()
        if quote.get('status')!='available' or quote['price']!=data.get('price') or consent.get('pilot') is not True: raise ValueError()
        pilot=hashlib.sha256(bytes.fromhex(data['invite'])).hexdigest()
    oid='check-'+uuid.uuid4().hex
    if persist:
        import hashlib
        if not re.fullmatch('[a-f0-9]{64}',data['request']) or (not live and consent.get('demo') is not True): raise ValueError()
        oid=('live8-' if live else 'demo8-')+hashlib.sha256(data['request'].encode()).hexdigest()[:32]
        digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    def seal(key,label,value):
        iv=os.urandom(12)
        return iv+key.encrypt(iv,value,(oid+':'+label).encode())
    def read(key,label,value):
        return key.decrypt(value[:12],value[12:],(oid+':'+label).encode())
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            keys=[]
            ready={}
            kept=False
            if persist:
                prior=db.execute("DECLARE $id AS Utf8; SELECT status,last_save FROM p8_orders WHERE id=$id;",id=oid)[0].rows
                if prior:
                    if prior[0].status in ('demo_saved','pilot_ready','pilot_pending','pilot_paid','pilot_canceled') and prior[0].last_save==digest:
                        return dict(saved=True,id=oid,audio=len(clips))
                    return dict(saved=False,error='conflict')
                bucket=('live8-'+str(int(time.time())//900)+'-'+(ip or 'shared')) if live else 'demo8'
                slots={r.key_hash for r in db.execute("DECLARE $b AS Utf8; SELECT key_hash FROM p8_unique_keys WHERE kind=$b;",b=bucket)[0].rows}
                slot=next((str(i) for i in range(12) if str(i) not in slots),None)
                if slot is None: return dict(saved=False,error='limit')
                now=int(time.time()*1000)
                db.execute("""DECLARE $bucket AS Utf8; DECLARE $slot AS Utf8; DECLARE $id AS Utf8; DECLARE $now AS Int64;
                    DECLARE $until AS Int64; DECLARE $consent AS String; DECLARE $digest AS Utf8;
                    INSERT INTO p8_unique_keys (kind,key_hash,oid) VALUES ($bucket,$slot,$id);
                    INSERT INTO p8_orders (id,status,created,deadline,revision,consent,last_save)
                    VALUES ($id,'draft'u,$now,$until,0,$consent,$digest);""",
                    bucket=bucket,slot=slot,id=oid,now=now,until=now+86400000,digest=digest,consent=seal(box,'consent',json.dumps(consent).encode()))
            else: db.draft(oid,seal(box,'draft',b'{}'),seal(box,'consent',json.dumps(consent).encode()))
            try:
                for field,c in clips.items():
                    if not re.fullmatch('[a-zA-Z0-9_]{1,60}',field) or not 1<=c['seconds']<=180: raise ValueError()
                    raw=base64.b64decode(c['data'],validate=True)
                    mime=c['type'].split(';')[0].lower()
                    if not raw or mime not in ('audio/webm','audio/mp4','audio/ogg','audio/wav'): raise ValueError()
                    label='clip:'+field
                    keys.append(db.add_clip(oid,field,seal(box,label,raw)))
                    if read(box,label,db.read_clip(oid,field))!=raw: raise RuntimeError()
                    ready[field]=uuid.uuid4().hex
                    fields.setdefault(field,{'text':''})['audio_id']=ready[field]
                result=rules.review(data['choices'],fields,audio_consent=bool(ready),ready_audio=ready)
                if not result['ready'] or set(ready)-set(result['fields']): raise ValueError()
                answers=json.dumps({'fields':fields,'choices':data['choices'],'audio':ready,'manual':result.get('safety_review_required',False),'mime':{f:c['type'].split(';')[0].lower() for f,c in clips.items()}}).encode()
                person=json.dumps(identity).encode()
                db.execute("""DECLARE $id AS Utf8; DECLARE $answers AS String; DECLARE $person AS String;
                    UPDATE p8_orders SET payload=$answers WHERE id=$id;
                    INSERT INTO p8_identities (oid,cipher) VALUES ($id,$person);""",
                    id=oid,answers=seal(box,'answers',answers),person=seal(contact,'identity',person))
                row=db.execute("""DECLARE $id AS Utf8;
                    SELECT o.payload AS payload,i.cipher AS cipher FROM p8_orders AS o
                    INNER JOIN p8_identities AS i ON o.id=i.oid WHERE o.id=$id;""",id=oid)[0].rows[0]
                if read(box,'answers',row.payload)!=answers or read(contact,'identity',row.cipher)!=person: raise RuntimeError()
                if persist:
                    if pilot:
                        db.execute("""DECLARE $id AS Utf8; DECLARE $pilot AS Utf8; DECLARE $price AS Int64;
                            UPDATE p8_orders SET status='pilot_ready'u,pilot=$pilot,price=$price WHERE id=$id;""",
                            id=oid,pilot=pilot,price=quote['price'])
                    else:
                        db.execute("DECLARE $id AS Utf8; UPDATE p8_orders SET status='demo_saved'u WHERE id=$id;",id=oid)
                    kept=True
                    return dict(saved=True,id=oid,audio=len(keys))
            finally:
                if not kept:
                    for key in keys: db.obj('DELETE',key)
                    db.execute("""DECLARE $id AS Utf8;
                    DELETE FROM p8_unique_keys WHERE kind=\u0027demo8\u0027u AND oid=$id;
                    DELETE FROM p8_clips WHERE oid=$id;
                    DELETE FROM p8_identities WHERE oid=$id;
                    DELETE FROM p8_orders WHERE id=$id;""",id=oid)
            return {'verified':True,'audio':len(keys),'cleaned':True}

def inspect_demo(event,context):
    from storage8 import Storage, DB, ENDPOINT, key_boxes, ydb
    oid=event.get('id','')
    if not re.fullmatch('demo8-[a-f0-9]{32}',oid): return {'error':'invalid'}
    token=context.token['access_token']
    box,contact=key_boxes(token)
    def decode(key,label,value):
        return key.decrypt(value[:12],value[12:],(oid+':'+label).encode())
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            rows=db.execute("""DECLARE $id AS Utf8;
                SELECT o.payload AS payload,i.cipher AS cipher FROM p8_orders AS o
                INNER JOIN p8_identities AS i ON o.id=i.oid
                WHERE o.id=$id AND o.status='demo_saved'u;""",id=oid)[0].rows
            if not rows: return {'found':False}
            row=rows[0]
            fields=json.loads(decode(box,'answers',row.payload))
            person=json.loads(decode(contact,'identity',row.cipher))
            clips=db.execute("DECLARE $id AS Utf8; SELECT field_id,object_key FROM p8_clips WHERE oid=$id;",id=oid)[0].rows
            if set(fields['audio'])!={c.field_id for c in clips}: raise ValueError()
            for c in clips:
                if not decode(box,'clip:'+c.field_id,db.read_clip(oid,c.field_id)): raise ValueError()
            if event.get('remove') is True:
                for c in clips: db.obj('DELETE',c.object_key)
                db.execute("""DECLARE $id AS Utf8;
                    DELETE FROM p8_unique_keys WHERE kind='demo8'u AND oid=$id;
                    DELETE FROM p8_clips WHERE oid=$id;
                    DELETE FROM p8_identities WHERE oid=$id;
                    DELETE FROM p8_orders WHERE id=$id;""",id=oid)
            return {'found':True,'audio':len(clips),'contact':bool(person['phone'])}

def storage_test(token):
    """Private test only. No HTTP call or merchant credentials."""
    from payment8 import checkout, amount
    from storage8 import Storage, DB, ENDPOINT, ydb
    oid='probe-pay-'+uuid.uuid4().hex
    invite=uuid.uuid4().hex
    pid=str(uuid.uuid4())
    now=int(time.time()*1000)
    calls=[]
    def mock(path,attempt=None,body=None):
        calls.append(path)
        if body:
            assert body['amount']==amount(10000) and body['metadata']['attempt']==attempt
            mock.meta=body['metadata']
        return dict(id=pid,amount=amount(10000),metadata=mock.meta,recipient={'account_id':'1'},
                    test=False,status='pending' if body else 'succeeded',paid=not bool(body))
    with ydb.Driver(endpoint=ENDPOINT,database=DB,credentials=ydb.AccessTokenCredentials(token)) as driver:
        driver.wait(timeout=15,fail_fast=True)
        with ydb.SessionPool(driver) as pool:
            db=Storage(pool,token)
            try:
                db.execute("""DECLARE $id AS Utf8; DECLARE $i AS Utf8; DECLARE $d AS Int64;
                    INSERT INTO p8_orders(id,status,pilot,price,deadline)
                    VALUES ($id,'pilot_ready'u,$i,10000,$d);""",id=oid,i=invite,d=now+60000)
                for action,expected in [('checkout','pilot_pending'),('payment_status','pilot_paid'),('checkout','pilot_paid')]:
                    result=checkout(db,oid,action,'1',mock,10000,invite,now+60000)
                    if result['status']!=expected: raise ValueError()
                if calls!=['payments','payments/'+pid]: raise ValueError()
            finally:
                db.execute("""DECLARE $id AS Utf8;
                    DELETE FROM p8_unique_keys WHERE oid=$id;
                    DELETE FROM p8_orders WHERE id=$id;""",id=oid)
    return {'verified':True}

# Persona traffic. No raw URLs, form contents, order identifiers or IPs.
import datetime as dt
from collections import Counter
MSK=dt.timezone(dt.timedelta(hours=3))
PFX='pv1/'
def track8(data,context):
    import live8
    if set(data)!={'action','visitor','visit','event','source','campaign','repeat','pos'}: raise ValueError()
    v,s,e=data['visitor'],data['visit'],data['event']
    if not all(re.fullmatch('[a-f0-9]{32}',x) for x in (v,s)): raise ValueError()
    if not re.fullmatch(r'landing|order|plan[123]|step[1-6]|finish|pay|q[1-6]',e): raise ValueError()
    if type(data['repeat']) is not bool: raise ValueError()
    for k in ('campaign','source'):
        if not re.fullmatch('[a-z0-9_-]{1,48}',data[k]): raise ValueError()
    if type(data['pos'])!=int or not 0<=data['pos']<=100: raise ValueError()
    day=dt.datetime.now(MSK).date().isoformat()
    key=PFX+day+'/'+v+'/'+s+'/'+e
    body=json.dumps([data['source'],data['campaign'],data['repeat'],int(time.time()*1000),data['pos']]).encode()
    with live8.connection(context.token['access_token']) as db:
        db.execute('DECLARE $i AS Utf8; DECLARE $p AS String; UPSERT INTO p8_meta(id,proof) VALUES ($i,$p);',i=key,p=body)
    return {'ok':True}

def report8(db,period):
    now=dt.datetime.now(MSK)
    days={'today':1,'yesterday':1,'7':7,'30':30}[period]
    end=now.date()+dt.timedelta(days=int(period!='yesterday'))
    start=end-dt.timedelta(days=days)
    def ms(d): return int(dt.datetime.combine(d,dt.time(),tzinfo=MSK).timestamp()*1000)
    byday={(start+dt.timedelta(days=i)).isoformat():dict(visitors=set(),orders=0,rub=0) for i in range(days)}
    visits={}; visitors=set(); returning=set(); events={}; sources=Counter(); campaigns=Counter()
    cursor=PFX+start.isoformat()
    while True:
        rows=db.execute("""DECLARE $lo AS Utf8; DECLARE $hi AS Utf8;
            SELECT id,proof FROM p8_meta WHERE id>$lo AND id<$hi ORDER BY id LIMIT 500;""",
            lo=cursor,hi=PFX+end.isoformat())[0].rows
        for row in rows:
            cursor=row.id
            _,day,v,s,e=cursor.split('/')
            source,campaign,rep,stamp,pos=json.loads(row.proof)
            visitors.add(v); byday[day]['visitors'].add(v)
            if rep: returning.add(v)
            key=(v,s)
            if key not in visits:
                sources[source]+=1
                if campaign!='none': campaigns[campaign]+=1
            visits.setdefault(key,{})[e]=stamp
            if e.startswith('q'): visits[key]['pos'+e[1]]=pos
            events.setdefault(e,set()).add(v)
        if len(rows)<500: break
    paid=db.execute("""DECLARE $lo AS Int64; DECLARE $hi AS Int64;
        SELECT paid_at,price FROM p8_orders WHERE status='pilot_paid'u AND StartsWith(id,'live8-'u)
        AND provider IS NOT NULL AND paid_at>=$lo AND paid_at<$hi;""",lo=ms(start),hi=ms(end))[0].rows
    for row in paid:
        d=byday[dt.datetime.fromtimestamp(row.paid_at/1000,MSK).date().isoformat()]
        d['orders']+=1; d['rub']+=row.price//100
    stops=Counter()
    for ev in visits.values():
        steps=[k for k in ev if k.startswith('step')]
        if steps and 'finish' not in ev:
            last=max(steps,key=lambda k:max(ev[k],ev.get('q'+k[-1],0)))
            pos=ev.get('pos'+last[-1])
            stops[last[-1]+(' · вопрос '+str(pos) if pos else '')]+=1
    for d in byday.values(): d['visitors']=len(d['visitors'])
    return dict(start=start.isoformat(),end=(end-dt.timedelta(days=1)).isoformat(),visitors=len(visitors),
        visits=len(visits),repeat=len(returning),orders=len(paid),rub=sum(d['rub'] for d in byday.values()),
        events={e:len(v) for e,v in events.items()},sources=sources.most_common(15),campaigns=campaigns.most_common(15),
        stops=stops.most_common(),daily=byday)

def daily8(context):
    import live8
    now=dt.datetime.now(MSK)
    if now.hour<23: return 'early'
    token=context.token['access_token']
    with live8.connection(token) as db:
        day=now.date().isoformat()
        key='daily8-'+day
        prev=db.execute("DECLARE $k AS Utf8; SELECT oid FROM p8_unique_keys WHERE kind='tg8'u AND key_hash=$k;",k=key)[0].rows
        if prev and prev[0].oid=='sent': return 'sent'
        start=db.execute("SELECT proof FROM p8_meta WHERE id='pv_since_v1'u;")[0].rows
        if not start or start[0].proof.decode()>day: return 'waiting'
        r=report8(db,'today')
        e=Counter(r['events'])
        def top(k): return ', '.join(f'{a} — {b}' for a,b in r[k][:5]) or '—'
        rate=f"{100*r['orders']/r['visitors']:.1f}" if r['visitors'] else '—'
        text=(f"Привет Виктор, подготовил отчет для тебя за сегодня:\n\n📊 БалансУм · {day} МСК\nПосетители — {r['visitors']} · повторные — {r['repeat']}\nВизиты — {r['visits']}\n"
              f"Тарифы 1 / 2 / 3 — {e['plan1']} / {e['plan2']} / {e['plan3']}\nБриф начали — {e['step1']} · отправили — {e['finish']}\n"
              f"Перешли к оплате — {e['pay']}\nОплачено заказов — {r['orders']}\nВыручка — {r['rub']:,} ₽\nЗаказов на 100 посетителей — {rate}\n"
              f"Источники визитов — {top('sources')}\nКампании — {top('campaigns')}\nНезавершённые визиты по шагам — {top('stops')}")
        sent=live8.telegram_once(db,token,key,text,int(now.timestamp()*1000))
        if sent:
            db.execute("DECLARE $lo AS Utf8; DECLARE $hi AS Utf8; DELETE FROM p8_meta WHERE id>=$lo AND id<$hi;",
                lo=PFX,hi=PFX+(now.date()-dt.timedelta(days=31)).isoformat())
        return 'sent' if sent else 'busy'

LEAD_PLANS={2:'Практика + консультация',3:'С личным сопровождением'}

def lead8(data,context,source=None):
    import live8
    plan=data['plan']
    name=' '.join(data['name'].split())
    phone=re.sub(r'[ ()+\-]','',data['phone'])
    rid=data['request']
    if (type(plan)!=int or plan not in LEAD_PLANS or not re.fullmatch('[a-f0-9]{32}',rid)
        or not re.fullmatch('[78][0-9]{10}',phone) or not 1<=len(name)<=100
        or not all(c.isalpha() or c in " -.’'ʼ" for c in name)): raise ValueError()
    token=context.token['access_token']
    now=int(time.time()*1000)
    channel=data.get('messenger','')
    contact=data.get('contact','').strip()
    if channel or contact:
        if channel not in ('Telegram','WhatsApp','MAX','ВКонтакте') or not 1<=len(contact)<=80 or not contact.isprintable() or not any(c.isalnum() for c in contact):
            raise ValueError()
    preference=f'\nНаписать в {channel}: {contact}' if channel else ''
    key='lead8/'+rid
    stamp=dt.datetime.fromtimestamp(now/1000,MSK).strftime('%d.%m.%Y · %H:%M МСК')
    text=f'🔔 Новая заявка · Тариф {plan}\n{LEAD_PLANS[plan]}\n\nИмя: {name}\nТелефон: +7{phone[1:]}{preference}\n{stamp}\n№ {rid[:10]}'
    with live8.connection(token) as db:
        if source:
            import hashlib
            bucket='lead-limit-'+str(now//900000)+'-'+hashlib.sha256(source.encode()).hexdigest()
            slots={r.key_hash:r.oid for r in db.execute("DECLARE $b AS Utf8; SELECT key_hash,oid FROM p8_unique_keys WHERE kind=$b;",b=bucket)[0].rows}
            if rid not in slots.values():
                slot=next((str(i) for i in range(12) if str(i) not in slots),None)
                if slot is None: return dict(ok=False,error='limit')
                db.execute("DECLARE $b AS Utf8; DECLARE $s AS Utf8; DECLARE $r AS Utf8; INSERT INTO p8_unique_keys(kind,key_hash,oid) VALUES ($b,$s,$r);",b=bucket,s=slot,r=rid)
        iv=os.urandom(12)
        proof=iv+live8.key_boxes(token)[1].encrypt(iv,text.encode(),key.encode())
        try:
            db.execute("DECLARE $i AS Utf8; DECLARE $p AS String; INSERT INTO p8_meta(id,proof) VALUES ($i,$p);",i=key,p=proof)
        except Exception:
            if not db.execute("DECLARE $i AS Utf8; SELECT id FROM p8_meta WHERE id=$i;",i=key)[0].rows: raise
            return {'ok':True}
        try: deliver_lead8(db,token,key,text,now)
        except Exception as exc: print('Lead queued',type(exc).__name__)
    return {'ok':True}

def deliver_lead8(db,token,key,text,now):
    import live8
    if live8.telegram_once(db,token,key,text,now) or db.execute(
        "DECLARE $k AS Utf8; SELECT oid FROM p8_unique_keys WHERE kind='tg8'u AND key_hash=$k AND oid='sent'u;",k=key)[0].rows:
        db.execute("DECLARE $i AS Utf8; DELETE FROM p8_meta WHERE id=$i;",i=key)

def retry_leads8(context):
    import live8
    token=context.token['access_token']
    with live8.connection(token) as db:
        rows=db.execute("SELECT id,proof FROM p8_meta WHERE id>='lead8/'u AND id<'lead80'u LIMIT 10;")[0].rows
        if not rows: return
        box=live8.key_boxes(token)[1]
        for row in rows:
            try:
                raw=row.proof
                text=box.decrypt(raw[:12],raw[12:],row.id.encode()).decode()
                deliver_lead8(db,token,row.id,text,int(time.time()*1000))
            except Exception as exc: print('Lead retry',type(exc).__name__)
