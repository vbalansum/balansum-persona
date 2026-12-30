"""Owner's Cloud Shell: python3 sales8.py [rubles]. No charge is created."""
import json, subprocess, sys, re, time, urllib.parse, urllib.request, urllib.error
FOLDER='b1g8nemb42p4sgklokod'
RUNTIME='aje3v7vh3q3ckjdl78av'
NAME='balansum-persona8-yookassa-live'
def yc(*args):
    try:
        raw=subprocess.check_output(['yc',*args,'--folder-id',FOLDER,'--format','json'],text=True,stderr=subprocess.PIPE)
    except subprocess.CalledProcessError:
        raise SystemExit('P8 CLI ERROR: '+' '.join(args[:3])) from None
    return json.loads(raw) if raw.strip() else {}
def api(url,body=None):
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'},
                               data=json.dumps(body).encode() if body else None)
    with urllib.request.urlopen(req,timeout=25) as r: return json.load(r)
def make_secret():
    import base64
    shop=input('shopId действующего магазина ЮKassa: ').strip()
    if not shop.isdigit(): raise SystemExit('Нужен числовой shopId')
    secret=''
    # Reuse only a matching production payment function, never the demo shop.
    try: functions=yc('serverless','function','list') or []
    except SystemExit: functions=[]
    for f in functions:
        if f['name'] not in ('balansum-persona-payment-live','balansum-persona-live-payment'): continue
        version=yc('serverless','function','version','get-by-tag','--function-id',f['id'],'--tag','$latest')
        refs={r.get('environment_variable',r.get('environmentVariable')):r for r in version.get('secrets',[])}
        def value(name):
            ref=refs.get(name,{})
            sid=ref.get('id') or ref.get('secret_id') or ref.get('secretId')
            if not sid or not re.fullmatch('[a-z0-9]{20}',sid): return ''
            url='https://payload.lockbox.api.cloud.yandex.net/lockbox/v1/secrets/'+sid+'/payload'
            try: entries=api(url)['entries']
            except urllib.error.HTTPError: return ''
            return next((e.get('textValue','') for e in entries if e['key']==ref.get('key')),'')
        if value('SHOP_ID')==shop:
            secret=value('SECRET_KEY')
            if secret: break
    if not secret: secret=getpass.getpass('Секретный ключ действующего магазина (ввод скрыт): ').strip()
    if not secret: raise SystemExit('Нет ключа')
    auth=base64.b64encode((shop+':'+secret).encode()).decode()
    req=urllib.request.Request('https://api.yookassa.ru/v3/me',headers={'Authorization':'Basic '+auth})
    with urllib.request.urlopen(req,timeout=20) as r: me=json.load(r)
    if me.get('test') is not False or str(me.get('account_id'))!=shop: raise SystemExit('P8 LIVE SHOP NOT VERIFIED')
    entries=[dict(key='SHOP_ID',textValue=shop),dict(key='SECRET_KEY',textValue=secret)]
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
token=subprocess.check_output(['yc','iam','create-token'],text=True).strip()
def invoke(**data):
    try:
        return api('https://functions.yandexcloud.net/'+fn+'?integration=raw',data)
    except urllib.error.HTTPError as ex:
        safe=re.findall(r'TEST_STORE|MODE_MISSING|ACCOUNT_MISSING|ACCOUNT_MISMATCH|HTTP Error [0-9]{3}|[a-z]+8.py.{0,6}line [0-9]+',ex.read().decode(errors='replace'))
        raise SystemExit('P8 '+data['action']+' HTTP '+str(ex.code)+' '+' '.join(safe[:6])) from None
if rub==0:
    if invoke(action='store_config',rub=0).get('open') is False: print('P8 PAUSED')
    else: raise SystemExit('Pause failed')
    sys.exit()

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
    if call({'action':'store'}).get('status')=='closed':
        for n in range(3):
            try:
                if invoke(action='issue_payment',secret_id=sid,rub=rub).get('rub')==rub: break
            except SystemExit as exc:
                if '403' not in str(exc) or n==2: raise
                time.sleep(4)
        else: raise SystemExit('P8 SHOP NOT CONFIRMED')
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
