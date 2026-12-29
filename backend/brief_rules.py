"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import json
from pathlib import Path

QUESTIONS = {int(k): v for k,v in json.loads(Path(__file__).with_name('questions.json').read_text(encoding='utf-8')).items()}
EXCLUSIVE = {'Нет','Ничего из перечисленного','Не замечаю выраженных ощущений','Предпочитаю обсудить это лично'}
NO_EXPERIENCE = 'Такого опыта пока нет'
NEW_SKILL = 'Хочу развить новый навык или качество'
PERSONAL = 'Предпочитаю обсудить это лично'
DETAIL_FIELDS = {2:'example',5:'detail',7:'detail',9:'detail',10:'detail',14:'detail',15:'detail',24:'detail'}


def review(snapshot):
    issues=[]
    rows={}
    def issue(q, field, code):
        issues.append({'question_id':q,'field_id':field,'code':code})
    for a in snapshot.get('answers', []):
        q=a.get('question_id'); f=a.get('field_id')
        if q not in QUESTIONS or (q,f) in rows:
            issue(q,f,'invalid_field'); continue
        rows[q,f]=a
    def choices(q):
        a=rows.get((q,'main'),{})
        v=a.get('options')
        return v if a.get('kind')=='choice' and isinstance(v,list) else []
    def text(q,f,required):
        a=rows.get((q,f))
        if a is None:
            if required: issue(q,f,'required')
            return
        if a.get('kind')=='text' and isinstance(a.get('text'),str) and not a.get('audio_id'):
            if required and not a['text'].strip(): issue(q,f,'required')
        elif a.get('kind')=='audio' and a.get('audio_id') and a.get('audio_ready') is True:
            if not snapshot.get('audio_consent'): issue(q,f,'audio_consent_required')
        else:
            issue(q,f,'invalid_kind')
    if not snapshot.get('client_name'): issue(0,'client_name','required')
    if not snapshot.get('phone'): issue(0,'phone','required')
    for q,rule in QUESTIONS.items():
        visible=set()
        if q==33 and NO_EXPERIENCE in choices(32):
            for n,f in rows:
                if n==q: issue(q,f,'hidden_field')
            continue
        visible.add('main')
        selected=choices(q)
        if rule['options']:
            a=rows.get((q,'main'))
            if a and (a.get('kind')!='choice' or not isinstance(a.get('options'),list) or a.get('audio_id')):
                issue(q,'main','invalid_kind')
            if rule['required'] and not selected: issue(q,'main','required')
            if any(not isinstance(x,str) or x not in rule['options'] for x in selected):
                issue(q,'main','invalid_option')
            elif len(set(selected))!=len(selected) or len(selected)>rule['max']:
                issue(q,'main','selection_limit')
            if len(selected)>1 and any(x in EXCLUSIVE for x in selected):
                issue(q,'main','exclusive_option')
            if 'Другое' in selected and q not in (33,35):
                visible.add('other'); text(q,'other',True)
        else:
            text(q,'main',rule['required'])
        if q in DETAIL_FIELDS:
            f=DETAIL_FIELDS[q]; visible.add(f); text(q,f,False)
        if q==3 and NEW_SKILL in selected:
            visible.add('skill'); text(q,'skill',True)
        if q==33 and selected and selected!=['Нет']:
            visible.add('detail'); text(q,'detail',False)
        if q==35 and selected and selected!=['Нет'] and PERSONAL not in selected:
            visible.add('detail'); text(q,'detail',False)
        for n,f in rows:
            if n==q and f not in visible: issue(q,f,'hidden_field')
    c33=[] if NO_EXPERIENCE in choices(32) else choices(33)
    c35=choices(35)
    manual=any(x!='Нет' for x in c33+c35)
    return {'ready':not issues,'issues':issues,'safety_review_required':manual,
            'personal_discussion':PERSONAL in c35,
            'memory_restrictions':{'q31':choices(31),'q34':choices(34),
                'default_no_personal_memories':not choices(31),
                'q34_has_priority':True}}


def fixture():
    def text(q,f='main'): return {'question_id':q,'field_id':f,'kind':'text','text':'Тестовый ответ'}
    def choice(q,*values): return {'question_id':q,'field_id':'main','kind':'choice','options':list(values)}
    a=[text(q) for q in (1,6,12,13)]
    a += [choice(q,QUESTIONS[q]['options'][0]) for q in (2,3,10,18,35)]
    return {'client_name':'Тест','phone':'+70000000000','answers':a}


def self_test():
    checks={}
    def run(name, change, predicate):
        s=fixture(); change(s); checks[name]='OK' if predicate(review(s)) else 'FAIL'
    def put(s,q,kind='choice',field='main',**kw):
        s['answers']=[a for a in s['answers'] if (a['question_id'],a['field_id'])!=(q,field)]
        s['answers'].append(dict(question_id=q,field_id=field,kind=kind,**kw))
    def has(r,q,code): return any(i['question_id']==q and i['code']==code for i in r['issues'])
    run('valid_brief',lambda s:None,lambda r:r['ready'] and not r['safety_review_required'])
    run('required_answer',lambda s:s['answers'].pop(0),lambda r:has(r,1,'required'))
    run('required_phone',lambda s:s.update(phone=None),lambda r:has(r,0,'required'))
    run('selection_limit',lambda s:put(s,18,options=QUESTIONS[18]['options'][:3]),lambda r:has(r,18,'selection_limit'))
    run('exclusive_option',lambda s:put(s,35,options=QUESTIONS[35]['options'][:2]),lambda r:has(r,35,'exclusive_option'))
    run('unknown_option',lambda s:put(s,2,options=['INVALID']),lambda r:has(r,2,'invalid_option'))
    run('other_required',lambda s:put(s,2,options=['Другое']),lambda r:has(r,2,'required'))
    def other_filled(s):
        put(s,2,options=['Другое']); put(s,2,'text','other',text='Тест')
    run('other_filled',other_filled,lambda r:r['ready'])
    run('skill_required',lambda s:put(s,3,options=[NEW_SKILL]),lambda r:has(r,3,'required'))
    def hidden(s):
        put(s,32,options=[NO_EXPERIENCE]); put(s,33,options=['Нет'])
    run('hidden_question',hidden,lambda r:has(r,33,'hidden_field'))
    run('safety_33',lambda s:put(s,33,options=[QUESTIONS[33]['options'][1]]),lambda r:r['ready'] and r['safety_review_required'])
    run('safety_35',lambda s:put(s,35,options=[PERSONAL]),lambda r:r['ready'] and r['safety_review_required'] and r['personal_discussion'])
    def no_details(s):
        put(s,35,options=[PERSONAL]); put(s,35,'text','detail',text='Тест')
    run('personal_details_hidden',no_details,lambda r:has(r,35,'hidden_field'))
    run('optional_33_skipped',lambda s:put(s,32,options=[QUESTIONS[32]['options'][1]]),lambda r:r['ready'] and not r['safety_review_required'])
    run('memory_default',lambda s:None,lambda r:r['memory_restrictions']['default_no_personal_memories'])
    return checks
