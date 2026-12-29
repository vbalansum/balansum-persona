"""Balansum R7.3 live bundle. Deploy only via gateway_entry handlers."""
import base64
import hashlib
import json
import os
import re
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs
import admin_v2 as admin
import admin_auth_r7 as auth
import ydb
import ydb.iam
from contextlib import contextmanager

COOKIE='__Host-balansum-admin'
TTL=1800
ORIGIN=re.compile(r'https://[a-z0-9-]+(?:\.[a-z0-9-]+)*\.apigw\.yandexcloud\.net\Z')
LOGIN='''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Балансум · Вход</title><style>*{box-sizing:border-box}body{margin:0;background:#fffdfa;color:#2e2930;font:16px/1.5 system-ui,Arial,sans-serif;min-height:100vh;display:grid;place-items:center;padding:20px}main{width:100%;max-width:420px;padding:28px;border:1px solid #e4dce6;border-radius:16px;background:white}h1{font-size:25px;color:#3b164b;margin:0 0 12px}p{margin:0 0 18px}label{display:block;margin-bottom:8px}input,button{font:inherit;width:100%;border-radius:8px;padding:12px;border:1px solid #aca0ad;margin-bottom:14px}button{background:#3b164b;color:white;border:0;cursor:pointer}small{color:#62576a}input[readonly]{background:#f5eff6}</style></head><body><main><h1>Балансум · Заказы</h1><p>Кабинет заказов</p><form action="/admin" method="post"><input type="hidden" name="action" value="login"><label for="user">Логин</label><input id="user" name="username" value="admin" autocomplete="username" readonly><label for="key">Ключ администратора</label><input id="key" type="password" name="key" autocomplete="current-password" required minlength="64" maxlength="64" spellcheck="false" autocapitalize="none"><button type="submit">Войти</button></form><p id="login-status" role="status" aria-live="polite"></p><small>Сессия действует 30 минут. Только оплаченные заказы.</small></main><script>(function(){'use strict';const f=document.querySelector('form'),k=document.getElementById('key'),b=f.querySelector('button'),msg=document.getElementById('login-status');f.addEventListener('submit',async e=>{e.preventDefault();if(b.disabled)return;b.disabled=true;msg.textContent='Проверяем доступ…';const data=new URLSearchParams(new FormData(f));k.value='';try{const r=await fetch('/admin',{method:'POST',body:data,credentials:'same-origin',cache:'no-store',redirect:'follow'});if(r.ok&&r.redirected&&new URL(r.url).origin===location.origin&&new URL(r.url).pathname==='/admin'){location.replace('/admin');return}msg.textContent=r.status===429?'Слишком много попыток. Повторите через 15 минут.':r.status===403?'Доступ не подтверждён. Проверьте ключ.':'Не удалось войти. Код ответа: '+r.status;}catch(e){msg.textContent='Не удалось связаться с сервером. Повторите вход.'}finally{data.delete('key');b.disabled=false;k.focus()}})})();</script></body></html>'''

def origin_key():
    origin=os.environ.get('ADMIN_ORIGIN','')
    key=os.environ.get('ADMIN_KEY','')
    if not ORIGIN.fullmatch(origin) or not admin.KEY.fullmatch(key):raise ValueError('Admin not configured')
    auth.configuration()
    return origin,key

def cookie(headers):
    try:
        raw=headers.get('cookie','')
        if not isinstance(raw,str) or len(raw)>4096:return ''
        jar=SimpleCookie();jar.load(raw)
        return jar[COOKIE].value if COOKIE in jar else ''
    except Exception:return ''

def set_cookie(token,age):
    return f'{COOKIE}={token}; Max-Age={age}; Path=/; Secure; HttpOnly; SameSite=Strict'

def csp(page=''):
    def hashes(tag):
        return ' '.join("'sha256-"+base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()+"'" for x in re.findall(r'<'+tag+r'>(.*?)</'+tag+r'>',page,re.S)) or "'none'"
    return "default-src 'none'; script-src "+hashes('script')+"; style-src "+hashes('style')+"; connect-src 'self'; media-src blob:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'"

