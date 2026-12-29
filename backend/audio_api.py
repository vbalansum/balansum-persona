"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import io
import os
import re
import secrets
import uuid
import wave
import urllib.request
import urllib.error
import brief_rules as rules

MAX_BYTES = 1500000
CONSENT_VERSION = 'diagnostic-v1'
MIMES = {'audio/wav': 'wav', 'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/mp4': 'm4a'}


def core():
    import index
    return index


def storage(context, method, key, data=None, mime=None):
    if not re.fullmatch(r'production/brief-audio/live-brief-[0-9a-f]{32}/[0-9a-f]{32}\.(wav|webm|ogg|m4a)', key):
        raise ValueError('Invalid diagnostic key')
    url = 'https://storage.yandexcloud.net/' + os.environ['BUCKET_NAME'] + '/' + key
    headers = {'Authorization': 'Bearer ' + context.token['access_token']}
    if mime: headers['Content-Type'] = mime
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read(MAX_BYTES + 1)


def missing(context, key):
    try:
        storage(context, 'GET', key)
        return False
    except urllib.error.HTTPError as e:
        if e.code == 404: return True
        raise


def save_consent(pool, data):
    c = core(); auth = c.auth_args(data)
    if data.get('version') != CONSENT_VERSION or data.get('personal_data') is not True or type(data.get('audio')) is not bool:
        raise c.ApiError(400, 'Invalid diagnostic consent')
    def op(tx):
        order = c.authorized(tx, auth)
        # No withdrawal in this diagnostic build; explicit delete before changing mode.
        if order.audio_consent_at is not None and not data['audio']:
            raise c.ApiError(409, 'Audio consent withdrawal not enabled in diagnostic build')
        sql = '''DECLARE $id AS Utf8; DECLARE $v AS Utf8;
            UPDATE orders SET consent_version = $v,
                consent_at = CurrentUtcTimestamp(),
                audio_consent_at = ''' + ('CurrentUtcTimestamp()' if data['audio'] else 'NULL') + ''',
                updated_at = CurrentUtcTimestamp() WHERE order_id = $id;'''
        c.run(tx, sql, {'$id':auth['$id'], '$v':CONSENT_VERSION})
        return {'saved':True, 'audio_consent':data['audio']}
    return c.atomic(pool, op)


def field_args(data):
    c=core(); auth=c.auth_args(data); q=c.question(data.get('question_id')); f=data.get('field_id','main')
    if not isinstance(f,str) or f not in c.FIELDS: raise c.ApiError(400,'Invalid field')
    return auth,q,f,{'$id':auth['$id'],'$qid':c.uint32(q),'$field':f}


DECL = 'DECLARE $id AS Utf8; DECLARE $qid AS Uint32; DECLARE $field AS Utf8; '


def current(tx,key):
    c=core()
    rows=c.run(tx,DECL+'''SELECT audio_id FROM answers WHERE order_id=$id AND question_id=$qid AND field_id=$field;''',key)[0]
    return rows[0].audio_id if rows else None


def options(tx, oid, q):
    c=core(); import json
    rows=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $qid AS Uint32;
        SELECT selected_options FROM answers WHERE order_id=$id AND question_id=$qid AND field_id=Utf8("main");''',{'$id':oid,'$qid':c.uint32(q)})[0]
    if not rows: return []
    v=rows[0].selected_options
    if isinstance(v,(str,bytes)): v=json.loads(v)
    return v if isinstance(v,list) else []


def allowed(tx, oid, q, f):
    if f=='main': return not rules.QUESTIONS[q]['options']
    selected=options(tx,oid,q)
    if f=='other': return q not in (33,35) and 'Другое' in selected
    if f=='skill': return q==3 and rules.NEW_SKILL in selected
    if rules.DETAIL_FIELDS.get(q)==f: return True
    if f=='detail' and q==33:
        return rules.NO_EXPERIENCE not in options(tx,oid,32) and bool(selected) and selected!=['Нет']
    if f=='detail' and q==35: return bool(selected) and selected!=['Нет'] and rules.PERSONAL not in selected
    return False


def audio_row(tx, oid, aid):
    c=core(); rows=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
        SELECT audio_id, object_key, mime_type, status, file_size,
            delete_after > CurrentUtcTimestamp() AS fresh
        FROM audio_files WHERE audio_id=$aid AND order_id=$id;''',{'$id':oid,'$aid':aid})[0]
    return rows[0] if rows else None


