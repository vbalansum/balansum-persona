"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import hashlib
import hmac
import os
import re
import uuid
import index as c

BASE='https://balansum.ru/persona-complete'
ACTION='v2_return_status'
PATTERN=r'(live-brief-[0-9a-f]{32})\.([0-9a-f]{64})'

def attempt_key(oid):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'balansum:live:payment:return-v1:'+oid))

def signature(oid,key):
    if not isinstance(key,str) or len(key)<32:raise c.ApiError(503,'Return not configured')
    return hmac.new(key.encode(),('balansum:live:payment-status:v1:'+oid).encode(),hashlib.sha256).hexdigest()

def link(oid,key):
    return BASE+'#receipt='+oid+'.'+signature(oid,key)

def verify_ticket(ticket,key):
    if not isinstance(ticket,str) or len(ticket)>120:raise c.ApiError(403,'Return access denied')
    m=re.fullmatch(PATTERN,ticket)
    if not m or not hmac.compare_digest(signature(m[1],key),m[2]):raise c.ApiError(403,'Return access denied')
    return m[1]

def check(pool,oid):
    import payment_entry as pay
    import payment_v2 as pv
    import persistence_v2 as p
    pv.require_store()
    def op(tx):
        rows=c.run(tx,'''DECLARE $id AS Utf8;
          SELECT resume_token_hash FROM orders WHERE order_id=$id
          AND expires_at>CurrentUtcTimestamp() AND brief_status=Utf8("v2_live_saved")
          AND status IN (Utf8("awaiting_payment"),Utf8("paid"));''',{'$id':oid})[0]
        if len(rows)!=1:raise c.ApiError(403,'Return access denied')
        auth={'$id':oid,'$hash':rows[0].resume_token_hash}
        pv.snapshot(tx,auth,allow_audio=True)
        a=pay.get_attempt(tx,oid)
        if not a or a.idempotency_key!=attempt_key(oid) or not a.yookassa_payment_id:
            raise c.ApiError(409,'Return not available')
        return auth,a
    auth,a=c.atomic(pool,op)
    provider=pay.api('GET','/payments/'+str(uuid.UUID(a.yookassa_payment_id)))
    pay.verify(provider,oid,a.yookassa_payment_id)
    r=pay.register_auth(pool,auth,provider)
    # Minimal public projection. Do not return identifiers, answers, contacts or general access tokens.
    out={'status':r['status'],'paid':r['paid'],'amount_kopecks':c.price(oid),'test_only':False}
    u=r.get('confirmation_url')
    if r['status']=='pending' and isinstance(u,str):
        from urllib.parse import urlsplit
        parsed=urlsplit(u)
        if parsed.scheme=='https' and parsed.netloc in ('yoomoney.ru','yookassa.ru'):
            out['confirmation_url']=u
    return out