def response(code,data,headers=None):
    page=data if isinstance(data,str) else ''
    h={'Content-Type':'text/html; charset=utf-8' if page else 'application/json; charset=utf-8','Cache-Control':'no-store, private','Pragma':'no-cache','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','X-Robots-Tag':'noindex, nofollow','Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=()','Content-Security-Policy':csp(page),'Strict-Transport-Security':'max-age=31536000','X-Balansum-Admin-Web-Build':'r7-3-key'}
    if headers:h.update(headers)
    return {'statusCode':code,'headers':h,'body':data if page else json.dumps(data,ensure_ascii=False)}

def redirect(token,age):
    return response(303,{'ok':True},{'Location':'/admin','Set-Cookie':set_cookie(token,age)})

def body(event):
    raw=event.get('body')
    if not isinstance(raw,str) or not 0<len(raw)<=4096:raise ValueError('Invalid body')
    if event.get('isBase64Encoded') is True:raw=base64.b64decode(raw,validate=True).decode('utf-8')
    if len(raw.encode('utf-8'))>2048:raise ValueError('Invalid body')
    return raw

@contextmanager
def database():
    with ydb.Driver(endpoint=os.environ['YDB_ENDPOINT'],database=os.environ['YDB_DATABASE'],credentials=ydb.iam.MetadataUrlCredentials()) as driver:
        driver.wait(timeout=5,fail_fast=True)
        with ydb.QuerySessionPool(driver) as pool:
            yield pool

def session_remaining(token):
    if not auth.TOKEN.fullmatch(token or ''):return 0
    with database() as pool:return auth.check(pool,token)

def handle(event,context):
    try:
        origin,key=origin_key()
        headers={str(k).lower():v for k,v in (event.get('headers') or {}).items()}
        if event.get('path')!='/admin' or headers.get('host')!=origin.removeprefix('https://'):
            return response(404,{'error':'Not found'})
        if event.get('queryStringParameters') or event.get('multiValueQueryStringParameters'):
            return response(400,{'error':'Invalid request'})
        method=event.get('httpMethod')
        if method=='GET':
            if headers.get('sec-fetch-site') not in (None,'none','same-origin','cross-site','same-site'):
                return response(403,{'error':'Access denied'})
            token=cookie(headers)
            page=LOGIN
            left=session_remaining(token)
            if left:
                remaining=left*1000
                page=Path(__file__).with_name('admin_mobile.html').read_text(encoding='utf-8').replace('__SESSION_REMAINING_MS__',str(remaining))
            return response(200,page)
        if method!='POST' or headers.get('origin')!=origin or headers.get('sec-fetch-site') not in (None,'same-origin'):
            return response(403,{'error':'Access denied'})
        if any(k in headers for k in ('x-balansum-stage-key','x-balansum-admin-key','x-balansum-site-invite','x-balansum-receipt')):
            return response(403,{'error':'Access denied'})
        ct=str(headers.get('content-type','')).split(';',1)[0].strip().lower()
        if ct=='application/x-www-form-urlencoded':
            fields=parse_qs(body(event),keep_blank_values=True,strict_parsing=True,max_num_fields=4)
            if fields=={'action':['logout']}:
                with database() as pool:auth.logout(pool,cookie(headers))
                return redirect('',0)
            if set(fields)!={'action','username','key'} or fields.get('action')!=['login'] or fields.get('username')!=['admin'] or len(fields['key'])!=1:
                return response(400,{'error':'Invalid login'})
            with database() as pool:
                status,token=auth.login(pool,fields['key'][0])
            if status!=200:return response(status,{'error':'Access denied'})
            return redirect(token,TTL)
        if ct!='application/json' or headers.get('x-balansum-admin-web')!='1':return response(415,{'error':'Invalid request'})
        if not session_remaining(cookie(headers)):return response(401,{'error':'Сессия истекла'})
        # Reuse the existing test-only, read-only admin validator and DB/audio access.
        internal={'httpMethod':'POST','headers':{'Content-Type':'application/json','X-Balansum-Admin-Key':key},'body':body(event)}
        result=admin.handle(internal,context)
        if not isinstance(result,dict):return response(500,{'error':'Admin request failed'})
        data=json.loads(result['body'])
        if result['statusCode']==200 and data.get('test_only') is not False:return response(502,{'error':'Test mode required'})
        return response(result['statusCode'],data)
    except (TypeError,ValueError,UnicodeError,AttributeError):return response(400,{'error':'Invalid request or cabinet not configured'})
    except Exception:return response(500,{'error':'Admin request failed'})
