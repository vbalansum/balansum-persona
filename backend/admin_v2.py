"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import hmac
import json
import os
import re
import urllib.error

import index as c
import persistence_v2 as p
import payment_entry as pay
import audio_api as audio

OID = re.compile(r'live-brief-[0-9a-f]{32}\Z')
AID = re.compile(r'[0-9a-f]{32}\Z')
KEY = re.compile(r'[0-9a-f]{64}\Z')
FIELDS = {'admin_list': {'action'}, 'admin_order': {'action','order_id'},
          'admin_audio': {'action','order_id','audio_id'}}


def decode(event, key):
    if not isinstance(event,dict): return None
    raw=event.get('headers') or {}
    if not isinstance(raw,dict): return None
    headers={str(k).lower():v for k,v in raw.items()}
    if 'x-balansum-admin-key' not in headers: return None
    supplied=headers['x-balansum-admin-key']
    if (event.get('httpMethod')!='POST' or headers.get('origin') is not None
        or any(k in headers for k in ('x-balansum-stage-key','x-balansum-receipt','x-balansum-site-invite'))
        or not isinstance(key,str) or not KEY.fullmatch(key)
        or not isinstance(supplied,str) or not KEY.fullmatch(supplied)
        or not hmac.compare_digest(key,supplied)):
        raise c.ApiError(403,'Admin access denied')
    if str(headers.get('content-type','')).split(';',1)[0].strip().lower()!='application/json':
        raise c.ApiError(415,'JSON required')
    raw=event.get('body')
    if not isinstance(raw,str) or len(raw)>1024: raise c.ApiError(400,'Invalid admin request')
    if event.get('isBase64Encoded') is True: raw=base64.b64decode(raw,validate=True)
    d=json.loads(raw)
    if not isinstance(d,dict) or not isinstance(d.get('action'),str) or d['action'] not in FIELDS or set(d)!=FIELDS[d['action']]:
        raise c.ApiError(400,'Invalid admin action')
    if 'order_id' in d and (not isinstance(d['order_id'],str) or not OID.fullmatch(d['order_id'])):
        raise c.ApiError(400,'Invalid test order')
    if 'audio_id' in d and (not isinstance(d['audio_id'],str) or not AID.fullmatch(d['audio_id'])):
        raise c.ApiError(400,'Invalid audio id')
    return d


def result(code,data):
    r=c.response(code,data)
    r['headers'].update({'X-Balansum-Admin-Build':'r5-test-admin-1','X-Content-Type-Options':'nosniff',
                         'Referrer-Policy':'no-referrer','X-Robots-Tag':'noindex, nofollow'})
    return r


def list_orders(pool):
    # No contacts/answers in the list. Only paid v2 test orders; exact ID lookup for older orders.
    rows=pool.execute_with_retries('''SELECT order_id,amount_kopecks,client_name,paid_at,safety_review_required
        FROM orders WHERE StartsWith(order_id,Utf8("live-brief-")) AND status=Utf8("paid")
        AND brief_status=Utf8("v2_live_saved") AND tariff=1u AND amount_kopecks IN (890000ul,10000ul)
        AND paid_at IS NOT NULL ORDER BY paid_at DESC,order_id LIMIT 100;''')[0].rows
    return {'test_only':False,'orders':[{'order_id':r.order_id,'amount_kopecks':r.amount_kopecks,'name':r.client_name or '',
        'paid_at':str(r.paid_at),'safety_review_required':r.safety_review_required is True} for r in rows if r.amount_kopecks==c.price(r.order_id)]}


def paid_order(tx,oid):
    if not OID.fullmatch(oid): raise c.ApiError(403,'Test order required')
    rs=c.run(tx,'''DECLARE $id AS Utf8;
       SELECT order_id,amount_kopecks,client_name,phone,contact_method,contact_details,paid_at,safety_review_required,
           audio_consent_at,consent_version,consent_at
       FROM orders WHERE order_id=$id AND status=Utf8("paid") AND brief_status=Utf8("v2_live_saved")
       AND tariff=1u AND amount_kopecks IN (890000ul,10000ul) AND paid_at IS NOT NULL;''',{'$id':oid})[0]
    if len(rs)!=1 or rs[0].amount_kopecks!=c.price(oid) or rs[0].consent_version!=p.CONSENT or rs[0].consent_at is None:
        raise c.ApiError(404,'Paid test order unavailable')
    a=pay.get_attempt(tx,oid)
    if (not a or a.status!='succeeded' or a.paid_at is None or a.amount_kopecks!=c.price(oid)
        or a.currency!='RUB' or not a.yookassa_payment_id):
        raise c.ApiError(409,'Payment records inconsistent')
    return rs[0]


