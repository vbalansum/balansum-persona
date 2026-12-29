"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import os
import re
import secrets
import uuid
import index as c
import persistence_v2 as p
import payment_entry as pay
import return_v2 as receipt


def require_store():
    import production_r7
    production_r7.credentials()


def snapshot(tx,auth,allow_audio=False):
    o=pay.get_order(tx,auth)
    if o.consent_version!=p.CONSENT or o.consent_at is None or o.brief_status!=p.SAVED or o.amount_kopecks!=c.price(auth['$id']) or o.tariff!=1:
        raise c.ApiError(409,'Saved v2 diagnostic brief required')
    rows=p.read_rows(tx,auth['$id'])
    meta=[r for r in rows if r['field']=='v2_meta']
    if len(meta)!=1 or meta[0]['meta'].get('version')!=p.VERSION or not re.fullmatch(r'[0-9a-f]{64}',meta[0]['meta'].get('checksum','')):
        raise c.ApiError(409,'Invalid v2 brief marker')
    if not allow_audio:
        # Retain the original text-only diagnostic contract.
        if any(r['audio_id'] is not None for r in rows) or c.run(tx,'''DECLARE $id AS Utf8; SELECT audio_id FROM audio_files WHERE order_id=$id;''',{'$id':auth['$id']})[0]:
            raise c.ApiError(409,'Text fixture required')
    elif o.status=='draft':
        # Before reserving a new payment, verify each audio reference against
        # fresh, field-specific metadata; an in-flight upload must not race with payment.
        audio_rows=c.run(tx,'''DECLARE $id AS Utf8;
            SELECT audio_id,question_id,field_id,status,delete_after>CurrentUtcTimestamp() AS fresh
            FROM audio_files WHERE order_id=$id;''',{'$id':auth['$id']})[0]
        if any(a.status=='uploading' or a.status not in ('ready','retired') for a in audio_rows):
            raise c.ApiError(409,'Audio upload not settled')
        refs=[(r['audio_id'],r['qid'],r['field']) for r in rows if r['audio_id'] is not None]
        available=[(a.audio_id,a.question_id,a.field_id) for a in audio_rows if a.status=='ready' and a.fresh]
        if len(refs)!=len(set(refs)) or len(available)!=len(set(available)) or set(refs)!=set(available) or any(a.status=='ready' and not a.fresh for a in audio_rows):
            raise c.ApiError(409,'Audio not ready for payment')
    # Reconciliation of an already reserved/paid order must not depend on audio retention.
    return o,rows


def reserve(pool,data,allow_audio=False):
    require_store(); auth=c.auth_args(data); oid=auth['$id']
    aid='attempt-'+uuid.uuid5(uuid.NAMESPACE_URL,'balansum:'+oid).hex
    old_idem=str(uuid.uuid5(uuid.NAMESPACE_URL,'balansum:live:payment:'+oid))
    idem=receipt.attempt_key(oid)
    def op(tx):
        o,_=snapshot(tx,auth,allow_audio=allow_audio)
        a=pay.get_attempt(tx,oid)
        if a:
            if o.status not in ('awaiting_payment','paid') or o.submitted_at is None or a.amount_kopecks!=c.price(auth['$id']) or a.currency!='RUB' or a.idempotency_key!=idem or a.payment_attempt_id!=aid:
                raise c.ApiError(409,'Invalid saved v2 payment attempt')
            return a
        if o.status!='draft' or o.submitted_at is not None or o.active is not True:
            raise c.ApiError(409,'Cannot reserve v2 payment')
        # State transition and payment attempt reservation are one transaction.
        c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8; DECLARE $key AS Utf8; DECLARE $price AS Uint64;
            $now=CurrentUtcTimestamp();
            UPDATE orders SET status=Utf8("awaiting_payment"), submitted_at=$now,updated_at=$now WHERE order_id=$id;
            INSERT INTO payments (payment_attempt_id,order_id,idempotency_key,amount_kopecks,currency,status,created_at,updated_at)
            VALUES ($aid,$id,$key,$price,Utf8("RUB"),Utf8("creating"),$now,$now);''',{'$id':oid,'$aid':aid,'$key':idem,'$price':c.ydb.TypedValue(c.price(oid),c.ydb.PrimitiveType.Uint64)})
        return pay.get_attempt(tx,oid)
    return c.atomic(pool,op)


def create(pool,data,allow_audio=False):
    a=reserve(pool,data,allow_audio=allow_audio); oid=a.order_id
    if a.yookassa_payment_id:
        response=pay.api('GET','/payments/'+str(uuid.UUID(a.yookassa_payment_id)))
        pay.verify(response,oid,a.yookassa_payment_id)
    else:
        if not c.atomic(pool,lambda tx:c.run(tx,'''DECLARE $id AS Utf8;
            SELECT order_id FROM payments WHERE order_id=$id AND status=Utf8("creating")
            AND created_at>CurrentUtcTimestamp()-Interval("PT20H");''',{'$id':oid})[0]):
            raise c.ApiError(409,'Payment needs review')
        response=pay.api('POST','/payments',{'amount':{'value':c.rub(oid),'currency':'RUB'},'capture':True,
            'confirmation':{'type':'redirect','return_url':receipt.link(oid,os.environ.get('LIVE_SIGNING_KEY','')) if a.idempotency_key==receipt.attempt_key(oid) else pay.RETURN_URL},
            'description':'Персональная аудиопрактика, тариф I',
            'metadata':{'order_id':oid}},a.idempotency_key)
        pay.verify(response,oid)
    return pay.register(pool,data,response)


