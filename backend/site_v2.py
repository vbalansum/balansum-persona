"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import hashlib
import hmac
import json
import re
import time
from pathlib import Path

import index as c
import persistence_v2 as p
import bridge_v2 as bridge
import legal_v2 as legal

ORIGIN = 'https://d5dkg54pnf9ebuvq5gcs.c9rejyzt.apigw.yandexcloud.net'
PARENT = 'https://balansum.ru'
MAX_BODY = 2_100_000
TTL = 7200
PATTERN = r'(live-brief-[0-9a-f]{32})\.([A-Za-z0-9_-]{43})\.([0-9]{10})\.([0-9a-f]{64})'
BRIEF = frozenset(('v2_start','v2_audio_consent','v2_audio_upload','v2_audio_read','v2_save')) | legal.ACTIONS
PAYMENT = bridge.PAYMENT_ACTIONS


def signature(body, key):
    if not isinstance(key,str) or not 32 <= len(key) <= 256:
        raise c.ApiError(503,'Site not configured')
    return hmac.new(key.encode(),('balansum:site-live:v1:'+body).encode(),hashlib.sha256).hexdigest()


def mint(pool,key,slot=None):
    signature('configuration-check',key)
    a=p.start(pool) if slot is None else p.start(pool,slot)
    body=a['order_id']+'.'+a['access_token']+'.'+str(int(time.time())+TTL)
    ticket=body+'.'+signature(body,key)
    return ticket


def verify(ticket,key,now=None):
    if not isinstance(ticket,str) or len(ticket)>180:
        raise c.ApiError(403,'Access denied')
    m=re.fullmatch(PATTERN,ticket)
    now=int(time.time()) if now is None else now
    if not m or not now < int(m[3]) <= now+TTL or not hmac.compare_digest(signature(ticket.rsplit('.',1)[0],key),m[4]):
        raise c.ApiError(403,'Access denied')
    return {'order_id':m[1],'access_token':m[2]}


def decode(event,key,actions):
    if not isinstance(event,dict):return None
    raw_headers=event.get('headers') or {}
    if not isinstance(raw_headers,dict):return None
    headers={str(k).lower():v for k,v in raw_headers.items()}
    if 'x-balansum-site-invite' not in headers:return None
    if event.get('httpMethod')!='POST' or headers.get('origin')!=ORIGIN:
        raise c.ApiError(403,'Access denied')
    if 'x-balansum-stage-key' in headers or 'x-balansum-receipt' in headers:
        raise c.ApiError(400,'Mixed authentication not permitted')
    a=verify(headers['x-balansum-site-invite'],key)
    if str(headers.get('content-type','')).split(';',1)[0].strip().lower()!='application/json':
        raise c.ApiError(415,'JSON required')
    raw=event.get('body')
    if not isinstance(raw,str):raise c.ApiError(400,'JSON body required')
    if len(raw)>(MAX_BODY*4//3+8 if event.get('isBase64Encoded') is True else MAX_BODY):
        raise c.ApiError(413,'Request too large')
    raw=base64.b64decode(raw,validate=True) if event.get('isBase64Encoded') is True else raw.encode()
    if len(raw)>MAX_BODY:raise c.ApiError(413,'Request too large')
    d=json.loads(raw)
    if not isinstance(d,dict) or not isinstance(d.get('action'),str) or d['action'] not in actions or set(d)&{'order_id','access_token','private_auth'}:
        raise c.ApiError(400,'Invalid site test action')
    if d['action']=='v2_start' and d!={'action':'v2_start','confirm':'live-order'}:
        raise c.ApiError(403,'Synthetic staging data only')
    if d['action']=='v2_save' and d.get('contact_method') not in ('telegram','vk','max','whatsapp'):
        raise c.ApiError(400,'Messenger required')
    return dict(d,**a)


def invoke(pool,data,context,is_brief):
    if is_brief and data['action'] in legal.ACTIONS | {'v2_audio_consent'}:
        return legal.accept(pool,data,data['action'])
    legal.gate(pool,data)
    if is_brief and data['action']=='v2_start':
        order=c.atomic(pool,lambda tx:p.get(tx,c.auth_args(data)))
        if order.brief_status!=p.NEW:raise c.ApiError(409,'Test order already saved')
        return {'brief_version':p.VERSION,'test_only':False,'amount_kopecks':c.price(data['order_id']),'legal_version':legal.VERSION}
    r=bridge.brief(pool,data,context) if is_brief else bridge.payment(pool,data)
    return {k:v for k,v in r.items() if k not in ('order_id','access_token','private_auth')}


def page():
    return {'statusCode':200,'headers':{
        'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store',
        'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer',
        'X-Robots-Tag':'noindex, nofollow', 'Permissions-Policy':'microphone=(self), camera=(), geolocation=()',
        'Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src https://static.tildacdn.com data:; media-src blob:; connect-src 'self'; form-action 'none'; base-uri 'none'; object-src 'none'; frame-ancestors https://balansum.ru"
    },'body':Path(__file__).with_name('site_brief.html').read_text(encoding='utf-8')}

def reissue_two(pool,key):
    import secrets
    oid=c.PILOTS[1]
    if not c.enabled(oid): raise c.ApiError(403,'Pilot disabled')
    token=secrets.token_urlsafe(32)
    body=oid+'.'+token+'.'+str(int(time.time())+TTL)
    ticket=body+'.'+signature(body,key)
    def rotate(tx):
        rows=c.run(tx,'''DECLARE $id AS Utf8;
          SELECT status,brief_status,tariff,amount_kopecks,site_legal_at,site_offer_at,
           site_audio_at,consent_at,audio_consent_at,submitted_at,paid_at
          FROM orders WHERE order_id=$id;''',{'$id':oid})[0]
        if len(rows)!=1: raise c.ApiError(409,'Slot 2 missing')
        row=rows[0]
        if (row.status!='draft' or row.brief_status!=p.NEW or row.tariff!=1 or row.amount_kopecks!=10000
            or any(v is not None for v in (row.site_legal_at,row.site_offer_at,row.site_audio_at,row.consent_at,
                row.audio_consent_at,row.submitted_at,row.paid_at))):
            raise c.ApiError(409,'Slot 2 already started')
        if c.run(tx,'''DECLARE $id AS Utf8; SELECT order_id FROM payments WHERE order_id=$id LIMIT 1;''',{'$id':oid})[0]:
            raise c.ApiError(409,'Payment exists')
        c.run(tx,'''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
            $now=CurrentUtcTimestamp();
            UPDATE orders SET resume_token_hash=$hash,updated_at=$now,expires_at=$now+Interval("P1D")
            WHERE order_id=$id;''',{'$id':oid,'$hash':c.digest(token)})
    c.atomic(pool,rotate)
    return ticket
