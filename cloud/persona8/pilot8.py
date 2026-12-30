"""Owner's Cloud Shell: python3 pilot8.py [rubles]. No charge is created."""
import json, subprocess, sys, re, time, urllib.parse, urllib.request, urllib.error
FOLDER='b1g8nemb42p4sgklokod'
RUNTIME='aje3v7vh3q3ckjdl78av'
NAME='balansum-persona8-yookassa'
def yc(*args):
    raw=subprocess.check_output(['yc',*args,'--folder-id',FOLDER,'--format','json'],text=True)
    return json.loads(raw) if raw.strip() else {}
def api(url,body=None):
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},
                               data=json.dumps(body).encode() if body else None)
    with urllib.request.urlopen(req,timeout=25) as r: return json.load(r)
def make_secret():
    version=yc('serverless','function','version','get-by-tag','--function-name','balansum-persona-payment','--tag','$latest')
    refs={r.get('environment_variable',r.get('environmentVariable')):r for r in version.get('secrets',[])}
    entries=[]
    for name in ('SHOP_ID','SECRET_KEY'):
        if name not in refs: raise SystemExit('Missing Lockbox reference: '+name)
        ref=refs[name]
        sid=ref.get('id') or ref.get('secret_id') or ref.get('secretId')
        ver=ref.get('version_id') or ref.get('versionId')
        if not sid or not re.fullmatch('[a-z0-9]{20}',sid): raise SystemExit('Invalid reference')
        url='https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/'+sid+'/payload'
        if ver and ver!='latest': url+='?'+urllib.parse.urlencode({'versionId':ver})
        found=[x['textValue'] for x in api(url)['entries'] if x['key']==ref['key']]
        if len(found)!=1: raise SystemExit('Missing '+name)
        entries.append(dict(key=name,textValue=found[0]))
    op=api('https://lockbox.api.cloud.yandex.net/lockbox/v1/secrets',
           dict(folderId=FOLDER,name=NAME,versionPayloadEntries=entries))
    for _ in range(40):
        if op.get('done'): break
        time.sleep(1)
        op=api('https://operation.api.cloud.yandex.net/operations/'+op['id'])
    if not op.get('response'): raise SystemExit('Creation failed')
    return op['response']['id']
rub=int(sys.argv[1]) if len(sys.argv)>1 else 100
if len(sys.argv)>2 or not 1<=rub<=100000: raise SystemExit('Expected whole rubles 1..100000')
token=subprocess.check_output(['yc','iam','create-token'],text=True).strip()
try:
    ids=[s['id'] for s in (yc('lockbox','secret','list') or []) if s['name']==NAME]
    if len(ids)>1: raise SystemExit('Ambiguous secret')
    sid=ids[0] if ids else make_secret()
    yc('lockbox','secret','add-access-binding','--id',sid,'--role','lockbox.payloadViewer','--service-account-id',RUNTIME)
    for n in range(3):
        time.sleep(3)
        out=yc('serverless','function','invoke','d4eof4jtrcjth4veiumr','--data',
               json.dumps(dict(action='issue_payment',secret_id=sid,rub=rub)))
        if isinstance(out,str): out=json.loads(out)
        if out.get('rub')==rub and re.fullmatch('[0-9a-f]{100,400}',out.get('invite','')): break
    else: raise SystemExit('P8 SHOP NOT CONFIRMED')
    print('P8 SHOP READY',rub,'RUB')
    print('Private link for one tester only. Do not send to chat.')
    print('https://balansum.ru/persona-demo-8#p8='+out['invite'])
except urllib.error.HTTPError as e:
    raise SystemExit('Cloud API HTTP '+str(e.code))
