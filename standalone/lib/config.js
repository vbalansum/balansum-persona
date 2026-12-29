import {readFileSync,existsSync} from 'node:fs'
import {digest} from './store.js'
export const loadJSON=path=>JSON.parse(readFileSync(new URL('../'+path,import.meta.url),'utf8'))
export const questions=loadJSON('public/questions.json')
export const content=loadJSON('public/content.json')
export function config(env) {
  const mode=env.MODE||'demo', demo=mode==='demo'
  if(!['demo','closed','pilot','live'].includes(mode)) throw Error('Unknown MODE')
  const origin=env.ORIGIN||(demo?'http://127.0.0.1:4173':'')
  if(new URL(origin).origin!==origin || (!demo&&!origin.startsWith('https://'))) throw Error('Set canonical HTTPS ORIGIN')
  const docs=demo?loadJSON('public/documents.json'):loadJSON('private/documents.json')
  const author=demo?'Автор практики':env.AUTHOR
  const email=demo?'':env.EMAIL
  const shop=env.SHOP_ID||env.PRODUCTION_SHOP_ID||'',secret=env.SHOP_SECRET||env.PRODUCTION_SECRET_KEY||'',admin=env.ADMIN_KEY
  if(!demo) {
    if(!author||!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)||!admin||admin.length<32||admin===env.DATA_KEY) throw Error('Set contact and distinct admin key')
    if(['privacy','offer','consent'].some(k=>!Array.isArray(docs[k])||docs[k].length<5||docs[k].some(([tag,t])=>!['h1','h2','h3','p','li'].includes(tag)||typeof t!=='string')) ||
      /\[[А-ЯЁA-Z_ ]+\]|REDACTED/.test(JSON.stringify(docs)) || env.DOCS_APPROVED!=='yes') throw Error('Complete and approve documents first')
    if(env.STORAGE_COUNTRY!=='RU')throw Error('Подтвердите размещение сервера, журналов и копий в РФ в STORAGE_COUNTRY.')
    const keys=[env.CONTACT_KEY,env.DATA_KEY]
    if(!keys.every(k=>/^[0-9a-f]{64}$/i.test(k))||new Set([...keys,admin].map(k=>k.toLowerCase())).size!==3)
      throw Error('Проверьте независимые ключи контактов, ответов и кабинета.')
    if(mode!=='closed'||shop||secret) {
      if(!/^\d{1,20}$/.test(shop)||shop==='1578675'||!/^live_\S{16,}$/.test(secret)) throw Error('Set production credentials')
    }
  }
  const pilots=mode==='pilot'?JSON.parse(env.PILOTS||'{}'):{}
  if(Object.keys(pilots).length>3||Object.entries(pilots).some(([k,t])=>!/^[a-f0-9]{64}$/.test(k)||!Number.isSafeInteger(t))) throw Error('Invalid pilot list')
  const revision=digest(JSON.stringify(docs))
  const sample=existsSync(new URL('../private/sample.mp3',import.meta.url))
  return {mode,paused:()=>existsSync(new URL('../private/PAUSE',import.meta.url)),permitRequired:!demo,origin,shop,secret,admin,pilots,docs,revision,author,email,sample,leads:demo||env.LEADS==='yes'}
}
