import test from 'node:test'
import assert from 'node:assert/strict'
import {randomUUID,randomBytes} from 'node:crypto'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {mkdtempSync,rmSync,readFileSync} from 'node:fs'
import {day,digest,openStore} from '../lib/store.js'
import {service} from '../lib/api.js'
import {config,questions} from '../lib/config.js'
import {handler} from '../lib/http.js'
import {verify,provider} from '../lib/payment.js'
import {initial,check,clean,toggle,phone,contact} from '../public/rules.js'

const key=randomBytes(32).toString('hex')
const legal={privacy:true,adult:true,personal:true,offer:true,revision:'x'}
const sample=(route=0)=>({...initial(),name:'Тестовый клиент',phone:'8 (999) 123-45-67',method:'telegram',contact:'example',
  choice:{route:[route],comfort:[0]},text:{episode:'мысль',response:'ответ',skill:'навык',route_other:'другое'}})
const clip={type:'audio/webm',seconds:3,data:Buffer.from('1a45dfa3'+'ab'.repeat(28),'hex').toString('base64')}
const payment=(r,status='succeeded')=>({id:r.provider||randomUUID(),metadata:{order_id:r.id,attempt:r.attempt},recipient:{account_id:'42'},test:false,amount:{value:(r.price/100).toFixed(2),currency:'RUB'},paid:status==='succeeded',status})
function browser(){
  return {sid:randomUUID(),set(k,v){this[k]=v}}
}
function setup(t,opt={},file=':memory:'){
  const db=openStore(file,key,'test'),cfg={...config({}),shop:'42',revision:'x',admin:key,...opt}
  let time=Date.now()
  const ctx=browser(),svc=service(db,cfg,()=>time)
  const call=(a,b={},who=ctx)=>svc.call(a,b,who)
  const begin=(b={})=>call('begin',{...legal,...b})
  const save=(r,d=sample())=>call('save',{id:r.id,version:r.revision,d})
  const checkout=r=>call('checkout',{id:r.id,version:r.revision,price:r.price})
  const voice=(r,c=clip,changes={})=>call('voice',{id:r.id,version:r.revision,d:r.d,audio:true,field:'episode',clip:c,...changes})
  const advance=ms=>{time+=ms}
  t.after(()=>db.close())
  return {db,ctx,svc,call,begin,save,checkout,advance,voice,cfg}
}
for(let i=0;i<6;i++)test('маршрут '+('ABCDEF'[i]),()=>{
  const d=clean(questions,sample(i))
  assert.deepEqual(check(questions,d),{})
  assert.equal('skill' in d.text,i===2)
  assert.equal('route_other' in d.text,i===5)
})
test('взаимоисключение и максимум ответов',()=>{
  assert.deepEqual(toggle('comfort',[2],0),[0])
  assert.deepEqual(toggle('recall',[0,2],4),[2,4])
  assert.deepEqual(toggle('guidance',[0,1],3),[0,1])
  for(const choice of [{route:[2]},{route:[5]},{comfort:[]},{comfort:[4,1]},{guidance:[0,1,2]},{recall:[0,4]},{attention:[6]},{practice:[0,1]},{exclude:[2,2]}]){
    const d=sample();delete d.text.skill;delete d.text.route_other
    Object.assign(d.choice,choice)
    assert.ok(Object.keys(check(questions,d)).length)
  }
})
test('ограничение на воспоминания',()=>{
  const d=sample(); d.text.experience='пример';d.choice.exclude=[3];d.choice.permission=[0]
  assert.ok(check(questions,d).permission)
  d.choice.exclude=[1];assert.equal(clean(questions,d).choice.permission,undefined)
})
test('нормализация номера и мессенджеров',()=>{
  assert.equal(phone(sample().phone),'+79991234567')
  assert.equal(contact(sample()),'@example')
  for(const method of ['whatsapp','max'])assert.equal(contact({...sample(),method,contact:sample().phone}),'+79991234567')
  assert.equal(contact({...sample(),method:'vk',contact:'89800123456'}),'')
})
test('закрытые продажи не создают заказ',async t=>{
  const {begin,call}=setup(t,{mode:'closed'})
  assert.equal((await call('state')).open,false)
  await assert.rejects(begin(),{status:503})
})
test('согласия и редакция обязательны до записи',async t=>{
  const {begin,db}=setup(t)
  for(const k of Object.keys(legal))await assert.rejects(begin({[k]:false}),{status:403})
  assert.equal(db.one('SELECT count(*) n FROM orders').n,0)
})
test('одно приглашение, один клиент, срок и сумма',async t=>{
  const {call,begin,advance,checkout,save}=setup(t,{mode:'pilot',pilots:{[digest('test')]:Date.now()},ask:async r=>payment(r)})
  await assert.rejects(begin(),{status:503})
  const r=await begin({code:'test'})
  assert.equal(r.price,10000)
  await assert.rejects(call('begin',{...legal,code:'test'},browser()),{status:409})
  assert.equal((await checkout(await save(r))).status,'paid')
  advance(7200001)
  assert.equal((await call('state',{code:'test'},browser())).open,false)
})
test('потерянный ответ begin и устаревшая вкладка',async t=>{
  const {begin,save,call}=setup(t)
  const r=await begin()
  assert.equal((await begin()).id,r.id)
  await save(r)
  assert.equal((await save(r)).revision,1)
  await assert.rejects(save(r,sample(1)),{status:409})
  assert.equal((await call('state')).order.d.name,sample().name)
  assert.equal((await call('state',{},browser())).order,null)
  await assert.rejects(call('status',{id:r.id},browser()),{status:403})
})
test('невалидное содержимое и подмена цены',async t=>{
  const {begin,checkout,call,save}=setup(t)
  const r=await begin()
  await assert.rejects(checkout(r),{status:422})
  const d=sample(); d.text.episode='x'.repeat(8001)
  await assert.rejects(save(r,d),{status:400})
  const a=await save(r)
  await assert.rejects(checkout({...a,price:10000}),{status:409})
  await assert.rejects(call('admin/item',{id:r.id}),{status:403})
})
test('голос привязан к анкете и вопросу, отдельное согласие и отзыв',async t=>{
  const {begin,save,voice,call}=setup(t)
  const r=await save(await begin())
  for(const changes of [{audio:false},{field:'skill'},{clip:{...clip,seconds:181}},{clip:{...clip,type:'audio/mp4'}}])
    await assert.rejects(voice(r,clip,changes))
  const next=await voice(r),q={id:r.id,field:'episode'}
  assert.deepEqual(await call('audio',q),clip)
  await assert.rejects(call('audio',q,browser()),{status:403})
  assert.deepEqual((await voice(next,null)).clips,[])
  await assert.rejects(call('audio',q),{status:404})
})
test('смена ветки удаляет голосовой ответ',async t=>{
  const {begin,save,voice}=setup(t)
  const r=await voice(await save(await begin()))
  assert.deepEqual((await save(r,sample(2))).clips,[])
})
test('автоматическое удаление черновика и записей',async t=>{
  const {begin,save,voice,advance,svc,db}=setup(t)
  await voice(await save(await begin()))
  advance(day);await svc.maintain()
  for(const table of ['orders','clips'])assert.equal(db.one('SELECT count(*) n FROM '+table).n,0)
})
test('обрыв, повтор, конкурирующее подтверждение и фоновая сверка',async t=>{
  const attempts=[]
  const {begin,save,checkout,svc,call,advance}=setup(t,{mode:'live',ask:async r=>{
    attempts.push(r.attempt)
    if(attempts.length===1)throw Error('timeout')
    return payment(r,r.provider?'succeeded':'pending')
  }})
  const r=await save(await begin())
  assert.equal((await checkout(r)).uncertain,true)
  await Promise.all([checkout(r),checkout(r)])
  assert.equal(attempts.length,2)
  advance(61000);await svc.maintain()
  assert.equal((await call('state')).order.status,'paid')
  assert.equal(new Set(attempts).size,1)
  assert.equal((await checkout(r)).status,'paid')
  assert.equal(attempts.length,3)
  await assert.rejects(call('simulate',{id:r.id,result:'paid'}),{status:403})
})
test('неясная оплата не удаляется и не повторяется после окна идемпотентности',async t=>{
  let tries=0
  const {begin,save,checkout,svc,call,advance}=setup(t,{mode:'live',ask:async()=>{tries++;throw Error()}})
  await checkout(await save(await begin()))
  advance(day*2);await svc.maintain()
  assert.equal(tries,1);assert.equal((await call('state')).order.status,'pending')
})
test('проверка ответа провайдера',()=>{
  const r={price:890000,id:randomUUID(),attempt:randomUUID(),provider:randomUUID()},p=payment(r)
  for(const override of [{test:true},{id:randomUUID()},{paid:false},{recipient:{}},{metadata:{}},{amount:{value:'100.00',currency:'RUB'}},{amount:{value:'8900.00',currency:'USD'}},{confirmation:{confirmation_url:'https://example.org/'}}])
    assert.throws(()=>verify(r,{...p,...override},'42'))
  assert.equal(verify(r,p,'42').status,'paid')
})
test('контракт HTTP ЮKassa без реальной сети',async()=>{
  const sent=[],r={attempt:randomUUID(),price:890000,id:randomUUID()}
  const ask=provider({origin:'https://example.org',shop:'42',secret:'fake'},async(url,opt)=>{sent.push({url,opt});return Response.json({})})
  await ask(r);await ask({...r,provider:randomUUID()})
  assert.equal(sent[0].opt.headers['Idempotence-Key'],r.attempt)
  assert.equal(JSON.parse(sent[0].opt.body).confirmation.return_url,'https://example.org/persona-complete')
  assert.equal(sent[1].opt.method,undefined)
  assert.equal(sent[0].opt.redirect,'error')
})
test('кабинет, прослушивание, истечение сессии, очистка и закрытие',async t=>{
  const {call,begin,save,checkout,voice,advance,svc}=setup(t,{mode:'live',ask:async r=>payment(r)})
  const r=await voice(await save(await begin())),q={id:r.id}
  await call('login',{key})
  assert.deepEqual(await call('admin/list'),[])
  await checkout(r)
  assert.equal((await call('status',q)).status,'paid')
  assert.equal((await call('admin/list')).length,1)
  assert.deepEqual(await call('admin/audio',{...q,field:'episode'}),clip)
  advance(1800001)
  await assert.rejects(call('admin/list'),{status:403})
  advance(30*day);await svc.maintain()
  await call('login',{key})
  assert.deepEqual((await call('admin/item',q)).clips,[])
  await call('admin/finish',{...q,confirm:q.id})
  assert.deepEqual(await call('admin/list'),[])
})
test('заявки без дублей, срок хранения',async t=>{
  const {call,advance,svc}=setup(t)
  const lead={name:'Тест',phone:sample().phone,personal:true,revision:'x',plan:1}
  await call('lead',lead);await call('lead',lead);await call('login',{key})
  assert.equal((await call('admin/list')).length,1)
  advance(7*day);await svc.maintain();await call('login',{key})
  assert.equal((await call('admin/list')).length,0)
})
test('диск, перезапуск и контроль подлинности',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'persona-')),file=join(dir,'storage.sqlite')
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  const {call,save,begin,ctx,db}=setup(t,{},file)
  await save(await begin())
  assert.equal(readFileSync(file).includes(Buffer.from(sample().name)),false)
  const other=openStore(file,key,'test')
  assert.equal((await service(other,{...config({}),revision:'x'}).call('state',{},ctx)).order.d.name,sample().name)
  other.close()
  assert.throws(()=>db.unpack('x',db.pack('y',{})))
  await call('forget',{id:(await call('state')).order.id})
  assert.equal((await call('state')).order,null)
})
test('HTTP, заголовки, доступ и лимит входа',async t=>{
  const {svc,cfg}=setup(t)
  const respond=handler(svc,cfg),headers={origin:cfg.origin,'content-type':'application/json'}
  const req={ip:'local',method:'POST',path:'/api/state',headers,body:async()=>'{}'}
  const res=await respond(req)
  assert.equal(res.code,200);assert.match(res.headers['Set-Cookie'],/HttpOnly/)
  assert.match(res.headers['Content-Security-Policy'],/frame-ancestors 'none'/)
  assert.equal((await respond({...req,headers:{...headers,origin:'https://example.org'}})).code,403)
  for(const path of ['/','/persona-start','/persona','/persona-complete','/admin','/data.json','/app.js','/stage5.png','/style.css','/health'])
    assert.equal((await respond({...req,method:'GET',path})).code,200)
  assert.equal((await respond({...req,method:'GET',path:'/data/demo.sqlite'})).code,404)
  for(let i=0;i<7;i++)assert.equal((await respond({...req,path:'/api/login'})).code,i===6?429:403)
})
test('HTTP от открытия до кабинета с двумя независимыми сеансами',async t=>{
  const {svc,cfg}=setup(t)
  const respond=handler(svc,cfg)
  function client(){
    const jar={}
    return async (a,b={})=>{
      const cookie=Object.entries(jar).map(([k,v])=>k+'='+v).join('; ')
      const res=await respond({ip:'test',path:'/api/'+a,method:'POST',
        headers:{'content-type':'application/json',origin:cfg.origin,cookie},body:async()=>JSON.stringify(b)})
      assert.equal(res.code,200,a)
      if(res.headers['Set-Cookie']){
        const [k,v]=res.headers['Set-Cookie'].split(';')[0].split('=')
        jar[k]=v
      }
      return JSON.parse(res.data)
    }
  }
  const user=client(),admin=client()
  await user('state')
  const {id}=await user('begin',legal)
  await user('save',{id,version:0,d:sample()})
  assert.equal((await user('state')).order.d.text.response,'ответ')
  await user('checkout',{id,version:1,price:890000})
  await user('simulate',{id,result:'paid'})
  await admin('login',{key})
  assert.equal((await admin('admin/item',{id})).d.contact,'@example')
  assert.equal((await admin('state')).order,null)
  await admin('logout')
  assert.equal((await admin('state')).logged,false)
})
test('повтор после отмены требует явного действия и новой версии',async t=>{
  const {begin,checkout,save,call}=setup(t)
  const original=await save(await begin())
  const {id}=await checkout(original)
  const canceled=await call('simulate',{id,result:'canceled'})
  assert.equal((await checkout(original)).status,'canceled')
  await assert.rejects(call('checkout',{id,price:890000,retry:true,version:original.revision}),{status:409})
  assert.equal((await call('checkout',{id,price:890000,retry:true,version:canceled.revision})).status,'pending')
})
test('документы изменились — приём приостановлен до повторного согласия',async t=>{
  const {begin,call,cfg,save}=setup(t)
  const r=await begin()
  cfg.revision='y'
  const state=await call('state')
  assert.equal(state.order.status,'outdated')
  assert.equal(state.order.d,undefined)
  await assert.rejects(save(r),{status:409})
})
test('закрытие продаж сохраняет возможность проверки начатой оплаты',async t=>{
  const {begin,save,checkout,call,cfg}=setup(t,{mode:'live',ask:async r=>payment(r,r.provider?'succeeded':'pending')})
  const r=await checkout(await save(await begin()))
  cfg.mode='closed'
  assert.equal((await call('status',{id:r.id})).status,'paid')
})
test('неверный ключ не открывает хранилище',t=>{
  const dir=mkdtempSync(join(tmpdir(),'persona-')),file=join(dir,'storage.sqlite')
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  openStore(file,key,'test').close()
  assert.throws(()=>openStore(file,randomBytes(32).toString('hex'),'test'),/mismatch/)
})
test('удаление черновика не позволяет заново использовать приглашение',async t=>{
  const {call,begin}=setup(t,{mode:'pilot',pilots:{[digest('once')]:Date.now()}})
  const {id}=await begin({code:'once'})
  await call('forget',{id})
  await assert.rejects(begin({code:'once'}),{status:409})
})
test('подтверждение документа одноразовое, приватное и ограничено по времени',async t=>{
  const {call,begin,db,advance}=setup(t,{mode:'live',permitRequired:true})
  const data={ref:'DOC_0000001',verified:true}
  await assert.rejects(begin(),{status:403})
  await assert.rejects(call('admin/permit',data),{status:403})
  const staff=browser()
  await call('login',{key},staff)
  await assert.rejects(call('admin/permit',{...data,verified:false},staff),{status:400})
  const {permit}=await call('admin/permit',data,staff)
  const expiring=await call('admin/permit',{...data,ref:'DOC_0000002'},staff)
  const r=await begin({permit})
  await assert.rejects(call('begin',{...legal,permit},browser()),{status:403})
  assert.equal(db.unpack(r.id+':legal',db.one('SELECT consent FROM orders WHERE id=?',r.id).consent).evidence.ref,data.ref)
  assert.ok(!JSON.stringify(await call('state')).includes(data.ref))
  advance(7200001)
  await assert.rejects(call('begin',{...legal,permit:expiring.permit},browser()),{status:403})
})
test('разделение контактов и ответов, журнал и окончательное удаление',async t=>{
  const {db,begin,save,voice,checkout,call}=setup(t,{mode:'live',ask:async r=>payment(r)})
  const r=await voice(await save(await begin()))
  const row=db.one('SELECT * FROM orders WHERE id=?',r.id)
  const answers=db.unpack(r.id,row.payload)
  assert.equal(answers.text.response,'ответ')
  for(const k of ['phone','contact','method','name'])assert.ok(!Object.hasOwn(answers,k))
  const record=db.one('SELECT cipher FROM identities WHERE oid=?',r.id)
  assert.throws(()=>db.unpack(r.id+':contact',record.cipher))
  assert.equal(db.joinPayload(row).phone,sample().phone)
  await checkout(r)
  const staff=browser()
  await call('login',{key},staff)
  await call('admin/item',{id:r.id},staff)
  await call('admin/audio',{id:r.id,field:'episode'},staff)
  await call('admin/finish',{id:r.id,confirm:r.id},staff)
  const audit=db.all('SELECT * FROM audit')
  for(const event of ['record_viewed','voice_playback','service_completed_erased'])assert.ok(audit.some(v=>v.event===event))
  for(const secret of [r.id,clip.data,sample().phone,sample().name,sample().text.episode])assert.ok(!JSON.stringify(audit).includes(secret))
  for(const table of ['identities','clips'])assert.equal(db.one('SELECT count(*) n FROM '+table).n,0)
  assert.deepEqual(db.joinPayload(db.one('SELECT * FROM orders WHERE id=?',r.id)),{})
})
test('пауза блокирует новые операции и не блокирует сверку существующего платежа',async t=>{
  let paused=false
  const {begin,call,save,checkout}=setup(t,{mode:'live',paused:()=>paused,ask:async r=>payment(r,r.provider?'succeeded':'pending')})
  const r=await checkout(await save(await begin()))
  paused=true
  assert.equal((await call('state',{},browser())).open,false)
  await assert.rejects(call('begin',legal,browser()),{status:503})
  assert.equal((await call('status',{id:r.id})).status,'paid')
})
test('все тестовые заказы отключаются по истечении срока, включая тестовую оплату',async t=>{
  const {begin,save,voice,checkout,call,advance,svc,db}=setup(t)
  const {id}=await checkout(await voice(await save(await begin())))
  await call('simulate',{id,result:'paid'})
  advance(day)
  await svc.maintain()
  for(const table of ['orders','clips','identities'])assert.equal(db.one('SELECT count(*) n FROM '+table).n,0)
})
test('изменение уже отправленной заявки не выдаётся за успешную запись',async t=>{
  const {call}=setup(t)
  const data={name:'Тест',phone:sample().phone,personal:true,revision:'x',plan:1}
  await call('lead',data)
  await assert.rejects(call('lead',{...data,name:'Другое имя'}),{status:409})
})
test('восстановление сохранённой анкеты вместе с аудио и отдельным ключом контактов',async t=>{
  const {backup}=await import('node:sqlite')
  const dir=mkdtempSync(join(tmpdir(),'persona-backup-'))
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  const file=join(dir,'original.sqlite'),dest=join(dir,'copy.sqlite')
  const second=randomBytes(32).toString('hex'),cfg={...config({}),revision:'x'}
  const db=openStore(file,key,'test',second),client=browser()
  const api=service(db,cfg)
  const {id}=await api.call('begin',legal,client)
  await api.call('voice',{id,d:sample(),field:'episode',clip,audio:true,version:0},client)
  db.close()
  const {DatabaseSync}=await import('node:sqlite')
  const raw=new DatabaseSync(file,{readOnly:true})
  await backup(raw,dest)
  raw.close()
  for(const text of [sample().phone,sample().name,sample().text.episode,clip.data])assert.equal(readFileSync(dest).includes(Buffer.from(text)),false)
  assert.throws(()=>openStore(dest,key,'test',randomBytes(32).toString('hex')),/CONTACT_KEY/)
  const restored=openStore(dest,key,'test',second)
  const api2=service(restored,cfg)
  const state=await api2.call('state',{},client)
  assert.equal(state.order.d.name,sample().name)
  assert.equal(state.order.d.text.response,sample().text.response)
  assert.deepEqual(await api2.call('audio',{id,field:'episode'},client),clip)
  await assert.rejects(api2.call('audio',{id,field:'episode'},browser()),{status:403})
  restored.close()
})
test('HTTP и SQLite — согласие, потеря ответа ЮKassa, перезапуск, оплата, кабинет и удаление',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'persona-restart-')),file=join(dir,'db.sqlite')
  const contactKey=randomBytes(32).toString('hex'),adminKey=randomBytes(32).toString('hex')
  const origin='https://test.example',seen=[],providerId=randomUUID()
  const cfg={...config({}),origin,mode:'live',permitRequired:true,admin:adminKey,shop:'42',revision:'x',
    ask:provider({shop:'42',secret:'test',origin},async(url,opt)=>{
      if(opt.method==='POST'){
        const body=JSON.parse(opt.body)
        assert.equal(body.amount.value,'8900.00')
        assert.equal(body.confirmation.return_url,origin+'/persona-complete')
        assert.ok(!opt.body.includes(sample().name))
        seen.push([opt.headers['Idempotence-Key'],body.metadata])
        if(seen.length===1)throw Error('ответ потерян')
        return Response.json({...payment({id:body.metadata.order_id,attempt:body.metadata.attempt,provider:providerId,price:890000},'pending'),
          confirmation:{confirmation_url:'https://yoomoney.ru/checkout'}})
      }
      assert.ok(url.endsWith('/'+providerId))
      return Response.json(payment({id:seen[0][1].order_id,attempt:seen[0][0],provider:providerId,price:890000}))
    })}
  let db,api,http,now=Date.now()
  function start(){
    db=openStore(file,key,'production',contactKey)
    api=service(db,cfg,()=>now);http=handler(api,cfg)
  }
  t.after(()=>{db.close();rmSync(dir,{recursive:true,force:true})})
  start()
  function session(){
    let cookie=''
    return async(action,b={},code=200)=>{
      const res=await http({method:'POST',path:'/api/'+action,headers:{cookie,origin,'content-type':'application/json'},ip:'127.0.0.1',body:async()=>JSON.stringify(b)})
      assert.equal(res.code,code,action)
      if(res.headers['Set-Cookie'])cookie=res.headers['Set-Cookie'].split(';')[0]
      return JSON.parse(res.data)
    }
  }
  const staff=session(),user=session()
  await staff('login',{key:adminKey})
  const {permit}=await staff('admin/permit',{ref:'REG_001',verified:true})
  assert.ok((await user('state')).permitRequired)
  const {id}=await user('begin',{...legal,permit})
  const r=await user('save',{id,version:0,d:sample()})
  assert.ok((await user('checkout',{id,version:r.revision,price:r.price})).uncertain)
  db.close();start()
  now+=61000;await api.maintain()
  assert.equal(seen.length,2);assert.deepEqual(seen[0],seen[1])
  assert.equal((await user('state')).order.url,'https://yoomoney.ru/checkout')
  assert.equal((await staff('admin/list')).length,0)
  await user('simulate',{id,result:'paid'},403)
  now+=61000;await api.maintain()
  assert.equal((await user('state')).order.status,'paid')
  assert.equal((await staff('admin/item',{id})).evidence,'REG_001')
  await staff('admin/finish',{id,confirm:id})
  assert.equal((await staff('admin/list')).length,0)
  assert.equal((await user('state')).order,null)
  assert.equal(seen.length,2)
})
