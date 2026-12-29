"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import index as c
import persistence_v2 as p
import audio_v2 as audio
import payment_v2 as pv
import payment_entry as pay

BRIEF_ACTIONS=frozenset(('v2_start','v2_audio_consent','v2_audio_upload','v2_audio_read','v2_audio_delete','v2_save'))
PAYMENT_ACTIONS=frozenset(('v2_create_payment','v2_check_payment'))


def guard_legacy(pool,data):
    if data['action']=='start':return
    auth=c.auth_args(data)
    def op(tx):
        rows=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
        SELECT brief_status FROM orders WHERE order_id=$id AND resume_token_hash=$hash;''',auth)[0]
        if not rows:raise c.ApiError(403,'Access denied')
        if rows[0].brief_status in (p.NEW,p.SAVED):raise c.ApiError(409,'Use v2 actions')
    c.atomic(pool,op)


def brief(pool,data,context):
    action=data['action']
    if action=='v2_start':
        if data.get('confirm')!='live-order':raise c.ApiError(403,'Synthetic staging data only')
        return dict(p.start(pool),brief_version=p.VERSION,test_only=False,amount_kopecks=c.AMOUNT,expires_in_seconds=86400)
    if action=='v2_audio_consent':
        audio.consent(pool,data)
        return {'consent_saved':True,'test_only':False}
    if action=='v2_audio_upload':return audio.upload(pool,data,context)
    if action=='v2_audio_read':return audio.read_audio(pool,data,context)
    if action=='v2_audio_delete':return {'deleted':audio.delete(pool,data,context)}
    if action=='v2_save':
        result=audio.save(pool,data,context)
        return dict(result,brief_version=p.VERSION,test_only=False,payment_enabled=True)
    raise c.ApiError(400,'Unknown v2 action')


def payment(pool,data):
    pv.require_store()
    if data['action']=='v2_create_payment':
        return pv.create(pool,data,allow_audio=True)
    if data['action']=='v2_check_payment':
        auth=c.auth_args(data)
        c.atomic(pool,lambda tx:pv.snapshot(tx,auth,allow_audio=True))
        return pay.check_payment(pool,data)
    raise c.ApiError(400,'Unknown v2 payment action')
