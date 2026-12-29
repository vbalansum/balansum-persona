import {randomBytes,randomUUID,timingSafeEqual} from 'node:crypto'
import {schema,check,clean,phone,contact,initial} from '../public/rules.js'
import {questions} from './config.js'
import {payments} from './payment.js'
import {digest,day} from './store.js'

export class Problem extends Error {
  constructor(status,message){super(message); this.status=status}
}
function requireThat(value,status=400,msg='Проверьте введённые данные.') {
  if(!value) throw new Problem(status,msg)
}
const token=()=>randomBytes(32).toString('hex')
function validClip(c) {
  requireThat(c&&Number.isInteger(c.seconds)&&c.seconds>0&&c.seconds<=180&&typeof c.data==='string'&&c.data.length<=2000000)
  const b=Buffer.from(c.data,'base64')
  const signatures={'audio/webm':'1a45dfa3','audio/ogg':'4f676753','audio/mp4':'66747970'}
  requireThat(b.length>=16&&b.toString('base64')===c.data&&Object.hasOwn(signatures,c.type))
  const offset=c.type==='audio/mp4'?4:0
  requireThat(b.subarray(offset,offset+4).toString('hex')===signatures[c.type],400,'Формат записи не поддерживается.')
  return {data:c.data,seconds:c.seconds,type:c.type}
}
export function service(db,cfg,now=Date.now) {
  const {one,all,run,pack,unpack,transaction,separate,audit,fingerprint}=db
  const {reserve,sync}=payments(db,cfg,now)
  const demo=cfg.mode==='demo'
  const get=id=>one('SELECT * FROM orders WHERE id=?',id)
  const fields=id=>all('SELECT field FROM clips WHERE oid=? AND created>?',id,now()-30*day).map(x=>x.field)
  const payload=db.joinPayload
  const sessionUntil=key=>key?one('SELECT expires FROM sessions WHERE hash=? AND expires>?',digest(key),now())?.expires||0:0
  const isAdmin=key=>sessionUntil(key)>0
  const unavailable='Приём заказов приостановлен.'
  const conflict='Анкета изменилась в другой вкладке. Обновите страницу для загрузки сохранённой версии.'
  const current=r=>r&&((!demo&&!['draft','canceled'].includes(r.status))||r.deadline>now())
  const show=r=>{
    if(!current(r))return null
    const info={id:r.id,status:r.status,price:r.price,revision:r.revision}
    if(r.status==='draft') Object.assign(info,{d:payload(r),clips:fields(r.id),voice:!!r.voice_at,expires:r.deadline})
    if(r.status==='pending'&&r.url) info.url=unpack(r.id+':url',r.url)
    return info
  }
  function view(r){
    requireThat(current(r)&&['paid','lead'].includes(r.status)&& (r.status!=='lead'||r.deadline>now()),404,'Заказ не найден.')
    const d=payload(r),clips=fields(r.id)
    return {...show(r),d,clips,manual:!!(d.choice?.adverse?.some(n=>n>0)||d.choice?.comfort?.some(n=>n>0)),created:r.created}
  }
  function agree(b) {
    requireThat(b.revision===cfg.revision&&b.adult===true&&b.privacy===true&&b.personal===true&&b.offer===true,403,'Подтвердите актуальные условия.')
    return {revision:cfg.revision,adult:true,privacy:true,personal:true,offer:true,at:now()}
  }
  function ticket(code) {
    const key=digest(String(code||'')),issued=cfg.pilots?.[key]
    return cfg.mode==='pilot'&&issued<=now()&&issued>now()-7200000 ? key:null
  }
  async function call(action,b,ctx) {
    const {sid,admin}=ctx, set=ctx.set.bind(ctx)
    requireThat(b&&typeof b==='object'&&!Array.isArray(b))
    const owner=sid?digest(sid):null
    let r=owner?one('SELECT * FROM orders WHERE owner=?',owner):null
    if(r&&!current(r)) {db.purge(now(),demo);r=null}
    const paused=!!cfg.paused?.()
    const allowed=!paused&&(demo||(cfg.mode==='live'&&!r?.pilot)||(cfg.mode==='pilot'&&!!r?.pilot))
    if(action==='state') {
      if(!sid) set('sid',token(),86400)
      if(r?.status==='draft')audit(now(),'draft_opened',r.id,'client')
      if(r?.status==='draft'&&(unpack(r.id+':legal',r.consent).revision!==cfg.revision||(cfg.permitRequired&&!unpack(r.id+':legal',r.consent).evidence))) r={...r,status:'outdated'}
      return {mode:cfg.mode,permitRequired:!!cfg.permitRequired,open:allowed||(!paused&&!!ticket(b.code)),price:r?.price||(ticket(b.code)?10000:890000),
        order:show(r),revision:cfg.revision,leads:!paused&&cfg.leads,sample:cfg.sample,author:cfg.author,email:cfg.email,cabinet:!!cfg.admin,logged:isAdmin(admin),sessionMs:Math.max(0,sessionUntil(admin)-now())}
    }
    if(action==='begin') {
      requireThat(owner,403,'Разрешите cookie и обновите страницу.')
      if(r){
        requireThat(r.status!=='draft'||unpack(r.id+':legal',r.consent).revision===cfg.revision,409,'Редакция документов изменилась.')
        return show(r)
      }
      set('sid',sid,86400)
      const pilot=ticket(b.code)
      requireThat(!paused&&(allowed||pilot),503,unavailable)
      const consent=agree(b),id=randomUUID()
      transaction(()=>{
        if(pilot) requireThat(run('INSERT OR IGNORE INTO redeemed VALUES(?,?)',pilot,cfg.pilots[pilot]+7200000).changes===1,409,'Приглашение уже использовано.')
        if(cfg.permitRequired){
          const code=digest(typeof b.permit==='string'?b.permit.trim():'')
          const permit=one('SELECT evidence FROM permits WHERE code=? AND expires>?',code,now())
          requireThat(permit,403,'Введите действующий код от исполнителя.')
          const evidence=unpack(code+':evidence',permit.evidence)
          requireThat(evidence.revision===cfg.revision,409,'Документы обновились. Запросите новый код.')
          consent.evidence=evidence
          run('DELETE FROM permits WHERE code=?',code)
        }
        run("INSERT INTO orders(id,owner,status,price,created,deadline,payload,consent,pilot) VALUES(?,?,'draft',?,?,?,?,?,?)",
          id,owner,pilot?10000:890000,now(),now()+day,pack(id,initial()),pack(id+':legal',consent),pilot)
        audit(now(),'consent_recorded',id,'client')
      })
      return show(get(id))
    }
    if(action==='lead') {
      requireThat(!paused&&cfg.leads&&owner,403,unavailable)
      requireThat(b.personal===true&&b.revision===cfg.revision&&typeof b.name==='string'&&b.name.trim()&&b.name.length<=100&&
        typeof b.phone==='string'&&b.phone.length<=32&&phone(b.phone)&&[0,1,2].includes(b.plan))
      const id=digest(owner+':lead:'+b.plan)
      transaction(()=>{
        const data={name:b.name.trim(),phone:phone(b.phone),plan:b.plan}
        const old=get(id)
        if(old&&old.deadline>now()){
          const prior=payload(old)
          requireThat(prior.phone===data.phone&&prior.name===data.name,409,'Заявка на этот тариф уже есть. Для уточнения свяжитесь с исполнителем.')
          return
        }
        if(old)run('DELETE FROM orders WHERE id=?',id)
        run("INSERT INTO orders(id,status,price,created,deadline,payload,consent) VALUES(?,'lead',0,?,?,?,?)",
          id,now(),now()+day*7,pack(id,{}),pack(id+':legal',{at:now(),revision:cfg.revision,personal:true}))
        run('UPDATE orders SET payload=? WHERE id=?',separate(id,data),id)
        audit(now(),'lead_created',id,'client')
      })
      return {ok:true}
    }
    if(action==='login') {
      requireThat(cfg.admin&&typeof b.key==='string'&&timingSafeEqual(Buffer.from(digest(b.key)),Buffer.from(digest(cfg.admin))),403,'Неверный ключ.')
      audit(now(),'login','','admin')
      const session=token()
      run('INSERT INTO sessions VALUES(?,?)',digest(session),now()+1800000)
      set('admin',session,1800)
      return {ok:true}
    }
    if(action==='logout') {
      run('DELETE FROM sessions WHERE hash=?',digest(admin||''))
      set('admin','',0)
      return {ok:true}
    }
    if(action.startsWith('admin/')) {
      requireThat(isAdmin(admin),403,'Войдите в кабинет.')
      if(action==='admin/permit'){
        requireThat(!paused,503,unavailable)
        requireThat(cfg.permitRequired&&b.verified===true&&typeof b.ref==='string'&&/^[A-Za-z0-9_-]{6,64}$/.test(b.ref),400,'Укажите код документа из внутреннего реестра без ФИО.')
        const value=randomBytes(18).toString('base64url'),code=digest(value)
        const evidence={ref:b.ref,verifiedAt:now(),revision:cfg.revision}
        run('INSERT INTO permits VALUES(?,?,?)',code,pack(code+':evidence',evidence),now()+7200000)
        audit(now(),'permit_issued',b.ref,'admin')
        return {permit:value}
      }
      if(action==='admin/list')return all("SELECT id,status,created,price FROM orders WHERE (status='paid' AND (?=0 OR deadline>?)) OR (status='lead' AND deadline>?) ORDER BY created DESC LIMIT 100",Number(demo),now(),now())
      requireThat(typeof b.id==='string')
      r=get(b.id)
      const detail=view(r)
      if(action==='admin/item'){
        audit(now(),'record_viewed',r.id,'admin')
        return {...detail,evidence:unpack(r.id+':legal',r.consent).evidence?.ref}
      }
      if(action==='admin/finish'){
        requireThat(b.confirm===r.id)
        transaction(()=>{
          run('DELETE FROM identities WHERE oid=?',r.id)
          run('DELETE FROM clips WHERE oid=?',r.id)
          audit(now(),'service_completed_erased',r.id,'admin')
          if(r.status==='lead')run('DELETE FROM orders WHERE id=?',r.id)
          else run("UPDATE orders SET status='finished',payload=?,last_save=NULL,owner=NULL WHERE id=?",pack(r.id,{}),r.id)
        })
        return {ok:true}
      }
      requireThat(action==='admin/audio',404)
    } else {
      requireThat(r&&r.id===b.id,403,'Сеанс завершён. Обновите страницу.')
    }
    if(action==='audio'||action==='admin/audio') {
      requireThat(action==='admin/audio'||r.status==='draft',403)
      requireThat(typeof b.field==='string'&&fields(r.id).includes(b.field),404,'Запись недоступна.')
      audit(now(),'voice_playback',r.id,action==='admin/audio'?'admin':'client')
      return unpack(r.id+':'+b.field,one('SELECT blob FROM clips WHERE oid=? AND field=?',r.id,b.field).blob)
    }
    if(action==='forget') {
      requireThat(['draft','paid','canceled'].includes(r.status),409)
      if(r.status==='paid')run('UPDATE orders SET owner=NULL WHERE id=?',r.id)
      else transaction(()=>{run('DELETE FROM orders WHERE id=?',r.id);audit(now(),'client_erased',r.id,'client')})
      set('sid',token(),86400)
      return {ok:true}
    }
    if(action==='save'||action==='voice') {
      requireThat(!paused,503,unavailable)
      const tag=fingerprint(JSON.stringify([b.version,action,b.d,b.field,b.clip,b.audio]))
      const consent=unpack(r.id+':legal',r.consent)
      requireThat(consent.revision===cfg.revision&&(!cfg.permitRequired||consent.evidence),409,'Обновите согласие перед продолжением.')
      if(r.status==='draft'&&r.revision===b.version+1&&r.last_save===tag)return show(r)
      requireThat(r.status==='draft'&&b.version===r.revision,409,conflict)
      let d
      try {d=clean(questions,b.d,fields(r.id))} catch {throw new Problem(400,'Некорректная анкета.')}
      const branchChanged=payload(r).choice.route?.[0]!==d.choice.route?.[0]
      const visible=schema(questions,d,fields(r.id)).filter(x=>!x.options).map(x=>x.id)
      transaction(()=>{
        for(const field of fields(r.id)){
          if(!visible.includes(field)||(branchChanged&&['route_other','skill','episode','response','episode_add','response_add','barrier'].includes(field))){
            run('DELETE FROM clips WHERE oid=? AND field=?',r.id,field)
            audit(now(),'voice_hidden_erased',r.id,'client')
          }
        }
        if(action==='voice') {
          audit(now(),b.clip===null?'voice_deleted':'voice_saved',r.id,'client')
          requireThat(visible.includes(b.field))
          if(b.clip===null)run('DELETE FROM clips WHERE oid=? AND field=?',r.id,b.field)
          else {
            requireThat(b.audio===true,403,'Нужно отдельное согласие на запись.')
            const clip=validClip(b.clip)
            run('INSERT OR REPLACE INTO clips VALUES(?,?,?,?)',r.id,b.field,now(),pack(r.id+':'+b.field,clip))
            run('UPDATE orders SET voice_at=coalesce(voice_at,?) WHERE id=?',now(),r.id)
          }
        }
        d=clean(questions,d,fields(r.id))
        run('UPDATE orders SET revision=revision+1,last_save=?,payload=? WHERE id=?',tag,separate(r.id,d),r.id)
      })
      return show(get(r.id))
    }
    if(action==='simulate') {
      requireThat(demo&&r.status==='pending'&&['paid','canceled'].includes(b.result),403)
      run('UPDATE orders SET status=?,paid_at=? WHERE id=?',b.result,b.result==='paid'?now():null,r.id)
      return show(get(r.id))
    }
    requireThat(['checkout','status'].includes(action),404)
    if(action==='checkout'&&r.status==='canceled'&&b.retry!==true)return show(r)
    if(action==='checkout'&&['draft','canceled'].includes(r.status)) {
      requireThat(allowed,503,unavailable)
      requireThat(b.version===r.revision&&b.price===r.price&&unpack(r.id+':legal',r.consent).revision===cfg.revision,409,conflict)
      if(cfg.permitRequired)requireThat(unpack(r.id+':legal',r.consent).evidence,403,'Нужно подтверждение исполнителя.')
      const d=payload(r)
      requireThat(!Object.keys(check(questions,d,fields(r.id))).length,422,'Проверьте обязательные ответы и контакты.')
      d.contact=contact(d); d.phone=phone(d.phone)
      transaction(()=>{
        run('UPDATE orders SET payload=? WHERE id=?',separate(r.id,d),r.id)
        reserve(r)
      })
      r=get(r.id)
    }
    if(r.status==='pending') {
      try {await sync(r)} catch {return {...show(get(r.id)),uncertain:true}}
    }
    return show(get(r.id))
  }
  async function maintain(){
    db.purge(now(),demo)
    if(!demo) for(const row of all("SELECT * FROM orders WHERE status='pending' AND checked<? ORDER BY checked LIMIT 20",now()-60000)){
      try {await sync(row)} catch {console.warn('payment_verification_deferred')}
    }
  }
  return {call,maintain}
}
