"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import index as c
import persistence_v2 as p
import audio_v2 as audio

VERSION = 'offer-20261228;privacy-20261228-v2;consent-20261228'
ACTIONS = frozenset(('v2_legal_accept','v2_offer_accept'))


def record(tx,auth):
    rows=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
        SELECT site_legal_version, site_legal_at, site_audio_at, site_offer_at,
               status, brief_status FROM orders
        WHERE order_id=$id AND resume_token_hash=$hash AND expires_at>CurrentUtcTimestamp();''',auth)[0]
    if len(rows)!=1:raise c.ApiError(403,'Access denied or order expired')
    return rows[0]


def require(row, *, audio_required=False, offer_required=False):
    if row.site_legal_version!=VERSION or row.site_legal_at is None:
        raise c.ApiError(403,'Adult confirmation and personal data consent required')
    if audio_required and row.site_audio_at is None:
        raise c.ApiError(403,'Voice consent required')
    if offer_required and row.site_offer_at is None:
        raise c.ApiError(403,'Offer acceptance required')


def accept(pool,data,kind):
    auth=c.auth_args(data)
    expected={'action':kind,'order_id':data['order_id'],'access_token':data['access_token'],'legal_version':VERSION}
    if kind=='v2_legal_accept': expected.update(adult=True,personal_data=True)
    elif kind=='v2_audio_consent': expected.update(personal_data=True,audio=True,consent_version=p.CONSENT)
    elif kind=='v2_offer_accept': expected.update(offer=True)
    else:raise c.ApiError(400,'Unknown consent action')
    if set(data)!=set(expected) or any(type(data[k]) is not type(v) or data[k]!=v for k,v in expected.items()):
        raise c.ApiError(400,'Explicit confirmation and current revision required')
    def op(tx):
        row=record(tx,auth)
        if row.status!='draft' or row.brief_status not in (p.NEW,p.SAVED):raise c.ApiError(409,'Order no longer editable')
        if kind=='v2_legal_accept':
            if row.site_legal_version==VERSION and row.site_legal_at is not None:return
            if row.site_legal_version is not None or row.site_legal_at is not None or row.brief_status!=p.NEW:raise c.ApiError(409,'Use a new test order')
            c.run(tx,'''DECLARE $id AS Utf8; DECLARE $v AS Utf8;
                UPDATE orders SET site_legal_version=$v,site_legal_at=CurrentUtcTimestamp(),updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',{'$id':auth['$id'],'$v':VERSION})
        else:
            require(row)
            if kind=='v2_audio_consent':
                if row.site_audio_at is not None:return
                if row.brief_status!=p.NEW:raise c.ApiError(409,'Brief already saved')
                c.run(tx,'''DECLARE $id AS Utf8; DECLARE $v AS Utf8;
                    $now=CurrentUtcTimestamp();
                    UPDATE orders SET site_audio_at=$now,audio_consent_at=$now,consent_at=$now,consent_version=$v,updated_at=$now WHERE order_id=$id;''',{'$id':auth['$id'],'$v':p.CONSENT})
            else:
                if row.site_offer_at is not None:return
                if row.brief_status!=p.NEW:raise c.ApiError(409,'Brief already saved')
                c.run(tx,'''DECLARE $id AS Utf8;
                    UPDATE orders SET site_offer_at=CurrentUtcTimestamp(),updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',{'$id':auth['$id']})
    c.atomic(pool,op)
    return {'consent_saved':True,'legal_version':VERSION,'test_only':False}


def gate(pool,data):
    action=data['action']
    auth=c.auth_args(data)
    c.atomic(pool,lambda tx:require(record(tx,auth),audio_required=action in ('v2_audio_upload','v2_audio_read'),offer_required=action in ('v2_save','v2_create_payment','v2_check_payment')))


def self_test(pool):
    """No real data, audio upload or payment. Only one disposable synthetic order."""
    import secrets
    checks={}; a=None; stage='create_test_order'
    def mark(ok):
        checks[stage]='OK' if ok else 'FAIL'
        if not ok:raise RuntimeError('Check failed')
    def denied(fn,code):
        try:fn()
        except c.ApiError as e:return e.code==code
        return False
    try:
        a=p.start(pool);mark(bool(a['order_id']))
        read=lambda:c.atomic(pool,lambda tx:record(tx,c.auth_args(a)))
        first=dict(a,action='v2_legal_accept',legal_version=VERSION,adult=True,personal_data=True)
        voice=dict(a,action='v2_audio_consent',legal_version=VERSION,personal_data=True,audio=True,consent_version=p.CONSENT)
        offer=dict(a,action='v2_offer_accept',legal_version=VERSION,offer=True)
        stage='initial_consent_required';mark(denied(lambda:gate(pool,dict(a,action='v2_start')),403) and denied(lambda:accept(pool,voice,'v2_audio_consent'),403))
        stage='unchecked_or_wrong_revision_rejected';mark(denied(lambda:accept(pool,dict(first,adult=False),'v2_legal_accept'),400) and denied(lambda:accept(pool,dict(first,personal_data=1),'v2_legal_accept'),400) and denied(lambda:accept(pool,dict(first,legal_version='wrong'),'v2_legal_accept'),400))
        stage='foreign_token_rejected';mark(denied(lambda:accept(pool,dict(first,access_token=secrets.token_urlsafe(32)),'v2_legal_accept'),403))
        stage='initial_receipt_saved';accept(pool,first,'v2_legal_accept');before=read();mark(before.site_legal_at is not None and before.site_legal_version==VERSION and before.site_audio_at is None and before.site_offer_at is None)
        stage='repeat_preserves_timestamp';accept(pool,first,'v2_legal_accept');mark(read().site_legal_at==before.site_legal_at)
        stage='voice_requires_separate_consent';mark(denied(lambda:gate(pool,dict(a,action='v2_audio_upload')),403))
        stage='voice_receipt_saved';accept(pool,voice,'v2_audio_consent');v=read();gate(pool,dict(a,action='v2_audio_upload'));mark(v.site_audio_at is not None and v.site_legal_at==before.site_legal_at)
        stage='offer_required_before_save_and_payment';mark(all(denied(lambda:gate(pool,dict(a,action=action)),403) for action in ('v2_save','v2_create_payment')))
        stage='offer_receipt_saved';accept(pool,offer,'v2_offer_accept');o=read();gate(pool,dict(a,action='v2_save'));gate(pool,dict(a,action='v2_create_payment'));mark(o.site_offer_at is not None and o.site_legal_at==before.site_legal_at)
        stage='receipts_survive_save';audio.save(pool,p.fixture(a),None);after=read();mark(after.site_legal_at==before.site_legal_at and after.site_audio_at==v.site_audio_at and after.site_offer_at==o.site_offer_at and after.brief_status==p.SAVED)
    except Exception:checks[stage]='FAIL'
    finally:
        try:checks['test_cleanup']='OK' if a and c.cleanup_test(pool,a['order_id']) else 'FAIL'
        except Exception:checks['test_cleanup']='FAIL'
    return checks
