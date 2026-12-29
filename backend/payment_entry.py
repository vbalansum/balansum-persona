"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import json
import os
import secrets
import uuid
import urllib.request
import urllib.error

import ydb
import ydb.iam
import index as c
import brief_rules
import audio_api
import submit_api

RETURN_URL = 'https://balansum.ru/persona-start'


def api(method, path, body=None, key=None):
    import production_r7 as live
    shop,secret=live.credentials()
    if method=='POST' and (not key or path!='/payments' or not c.enabled((body or {}).get('metadata',{}).get('order_id')) or body.get('amount')!={'value':c.rub(body['metadata']['order_id']),'currency':'RUB'}):
        raise c.ApiError(503,'Sales closed')
    headers = {'Authorization': 'Basic ' + base64.b64encode(
        (shop + ':' + secret).encode()).decode(), 'Accept': 'application/json'}
    if body is not None:
        headers['Content-Type'] = 'application/json'
    if key:
        headers['Idempotence-Key'] = key
    req = urllib.request.Request('https://api.yookassa.ru/v3'+path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers, method=method)
    try:
        with urllib.request.build_opener(live.NoRedirect()).open(req, timeout=18) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as e:
        raise c.ApiError(502, 'YooKassa HTTP '+str(e.code)) from None
    except (OSError, ValueError):
        raise c.ApiError(503, 'Payment service unavailable') from None


def get_order(tx, auth):
    rows = c.run(tx, '''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
        SELECT order_id, status, brief_status, tariff, amount_kopecks,
            paid_at, submitted_at, consent_at, consent_version, expires_at,
            expires_at > CurrentUtcTimestamp() AS active
        FROM orders WHERE order_id=$id AND resume_token_hash=$hash;''', auth)[0]
    if not rows or (rows[0].active is not True and rows[0].status != 'paid'):
        raise c.ApiError(403, 'Access denied or order expired')
    return rows[0]


def get_attempt(tx, oid):
    rows = c.run(tx, '''DECLARE $id AS Utf8;
        SELECT payment_attempt_id, order_id, yookassa_payment_id,
            idempotency_key, amount_kopecks, currency, status, paid_at,
            created_at
        FROM payments WHERE order_id=$id;''', {'$id':oid})[0]
    if len(rows)>1:
        raise c.ApiError(409, 'Multiple payment attempts require review')
    return rows[0] if rows else None


def verify(p,oid,pid=None):
    import production_r7 as live
    live.verify_payment(p,oid,pid if pid is not None else (p.get('id') if isinstance(p,dict) else None))
    return p


def register(pool,data,p):
    return register_auth(pool,c.auth_args(data),p)


def register_auth(pool,auth,p):
    oid=auth['$id']; verify(p,oid)
    def op(tx):
        o=get_order(tx,auth); a=get_attempt(tx,oid)
        if (not a or a.amount_kopecks!=c.price(oid) or a.currency!='RUB'
            or o.amount_kopecks!=c.price(oid) or o.status not in ('awaiting_payment','paid')
            or (a.yookassa_payment_id is not None and a.yookassa_payment_id!=p['id'])):
            raise c.ApiError(409,'Payment mismatch')
        if o.status=='paid' or a.status=='succeeded':
            if o.status!='paid' or a.status!='succeeded' or o.paid_at is None or a.paid_at is None or a.yookassa_payment_id!=p['id']:
                raise c.ApiError(409,'Inconsistent payment records')
            return {'status':'succeeded','paid':True,'payment_id':a.yookassa_payment_id,
                    'order_id':oid,'test':False,'already_registered':True,'confirmation_url':None}
        status=p['status']
        # A stale pending response must not overwrite a terminal cancellation.
        if a.status=='canceled' and status!='canceled':
            raise c.ApiError(409,'Payment status conflict')
        args={'$aid':a.payment_attempt_id,'$pid':p['id'],'$status':status}
        if status=='succeeded':
            c.run(tx,'''DECLARE $aid AS Utf8; DECLARE $pid AS Utf8; DECLARE $status AS Utf8;
                DECLARE $id AS Utf8; $now=CurrentUtcTimestamp();
                UPDATE payments SET yookassa_payment_id=$pid,status=$status,
                    paid_at=$now,updated_at=$now WHERE payment_attempt_id=$aid;
                UPDATE orders SET status=Utf8("paid"),paid_at=$now,updated_at=$now
                    WHERE order_id=$id;''',dict(args,**{'$id':oid}))
        else:
            c.run(tx,'''DECLARE $aid AS Utf8; DECLARE $pid AS Utf8; DECLARE $status AS Utf8;
                UPDATE payments SET yookassa_payment_id=$pid,status=$status,
                    updated_at=CurrentUtcTimestamp() WHERE payment_attempt_id=$aid;''',args)
        return {'status':status,'paid':status=='succeeded','payment_id':p['id'],
                'order_id':oid,'test':False,'already_registered':False,
                'confirmation_url':p.get('confirmation',{}).get('confirmation_url') if status=='pending' else None}
    return c.atomic(pool,op)


def check_payment(pool,data):
    auth=c.auth_args(data)
    def op(tx):
        get_order(tx,auth)
        return get_attempt(tx,auth['$id'])
    a=c.atomic(pool,op)
    if not a or not a.yookassa_payment_id:
        raise c.ApiError(409,'Payment not created or result unknown')
    p=api('GET','/payments/'+str(uuid.UUID(a.yookassa_payment_id)))
    verify(p,a.order_id,a.yookassa_payment_id)
    return register(pool,data,p)