"""Owner's Cloud Shell: python3 sales8.py [rubles]. No charge is created."""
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

import hashlib,getpass
fn='d4eof4jtrcjth4veiumr'
rub=int(sys.argv[1]) if len(sys.argv)>1 else 100
if not 0<=rub<=100000: raise SystemExit('Цена от 1 до 100000 рублей, 0 для паузы')
def invoke(**data):
    result=yc('serverless','function','invoke',fn,'--data',json.dumps(data))
    return json.loads(result) if isinstance(result,str) else result
if rub==0:
    if invoke(action='store_config',rub=0).get('open') is False: print('P8 PAUSED')
    else: raise SystemExit('Pause failed')
    sys.exit()
token=subprocess.check_output(['yc','iam','create-token'],text=True).strip()
def call(data):
    req=urllib.request.Request('https://d5d7ltfmlpuhn3uafcui.pzzsjmlr.apigw.yandexcloud.net/check',
        headers={'Origin':'https://balansum.ru','Content-Type':'text/plain'},data=json.dumps(data).encode())
    with urllib.request.urlopen(req,timeout=45) as res: return json.load(res)
try:
    ids=[s['id'] for s in (yc('lockbox','secret','list') or []) if s['name']==NAME]
    if len(ids)>1: raise SystemExit('Ambiguous secret')
    sid=ids[0] if ids else make_secret()
    yc('lockbox','secret','add-access-binding','--id',sid,'--role','lockbox.payloadViewer','--service-account-id',RUNTIME)
    name='balansum-persona8-maintenance'
    if not any(t['name']==name for t in (yc('serverless','trigger','list') or [])):
        yc('serverless','trigger','create','timer',name,'--cron-expression','0/5 * ? * * *',
           '--invoke-function-id',fn,'--invoke-function-service-account-id','aje94dnml0nfrh6nk581')
    if 'checked' not in invoke(action='live_maintenance'): raise SystemExit('Maintenance failed')
    pwd=getpass.getpass('Пароль нового кабинета (минимум 20 символов, ввод скрыт): ')
    if len(pwd)<20 or pwd!=getpass.getpass('Повторите пароль: '): raise SystemExit('Password mismatch or too short')
    if call({'action':'store'}).get('status')=='available':
        if not call({'action':'login','key':pwd}).get('ok'): raise SystemExit('Enter existing password')
    result=invoke(action='store_config',secret_id=sid,rub=rub,admin_hash=hashlib.sha256(pwd.encode()).hexdigest())
    if not result.get('open'): raise SystemExit('P8 SHOP NOT CONFIRMED')
    try:
        quote=call({'action':'store'})
        if quote.get('price')!=rub*100: raise ValueError()
        if 'rows' not in call({'action':'admin/list','key':pwd}): raise ValueError()
        if call({'action':'quote','invite':quote['invite']}).get('live') is not True: raise ValueError()
    except Exception:
        invoke(action='store_config',rub=0)
        raise SystemExit('P8 CHECK FAILED - PAUSED')
    print('P8 LIVE',rub,'RUB')
except urllib.error.HTTPError as e:
    raise SystemExit('HTTP '+str(e.code))
