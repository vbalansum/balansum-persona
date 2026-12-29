"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import json
import os
import re
import time
import uuid
import collections
import ydb
import ydb.iam
import index as c
import payment_entry as p
import audio_api as audio

ID = re.compile(r'live-brief-[0-9a-f]{32}\Z')
AID = re.compile(r'[0-9a-f]{32}\Z')
MAX_ORDERS = 12
MAX_AUDIO = 12


def check_id(oid):
    if not isinstance(oid, str) or not ID.fullmatch(oid):
        raise ValueError('Not a staging order')


def rows(tx, sql, args=None):
    return c.run(tx, sql, args or {})[0]


def state(tx, oid):
    check_id(oid)
    args = {'$id':oid}
    o = rows(tx, '''DECLARE $id AS Utf8;
        SELECT order_id,status,paid_at,amount_kopecks,tariff,
            expires_at <= CurrentUtcTimestamp() AS expired
        FROM orders WHERE order_id=$id;''', args)
    a = rows(tx, '''DECLARE $id AS Utf8;
        SELECT payment_attempt_id,order_id,yookassa_payment_id,status,
            amount_kopecks,currency,paid_at,idempotency_key,updated_at
        FROM payments WHERE order_id=$id ORDER BY payment_attempt_id;''', args)
    return (o[0] if o else None), a


def signature(a):
    return tuple((x.payment_attempt_id,x.order_id,x.yookassa_payment_id,x.status,
                  x.amount_kopecks,x.currency,x.paid_at,x.idempotency_key,x.updated_at) for x in a)


def decision(o, attempts, lookup):
    if o is None: return 'missing', None
    if o.status=='paid' or o.paid_at is not None: return 'paid_protected',None
    if o.expired is not True: return 'fresh',None
    if o.status not in ('draft','awaiting_payment','deleting'): return 'unknown_order_status',None
    if o.tariff!=1 or o.amount_kopecks!=c.price(o.order_id): return 'amount_mismatch',None
    if not attempts and o.status=="awaiting_payment":return "unknown_payment",None
    if not attempts: return 'delete',None
    if len(attempts)!=1: return 'multiple_attempts',None
    a=attempts[0]
    if a.order_id!=o.order_id or a.amount_kopecks!=c.price(o.order_id) or a.currency!='RUB': return 'amount_mismatch',None
    if not a.yookassa_payment_id: return 'unknown_payment',None
    try:
        payment=p.verify(lookup(a.yookassa_payment_id),o.order_id,a.yookassa_payment_id)
    except Exception:
        return 'unknown_payment',None
    if payment['status']=='succeeded':
        if o.status=='deleting' or a.status=='canceled': return 'payment_conflict',None
        return 'reconcile_paid',payment
    if a.status=='succeeded' or a.paid_at is not None: return 'payment_conflict',None
    if payment['status']=='canceled' and payment['paid'] is False: return 'delete',None
    return 'pending_payment',None


def real_lookup(pid):
    return p.api('GET','/payments/'+str(uuid.UUID(pid)))


def audio_rows(tx,oid):
    return rows(tx,'''DECLARE $id AS Utf8;
        SELECT a.audio_id AS audio_id,a.order_id AS order_id,a.object_key AS object_key,a.status AS status,
            (a.delete_after<=CurrentUtcTimestamp() OR
             (a.created_at<=CurrentUtcTimestamp()-Interval("P1D") AND
              (a.status=Utf8("uploading") OR COALESCE(o.brief_status,Utf8(""))!=Utf8("v2_live_saved")))) AS expired,
            a.created_at<CurrentUtcTimestamp()-Interval("PT3M") AS settled
        FROM audio_files AS a LEFT JOIN orders AS o ON a.order_id=o.order_id WHERE a.order_id=$id;''',{'$id':oid})


def claim(pool,oid,original,attempts,action,payment):
    def op(tx):
        o,a=state(tx,oid)
        if (not o or o.expired is not True or o.paid_at is not None
            or o.status!=original.status or o.amount_kopecks!=original.amount_kopecks
            or o.tariff!=original.tariff or signature(a)!=signature(attempts)):
            return 'changed'
        if action=='reconcile_paid':
            if o.status not in ('awaiting_payment','draft') or len(a)!=1:
                return 'payment_conflict'
            c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
                $now=CurrentUtcTimestamp();
                UPDATE orders SET status=Utf8("paid"),paid_at=$now,updated_at=$now WHERE order_id=$id;
                UPDATE payments SET status=Utf8("succeeded"),paid_at=$now,updated_at=$now WHERE payment_attempt_id=$aid;''',
                {'$id':oid,'$aid':a[0].payment_attempt_id})
            return 'reconciled_paid'
        if action!='delete': return 'changed'
        if any(x.status=='uploading' and x.settled is not True for x in audio_rows(tx,oid)):
            return 'upload_in_progress'
        # All object paths must belong to this order before allowing any deletion.
        for x in audio_rows(tx,oid): validate_path(x)
        if o.status!='deleting':
            c.run(tx,'''DECLARE $id AS Utf8;
                UPDATE orders SET status=Utf8("deleting"),updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',{'$id':oid})
        return 'claimed'
    return c.atomic(pool,op)