def detail(pool,oid):
    def op(tx):
        o=paid_order(tx,oid)
        rows=p.read_rows(tx,oid)
        meta=[r for r in rows if r['field']=='v2_meta']
        if len(meta)!=1 or not isinstance(meta[0]['meta'],dict) or meta[0]['meta'].get('version')!=p.VERSION:
            raise c.ApiError(409,'Invalid brief metadata')
        # Never return the checksum, object paths, access tokens, or authorization hashes.
        public=[]
        for r in rows:
            if r['field']=='v2_meta': continue
            m=r['meta'] if isinstance(r['meta'],dict) else {}
            public.append({'question_id':r['qid'],'field':r['field'],'type':r['kind'],
              'title':m.get('title',''),'text':r['text'] or '', 'options':m.get('options',[]),
              'audio_id':r['audio_id']})
        return {'test_only':False,'order':{'order_id':oid,'name':o.client_name or '',
            'phone':o.phone or '', 'contact_method':o.contact_method or '', 'contact_details':o.contact_details or '',
            'paid_at':str(o.paid_at),'amount_kopecks':c.price(oid),'safety_review_required':o.safety_review_required is True,
            'memory_permission':meta[0]['meta'].get('memory_permission')},'answers':public}
    return c.atomic(pool,op)


def read_audio(pool,oid,aid,context):
    def op(tx):
        o=paid_order(tx,oid)
        if o.audio_consent_at is None: raise c.ApiError(403,'Audio consent required')
        rs=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
          SELECT audio_id,question_id,field_id,object_key,mime_type,file_size,status,delete_after>CurrentUtcTimestamp() AS fresh
          FROM audio_files WHERE order_id=$id AND audio_id=$aid;''',{'$id':oid,'$aid':aid})[0]
        if len(rs)!=1 or rs[0].status!='ready' or rs[0].fresh is not True: raise c.ApiError(404,'Audio unavailable or expired')
        r=rs[0]
        refs=[x for x in p.read_rows(tx,oid) if x['audio_id']==aid and x['qid']==r.question_id and x['field']==r.field_id]
        if len(refs)!=1 or r.mime_type not in audio.MIMES or r.object_key!=f'production/brief-audio/{oid}/{aid}.{audio.MIMES[r.mime_type]}':
            raise c.ApiError(409,'Audio reference mismatch')
        return r
    r=c.atomic(pool,op)
    try: b=audio.storage(context,'GET',r.object_key)
    except urllib.error.HTTPError as e:
        if e.code==404: raise c.ApiError(404,'Audio unavailable or expired') from None
        raise c.ApiError(502,'Audio storage unavailable') from None
    if not 0<len(b)<=audio.MAX_BYTES or len(b)!=r.file_size: raise c.ApiError(409,'Audio size mismatch')
    return {'test_only':False,'audio_id':aid,'mime_type':r.mime_type,'audio_base64':base64.b64encode(b).decode('ascii')}


def invoke(pool,d,context):
    if d['action']=='admin_list':return list_orders(pool)
    if d['action']=='admin_order':return detail(pool,d['order_id'])
    return read_audio(pool,d['order_id'],d['audio_id'],context)


def handle(event,context):
    # Return None only when the admin header is absent. Invalid admin requests never fall through.
    try:
        data=decode(event,os.environ.get('ADMIN_KEY',''))
        if data is None: return None
        import ydb
        import ydb.iam
        with ydb.Driver(endpoint=os.environ['YDB_ENDPOINT'],database=os.environ['YDB_DATABASE'],credentials=ydb.iam.MetadataUrlCredentials()) as driver:
            driver.wait(timeout=5,fail_fast=True)
            with ydb.QuerySessionPool(driver) as pool:
                return result(200,invoke(pool,data,context))
    except c.ApiError as e: return result(e.code,{'error':e.message})
    except (ValueError,TypeError,UnicodeError): return result(400,{'error':'Invalid admin request'})
    except Exception: return result(500,{'error':'Admin request failed'})
