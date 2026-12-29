"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import json
import re
from pathlib import Path
DATA=json.loads(Path(__file__).with_name('questions_v2.json').read_text(encoding='utf8'))
CHOICES={k:v['options'] for k,v in DATA['q'].items() if v.get('options')}
CHOICES['adverse']=['Нет','Да','Предпочитаю обсудить лично']

def phone(v):
    if not isinstance(v,str): raise ValueError('phone')
    v=re.sub(r'[\s().-]','',v)
    v=re.sub(r'^[78]','+7',v)
    if not re.fullmatch(r'\+[1-9][0-9]{6,14}',v) or (v.startswith('+7') and len(v)!=12): raise ValueError('phone')
    return v

def contact(method,value,original):
    if method=='whatsapp': return phone(original)
    if not isinstance(value,str) or len(value)>160: raise ValueError('contact')
    value=value.strip()
    if method=='max': return phone(value)
    if method=='telegram':
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',value): value='@'+value
        if re.fullmatch(r'@[A-Za-z0-9_]+',value): return value
        return phone(value)
    if method=='vk' and re.fullmatch(r'@?[A-Za-z0-9_.-]+',value) and re.search(r'[A-Za-z]',value): return value
    raise ValueError('contact')

def review(choices, fields, *, audio_consent=False, ready_audio=None):
    """choices: field -> zero-based option indexes; fields: field -> {text,audio_id}.
    ready_audio must come from server-side order/field-specific verified storage, never request.
    Hidden fields excluded from result. This is not yet a persistence endpoint."""
    ready_audio=ready_audio or {}; issues=[]; clean={}; selected={}; seen_audio=set()
    def issue(k,c): issues.append({'field':k,'code':c})
    def pick(k,required=False,visible=True,maxn=6,solo=(),exclusive=(),allowed=None):
        if not visible:return []
        v=choices.get(k,[]); n=len(CHOICES[k]); allowed=set(range(n)) if allowed is None else set(allowed)
        if not isinstance(v,list) or any(type(i) is not int or i not in allowed for i in v): issue(k,'invalid_option');return []
        if len(v)!=len(set(v)) or len(v)>maxn: issue(k,'selection_limit')
        if len(v)>1 and any(i in solo for i in v) or len(set(v)&set(exclusive))>1: issue(k,'exclusive_option')
        if required and not v:issue(k,'required')
        selected[k]=v
        return v
    def field(k,required=False,visible=True):
        if not visible:return False
        a=fields.get(k,{})
        if not isinstance(a,dict):issue(k,'invalid_field');return False
        t=a.get('text',''); aid=a.get('audio_id')
        if not isinstance(t,str) or len(t)>8000:issue(k,'invalid_text');t=''
        if aid is not None:
            if not isinstance(aid,str) or not audio_consent or ready_audio.get(k)!=aid or aid in seen_audio:issue(k,'invalid_audio');aid=None
            else:seen_audio.add(aid)
        present=bool(t.strip() or aid)
        if required and not present:issue(k,'required')
        if present:clean[k]={'text':t,'audio_id':aid}
        return present
    def other(k,v):field(k+'_other',required=True,visible=(5 in v))
    r=pick('route',True,maxn=1);other('route',r)
    branch='ABCDEF'[r[0]] if len(r)==1 else None
    field('skill',True,branch=='C')
    for k in ('episode','response','barrier'):
        field(k,k!='barrier',bool(branch));
        if k!='barrier':field(k+'_add',visible=bool(branch))
    v=pick('concerns',solo=(0,));other('concerns',v);field('preserve',visible=any(i!=0 for i in v))
    exp=field('experience');support=field('support')
    v=pick('recall',exclusive=(0,1,4));other('recall',v);field('recall_help',visible=4 in v)
    v=pick('attention');other('attention',v);field('attention_help',visible=not support and bool(set(v)&{2,3,4}))
    v=pick('guidance',maxn=2);other('guidance',v)
    v=pick('practice',maxn=1);other('practice',v)
    adverse=pick('adverse',visible=any(i!=0 for i in v),maxn=1);field('adverse_detail',visible=1 in adverse)
    ex=pick('exclude',solo=(4,));other('exclude',ex)
    permission=pick('permission',visible=exp and 1 not in ex,maxn=1,allowed=range(1,4) if 3 in ex else range(4))
    v=pick('comfort',True,solo=(0,4));field('comfort_detail',visible=bool(set(v)&{1,2,3,5}));field('extra')
    manual=bool(set(adverse)&{1,2} or any(i!=0 for i in v))
    return dict(ready=not issues,issues=issues,branch=branch,choices=selected,fields=clean,safety_review_required=manual,memory_permission=permission[0] if len(permission)==1 else 3)

def self_test():
    checks={}
    def run(name,ok):checks[name]='OK' if ok else 'FAIL'
    def fixture(i=0):return {'route':[i],'comfort':[0]}, {'episode':{'text':'test'},'response':{'text':'test'}}
    for i in range(6):
        c,f=fixture(i)
        if i==2:f['skill']={'text':'test'}
        if i==5:f['route_other']={'text':'test'}
        run('branch_'+str(i+1),review(c,f)['ready'])
    c,f=fixture(2);run('skill_required',not review(c,f)['ready'])
    c,f=fixture(5);run('other_required',not review(c,f)['ready'])
    c,f=fixture();f.pop('episode');run('episode_required',not review(c,f)['ready'])
    c,f=fixture();c['comfort']=[];run('comfort_required',not review(c,f)['ready'])
    c,f=fixture();c['comfort']=[0,1];run('exclusive_comfort',not review(c,f)['ready'])
    c,f=fixture();c['recall']=[0,4];run('exclusive_recall',not review(c,f)['ready'])
    c,f=fixture();c['guidance']=[0,1,2];run('guidance_limit',not review(c,f)['ready'])
    c,f=fixture();c['comfort']=[4];run('manual_comfort',review(c,f)['safety_review_required'])
    c,f=fixture();c.update(practice=[1],adverse=[2]);run('manual_adverse',review(c,f)['safety_review_required'])
    c,f=fixture();c.update(exclude=[1],permission=[0]);f['experience']={'text':'test'};run('memory_restriction',review(c,f)['memory_permission']==3)
    c,f=fixture();f['skill']={'text':'stale'};run('hidden_excluded','skill' not in review(c,f)['fields'])
    c,f=fixture();f['episode']={'text':'test','audio_id':'a'};run('mixed_answer',review(c,f,audio_consent=True,ready_audio={'episode':'a'})['ready']);run('foreign_audio_blocked',not review(c,f,audio_consent=True,ready_audio={})['ready'])
    run('phone_normalized',phone('89991234567')==phone('79991234567')=='+79991234567')
    run('telegram_nick',contact('telegram','ivan_petrov','')=='@ivan_petrov')
    run('max_phone',contact('max','89991234567','')=='+79991234567')
    run('whatsapp_original',contact('whatsapp','','79991234567')=='+79991234567')
    run('vk_nick',contact('vk','ivan.petrov','')=='ivan.petrov')
    try:contact('vk','89991234567','');ok=False
    except ValueError:ok=True
    run('vk_phone_blocked',ok)
    return checks