def validate_path(row):
    check_id(row.order_id)
    if not isinstance(row.audio_id,str) or not AID.fullmatch(row.audio_id): raise ValueError('Bad audio id')
    if not isinstance(row.object_key,str) or not re.fullmatch(
        r'production/brief-audio/'+row.order_id+'/'+row.audio_id+r'\.(wav|webm|ogg|m4a)',row.object_key):
        raise ValueError('Bad object path')


def remove_audio(pool,context,oid,aid,whole_order=False):
    def retire(tx):
        o,_=state(tx,oid)
        if not o: return None
        a=next((x for x in audio_rows(tx,oid) if x.audio_id==aid),None)
        if not a: return None
        validate_path(a)
        if whole_order:
            if o.status!='deleting' or o.paid_at is not None: return None
        elif a.status!='retired' and not (a.expired is True and a.status in ('ready','uploading')):
            return None
        if a.status=='uploading' and a.settled is not True: return None
        c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
            UPDATE audio_files SET status=Utf8("retired") WHERE audio_id=$aid AND order_id=$id;''',{'$id':oid,'$aid':aid})
        return a.object_key
    path=c.atomic(pool,retire)
    if path is None: return False
    audio.storage(context,'DELETE',path)
    if not audio.missing(context,path): raise RuntimeError('Object still exists')
    def forget(tx):
        a=next((x for x in audio_rows(tx,oid) if x.audio_id==aid),None)
        if not a: return True
        if a.status!='retired' or a.object_key!=path: raise RuntimeError('Audio state changed')
        c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
            UPDATE answers SET audio_id=NULL,answer_type=Utf8("audio_expired"),updated_at=CurrentUtcTimestamp()
                WHERE order_id=$id AND audio_id=$aid;
            UPSERT INTO deletion_audit_r7 (order_id,record_id,kind,deleted_at)
                VALUES ($id,$aid,Utf8("audio"),CurrentUtcTimestamp());
            DELETE FROM audio_files WHERE audio_id=$aid AND order_id=$id AND status=Utf8("retired");''',{'$id':oid,'$aid':aid})
        return True
    return c.atomic(pool,forget)


def process_order(pool,context,oid,lookup=real_lookup,dry=True,deadline=None):
    o,a=c.atomic(pool,lambda tx:state(tx,oid))
    action,verified=decision(o,a,lookup)
    if dry or action not in ('delete','reconcile_paid'): return action
    if deadline is not None and time.monotonic()>deadline: return 'budget_deferred'
    result=claim(pool,oid,o,a,action,verified)
    if result!='claimed': return result
    for x in c.atomic(pool,lambda tx:audio_rows(tx,oid)):
        if deadline is not None and time.monotonic()>deadline: return 'cleanup_incomplete'
        if not remove_audio(pool,context,oid,x.audio_id,True): return 'cleanup_incomplete'
    def finish(tx):
        order,attempts=state(tx,oid)
        if not order: return 'deleted'
        if (order.status!='deleting' or order.paid_at is not None or order.expired is not True
            or signature(attempts)!=signature(a) or audio_rows(tx,oid)):
            return 'cleanup_incomplete'
        c.run(tx,'''DECLARE $id AS Utf8;
            UPSERT INTO deletion_audit_r7 (order_id,record_id,kind,deleted_at)
                VALUES ($id,Utf8("order"),Utf8("expired_unpaid_order"),CurrentUtcTimestamp());
            DELETE FROM answers WHERE order_id=$id;
            DELETE FROM payments WHERE order_id=$id;
            DELETE FROM orders WHERE order_id=$id;''',{'$id':oid})
        return 'deleted'
    return c.atomic(pool,finish)


