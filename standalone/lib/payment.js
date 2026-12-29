import {randomUUID} from 'node:crypto'

export function provider({shop,secret,origin},send=fetch) {
  return async row=>{
    const path=row.provider?'/'+encodeURIComponent(row.provider):''
    const headers={Authorization:'Basic '+Buffer.from(shop+':'+secret).toString('base64')}
    const options={headers,redirect:'error',signal:AbortSignal.timeout(12000)}
    if(!path) {
      headers['Idempotence-Key']=row.attempt
      headers['Content-Type']='application/json'
      options.method='POST'
      options.body=JSON.stringify({
        amount:{value:(row.price/100).toFixed(2),currency:'RUB'},capture:true,
        confirmation:{type:'redirect',return_url:origin+'/persona-complete'},
        metadata:{order_id:row.id,attempt:row.attempt},
        description:'Персональная аудиопрактика'
      })
    }
    const res=await send('https://api.yookassa.ru/v3/payments'+path,options)
    if(!res.ok) throw Error('Provider unavailable')
    return res.json()
  }
}
export function verify(row,p,shop) {
  if(!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(p.id) ||
    (row.provider && p.id!==row.provider)|| p.test!==false ||
    String(p.recipient?.account_id)!==shop || p.metadata?.order_id!==row.id ||
    p.metadata?.attempt!==row.attempt || p.amount?.currency!=='RUB' ||
    p.amount.value!==(row.price/100).toFixed(2) ||
    !['pending','succeeded','canceled','waiting_for_capture'].includes(p.status) ||
    typeof p.paid!=='boolean'|| (p.status!=='waiting_for_capture'&&p.paid!==(p.status==='succeeded')))
    throw Error('Unverified payment')
  const link=p.confirmation?.confirmation_url
  if(link) {
    const u=new URL(link)
    if(u.protocol!=='https:'||u.username||u.password||u.port||!['yoomoney.ru','yookassa.ru'].includes(u.hostname))
      throw Error('Unexpected payment destination')
  }
  return {status:p.status==='succeeded'?'paid':p.status==='canceled'?'canceled':'pending',link}
}
export function payments(db,cfg,now) {
  const pending=new Map()
  const ask=cfg.ask||provider(cfg)
  function reserve(row) {
    const attempt=randomUUID()
    db.run("UPDATE orders SET status='pending', attempt=?,started=?,revision=revision+1,provider=NULL,url=NULL,checked=0 WHERE id=? AND status IN ('draft','canceled')",attempt,now(),row.id)
  }
  async function sync(row) {
    if(row.status!=='pending'||cfg.mode==='demo') return
    if(pending.has(row.id)) return pending.get(row.id)
    // Ambiguous POSTs are retried with the same key, never beyond the safe window.
    const job=(async()=>{
      db.run('UPDATE orders SET checked=? WHERE id=?',now(),row.id)
      if(!row.provider&&(cfg.paused?.()||cfg.mode==='closed'))throw Error('Creation paused')
      if(!row.provider && now()-row.started>=20*3600000) throw Error('Manual reconciliation required')
      const p=await ask(row)
      const {status,link}=verify(row,p,cfg.shop)
      db.run(`UPDATE orders SET status=?, provider=?, url=?, paid_at=? WHERE id=? AND attempt=? AND status='pending'`,
        status,p.id,status==='pending'?(link?db.pack(row.id+':url',link):row.url):null,status==='paid'?now():null,row.id,row.attempt)
    })()
    pending.set(row.id,job)
    try {await job} finally {pending.delete(row.id)}
  }
  return {reserve,sync}
}
