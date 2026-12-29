import {createServer} from 'node:http'
import {mkdirSync,readFileSync,writeFileSync,existsSync} from 'node:fs'
import {randomBytes} from 'node:crypto'
import {config} from './lib/config.js'
import {openStore} from './lib/store.js'
import {service,Problem} from './lib/api.js'
import {handler} from './lib/http.js'

process.umask(0o077)
const cfg=config(process.env),demo=cfg.mode==='demo'
if(demo&&existsSync('private/.production'))throw Error('Use node deploy.js closed to keep production data and payments available')
mkdirSync('data',{recursive:true,mode:0o700})
if(demo&&!existsSync('data/demo.key'))writeFileSync('data/demo.key',randomBytes(32).toString('hex'),{flag:'wx'})
const db=openStore(demo?'data/demo.sqlite':'data/persona.sqlite',demo?readFileSync('data/demo.key','utf8'):process.env.DATA_KEY,demo?'demo':'production',demo?undefined:process.env.CONTACT_KEY)
if(!demo&&!cfg.shop&&db.one("SELECT 1 FROM orders WHERE status='pending'"))throw Error('Keep payment credentials for pending orders')
const api=service(db,cfg)
const respond=handler(api,cfg)
const server=createServer({requestTimeout:30000,headersTimeout:10000},async(req,res)=>{
  const read=limit=>new Promise((resolve,reject)=>{
    const chunks=[]
    let size=0
    req.on('data',chunk=>{
      size+=chunk.length
      if(size>limit) reject(new Problem(413,'Слишком большой запрос.'))
      else chunks.push(chunk)
    })
    req.on('error',reject)
    req.on('end',()=>resolve(Buffer.concat(chunks).toString()))
  })
  const ip=process.env.TRUST_PROXY==='yes'?req.headers['x-real-ip']||req.socket.remoteAddress:req.socket.remoteAddress
  const out=await respond({method:req.method,path:req.url.split('?')[0],headers:req.headers,ip,body:read})
  res.writeHead(out.code,out.headers)
  res.end(req.method==='HEAD'?undefined:out.data)
})
async function sweep(){
  try {await api.maintain()} catch {console.error('maintenance_failed')}
  setTimeout(sweep,60000).unref()
}
sweep()
server.listen(Number(process.env.PORT||4173),process.env.HOST||'127.0.0.1',()=>console.log(cfg.origin,cfg.mode))
