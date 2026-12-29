"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import secrets
import uuid
import re
import index as c
import persistence_v2 as p
import rules_v2 as rules
import audio_api as storage

FIELDS=frozenset(p.QIDS)-frozenset(rules.CHOICES)


def field(data):
    auth=c.auth_args(data); key=data.get('field')
    if not isinstance(key,str) or key not in FIELDS:raise c.ApiError(400,'Invalid v2 audio field')
    return auth,key,dict(**{'$id':auth['$id'],'$qid':c.uint32(p.QIDS[key]),'$field':'v2_'+key})


def consent(pool,data):
    auth=c.auth_args(data)
    if data.get('personal_data') is not True or data.get('audio') is not True or data.get('consent_version')!=p.CONSENT:
        raise c.ApiError(400,'Explicit diagnostic audio consent required')
    def op(tx):
        order=p.get(tx,auth)
        if order.brief_status!=p.NEW:raise c.ApiError(409,'Brief already saved')
        c.run(tx,'''DECLARE $id AS Utf8; DECLARE $v AS Utf8;
            UPDATE orders SET consent_version=$v,consent_at=CurrentUtcTimestamp(),audio_consent_at=CurrentUtcTimestamp(),updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',{'$id':auth['$id'],'$v':p.CONSENT})
    c.atomic(pool,op)


def permitted(tx,auth,mutable=False):
    order=p.get(tx,auth)
    if order.audio_consent_at is None or order.consent_version!=p.CONSENT:raise c.ApiError(403,'Audio consent required')
    if mutable and order.brief_status!=p.NEW:raise c.ApiError(409,'Brief already saved')
    return order


def ready_rows(tx,oid):
    rows=c.run(tx,'''DECLARE $id AS Utf8;
        SELECT audio_id,question_id,field_id,object_key,mime_type,file_size,duration_seconds,status,
        delete_after>CurrentUtcTimestamp() AS fresh
        FROM audio_files WHERE order_id=$id AND status=Utf8("ready");''',{'$id':oid})[0]
    result={}
    for r in rows:
        k=r.field_id[3:] if r.field_id.startswith('v2_') else ''
        if k not in FIELDS or r.question_id!=p.QIDS[k] or k in result:raise c.ApiError(409,'Invalid audio state')
        result[k]=r
    return result


def payload(data):
    mime=data.get('mime_type'); duration=data.get('duration_seconds'); raw=data.get('audio_base64')
    if mime not in storage.MIMES or type(duration) is not int or not 1<=duration<=180 or not isinstance(raw,str) or len(raw)>storage.MAX_BYTES*4//3+4:raise c.ApiError(400,'Invalid audio parameters')
    try:b=base64.b64decode(raw,validate=True)
    except ValueError:raise c.ApiError(400,'Invalid audio encoding') from None
    if not 0<len(b)<=storage.MAX_BYTES:raise c.ApiError(400,'Invalid audio size')
    signatures={'audio/wav':b[:4]==b'RIFF' and b[8:12]==b'WAVE','audio/webm':b[:4]==b'\x1a\x45\xdf\xa3','audio/ogg':b[:4]==b'OggS','audio/mp4':b[4:8]==b'ftyp'}
    if not signatures[mime]:raise c.ApiError(400,'Invalid audio format')
    return b,mime,duration


def upload(pool,data,context):
    auth,k,key=field(data); oid=auth['$id']; b,mime,duration=payload(data)
    aid=uuid.uuid4().hex; path=f'production/brief-audio/{oid}/{aid}.{storage.MIMES[mime]}'
    def reserve(tx):
        permitted(tx,auth,True); old=ready_rows(tx,oid).get(k)
        c.run(tx,storage.DECL+'''DECLARE $aid AS Utf8; DECLARE $path AS Utf8; DECLARE $mime AS Utf8; DECLARE $size AS Uint64; DECLARE $duration AS Uint32;
            $now=CurrentUtcTimestamp();
            INSERT INTO audio_files (audio_id,order_id,question_id,field_id,object_key,mime_type,file_size,duration_seconds,status,created_at,delete_after)
            VALUES ($aid,$id,$qid,$field,$path,$mime,$size,$duration,Utf8("uploading"),$now,$now+Interval("P1D"));''',dict(key,**{'$aid':aid,'$path':path,'$mime':mime,'$size':c.ydb.TypedValue(len(b),c.ydb.PrimitiveType.Uint64),'$duration':c.uint32(duration)}))
        return old.audio_id if old else None
    old=c.atomic(pool,reserve)
    # Metadata remains for the expiry worker if upload or verification fails.
    storage.storage(context,'PUT',path,b,mime)
    if storage.storage(context,'GET',path)!=b:raise RuntimeError('Audio verification failed')
    def finalize(tx):
        permitted(tx,auth,True); current=ready_rows(tx,oid).get(k)
        if (current.audio_id if current else None)!=old:raise c.ApiError(409,'Audio changed during upload')
        reserved=storage.audio_row(tx,oid,aid)
        if not reserved or reserved.status!='uploading' or not reserved.fresh:raise c.ApiError(409,'Upload state changed')
        oldpath=storage.retire(tx,oid,old)
        c.run(tx,'''DECLARE $aid AS Utf8; DECLARE $id AS Utf8;
            UPDATE audio_files SET status=Utf8("ready") WHERE audio_id=$aid AND order_id=$id;''',{'$aid':aid,'$id':oid})
        return oldpath
    oldpath=c.atomic(pool,finalize)
    return {'audio_id':aid,'previous_deleted':storage.purge_retired(pool,context,oid,old,oldpath)}


def read_audio(pool,data,context):
    auth,k,_=field(data); oid=auth['$id']
    def op(tx):
        permitted(tx,auth); r=ready_rows(tx,oid).get(k)
        if not r or not r.fresh:raise c.ApiError(404,'Audio unavailable')
        return r
    r=c.atomic(pool,op); b=storage.storage(context,'GET',r.object_key)
    if len(b)!=r.file_size or len(b)>storage.MAX_BYTES:raise RuntimeError('Audio size mismatch')
    return {'audio_id':r.audio_id,'audio_base64':base64.b64encode(b).decode('ascii'),'mime_type':r.mime_type}


def delete(pool,data,context):
    auth,k,_=field(data); oid=auth['$id']
    def op(tx):
        permitted(tx,auth,True); r=ready_rows(tx,oid).get(k)
        return (r.audio_id,storage.retire(tx,oid,r.audio_id)) if r else (None,None)
    aid,path=c.atomic(pool,op)
    return storage.purge_retired(pool,context,oid,aid,path)


def save(pool,data,context):
    # All audio references are derived from DB metadata bound to the authenticated order and field.
    auth=c.auth_args(data); oid=auth['$id']
    def op(tx):
        order=p.get(tx,auth)
        ready=ready_rows(tx,oid); mapping={k:r.audio_id for k,r in ready.items() if r.fresh}
        audio_consent=order.audio_consent_at is not None and order.consent_version==p.CONSENT
        if ready and not audio_consent:raise c.ApiError(403,'Audio consent required')
        if order.tariff!=1 or order.amount_kopecks!=c.price(oid) or order.submitted_at is not None:raise c.ApiError(409,'Invalid diagnostic order')
        if c.run(tx,'''DECLARE $id AS Utf8; SELECT audio_id FROM audio_files WHERE order_id=$id AND status=Utf8("uploading");''',{'$id':oid})[0]:raise c.ApiError(409,'Audio upload not settled')
        body,checksum=p.prepare(data,audio_consent=audio_consent,ready_audio=mapping)
        if order.brief_status==p.SAVED:
            prior=p.read_rows(tx,oid)
            if not any(r['field']=='v2_meta' and r['meta'].get('checksum')==checksum for r in prior):raise c.ApiError(409,'Already saved with different content')
            return {'saved':True,'repeated':True,'rows':len(prior),'payment_enabled':False},[]
        if p.read_rows(tx,oid):raise c.ApiError(409,'Unexpected existing answers')
        fields=data['fields']
        for k,a in fields.items():
            if a.get('audio_id') is not None and mapping.get(k)!=a['audio_id']:raise c.ApiError(409,'Audio belongs to another field or is unavailable')
        # Never silently drop a ready recording. Client must explicitly include or delete it.
        if any(fields.get(k,{}).get('audio_id')!=r.audio_id for k,r in ready.items()):raise c.ApiError(409,'Unreferenced recording')
        included={r.get('audio_id') for r in body['rows'] if r.get('audio_id')}
        retired=[(r.audio_id,storage.retire(tx,oid,r.audio_id)) for r in ready.values() if r.audio_id not in included]
        result=p.write_rows(tx,auth,body)
        return result,retired
    result,retired=c.atomic(pool,op)
    result['hidden_audio_deleted']=all([storage.purge_retired(pool,context,oid,aid,path) for aid,path in retired])
    return result


def self_test(pool,context):
    names=('consent_required','consent_saved','invalid_format','invalid_field','upload','read','foreign_read','foreign_write','replacement','old_deleted','delete','foreign_audio_blocked','wrong_field_blocked','unreferenced_blocked','no_partial_answers','mixed_and_audio_only_saved','hidden_audio_deleted','repeat_no_duplicates','changed_replay_blocked','saved_immutable','expired_access','payment_disabled','test_cleanup')
    checks=dict.fromkeys(names,'NOT_TESTED'); auth=None; stage=names[0]
    def mark(ok):checks[stage]='OK' if ok else 'FAIL'
    def denied(fn,code):
        try:fn()
        except c.ApiError as e:return e.code==code
        return False
    try:
        auth=p.start(pool);oid=auth['order_id']; wrong=dict(auth,access_token=secrets.token_urlsafe(32)); b1=storage.make_audio(0);b2=storage.make_audio(100)
        def up(k='episode',b=b1,a=auth):return upload(pool,dict(a,field=k,mime_type='audio/wav',duration_seconds=1,audio_base64=base64.b64encode(b).decode()),context)
        def rd(k='episode',a=auth):return read_audio(pool,dict(a,field=k),context)
        def meta(aid):return c.atomic(pool,lambda tx:storage.audio_row(tx,oid,aid))
        mark(denied(up,403))
        stage='consent_saved';consent(pool,dict(auth,personal_data=True,audio=True,consent_version=p.CONSENT));mark(p.read(pool,auth)[0].audio_consent_at is not None)
        stage='invalid_format';mark(denied(lambda:up(b=b'invalid'),400))
        stage='invalid_field';mark(denied(lambda:up('route'),400))
        stage='upload';a1=up()['audio_id'];old=meta(a1);mark(old.status=='ready' and old.fresh)
        stage='read';mark(base64.b64decode(rd()['audio_base64'])==b1)
        stage='foreign_read';mark(denied(lambda:rd(a=wrong),403))
        stage='foreign_write';mark(denied(lambda:up(a=wrong),403))
        stage='replacement';r=up(b=b2);a2=r['audio_id'];mark(a1!=a2 and base64.b64decode(rd()['audio_base64'])==b2)
        stage='old_deleted';mark(r['previous_deleted'] and meta(a1) is None and storage.missing(context,old.object_key))
        stage='delete';aid=up('barrier')['audio_id'];row=meta(aid);mark(delete(pool,dict(auth,field='barrier'),context) and storage.missing(context,row.object_key) and denied(lambda:rd('barrier'),404))
        response=up('response')['audio_id'];hidden=up('attention_help')['audio_id'];hiddenpath=meta(hidden).object_key
        data=p.fixture(auth);data['fields']['episode']['audio_id']=a2;data['fields']['response']={'audio_id':response};data['fields']['attention_help']['audio_id']=hidden
        stage='foreign_audio_blocked';mark(denied(lambda:save(pool,dict(data,fields=dict(data['fields'],episode={'audio_id':uuid.uuid4().hex})),context),409))
        stage='wrong_field_blocked';mark(denied(lambda:save(pool,dict(data,fields=dict(data['fields'],episode={'audio_id':response})),context),409))
        stage='unreferenced_blocked';mark(denied(lambda:save(pool,dict(data,fields=dict(data['fields'],episode={'text':'Тест'})),context),409))
        stage='no_partial_answers';mark(not p.read(pool,auth)[1])
        stage='mixed_and_audio_only_saved';saved=save(pool,data,context);order,rows=p.read(pool,auth);by={r['field']:r for r in rows};mark(saved['saved'] and by['v2_episode']['audio_id']==a2 and by['v2_episode']['text']=='Тестовый пример' and by['v2_episode']['kind']=='mixed' and by['v2_response']['audio_id']==response and by['v2_response']['kind']=='audio' and by['v2_response']['text']=='')
        stage='hidden_audio_deleted';mark(saved['hidden_audio_deleted'] and 'v2_attention_help' not in by and meta(hidden) is None and storage.missing(context,hiddenpath))
        stage='repeat_no_duplicates';mark(save(pool,data,context)['repeated'] and len(p.read(pool,auth)[1])==len(rows))
        stage='changed_replay_blocked';mark(denied(lambda:save(pool,dict(data,client_name='Другой тест'),context),409))
        stage='saved_immutable';mark(denied(lambda:up(),409) and denied(lambda:delete(pool,dict(auth,field='episode'),context),409))
        stage='expired_access';pool.execute_with_retries('DECLARE $id AS Utf8; UPDATE audio_files SET delete_after=CurrentUtcTimestamp()-Interval("PT1S") WHERE order_id=$id;',{'$id':oid});mark(denied(rd,404))
        stage='payment_disabled';mark(order.status=='draft' and order.submitted_at is None and not saved['payment_enabled'])
    except Exception as e:
        checks[stage]='FAIL';checks['error_type']=type(e).__name__
    finally:
        try:
            if not auth:raise RuntimeError('No test order')
            oid=auth['order_id']; rows=pool.execute_with_retries('DECLARE $id AS Utf8; SELECT object_key FROM audio_files WHERE order_id=$id;',{'$id':oid})[0].rows
            for r in rows:
                storage.storage(context,'DELETE',r.object_key)
                if not storage.missing(context,r.object_key):raise RuntimeError('Object remains')
            pool.execute_with_retries('DECLARE $id AS Utf8; DELETE FROM audio_files WHERE order_id=$id;',{'$id':oid});checks['test_cleanup']='OK' if c.cleanup_test(pool,oid) and not pool.execute_with_retries('DECLARE $id AS Utf8; SELECT audio_id FROM audio_files WHERE order_id=$id;',{'$id':oid})[0].rows else 'FAIL'
        except Exception:checks['test_cleanup']='FAIL'
    return checks
