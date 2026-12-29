"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import secrets
import uuid
import brief_rules
import audio_api


def core():
    import index
    return index


def get_order(tx, auth):
    c = core()
    rows = c.run(tx, '''
        DECLARE $id AS Utf8;
        DECLARE $hash AS Utf8;
        SELECT order_id, client_name, phone, tariff, amount_kopecks,
            status, brief_status, safety_review_required, current_question,
            consent_version, consent_at, audio_consent_at, submitted_at
        FROM orders WHERE order_id = $id AND resume_token_hash = $hash
            AND expires_at > CurrentUtcTimestamp()
            AND status IN (Utf8("draft"), Utf8("awaiting_payment"));
    ''', auth)[0]
    if not rows:
        raise c.ApiError(403, 'Access denied or order expired')
    return rows[0]


def summary(order, repeated=False):
    return {'order_id': order.order_id, 'status': order.status,
            'brief_status': order.brief_status,
            'safety_review_required': order.safety_review_required is True,
            'amount_kopecks': order.amount_kopecks, 'currency': 'RUB',
            'submitted': order.submitted_at is not None,
            'already_submitted': repeated, 'payment_enabled': False}


def submit(pool, data):
    c = core(); auth = c.auth_args(data)
    if data.get('confirm') is not True:
        raise c.ApiError(400, 'Explicit confirmation required')
    def op(tx):
        order = get_order(tx, auth)
        if order.status == 'awaiting_payment' and order.submitted_at is not None:
            return summary(order, True)
        if order.status != 'draft':
            raise c.ApiError(409, 'Order cannot be submitted')
        if order.consent_at is None or order.consent_version != audio_api.CONSENT_VERSION:
            raise c.ApiError(403, 'Diagnostic consent required')
        if order.tariff != 1 or order.amount_kopecks != c.AMOUNT:
            raise c.ApiError(409, 'Order amount mismatch')
        pending = c.run(tx, '''DECLARE $id AS Utf8;
            SELECT audio_id FROM audio_files WHERE order_id=$id AND status=Utf8("uploading");
        ''', {'$id':auth['$id']})[0]
        if pending:
            raise c.ApiError(409, 'Audio upload not completed')
        review = brief_rules.review(c.snapshot(tx, auth, order))
        if not review['ready']:
            raise c.ApiError(409, 'Brief incomplete or invalid')
        manual = review['safety_review_required']
        brief_status = 'needs_review' if manual else 'submitted'
        c.run(tx, '''DECLARE $id AS Utf8; DECLARE $brief AS Utf8; DECLARE $manual AS Bool;
            $now=CurrentUtcTimestamp();
            UPDATE orders SET status=Utf8("awaiting_payment"), brief_status=$brief,
                safety_review_required=$manual, submitted_at=$now, updated_at=$now
            WHERE order_id=$id;
        ''', {'$id':auth['$id'], '$brief':brief_status, '$manual':manual})
        return summary(get_order(tx, auth))
    return c.atomic(pool, op)


def submission_status(pool, data):
    c=core(); auth=c.auth_args(data)
    return c.atomic(pool, lambda tx: summary(get_order(tx, auth)))


def clear_answer(pool, data, context):
    c=core(); auth,q,f,key=audio_api.field_args(data); oid=auth['$id']
    def op(tx):
        c.authorized(tx, auth)
        aid=audio_api.current(tx,key)
        path=audio_api.retire(tx,oid,aid) if aid else None
        c.run(tx,audio_api.DECL+'''DELETE FROM answers WHERE order_id=$id AND question_id=$qid AND field_id=$field;''',key)
        c.run(tx,'''DECLARE $id AS Utf8; UPDATE orders SET updated_at=CurrentUtcTimestamp() WHERE order_id=$id;''',{'$id':oid})
        return aid,path
    aid,path=c.atomic(pool,op)
    return {'cleared':True,'object_deleted':audio_api.purge_retired(pool,context,oid,aid,path)}


def dispatch(pool,data,context):
    return {'submit':lambda:submit(pool,data), 'submission_status':lambda:submission_status(pool,data),
            'clear_answer':lambda:clear_answer(pool,data,context)}[data['action']]()