def retire(tx,oid,aid):
    if not aid: return None
    c=core(); row=audio_row(tx,oid,aid)
    if not row: raise RuntimeError('Audio metadata missing')
    c.run(tx,'''DECLARE $aid AS Utf8; DECLARE $id AS Utf8;
        UPDATE audio_files SET status=Utf8("retired") WHERE audio_id=$aid AND order_id=$id;''',{'$aid':aid,'$id':oid})
    return row.object_key


def purge_retired(pool,context,oid,aid,path):
    c=core()
    if not aid: return True
    try:
        storage(context,'DELETE',path)
        if not missing(context,path): return False
        def forget(tx):
            row=audio_row(tx,oid,aid)
            if row is None:return True
            if row.status!='retired' or row.object_key!=path:return False
            c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
              UPSERT INTO deletion_audit_r7 (order_id,record_id,kind,deleted_at)
                VALUES ($id,$aid,Utf8("audio"),CurrentUtcTimestamp());
              DELETE FROM audio_files WHERE audio_id=$aid AND order_id=$id AND status=Utf8("retired");''',{'$id':oid,'$aid':aid})
            return True
        return c.atomic(pool,forget)
    except Exception:
        # Retain metadata for cleanup; never roll back a successfully linked new recording.
        return False


def save_audio(pool,data,context):
    c=core(); auth,q,f,key=field_args(data); oid=auth['$id']
    mime=data.get('mime_type'); duration=data.get('duration_seconds'); encoded=data.get('audio_base64')
    if not isinstance(mime,str) or mime not in MIMES or type(duration) is not int or not 1<=duration<=180 or not isinstance(encoded,str) or len(encoded)>MAX_BYTES*4//3+4:
        raise c.ApiError(400,'Invalid audio parameters')
    try: payload=base64.b64decode(encoded,validate=True)
    except ValueError: raise c.ApiError(400,'Invalid audio encoding')
    if not 0<len(payload)<=MAX_BYTES: raise c.ApiError(400,'Invalid audio size')
    valid = {'audio/wav':payload[:4]==b'RIFF' and payload[8:12]==b'WAVE', 'audio/webm':payload[:4]==b'\x1a\x45\xdf\xa3', 'audio/ogg':payload[:4]==b'OggS', 'audio/mp4':payload[4:8]==b'ftyp'}
    if not valid[mime]: raise c.ApiError(400,'Invalid audio format')
    aid=uuid.uuid4().hex; path=f'production/brief-audio/{oid}/{aid}.{MIMES[mime]}'
    def reserve(tx):
        order=c.authorized(tx,auth)
        if order.audio_consent_at is None or order.consent_version!=CONSENT_VERSION:
            raise c.ApiError(403,'Audio consent required')
        if not allowed(tx,oid,q,f): raise c.ApiError(400,'Audio not allowed for field')
        old=current(tx,key)
        c.run(tx,DECL+'''DECLARE $aid AS Utf8; DECLARE $path AS Utf8; DECLARE $mime AS Utf8;
            DECLARE $size AS Uint64; DECLARE $duration AS Uint32;
            $now=CurrentUtcTimestamp();
            INSERT INTO audio_files (audio_id,order_id,question_id,field_id,object_key,mime_type,file_size,duration_seconds,status,created_at,delete_after)
            VALUES ($aid,$id,$qid,$field,$path,$mime,$size,$duration,Utf8("uploading"),$now,$now+Interval("P30D"));''',dict(key,**{'$aid':aid,'$path':path,'$mime':mime,'$size':c.ydb.TypedValue(len(payload),c.ydb.PrimitiveType.Uint64),'$duration':c.uint32(duration)}))
        return old
    old=c.atomic(pool,reserve)
    # An interrupted upload retains metadata for the future cleanup worker.
    storage(context,'PUT',path,payload,mime)
    if storage(context,'GET',path)!=payload: raise RuntimeError('Audio verification failed')
    def finalize(tx):
        order=c.authorized(tx,auth)
        if order.audio_consent_at is None or not allowed(tx,oid,q,f): raise c.ApiError(403,'Audio no longer allowed')
        if current(tx,key)!=old: raise c.ApiError(409,'Answer changed during upload')
        row=audio_row(tx,oid,aid)
        if not row or row.status!='uploading': raise c.ApiError(409,'Audio upload state changed')
        old_path=retire(tx,oid,old)
        c.run(tx,DECL+'''DECLARE $aid AS Utf8;
          UPDATE audio_files SET status=Utf8("ready") WHERE audio_id=$aid AND order_id=$id;
          UPSERT INTO answers (order_id,question_id,field_id,answer_type,audio_id,text_answer,selected_options,created_at,updated_at)
          VALUES ($id,$qid,$field,Utf8("audio"),$aid,NULL,NULL,CurrentUtcTimestamp(),CurrentUtcTimestamp());
          UPDATE orders SET updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',dict(key,**{'$aid':aid}))
        return old_path
    old_path=c.atomic(pool,finalize)
    return {'saved':True,'audio_id':aid,'previous_deleted':purge_retired(pool,context,oid,old,old_path)}


