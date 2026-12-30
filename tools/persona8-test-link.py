"""Private test checkout. Run only in the owner's Yandex Cloud Shell."""
import json, re, subprocess, urllib.request

def yc(*args):
    raw=subprocess.check_output(['yc',*args,'--folder-id','b1g8nemb42p4sgklokod','--format','json'],text=True)
    return json.loads(raw)

sid=yc('lockbox','secret','get','--name','balansum-persona8-yookassa')['id']
payload=dict(action='issue_payment',secret_id=sid,rub=100,sandbox=True)
out=yc('serverless','function','invoke','d4eof4jtrcjth4veiumr','--data',json.dumps(payload))
if isinstance(out,str): out=json.loads(out)
invite=out.get('invite','')
if not re.fullmatch('[a-f0-9]{100,400}',invite): raise SystemExit('No test invitation')
req=urllib.request.Request('https://d5d7ltfmlpuhn3uafcui.pzzsjmlr.apigw.yandexcloud.net/check',
    data=json.dumps(dict(action='quote',invite=invite)).encode(),
    headers={'Origin':'https://balansum.ru','Content-Type':'text/plain'})
with urllib.request.urlopen(req,timeout=45) as response: q=json.load(response)
if q.get('sandbox') is not True or q.get('live') is not False or q.get('price')!=10000 or q.get('status')!='available':
    raise SystemExit('Test store not confirmed')
print('P8 TEST READY — 2 часа, один заказ, только тестовая карта')
print('https://balansum.ru/persona-start?v=8.6&sandbox=1#sandbox8='+invite)
