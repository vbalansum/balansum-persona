"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import json
import secrets
import uuid
import hashlib
import index as c
import rules_v2 as rules

VERSION = '2.0'
CONSENT = 'live-v2'
NEW = 'v2_live_new'
SAVED = 'v2_live_saved'
QIDS = dict(route=1,route_other=1,skill=2,episode=2,episode_add=2,response=3,response_add=3,barrier=4,
            concerns=5,concerns_other=5,preserve=5,experience=6,support=7,recall=8,recall_other=8,recall_help=8,
            attention=9,attention_other=9,attention_help=9,guidance=10,guidance_other=10,practice=11,practice_other=11,
            adverse=11,adverse_detail=11,exclude=12,exclude_other=12,permission=13,comfort=14,comfort_detail=14,extra=15)
LABELS = dict(skill='Какой именно навык или качество вы хотите развить?',
    episode_add='Какой один момент лучше всего показывает, что тогда происходило?',
    response_add='Что вы сделаете первым делом, если это получится?',
    preserve='Что вам особенно важно сохранить в себе или в своей жизни?',
    recall_help='Что помогает вам представить происходящее без картинки?',
    attention_help='Что в такие моменты помогает вам переключиться?',
    adverse='Были ли во время или после практики неприятные ощущения, о которых нам важно знать?',
    adverse_detail='Что стоит учесть или исключить? Подробности не обязательны',
    comfort_detail='Можете добавить то, чем вам комфортно поделиться')


def title(key, branch):
    if key in ('episode','response','barrier'):
        return rules.DATA['branches'][branch][('episode','response','barrier').index(key)]
    if key.endswith('_other'):
        return rules.DATA['q'][key[:-6]]['title']+' — Ваш вариант'
    if key in LABELS:return LABELS[key]
    return rules.DATA['q'][key]['title']


def prepare(data, *, audio_consent=False, ready_audio=None):
    """Pure server-side validation. No data from unknown/hidden fields is persisted."""
    if data.get('confirm') is not True or data.get('personal_data') is not True or data.get('consent_version') != CONSENT:
        raise c.ApiError(403,'Diagnostic consent and confirmation required')
    name=data.get('client_name')
    if not isinstance(name,str) or not 1<=len(name.strip())<=100:
        raise c.ApiError(400,'Invalid name')
    try:
        phone=rules.phone(data.get('phone'))
        method=data.get('contact_method','')
        if method not in ('','telegram','vk','max','whatsapp'):raise ValueError('method')
        details=rules.contact(method,data.get('contact_details',''),phone) if method else ''
    except (ValueError,TypeError):raise c.ApiError(400,'Invalid contact') from None
    choices=data.get('choices'); fields=data.get('fields')
    if not isinstance(choices,dict) or not isinstance(fields,dict) or set(choices)-set(rules.CHOICES) or set(fields)- (set(QIDS)-set(rules.CHOICES)):
        raise c.ApiError(400,'Invalid v2 fields')
    # No audio persistence at this stage. Fail closed rather than discard an uploaded recording.
    if any(not isinstance(v,dict) or (not audio_consent and v.get('audio_id') is not None) or set(v)-{'text','audio_id'} for v in fields.values()):
        raise c.ApiError(400,'Text-only diagnostic')
    result=rules.review(choices,fields,audio_consent=audio_consent,ready_audio=ready_audio)
    if not result['ready']:raise c.ApiError(409,'Brief incomplete or invalid')
    rows=[]
    for key,indices in result['choices'].items():
        if indices:
            rows.append(dict(qid=QIDS[key],field='v2_'+key,kind='choice',text='',meta=dict(version=VERSION,title=title(key,result['branch']),indices=indices,options=[rules.CHOICES[key][i] for i in indices])))
    for key,answer in result['fields'].items():
        rows.append(dict(qid=QIDS[key],field='v2_'+key,kind=('mixed' if answer['text'].strip() else 'audio') if answer['audio_id'] else 'text',text=answer['text'],meta=dict(version=VERSION,title=title(key,result['branch'])),**({'audio_id':answer['audio_id']} if answer['audio_id'] else {})))
    rows.sort(key=lambda r:(r['qid'],r['field']))
    body=dict(version=VERSION,name=name.strip(),phone=phone,method=method,details=details,branch=result['branch'],manual=result['safety_review_required'],memory_permission=result['memory_permission'],rows=rows)
    checksum=hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    rows.append(dict(qid=0,field='v2_meta',kind='meta',text='',meta=dict(version=VERSION,branch=result['branch'],memory_permission=result['memory_permission'],checksum=checksum)))
    return body,checksum