def read_audio(pool,data,context):
    c=core(); auth,q,f,key=field_args(data); oid=auth['$id']
    def op(tx):
        order=c.authorized(tx,auth)
        if order.audio_consent_at is None or not allowed(tx,oid,q,f): raise c.ApiError(403,'Audio access denied')
        aid=current(tx,key)
        row=audio_row(tx,oid,aid) if aid else None
        if not row or row.status!='ready' or row.fresh is not True: raise c.ApiError(404,'Audio unavailable')
        return row
    row=c.atomic(pool,op); payload=storage(context,'GET',row.object_key)
    if len(payload)!=row.file_size or len(payload)>MAX_BYTES: raise RuntimeError('Audio size mismatch')
    return {'audio_id':row.audio_id,'mime_type':row.mime_type,'audio_base64':base64.b64encode(payload).decode('ascii')}


def delete_audio(pool,data,context):
    c=core(); auth,q,f,key=field_args(data); oid=auth['$id']
    def op(tx):
        c.authorized(tx,auth); aid=current(tx,key)
        if not aid: return None,None
        path=retire(tx,oid,aid)
        c.run(tx,DECL+'''DELETE FROM answers WHERE order_id=$id AND question_id=$qid AND field_id=$field;''',key)
        return aid,path
    aid,path=c.atomic(pool,op)
    return {'deleted':True,'object_deleted':purge_retired(pool,context,oid,aid,path)}


def dispatch(pool,data,context):
    action=data['action']
    if action=='save_consent': return save_consent(pool,data)
    return {'save_audio':save_audio,'read_audio':read_audio,'delete_audio':delete_audio}[action](pool,data,context)