def self_test(pool, context):
    c=core(); oid=c.PREFIX+uuid.uuid4().hex; token=secrets.token_urlsafe(32)
    auth={'order_id':oid,'access_token':token}; wrong=dict(auth,access_token=secrets.token_urlsafe(32))
    confirm=dict(auth,confirm=True)
    names=('confirmation_required','unauthorized_submit','consent_required','incomplete_blocked','hidden_answer_cleared','valid_review','submission_saved','safety_flag_saved','duplicate_submission','submitted_write_blocked','status_access_protected','expired_status_blocked','test_cleanup')
    checks=dict.fromkeys(names,'NOT_TESTED'); stage=names[0]
    def mark(ok): checks[stage]='OK' if ok else 'FAIL'
    def denied(fn, code):
        try: fn()
        except c.ApiError as e: return e.code==code
        return False
    def read():
        return pool.execute_with_retries('''DECLARE $id AS Utf8;
            SELECT status, brief_status, safety_review_required, submitted_at, expires_at, amount_kopecks
            FROM orders WHERE order_id=$id;''',{'$id':oid})[0].rows[0]
    try:
        c.start(pool,oid,token)
        mark(denied(lambda:submit(pool,auth),400))
        stage='unauthorized_submit'; mark(denied(lambda:submit(pool,dict(wrong,confirm=True)),403))
        stage='consent_required'; mark(denied(lambda:submit(pool,confirm),403))
        audio_api.save_consent(pool,dict(auth,version=audio_api.CONSENT_VERSION,personal_data=True,audio=False))
        stage='incomplete_blocked'; mark(denied(lambda:submit(pool,confirm),409) and read().status=='draft')
        f=brief_rules.fixture()
        c.save_identity(pool,dict(auth,client_name=f['client_name'],phone=f['phone']))
        for answer in f['answers']: c.save_answer(pool,dict(auth,**answer))
        stage='hidden_answer_cleared'
        c.save_answer(pool,dict(auth,question_id=2,field_id='other',kind='text',text='Тестовое скрытое поле'))
        blocked=denied(lambda:submit(pool,confirm),409)
        cleared=clear_answer(pool,dict(auth,question_id=2,field_id='other'),context)
        mark(blocked and cleared['cleared'] and brief_rules.review(c.resume(pool,auth))['ready'])
        stage='valid_review'
        c.save_answer(pool,dict(auth,question_id=35,kind='choice',options=[brief_rules.PERSONAL]))
        result=brief_rules.review(c.resume(pool,auth)); mark(result['ready'] and result['safety_review_required'])
        before=read()
        stage='submission_saved'; result=submit(pool,confirm); after=read()
        mark(result['submitted'] and result['payment_enabled'] is False and after.status=='awaiting_payment' and after.submitted_at is not None and after.amount_kopecks==890000 and before.expires_at==after.expires_at)
        stage='safety_flag_saved'; mark(after.brief_status=='needs_review' and after.safety_review_required is True)
        stage='duplicate_submission'; repeated=submit(pool,confirm); mark(repeated['already_submitted'] and read().submitted_at==after.submitted_at)
        stage='submitted_write_blocked'; mark(denied(lambda:c.save_answer(pool,dict(auth,question_id=1,kind='text',text='Тест изменения')),403) and denied(lambda:c.save_identity(pool,dict(auth,client_name='Тест изменения',phone='+70000000000')),403) and denied(lambda:clear_answer(pool,dict(auth,question_id=1),context),403))
        stage='status_access_protected'; mark(submission_status(pool,auth)['submitted'] and denied(lambda:submission_status(pool,wrong),403))
        stage='expired_status_blocked'; pool.execute_with_retries('DECLARE $id AS Utf8; UPDATE orders SET expires_at=CurrentUtcTimestamp()-Interval("PT1S") WHERE order_id=$id;',{'$id':oid}); mark(denied(lambda:submission_status(pool,auth),403) and denied(lambda:submit(pool,confirm),403))
    except Exception as e:
        checks[stage]=type(e).__name__; checks['error_detail']=str(e)
    finally:
        try: checks['test_cleanup']='OK' if c.cleanup_test(pool,oid) else 'FAIL'
        except Exception as e: checks['test_cleanup']=type(e).__name__; checks['cleanup_error']=str(e)
    return c.response(200 if all(v=='OK' for v in checks.values()) else 500,checks)
