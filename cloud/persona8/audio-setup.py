"""Add runtime READ + WRITE to an existing private bucket with a scoped policy."""
import json,subprocess,tempfile,os,re,urllib.request
bucket='balansum-persona-audio'
sid='aje3v7vh3q3ckjdl78av'
def yc(*args):
    return subprocess.check_output(['yc',*args],text=True).strip()
def policy():
    req=urllib.request.Request('https://storage.yandexcloud.net/'+bucket+'?policy',headers={'Authorization':'Bearer '+yc('iam','create-token')})
    with urllib.request.urlopen(req,timeout=20) as res: return json.load(res)
def read():
    info=json.loads(yc('storage','bucket','get',bucket,'--with-acl','--format','json'))
    acl=info['acl']
    return acl.get('grants',[])
def many(x):
    return x if isinstance(x,list) else [x]
def check(p):
    ok=False
    for st in p['Statement']:
        if st['Effect']!='Allow': continue
        who=st.get('Principal')
        if not isinstance(who,dict) or set(who)!={'CanonicalUser'}: raise SystemExit('STOP: review policy')
        ids=many(who['CanonicalUser'])
        if '*' in ids: raise SystemExit('STOP: wildcard')
        if sid not in ids: continue
        if many(st['Resource'])!=['arn:aws:s3:::'+bucket+'/persona8/*'] or set(many(st['Action']))!={'s3:GetObject','s3:PutObject','s3:DeleteObject'}:
            raise SystemExit('STOP: unexpected scope')
        ok=True
    if not ok: raise SystemExit('STOP: missing prefix policy')
p=policy()
check(p)
old=read()
def pairs(grants):
    out=[]
    for g in grants:
        if g['grant_type']!='GRANT_TYPE_ACCOUNT' or not re.fullmatch('[a-z0-9]{20}',g['grantee_id']):
            raise SystemExit('STOP: unexpected ACL, no changes')
        out.append((g['grantee_id'],g['permission']))
    return out
wanted=pairs(old)
for perm in ['PERMISSION_READ','PERMISSION_WRITE']:
    if (sid,perm) not in wanted: wanted.append((sid,perm))
if len(wanted)!=len(old):
    with tempfile.NamedTemporaryFile(mode='w',dir=os.path.expanduser('~'),prefix='p8-acl-',suffix='.json',delete=False) as f:
        json.dump({'grants':old,'policy':p},f)
        print('Backup',f.name)
    args=[]
    for user,perm in wanted:
        args+=['--grants','grant-type=grant-type-account,grantee-id='+user+',permission='+perm.lower().replace('_','-')]
    if read()!=old or policy()!=p: raise SystemExit('STOP: concurrent change')
    import time
    me=yc('iam','whoami','--format','json')
    try:
        info=json.loads(me)
        if isinstance(info,dict): me=info.get('id') or info.get('subject_id') or me
    except ValueError: pass
    ids=set(re.findall(r'(?<![a-z0-9])[a-z0-9]{20}(?![a-z0-9])',me))
    if len(ids)!=1: raise SystemExit('STOP: cannot identify Cloud Shell user')
    user=ids.pop()
    if user==sid: raise SystemExit('STOP: use owner account')
    tag='Persona8Setup'+os.urandom(5).hex()
    rule={'Sid':tag,'Effect':'Allow','Principal':{'CanonicalUser':user},
          'Action':['s3:PutBucketAcl','s3:GetBucketAcl'],'Resource':'arn:aws:s3:::'+bucket}
    def apply(obj):
        yc('storage','bucket','update',bucket,'--policy',json.dumps(obj))
    if policy()!=p: raise SystemExit('STOP: policy changed')
    try:
        apply(dict(p,Statement=p['Statement']+[rule]))
        time.sleep(5)
        active=policy()
        if not any(r.get('Sid')==tag for r in active['Statement']) or read()!=old:
            raise SystemExit('STOP: recheck policy and ACL')
        yc('storage','bucket','update',bucket,*args)
    finally:
        for i in range(3):
            try:
                current=policy()
                kept=[r for r in current['Statement'] if r.get('Sid')!=tag]
                if len(kept)!=len(current['Statement']):
                    apply(dict(current,Statement=kept))
                if not any(r.get('Sid')==tag for r in policy()['Statement']):
                    print('Temporary ACL rule removed')
                    break
            except Exception:
                pass
            time.sleep(2)
        else:
            raise SystemExit('Remove temporary rule manually: '+tag)
if set(pairs(read()))!=set(wanted): raise SystemExit('Check ACL')
check(policy())
print('P8 ACL READY')
