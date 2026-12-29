"""Run in the owner's Cloud Shell. No change to existing gateways."""
import json, subprocess, tempfile, time, urllib.request, urllib.error, re
folder='b1g8nemb42p4sgklokod'
fn='d4eof4jtrcjth4veiumr'
sa='aje94dnml0nfrh6nk581'
name='balansum-persona8-check'
def yc(*args):
    return subprocess.check_output(['yc','serverless',*args,'--folder-id',folder,'--format','json'],text=True)
def issue():
    t=json.loads(yc('function','invoke',fn,'--data','{"action":"issue_preview"}'))
    if isinstance(t,str): t=json.loads(t)
    if not re.fullmatch('[a-f0-9]{76}',t.get('ticket','')): raise SystemExit('No preview ticket')
    return t['ticket']
ticket=issue()
gateways=json.loads(yc('api-gateway','list')) or []
if not any(g['name']==name for g in gateways):
    yc('function','add-access-binding',fn,'--role','functions.functionInvoker','--service-account-id',sa)
    operation={'x-yc-apigateway-integration':dict(type='cloud_functions',function_id=fn,
               service_account_id=sa,tag='$latest',payload_format_version='1.0'),
               'responses':{'200':{'description':'OK'}}}
    with tempfile.NamedTemporaryFile(mode='w',suffix='.json') as f:
        json.dump({'openapi':'3.0.0','info':{'title':'Persona 8 check','version':'1.0.0'},
                   'paths':{'/check':{'post':operation,'options':operation}}},f)
        f.flush()
        yc('api-gateway','create','--name',name,'--spec',f.name)
gateway=json.loads(yc('api-gateway','get',name))
host=gateway['domain'].rstrip('.')
if not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)?\.apigw\.yandexcloud\.net',host): raise SystemExit('Unexpected gateway domain')
headers={'Origin':'https://balansum.ru','Content-Type':'application/json','X-P8-Test':ticket}
for attempt in range(10):
    try:
        # A non-brief request must reach the authenticated validator, never storage.
        req=urllib.request.Request('https://'+host+'/check',data=b'{}',headers=headers)
        urllib.request.urlopen(req,timeout=10)
    except urllib.error.HTTPError as e:
        if e.code==400 and e.headers.get('Access-Control-Allow-Origin')==headers['Origin']:
            print('P8 GATEWAY READY')
            print('Private test code (do not share):')
            print(host+'|'+ticket)
            break
        print('HTTP',e.code)
    except OSError: pass
    time.sleep(4)
else: raise SystemExit('Gateway not ready')