def start(pool,slot=None):
    oid=c.PREFIX+uuid.uuid4().hex if slot is None else c.PILOTS[slot-1]
    if slot is not None:
        if not c.enabled(oid):raise c.ApiError(403,'Pilot disabled')
        if pool.execute_with_retries('DECLARE $id AS Utf8; SELECT order_id FROM orders WHERE order_id=$id;',{'$id':oid})[0].rows:
            raise c.ApiError(409,'Invitation already issued')
    token=secrets.token_urlsafe(32)
    pool.execute_with_retries('''DECLARE $id AS Utf8; DECLARE $hash AS Utf8; DECLARE $brief AS Utf8; DECLARE $price AS Uint64;
        $now=CurrentUtcTimestamp();
        INSERT INTO orders (order_id,resume_token_hash,tariff,amount_kopecks,status,brief_status,safety_review_required,current_question,created_at,updated_at,expires_at)
        VALUES ($id,$hash,1u,$price,Utf8("draft"),$brief,false,1u,$now,$now,$now+Interval("P1D"));''',
        {'$id':oid,'$hash':c.digest(token),'$brief':NEW,'$price':c.ydb.TypedValue(c.price(oid),c.ydb.PrimitiveType.Uint64)})
    return {'order_id':oid,'access_token':token}


def get(tx,auth):
    rows=c.run(tx,'''DECLARE $id AS Utf8; DECLARE $hash AS Utf8;
        SELECT order_id,client_name,phone,contact_method,contact_details,status,brief_status,safety_review_required,consent_version,consent_at,audio_consent_at,submitted_at,tariff,amount_kopecks
        FROM orders WHERE order_id=$id AND resume_token_hash=$hash AND status=Utf8("draft") AND expires_at>CurrentUtcTimestamp();''',auth)[0]
    if not rows or rows[0].brief_status not in (NEW,SAVED):raise c.ApiError(403,'Access denied or order expired')
    return rows[0]


def decode(v):
    return json.loads(v) if isinstance(v,(str,bytes)) else v


def read_rows(tx,oid):
    rows=c.run(tx,'''DECLARE $id AS Utf8;
        SELECT question_id,field_id,answer_type,text_answer,selected_options,audio_id
        FROM answers WHERE order_id=$id ORDER BY question_id,field_id;''',{'$id':oid})[0]
    return [dict(qid=r.question_id,field=r.field_id,kind=r.answer_type,text=r.text_answer,meta=decode(r.selected_options),audio_id=r.audio_id) for r in rows]


def save(pool,data):
    auth=c.auth_args(data)
    body,checksum=prepare(data)
    def op(tx):
        order=get(tx,auth)
        if order.tariff!=1 or order.amount_kopecks!=c.price(auth['$id']) or order.submitted_at is not None:raise c.ApiError(409,'Invalid diagnostic order')
        if order.brief_status==SAVED:
            prior=read_rows(tx,auth['$id'])
            if not any(r['field']=='v2_meta' and r['meta'].get('checksum')==checksum for r in prior):raise c.ApiError(409,'Already saved with different content')
            return {'saved':True,'repeated':True,'rows':len(prior),'payment_enabled':False}
        if read_rows(tx,auth['$id']):raise c.ApiError(409,'Unexpected existing answers')
        return write_rows(tx,auth,body)
    return c.atomic(pool,op)



def write_rows(tx,auth,body):
    for row in body['rows']:
        aid=row.get('audio_id')
        audio_decl='DECLARE $aid AS Utf8; ' if aid else ''
        audio_value='$aid' if aid else 'NULL'
        c.run(tx,audio_decl+'''DECLARE $id AS Utf8; DECLARE $qid AS Uint32; DECLARE $field AS Utf8;
            DECLARE $kind AS Utf8; DECLARE $text AS Utf8; DECLARE $meta AS JsonDocument;
            INSERT INTO answers (order_id,question_id,field_id,answer_type,text_answer,selected_options,audio_id,created_at,updated_at)
            VALUES ($id,$qid,$field,$kind,$text,$meta,'''+audio_value+''',CurrentUtcTimestamp(),CurrentUtcTimestamp());''',
            {'$id':auth['$id'],'$qid':c.uint32(row['qid']),'$field':row['field'],'$kind':row['kind'],'$text':row['text'],'$meta':c.document(row['meta']),**({'$aid':aid} if aid else {})})
    c.run(tx,'''DECLARE $id AS Utf8; DECLARE $name AS Utf8; DECLARE $phone AS Utf8; DECLARE $method AS Utf8; DECLARE $details AS Utf8;
        DECLARE $brief AS Utf8; DECLARE $manual AS Bool; DECLARE $consent AS Utf8;
        UPDATE orders SET client_name=$name,phone=$phone,contact_method=$method,contact_details=$details,
        brief_status=$brief,safety_review_required=$manual,consent_version=$consent,consent_at=CurrentUtcTimestamp(),updated_at=CurrentUtcTimestamp()
        WHERE order_id=$id;''',{'$id':auth['$id'],'$name':body['name'],'$phone':body['phone'],'$method':body['method'],'$details':body['details'],'$brief':SAVED,'$manual':body['manual'],'$consent':CONSENT})
    # Extend only successfully submitted, referenced recordings. The deadline is
    # calculated from the original upload, not from submission or download.
    for row in body['rows']:
        if row.get('audio_id'):
            c.run(tx,'''DECLARE $id AS Utf8; DECLARE $aid AS Utf8;
                UPDATE audio_files SET delete_after=created_at+Interval("P30D")
                WHERE order_id=$id AND audio_id=$aid AND status=Utf8("ready")
                AND delete_after>CurrentUtcTimestamp();''',{'$id':auth['$id'],'$aid':row['audio_id']})
    return {'saved':True,'repeated':False,'rows':len(body['rows']),'payment_enabled':False}