def make_audio(sample):
    b=io.BytesIO()
    with wave.open(b,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
        w.writeframes(sample.to_bytes(2,'little',signed=True)*16000)
    return b.getvalue()


def self_test(pool,context):
    c=core(); oid=c.PREFIX+uuid.uuid4().hex; token=secrets.token_urlsafe(32); auth={'order_id':oid,'access_token':token}
    wrong=dict(auth,access_token=secrets.token_urlsafe(32)); field=dict(auth,question_id=1,field_id='main')
    data1=make_audio(0); data2=make_audio(100)
    def upload(payload,where=field):
        return save_audio(pool,dict(where,mime_type='audio/wav',duration_seconds=1,audio_base64=base64.b64encode(payload).decode()),context)
    def denied(fn,code):
        try: fn()
        except c.ApiError as e: return e.code==code
        return False
    names=('consent_required','consent_saved','audio_upload','audio_read','audio_review','unauthorized_read','unauthorized_write','invalid_field','audio_replace','old_audio_deleted','audio_delete','text_after_audio','expired_audio_access','test_cleanup')
    checks=dict.fromkeys(names,'NOT_TESTED'); stage=names[0]
    def mark(ok): checks[stage]='OK' if ok else 'FAIL'
    def audio_meta(aid):
        return c.atomic(pool,lambda tx:audio_row(tx,oid,aid))
    try:
        c.start(pool,oid,token)
        mark(denied(lambda:upload(data1),403))
        stage='consent_saved'; save_consent(pool,dict(auth,version=CONSENT_VERSION,personal_data=True,audio=True)); mark(c.resume(pool,auth)['audio_consent'])
        stage='audio_upload'; first=upload(data1); a1=first['audio_id']; old=audio_meta(a1); mark(first['saved'] and old.status=='ready')
        stage='audio_read'; mark(base64.b64decode(read_audio(pool,field,context)['audio_base64'])==data1)
        stage='audio_review'; snap=rules.fixture(); snap['audio_consent']=True; snap['answers']=[a for a in snap['answers'] if a['question_id']!=1]+c.resume(pool,auth)['answers']; mark(rules.review(snap)['ready'])
        stage='unauthorized_read'; mark(denied(lambda:read_audio(pool,dict(wrong,question_id=1),context),403))
        stage='unauthorized_write'; mark(denied(lambda:upload(data1,dict(wrong,question_id=1)),403))
        stage='invalid_field'; mark(denied(lambda:upload(data1,dict(auth,question_id=2)),400))
        stage='audio_replace'; second=upload(data2); mark(second['audio_id']!=a1 and base64.b64decode(read_audio(pool,field,context)['audio_base64'])==data2)
        stage='old_audio_deleted'; mark(second['previous_deleted'] and missing(context,old.object_key) and audio_meta(a1) is None)
        stage='audio_delete'; new=audio_meta(second['audio_id']); deleted=delete_audio(pool,field,context); mark(deleted['object_deleted'] and missing(context,new.object_key) and denied(lambda:read_audio(pool,field,context),404))
        stage='text_after_audio'; c.save_answer(pool,dict(field,kind='text',text='Тест')); mark(c.resume(pool,auth)['answers'][0]['text']=='Тест')
        stage='expired_audio_access'; upload(data1); pool.execute_with_retries('DECLARE $id AS Utf8; UPDATE orders SET expires_at=CurrentUtcTimestamp()-Interval("PT1S") WHERE order_id=$id;',{'$id':oid}); mark(denied(lambda:read_audio(pool,field,context),403) and denied(lambda:upload(data2),403))
    except Exception as e:
        checks[stage]=type(e).__name__;checks['error_detail']=str(e)
    finally:
        try:
            rows=pool.execute_with_retries('DECLARE $id AS Utf8; SELECT object_key FROM audio_files WHERE order_id=$id;',{'$id':oid})[0].rows
            for row in rows:
                storage(context,'DELETE',row.object_key)
                if not missing(context,row.object_key): raise RuntimeError('Test object remains')
            pool.execute_with_retries('DECLARE $id AS Utf8; DELETE FROM audio_files WHERE order_id=$id;',{'$id':oid})
            checks['test_cleanup']='OK' if c.cleanup_test(pool,oid) and not pool.execute_with_retries('DECLARE $id AS Utf8; SELECT audio_id FROM audio_files WHERE order_id=$id;',{'$id':oid})[0].rows else 'FAIL'
        except Exception as e: checks['test_cleanup']=type(e).__name__;checks['cleanup_error']=str(e)
    return c.response(200 if all(v=='OK' for v in checks.values()) else 500,checks)