def reconcile_fresh_v2(pool,oid):
    # Verify a known, fresh, pending payment with the provider even if the client never returns.
    import payment_v2 as v2
    v2.require_store()
    check_id(oid)
    def prepare(tx):
        rs=rows(tx,'''DECLARE $id AS Utf8;
          SELECT resume_token_hash FROM orders WHERE order_id=$id
          AND status=Utf8("awaiting_payment") AND brief_status=Utf8("v2_live_saved")
          AND expires_at>CurrentUtcTimestamp();''',{'$id':oid})
        if len(rs)!=1:return None
        auth={'$id':oid,'$hash':rs[0].resume_token_hash}
        v2.snapshot(tx,auth,allow_audio=True)
        a=p.get_attempt(tx,oid)
        if not a or a.status not in ('pending','waiting_for_capture') or not a.yookassa_payment_id:return None
        return auth,a
    ready=c.atomic(pool,prepare)
    if ready is None:return 'changed'
    auth,a=ready
    try:
        provider=p.verify(real_lookup(a.yookassa_payment_id),oid,a.yookassa_payment_id)
    except Exception:
        # Fair retry: move this unchanged attempt behind others, without changing its payment status.
        def postpone(tx):
            current=p.get_attempt(tx,oid)
            if current and current.payment_attempt_id==a.payment_attempt_id and current.status==a.status and current.yookassa_payment_id==a.yookassa_payment_id:
                c.run(tx,'''DECLARE $aid AS Utf8; UPDATE payments SET updated_at=CurrentUtcTimestamp()
                   WHERE payment_attempt_id=$aid;''',{'$aid':a.payment_attempt_id})
        c.atomic(pool,postpone)
        return 'provider_unavailable'
    r=p.register_auth(pool,auth,provider)
    return 'reconciled_paid' if r['paid'] else 'provider_'+r['status']


def fresh_candidates(pool):
    return pool.execute_with_retries('''SELECT o.order_id AS order_id, a.updated_at AS last_checked FROM orders AS o
        INNER JOIN payments AS a ON o.order_id=a.order_id
        WHERE StartsWith(o.order_id,Utf8("live-brief-")) AND o.status=Utf8("awaiting_payment")
        AND o.brief_status=Utf8("v2_live_saved") AND o.expires_at>CurrentUtcTimestamp()
        AND a.status IN (Utf8("pending"),Utf8("waiting_for_capture")) AND a.yookassa_payment_id IS NOT NULL
        ORDER BY last_checked,order_id LIMIT 1;''')[0].rows


def batch(pool,context,dry=True):
    # Aggregate only. No tokens, phone numbers, answers, or object paths in output.
    deadline=time.monotonic()+65
    counts=collections.Counter()
    try: fresh=fresh_candidates(pool)
    except Exception: fresh=[]; counts['fresh_query_error']+=1
    for row in fresh:
        try: counts['fresh_'+('candidate' if dry else reconcile_fresh_v2(pool,row.order_id))]+=1
        except Exception: counts['fresh_error']+=1
    orders=pool.execute_with_retries('''SELECT order_id FROM orders
        WHERE StartsWith(order_id,Utf8("live-brief-")) AND expires_at<=CurrentUtcTimestamp()
            AND status IN (Utf8("draft"),Utf8("awaiting_payment"),Utf8("deleting"))
        ORDER BY expires_at,order_id LIMIT 12;''')[0].rows
    for row in orders:
        if time.monotonic()>deadline: counts['budget_deferred']+=1; break
        try: counts[process_order(pool,context,row.order_id,dry=dry,deadline=deadline)]+=1
        except Exception: counts['order_error']+=1
    files=pool.execute_with_retries('''SELECT a.order_id AS order_id,a.audio_id AS audio_id,a.delete_after AS deadline FROM audio_files AS a
        LEFT JOIN orders AS o ON a.order_id=o.order_id
        WHERE StartsWith(a.order_id,Utf8("live-brief-")) AND
        (a.status=Utf8("retired") OR (a.status IN (Utf8("ready"),Utf8("uploading")) AND
         (a.delete_after<=CurrentUtcTimestamp() OR (a.created_at<=CurrentUtcTimestamp()-Interval("P1D") AND
          (a.status=Utf8("uploading") OR COALESCE(o.brief_status,Utf8(""))!=Utf8("v2_live_saved"))))))
        ORDER BY deadline,audio_id LIMIT 12;''')[0].rows
    for row in files:
        if time.monotonic()>deadline: counts['budget_deferred']+=1; break
        try:
            if dry: counts['audio_candidate']+=1
            elif remove_audio(pool,context,row.order_id,row.audio_id): counts['audio_deleted']+=1
            else: counts['audio_deferred']+=1
        except Exception: counts['audio_error']+=1
    return {'mode':'inspect' if dry else 'live_cleanup','live_orders_only':True,
            'orders_selected':len(orders),'audio_selected':len(files),'fresh_payments_selected':len(fresh),'counts':dict(counts),
            'batch_limit':12}

