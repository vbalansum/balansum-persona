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
    yc('storage','bucket','update',bucket,*args)
if set(pairs(read()))!=set(wanted): raise SystemExit('Check ACL')
check(policy())
print('P8 ACL READY')
