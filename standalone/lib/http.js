import {readFileSync} from 'node:fs'
import {Problem} from './api.js'
import {content,questions} from './config.js'
const read=name=>readFileSync(new URL('../'+name,import.meta.url))
const pages=['/','/persona','/persona-start','/persona-complete','/admin','/privacy','/offer','/consent']
export function handler(api,cfg){
  const files=new Map()
  for(const path of pages) files.set(path,['text/html',read('public/index.html')])
  for(const name of ['app','rules','landing','recorder']) files.set('/'+name+'.js',['text/javascript',read('public/'+name+'.js')])
  files.set('/style.css',['text/css',read('public/style.css')])
  for(let i=1;i<=5;i++) files.set('/stage'+i+'.png',['image/png',read('public/stage'+i+'.png')])
  if(cfg.sample) files.set('/sample.mp3',['audio/mpeg',read('private/sample.mp3')])
  files.set('/data.json',['application/json',JSON.stringify({content,questions,docs:cfg.docs})])
  const limits=new Map()
  const secure=cfg.origin.startsWith('https:')
  const prefix=secure?'__Host-':''
  return async function respond({method,path,headers,ip,body}){
    const h={'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Cache-Control':'no-store',
      'Permissions-Policy':'camera=(), geolocation=(), microphone=(self)','X-Frame-Options':'DENY',
      'Content-Security-Policy':"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; media-src 'self' blob:; img-src 'self' data:"}
    const result=(code,data,type='application/json')=>({code,headers:{...h,'Content-Type':type+(type.startsWith('audio/')||type.startsWith('image/')?'':'; charset=utf-8')},data:type==='application/json'&&typeof data!=='string'?JSON.stringify(data):data})
    try {
      if(method==='GET'||method==='HEAD'){
        if(path==='/health')return result(200,{ok:true})
        const file=files.get(path)
        if(!file)return result(404,'Страница не найдена','text/plain')
        return result(200,file[1],file[0])
      }
      if(method!=='POST'||!/^\/api\/(admin\/)?[a-z]+$/.test(path)) throw new Problem(404,'Страница не найдена.')
      if(headers.origin!==cfg.origin||headers['content-type']?.split(';')[0]!=='application/json')throw new Problem(403,'Обновите страницу на основном сайте.')
      const action=path.slice(5)
      const key=ip+':'+action,now=Date.now()
      if(limits.size>5000) for(const [k,v] of limits) if(v.until<=now)limits.delete(k)
      let entry=limits.get(key)
      if(!entry||entry.until<=now) {entry={n:0,until:now+60000}; limits.set(key,entry)}
      const cap={login:6,begin:12,lead:10,checkout:10,status:30,voice:20}[action]||180
      if(++entry.n>cap||limits.size>12000)throw new Problem(429,'Слишком много запросов. Повторите через минуту.')
      const cookies=Object.fromEntries((headers.cookie||'').split(/; */).map(x=>x.split('=')))
      const ctx={sid:cookies[prefix+'sid'],admin:cookies[prefix+'admin'],set(name,value,ttl){
        h['Set-Cookie']=prefix+name+'='+value+'; HttpOnly; SameSite=Lax; Path=/; Max-Age='+ttl+(secure?'; Secure':'')
      }}
      const raw=await body(action==='voice'?3000000:850000)
      let b
      try{b=JSON.parse(raw)}catch{throw new Problem(400,'Проверьте данные формы.')}
      return result(200,await api.call(action,b,ctx))
    }catch(e){
      if(e instanceof Problem)return result(e.status,{error:e.message})
      console.error('request_failed')
      return result(500,{error:'Сервис временно недоступен. Попробуйте ещё раз.'})
    }
  }
}
