import {initial,channels,phone,schema,check,toggle,single,clean,stages} from './rules.js'
import {startPage,landing,header,footer,esc,money,link} from './landing.js'
import {recorder,playback,release} from './recorder.js'

const $=s=>document.querySelector(s)
const main=$('#app'),dialog=$('#modal'),message=$('#notice')
const offline=!!globalThis.DEMO
let info,order,d,questions,content,docs,route,timer,noticeTimer,queue=Promise.resolve(),dirty=0,saved=0,busy=false
let pilot=location.hash.startsWith('#pilot=')?location.hash.slice(7):''
if(pilot)history.replaceState(null,'',location.pathname+'#start')
const demo=()=>info.mode==='demo'
const count=()=>order?.clips||[]
const page=(body,cls='')=>`<section class="panel ${cls}">${body}</section>`
const button=(id,t,css='')=>`<button type="button" data-act="${id}" class="${css}">${t}</button>`
const docLink=(k,t)=>`<button type="button" class="inline" data-act="doc:${k}">${t}</button>`
const box=(id,t)=>`<label class="opt"><input id="${id}" type="checkbox" required><span>${t}</span></label>`
const input=(id,label,type,max,value='',placeholder='')=>`<label class="field" id="row-${id}">${label}<input type="${type}" id="${id}" value="${esc(value)}" maxlength="${max}" placeholder="${esc(placeholder)}" autocomplete="off" required></label>`
const docBody=k=>(demo()?'<p class="warning">Демонстрационная копия. Реквизиты скрыты.</p>':'')+docs[k].map(([tag,t])=>`<${tag}>${esc(t)}</${tag}>`).join('')
function notify(t){
  clearTimeout(noticeTimer)
  message.textContent=t;message.hidden=false
  noticeTimer=setTimeout(()=>message.hidden=true,7000)
}
async function api(action,b={}){
  if(offline)return globalThis.DEMO.call(action,b)
  let res,json
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),20000)
  try{
    res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b),signal:controller.signal})
    json=await res.json()
  }catch{throw Object.assign(Error('Нет ответа сервера. Проверьте сеть и повторите. Не закрывайте вкладку.'),{uncertain:true})}
  finally{clearTimeout(timeout)}
  if(!res.ok)throw Error(json.error||'Запрос не выполнен.')
  return json
}
function syncNote(t){
  const node=$('#sync')
  if(node)node.textContent=t
}
// First replay an unacknowledged write, byte for byte, before newer edits.
let unconfirmed
async function transmit(write){
  let next
  try{next=await api(write.action,write.body)}
  catch(e){unconfirmed=e.uncertain?write:null;throw e}
  unconfirmed=null
  order=next;saved=write.version
  if(dirty===saved)d=next.d
}
function save(extra){
  clearTimeout(timer)
  const version=dirty
  const copy=JSON.parse(JSON.stringify(d))
  const run=async()=>{
    if(!order||order.status!=='draft')return
    if(unconfirmed&&unconfirmed.body.id===order.id)await transmit(unconfirmed)
    if(!extra&&saved===version){syncNote(offline?'Демо · только в этой вкладке':'Черновик сохранён');return}
    syncNote('Сохранение…')
    await transmit({action:extra?'voice':'save',body:{id:order.id,version:order.revision,d:copy,...extra},version})
    syncNote(dirty===saved?(offline?'Демо · только в этой вкладке':'Черновик сохранён'):'Сохранение…')
  }
  queue=queue.catch(()=>{}).then(run)
  return queue
}
function changed(){
  dirty++
  syncNote('Есть изменения')
  clearTimeout(timer)
  timer=setTimeout(()=>save().catch(e=>{syncNote('Не сохранено. Нажмите «Сохранить».');notify(e.message)}),650)
}
window.addEventListener('beforeunload',e=>{if((dirty!==saved||unconfirmed)&&!offline){e.preventDefault();e.returnValue=''}})
window.addEventListener('online',()=>{if(dirty!==saved)save().catch(e=>notify(e.message))})
let expireAdmin
function maskAdmin(){
  if(route==='admin'){
    release(main)
    main.innerHTML=page(button('refresh','Открыть кабинет'))
  }
}
document.addEventListener('visibilitychange',()=>{
  if(document.hidden&&dirty!==saved)save().catch(()=>{})
  if(document.hidden)maskAdmin()
})
function agree(){
  return page(`${link('start','К этапам заказа')}<h1>Ваша персональная аудиопрактика</h1>
  <p>Вспомните одну ситуацию, в которой вам пригодилась бы практика. На её примере мы разберёмся, что происходит сейчас и как вам хотелось бы действовать.</p>
  <p>Можно написать несколько слов или записать голосовой ответ. Если трудно начать, нажмите «Помочь сформулировать ответ». Подсказки можно использовать выборочно.</p>
  <p>Обязательные вопросы отмечены текстом. Личные подробности можно опустить.</p>
  ${demo()?'<p class="warning">Демо без списаний. Используйте вымышленные данные. '+(offline?'После перезагрузки ответы исчезнут.':'Черновик хранится на тестовом сервере до суток.')+'</p>':'<p>Черновик доступен в этом браузере до 24 часов. На общем устройстве удалите его после работы.</p>'}
  <form id="agree">
  ${info.permitRequired?'<p>Перед заполнением получите у исполнителя код после оформления отдельного письменного согласия на обработку сведений о здоровье. '+(info.leads?link('request0','Связаться с исполнителем'):'Связь — по адресу внизу страницы.')+'</p>'+input('permit','Код от исполнителя','text',64):''}
  ${box('privacy','Я ознакомился(-ась) с '+docLink('privacy','политикой обработки персональных данных')+'.')}
  ${box('personal','Даю '+docLink('consent','согласие на обработку персональных данных')+'.')}
  ${box('adult','Принимаю условия '+docLink('offer','публичной оферты')+' и подтверждаю, что соответствую требованиям к заказчику (п. 1.1: для совершеннолетних дееспособных клиентов).')}
  <p>Не сообщайте сведения о здоровье, диагнозах, лечении или других людях.</p>
  <button type="button" data-act="begin">Начать заполнение</button></form>`)
}
function voice(id,admin=''){
  return `<div class="voice">${admin||count().includes(id)?
    button('listen:'+id+':'+admin,'Прослушать','quiet')+`<audio hidden controls id="audio-${id}"></audio>`+(admin?'':button('remove:'+id,'Удалить запись','quiet')):''}
    ${admin?'':button('record:'+id,count().includes(id)?'Перезаписать':'Ответить голосом','quiet')}</div>`
}
// Explicit buttons work even when a preview suppresses native label activation.
function option(id,value,text,selected,radio,tabStop){
  const role=radio?'radio':'checkbox'
  return `<button type="button" class="opt answer" role="${role}" aria-checked="${selected}"
    data-choice="${id}" value="${value}" tabindex="${tabStop?0:-1}"><span class="mark" aria-hidden="true"></span><span>${esc(text)}</span></button>`
}
function group(row){
  const {id,options,title,hints,required}=row
  const optional=id.endsWith('_add')||id==='support'
  const help=hints?.length?`<details><summary>Помочь сформулировать ответ</summary>${hints.map(t=>`<p>${esc(t)}</p>`).join('')}</details>`:''
  const radio=single.includes(id),values=d.choice[id]||[]
  const firstOption=id==='permission'&&d.choice.exclude?.includes(3)?1:0
  const controls=options?options.map((text,i)=>{
    if(id==='permission'&&i===0&&d.choice.exclude?.includes(3))return ''
    return option(id,i,text,values.includes(i),radio,!radio||i===(values[0]??firstOption))
  }).join(''):`${help}<textarea aria-label="${esc(title)}" maxlength="8000" data-field="${id}" rows="3" placeholder="Ваш ответ">${esc(d.text[id])}</textarea>${voice(id)}`
  const q=`<fieldset id="row-${id}" ${radio?'role="radiogroup"':''} aria-labelledby="title-${id}"><legend id="title-${id}">${esc(title)}</legend>${required?'<small>Обязательный вопрос</small>':''}${id==='guidance'?'<small>Выберите до двух вариантов.</small>':''}${controls}</fieldset>`
  return optional?`<details ${d.text[id]||count().includes(id)?'open':''}><summary>${id==='support'?'Добавить, что ещё мне помогает':'Дополнить'}</summary>${q}</details>`:q
}
function contacts(){
  const opts=Object.entries(channels).map(([k,t],i)=>option('method',k,t,d.method===k,true,d.method?d.method===k:i===0)).join('')
  const label={max:'Телефон MAX',vk:'Имя пользователя ВКонтакте',telegram:'Телефон или ник Telegram'}[d.method]
  return `<fieldset id="row-method" role="radiogroup" aria-labelledby="title-method"><legend id="title-method">В каком мессенджере вам удобнее связаться?</legend>${opts}</fieldset>
    ${label?input('contact',label,'text',160,d.contact):''}
    <p>После подтверждения отправки и оплаты ваши ответы поступят в обработку, и мы свяжемся с вами.</p>
    ${info.leads?link('request1','Перейти к консультации с психологом'):''}`
}
function brief(){
  const n=d.step
  const top=`<div class="bar">${link('start','К этапам заказа')}<small id="sync" role="status">${offline?'Демо · только в этой вкладке':dirty!==saved?'Есть изменения':'Черновик сохранён'}</small></div>
    <div class="progress">${stages.slice(0,5).map((_,i)=>`<i class="${i<=n?'on':''}"></i>`).join('')}</div>
    <small>${n===5?'Бриф заполнен':'Шаг '+(n+1)+' из 5'}</small><h1>${stages[n]}</h1>`
  const identity=input('name','Как к вам обращаться?','text',100,d.name,'Ваше имя')+input('phone','Ваш номер телефона','tel',32,d.phone,'+7 999 123-45-67')
  const rows=schema(questions,d,count()).filter(x=>x.step===n)
  const groups=n===0?group(rows[0])+'<div id="branch-fields" aria-live="polite">'+rows.slice(1).map(group).join('')+'</div>':rows.map(group).join('')
  return page(top+`<form id="brief-form" novalidate>
    ${n===0?identity:''}${n===1?`<details><summary>Мой пример</summary><p>${esc(d.text.episode)}</p>${count().includes('episode')?voice('episode'):''}</details>`:''}
    ${n===4?'<p>Вы можете ответить без подробностей. Если вам удобнее обсудить этот вопрос лично, просто отметьте это.</p>':''}
    ${n===5?contacts():groups}<div class="bar">${n?button('back','Назад','quiet'):''}
    <button type="button" data-act="next">${n===5?(demo()?'Тестовая оплата':'Подтвердить и перейти к оплате')+' · '+money(order.price):n===4?'Выбрать способ связи':'Продолжить'}</button></div></form>
    <div class="bar secondary">${button('save','Сохранить','quiet')}${button('forget','Удалить черновик','quiet')}</div>`)
}
function complete(){
  const s=order?.status
  if(!s||s==='draft')return page('<h1>Оплата не подтверждена</h1>'+link('start','К этапам заказа','btn'))
  if(s==='outdated')return page('<h1>Документы обновлены</h1><p>Удалите старый черновик и ознакомьтесь с новой редакцией.</p>'+button('forget','Удалить черновик'))
  const title={pending:'Ожидаем оплату',canceled:'Платёж отменён',paid:demo()?'Демо завершено':'Оплата подтверждена'}[s]
  return page(`<h1>${title}</h1><p>${money(order.price)} · ${demo()?'Демонстрация без списания денег':'ЮKassa'}</p>
    ${s==='paid'?'<p>'+(demo()?'Это тестовый заказ. Деньги не списаны.':'Спасибо! Бриф поступил в обработку. Мы свяжемся с вами.')+'</p>'+button('forget',demo()?'Пройти заново':'Завершить сеанс'):''}
    ${s==='canceled'&&info.open?button('retry','Повторить оплату'):''}
    ${s==='canceled'?button('forget','Удалить анкету','quiet'):''}
    ${s==='pending'?`<p>${order.uncertain?'Сервер пока не смог подтвердить результат. Повторите проверку позже.':'Бриф сохранён. Оплата пока не подтверждена.'}</p>
    <div class="bar">${demo()?button('simulate','Подтвердить тестовую оплату')+button('cancel','Отменить платёж','quiet'):
    order.url?`<a class="btn" rel="noreferrer" href="${esc(order.url)}">Перейти к оплате</a>`:''}
    ${button('status','Проверить статус оплаты','quiet')}</div>`:''}`)
}
function requestForm(i){
  if(!info.leads)return page('<h1>Приём заявок приостановлен</h1>'+link('start','К этапам заказа'))
  return page(`${link('plans','К тарифам')}<h1>${content.tariffs[[2,11,20][i]]}</h1>
    <p>${demo()?'Демо. Введите вымышленные контакты.':content.tariffs[28]}</p>
    <form id="lead">${input('leadName','Имя','text',100)}${input('leadPhone','Телефон','tel',32)}
    ${box('leadConsent','Даю '+docLink('consent','согласие на обработку персональных данных')+'. '+docLink('privacy','Политика конфиденциальности'))}
    <button type="button" data-act="lead">Отправить заявку</button></form>`)
}
async function cabinet(){
  if(!info.logged)return page(`<h1>Кабинет</h1><form id="login">${input('key','Ключ доступа','password',256)}<button>Войти</button></form>`)
  const rows=await api('admin/list')
  const grant=info.permitRequired?`<details><summary>Выдать код для брифа</summary>
    <form id="permit-form">${input('reference','Номер документа в реестре без имени и телефона','text',64)}
      ${box('verified','Я проверил отдельное письменное согласие клиента, в том числе на сведения о здоровье.')}
      <button>Получить одноразовый код</button>
    </form><p id="permit-result" role="status"></p></details>`:''
  return page(`<h1>Заказы и заявки</h1>${button('logout','Выйти','quiet')}${grant}<form id="lookup">${input('lookupId','Номер заказа','text',64)}<button>Найти</button></form>
  ${rows.length?rows.map(x=>button('item:'+x.id,new Date(x.created).toLocaleString('ru')+' · '+(x.status==='lead'?'Заявка':money(x.price))+' · '+x.id.slice(0,8),'opt')).join(''):'<p>Нет оплаченных заказов и заявок.</p>'}`)
}
function detailsView(data){
  const v=data.d
  const body=data.status==='lead'?esc(content.tariffs[[2,11,20][v.plan]]):schema(questions,v,data.clips).map(({title,id,options})=>{
    const value=options?v.choice[id]?.map(n=>options[n]).join(' '):v.text[id]
    if(!value&&!data.clips.includes(id))return ''
    return `<h3>${esc(title)}</h3><p>${esc(value)}</p>${data.clips.includes(id)?voice(id,data.id):''}`
  }).join('')
  return page(`${button('refresh','К списку','quiet')}<h1>${esc(v.name)}</h1><p>${esc(data.id)}</p>${data.evidence?`<p>Документ в реестре — ${esc(data.evidence)}</p>`:''}
    <p>${esc(v.phone)} · ${esc(channels[v.method])} ${esc(v.contact)}</p>${data.manual?'<strong>Требуется личное обсуждение</strong>':''}
    ${body}${button('finish:'+data.id,'Завершить и удалить данные анкеты','quiet')}`)
}
async function refresh(){
  info=await api('state',{code:pilot})
  clearTimeout(expireAdmin)
  if(info.logged)expireAdmin=setTimeout(maskAdmin,info.sessionMs)
  order=info.order;d=order?.d;dirty=saved=0;unconfirmed=null
}
let generation=0
async function render(scroll=true){
  const run=++generation
  route=(offline?route:location.hash.slice(1))||({'/persona':'persona','/persona-complete':'complete','/admin':'admin','/offer':'offer','/privacy':'privacy','/consent':'consent'}[location.pathname]||'start')
  if(dialog.open)dialog.close()
  $('#head').innerHTML=header(demo(),offline);$('#foot').innerHTML=footer(info,offline)
  let html
  if(['persona','plans','faq'].includes(route))html=landing(content,info)
  else if(['privacy','offer','consent'].includes(route))html=page(docBody(route))
  else if(route==='admin'&&!offline)html=await cabinet()
  else if(/^request[012]$/.test(route))html=requestForm(Number(route.at(-1)))
  else if(['agree','brief'].includes(route)&&order?.status==='draft')html=brief()
  else if(route==='complete'||(['agree','brief'].includes(route)&&order))html=complete()
  else if(['agree','brief'].includes(route)&&info.open)html=agree()
  else html=startPage(content,info,order)
  if(run!==generation)return
  if(route==='admin'&&document.hidden)return maskAdmin()
  release(main);main.innerHTML=html
  if(scroll){main.focus({preventScroll:true});window.scrollTo(0,0);if(['plans','faq'].includes(route))$('#'+route)?.scrollIntoView()}
}
function go(to){
  if(offline){route=to;return render()}
  if(location.hash==='#'+to)return render()
  location.hash=to
}
function askUser(text,yes){
  return new Promise(resolve=>{
    dialog.innerHTML=`<h2 id="modalTitle">Подтверждение</h2><p>${esc(text)}</p><div class="bar"><button type="button" id="no" class="quiet">Отмена</button><button type="button" id="yes">${esc(yes)}</button></div>`
    let accepted=false
    dialog.addEventListener('close',()=>resolve(accepted),{once:true})
    $('#no').onclick=()=>dialog.close()
    $('#yes').onclick=()=>{accepted=true;dialog.close()}
    dialog.showModal()
  })
}
function report(errors){
  for(const [id,msg] of Object.entries(errors)){
    const row=$('#row-'+id)
    if(!row)continue
    const el=document.createElement('p');el.textContent=msg;el.className='error';el.setAttribute('role','alert');row.append(el)
  }
  const first=$('.error')
  if(first){first.parentElement.querySelector('input,textarea,button.answer')?.focus();first.scrollIntoView({block:'center'})}
}
async function submit(id){
  if(id==='agree'){
    if(!['privacy','personal','adult'].every(k=>$('#'+k).checked))return notify('Подтвердите все три пункта.')
    order=await api('begin',{revision:info.revision,code:pilot,permit:$('#permit')?.value.trim(),privacy:$('#privacy').checked,personal:$('#personal').checked,adult:$('#adult').checked,offer:$('#adult').checked})
    pilot='';d=order.d;return go('brief')
  }
  if(id==='lead'){
    if(!$('#leadName').value.trim()||!$('#leadConsent').checked)return notify('Укажите имя и подтвердите согласие.')
    const tel=$('#leadPhone').value
    if(!phone(tel))return notify('Проверьте телефон.')
    await api('lead',{name:$('#leadName').value,phone:tel,personal:$('#leadConsent').checked,revision:info.revision,plan:Number(route.at(-1))})
    main.innerHTML=page('<h1>'+(demo()?'Демо завершено':'Заявка принята')+'</h1>'+link('start','К этапам заказа','btn'));return
  }
  if(id==='login'){await api('login',{key:$('#key').value});info.logged=true;clearTimeout(expireAdmin);expireAdmin=setTimeout(maskAdmin,1800000);return render()}
  if(id==='permit-form'){
    const outcome=await api('admin/permit',{verified:$('#verified').checked,ref:$('#reference').value.trim()})
    $('#permit-form').reset()
    $('#permit-result').textContent='Передайте лично клиенту. Срок действия 2 часа. Код '+outcome.permit
    return
  }
  if(id==='lookup')return act('item:'+$('#lookupId').value.trim())
  const before=JSON.stringify(d)
  readTextFields()
  if(JSON.stringify(d)!==before)changed()
  main.querySelectorAll('.error').forEach(el=>el.remove())
  const errors=check(questions,d,count(),d.step===5?null:d.step)
  if(Object.keys(errors).length){
    if(d.step===5){
      const key=Object.keys(errors)[0]
      d.step=['method','contact'].includes(key)?5:schema(questions,d,count()).find(x=>x.id===key)?.step||0
      await render()
    }
    return report(errors)
  }
  if(d.step<5){d.step++;changed();await render();save().catch(e=>notify(e.message));return}
  const currentForm=$('#brief-form')
  currentForm.inert=true
  try {await save();return await act('retry')} finally {currentForm.inert=false}
}
async function act(name){
  const [action,id,admin]=name.split(':')
  if(action==='lead')return submit('lead')
  if(action==='begin')return submit('agree')
  if(action==='next')return submit('brief-form')
  if(action==='doc'){
    dialog.innerHTML=`<h2 id="modalTitle">Документы</h2>${button('close','Закрыть','quiet')}${docBody(id)}${button('close','Закрыть')}`
    dialog.showModal();dialog.scrollTop=0;return
  }
  if(action==='close')return dialog.close()
  if(action==='refresh') {if(dirty!==saved)await save();await refresh();return render()}
  if(action==='save'){readTextFields();changed();await save();return notify(offline?'Ответы доступны до перезагрузки.':'Черновик сохранён.')}
  if(action==='back'){readTextFields();d.step--;changed();return render()}
  if(action==='forget'){
    if(order.status!=='paid'&&!await askUser('Удалить анкету и голосовые ответы без возможности восстановления?','Удалить'))return
    clearTimeout(timer);await queue.catch(()=>{})
    await api('forget',{id:order.id});await refresh();return go('start')
  }
  if(action==='record'){
    readTextFields()
    return recorder(dialog,async clip=>{await save({field:id,clip,audio:true});await render(false)})
  }
  if(action==='remove'){readTextFields();await save({field:id,clip:null});return render(false)}
  if(action==='listen'){
    const clip=await api(admin?'admin/audio':'audio',{id:admin||order.id,field:id})
    const audio=$('#audio-'+id)
    if(audio.src)URL.revokeObjectURL(audio.src)
    playback(audio,clip);await audio.play().catch(()=>{});return
  }
  if(action==='item'){const item=await api('admin/item',{id});if(route!=='admin'||document.hidden)return;release(main);main.innerHTML=detailsView(item);window.scrollTo(0,0);return}
  if(action==='finish'){
    if(!await askUser('Завершить работу и безвозвратно удалить контакты, ответы и записи?','Завершить'))return
    await api('admin/finish',{id,confirm:id});return render()
  }
  if(action==='logout'){await api('logout');info.logged=false;return render()}
  if(['retry','status','simulate','cancel'].includes(action)){
    const method=action==='retry'?'checkout':action==='status'?'status':'simulate'
    try {
      order=await api(method,{id:order.id,version:order.revision,price:order.price,retry:order.status==='canceled',result:action==='simulate'?'paid':'canceled'})
    }catch(e){
      if(method==='checkout'){
        const state=await api('state')
        if(state.order?.id===order.id&&state.order.status!=='draft')order=state.order
        else throw e
      }else throw e
    }
    return go('complete')
  }
}
async function safe(fn){
  if(busy)return
  busy=true;message.hidden=true
  const form=main.querySelector('form')
  if(form)form.setAttribute('aria-busy','true')
  try{await fn()}catch(e){
    if(route==='admin'&&e.message==='Войдите в кабинет.'){info.logged=false;await render()}
    notify(e.message)
  }finally{busy=false;if(form)form.removeAttribute('aria-busy')}
}
document.addEventListener('click',e=>{
  const btn=e.target.closest('[data-act]')
  if(btn){e.preventDefault();return safe(()=>act(btn.dataset.act))}
  if(offline){
    const local=e.target.closest('a[href^="#"]')
    if(local){
      e.preventDefault()
      const page=local.getAttribute('href').slice(1)
      return safe(async()=>{if(dirty!==saved)await save();return go(page)})
    }
  }
})
main.addEventListener('submit',e=>{e.preventDefault();return safe(()=>submit(e.target.id))})
main.addEventListener('input',({target:t})=>{
  if(!t.closest('#brief-form'))return
  if(t.dataset.field)d.text[t.dataset.field]=t.value
  else if(['name','phone','contact'].includes(t.id))d[t.id]=t.value
  else return
  changed()
})
const branchKeys=['route_other','skill','episode','response','barrier','episode_add','response_add']
function readTextFields(){
  const form=$('#brief-form')
  if(!form)return
  for(const t of form.querySelectorAll('input,textarea')){
    if(t.dataset.field)d.text[t.dataset.field]=t.value
    else if(['name','phone','contact'].includes(t.id))d[t.id]=t.value
  }
}
async function choose(btn){
  const id=btn.dataset.choice,value=btn.value
  readTextFields()
  if(id==='method'){
    if(d.method===value)return
    d.method=value;d.contact=''
  }else{
    const n=Number(value),v=d.choice[id]||[]
    if(single.includes(id)&&v[0]===n)return
    if(id==='route'&&v.length){
      const filled=branchKeys.some(k=>d.text[k]?.trim()||count().includes(k))
      if(filled&&!await askUser('Смена запроса очистит ответы о выбранной ситуации. Продолжить?','Сменить запрос'))return
      for(const k of branchKeys)delete d.text[k]
      order.clips=count().filter(k=>!branchKeys.includes(k))
    }
    d.choice[id]=toggle(id,v,n)
    if(id==='guidance'&&d.choice[id]===v)return notify('Выберите до двух вариантов.')
    if(id==='exclude'&&d.choice.exclude.includes(3)&&d.choice.permission?.includes(0))d.choice.permission=[]
  }
  d=clean(questions,d,count())
  changed()
  if(id==='route'){
    // Keep the selected control, keyboard focus and contact fields in place.
    const groupEl=$('#row-route'),fields=$('#branch-fields')
    for(const item of groupEl.querySelectorAll('button[data-choice]')){
      const on=item.value===value
      item.setAttribute('aria-checked',String(on))
      item.tabIndex=on?0:-1
    }
    groupEl.querySelector('.error')?.remove()
    release(fields)
    fields.innerHTML=schema(questions,d,count()).filter(x=>x.step===0&&x.id!=='route').map(group).join('')
    return
  }
  await render(false)
  main.querySelector('button[data-choice="'+id+'"][value="'+value+'"]')?.focus({preventScroll:true})
}
main.addEventListener('click',e=>{
  const btn=e.target.closest('button[data-choice]')
  if(!btn)return
  e.preventDefault()
  return safe(()=>choose(btn))
})
main.addEventListener('keydown',e=>{
  const btn=e.target.closest('button[role="radio"]')
  if(!btn||!['ArrowUp','ArrowLeft','ArrowDown','ArrowRight','Home','End'].includes(e.key))return
  e.preventDefault()
  const options=[...btn.closest('fieldset').querySelectorAll('button[role="radio"]')]
  const delta=['ArrowUp','ArrowLeft'].includes(e.key)?-1:1
  const i=e.key==='Home'?0:e.key==='End'?options.length-1:(options.indexOf(btn)+delta+options.length)%options.length
  options[i].focus()
  options[i].click()
})
window.addEventListener('hashchange',async()=>{
  if(offline)return
  try{
    if(dirty!==saved)await save()
    await render()
  }catch(e){notify(e.message)}
})
window.addEventListener('pageshow',e=>{if(e.persisted&&!offline&&dirty===saved)location.reload()})
async function boot(){
  try{
    const data=offline?globalThis.DEMO.data:await (await fetch('/data.json')).json()
    ;({content,questions,docs}=data)
    await refresh()
    if(location.pathname==='/persona-complete'&&order?.status==='pending')order=await api('status',{id:order.id})
    await render()
  }catch{
    main.innerHTML=page('<h1>Не удалось открыть страницу</h1><p>Проверьте подключение и повторите попытку.</p><button id="reload">Повторить</button>')
    $('#reload').onclick=()=>location.reload()
  }
}
boot()
