"""Run once in Yandex Cloud Shell with the folder owner's session."""
import json,subprocess,urllib.request,os,tempfile,re
folder='b1g8nemb42p4sgklokod'
bucket='balansum-persona-audio'
def yc(*args):
    return subprocess.check_output(['yc',*args,'--folder-id',folder],text=True).strip()
def policy():
    token=subprocess.check_output(['yc','iam','create-token'],text=True).strip()
    req=urllib.request.Request('https://storage.yandexcloud.net/'+bucket+'?policy',headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req,timeout=25) as resp:
        obj=json.load(resp)
    if not isinstance(obj.get('Statement'),list): raise ValueError('Unexpected policy, no changes')
    return obj
old=policy()
name='balansum-persona8-runtime'
accounts=json.loads(yc('iam','service-account','list','--format','json'))
sa=next((x for x in accounts if x['name']==name),None)
if not sa:
    sa=json.loads(yc('iam','service-account','create',name,'--format','json'))
sid=sa['id']
if not re.fullmatch('[a-z0-9]{20}',sid): raise ValueError('Invalid account')
rule={'Sid':'Persona8PrivateAudio','Effect':'Allow','Principal':{'CanonicalUser':sid},
      'Action':['s3:PutObject','s3:GetObject','s3:DeleteObject'],'Resource':'arn:aws:s3:::'+bucket+'/persona8/*'}
prior=[s for s in old['Statement'] if s.get('Sid')==rule['Sid']]
if prior and prior!=[rule]: raise ValueError('Rule exists with different permissions, stopped')
if not prior:
    with tempfile.NamedTemporaryFile(mode='w',dir=os.path.expanduser('~'),prefix='before-persona8-',suffix='.json',delete=False) as out:
        json.dump(old,out)
        print('Backup',out.name)
    if policy()!=old: raise ValueError('Concurrent policy change')
    yc('storage','bucket','update',bucket,'--policy',json.dumps(dict(old,Statement=old['Statement']+[rule])))
    if not any(s.get('Sid')==rule['Sid'] for s in policy()['Statement']): raise ValueError('Check policy')
yc('ydb','database','add-access-binding','etnhjlp1qi95kfs0aljv','--role','ydb.editor','--service-account-id',sid)
yc('iam','service-account','add-access-binding',sid,'--role','iam.serviceAccounts.user','--subject','serviceAccount:ajero87h3qk5uq8cuqgf')
print('P8_RUNTIME_ID='+sid)