def read(pool,data):
    auth=c.auth_args(data)
    return c.atomic(pool,lambda tx:(get(tx,auth),read_rows(tx,auth['$id'])))


def fixture(auth=None):
    return dict(auth or {},confirm=True,personal_data=True,consent_version=CONSENT,client_name='Тестовый клиент',phone='89990000000',contact_method='telegram',contact_details='test_persona',choices={'route':[2],'comfort':[4],'practice':[0],'permission':[0]},fields={'skill':{'text':'Тестовый навык'},'episode':{'text':'Тестовый пример'},'response':{'text':'Тестовая реакция'},'episode_add':{'text':'Тестовое дополнение'},'attention_help':{'text':'Скрытое поле'}})


def self_test(pool):
    checks={}; auth=None; stage='order_created'
    def mark(ok):checks[stage]='OK' if ok else 'FAIL'
    def denied(fn,code):
        try:fn()
        except c.ApiError as exc:return exc.code==code
        return False
    try:
        auth=start(pool); data=fixture(auth); order,rows=read(pool,auth);mark(order.brief_status==NEW and not rows)
        stage='foreign_token_blocked';mark(denied(lambda:save(pool,dict(data,access_token=secrets.token_urlsafe(32))),403))
        stage='consent_required';mark(denied(lambda:save(pool,dict(data,personal_data=False)),403))
        stage='incomplete_blocked';mark(denied(lambda:save(pool,dict(data,fields={})),409))
        stage='audio_not_silently_dropped';mark(denied(lambda:save(pool,dict(data,fields=dict(data['fields'],episode={'audio_id':'fake'}))),400))
        stage='no_partial_rows';mark(not read(pool,auth)[1])
        stage='save_transaction';saved=save(pool,data);mark(saved['saved'] and not saved['repeated'])
        order,rows=read(pool,auth); by={r['field']:r for r in rows}
        stage='identity_and_contact';mark(order.client_name=='Тестовый клиент' and order.phone=='+79990000000' and order.contact_method=='telegram' and order.contact_details=='@test_persona')
        stage='question_and_choice_labels';mark(by['v2_episode']['meta']['title']==rules.DATA['branches']['C'][0] and by['v2_route']['meta']['options']==[rules.CHOICES['route'][2]])
        stage='text_and_supplement';mark(by['v2_episode']['text']=='Тестовый пример' and by['v2_episode_add']['text']=='Тестовое дополнение')
        stage='hidden_excluded';mark('v2_attention_help' not in by and 'v2_permission' not in by)
        stage='manual_review_saved';mark(order.safety_review_required is True and by['v2_meta']['meta']['memory_permission']==3)
        stage='payment_disabled';mark(order.status=='draft' and order.submitted_at is None and order.consent_version==CONSENT and not saved['payment_enabled'])
        stage='repeat_no_duplicates';again=save(pool,data);mark(again['repeated'] and len(read(pool,auth)[1])==len(rows))
        stage='changed_replay_blocked';mark(denied(lambda:save(pool,dict(data,client_name='Другой тест')),409))
        stage='read_access_protected';mark(denied(lambda:read(pool,dict(auth,access_token=secrets.token_urlsafe(32))),403))
    except Exception:
        checks[stage]='FAIL'
    finally:
        try:checks['test_cleanup']='OK' if auth and c.cleanup_test(pool,auth['order_id']) else 'FAIL'
        except Exception:checks['test_cleanup']='FAIL'
    return checks
