"""Run in the owner's Cloud Shell. No tokens in commands or output."""
import getpass,json,re,secrets,subprocess,sys,time,urllib.request
F='b1g8nemb42p4sgklokod'
SA='aje3v7vh3q3ckjdl78av'
NAME='balansum-persona8-telegram'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw): return None
def api(url,body=None,iam=None):
    headers={'Content-Type':'application/json'}
    if iam: headers['Authorization']='Bearer '+iam
    req=urllib.request.Request(url,headers=headers,data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=30) as r: return json.load(r)
def yc(*args):
    return subprocess.check_output(['yc',*args],text=True).strip()
def main():
    if not sys.stdin.isatty(): raise SystemExit('Use interactive Cloud Shell')
    existing=json.loads(yc('lockbox','secret','list','--folder-id',F,'--format','json')) or []
    sid=next((x['id'] for x in existing if x['name']==NAME),None)
    if not sid:
        key=getpass.getpass('Токен BotFather (ввод скрыт): ').strip()
        if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]{25,}',key): raise SystemExit('Неверный формат токена')
        def tg(method,**kw):
            return api('https://api.telegram.org/bot'+key+'/'+method,kw)['result']
        bot=tg('getMe')['username']
        if tg('getWebhookInfo')['url']: raise SystemExit('Бот уже подключён к другому сервису')
        code=secrets.token_hex(8)
        print('Откройте в Telegram https://t.me/'+bot+'?start='+code+' и нажмите Старт. Жду 3 минуты.',flush=True)
        end=time.monotonic()+180
        chat=None
        while not chat and time.monotonic()<end:
            for update in tg('getUpdates',timeout=10):
                msg=update.get('message',{})
                c=msg.get('chat',{})
                if c.get('type')=='private' and msg.get('from',{}).get('id')==c['id'] and msg.get('text')=='/start '+code:
                    chat=str(c['id'])
                    break
        if not chat: raise SystemExit('Время истекло. Запустите заново.')
        iam=yc('iam','create-token')
        op=api('https://lockbox.api.cloud.yandex.net/lockbox/v1/secrets',dict(folderId=F,name=NAME,versionPayloadEntries=[dict(key='BOT_TOKEN',textValue=key),dict(key='CHAT_ID',textValue=chat)]),iam)
        while not op.get('done'):
            time.sleep(1)
            op=api('https://operation.api.cloud.yandex.net/operations/'+op['id'],iam=iam)
        sid=op['response']['id']
    else:
        print('Используется ранее созданный секрет. Содержимое не менялось.')
    yc('lockbox','secret','add-access-binding','--id',sid,'--role','lockbox.payloadViewer','--service-account-id',SA,'--folder-id',F)
    print('P8 TELEGRAM READY',sid)
try: main()
except Exception as exc:
    raise SystemExit('Ошибка подключения: '+type(exc).__name__+' '+str(getattr(exc,'code',''))) from None
