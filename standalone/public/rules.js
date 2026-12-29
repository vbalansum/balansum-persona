export const channels = {telegram:'Telegram',whatsapp:'WhatsApp',max:'MAX',vk:'ВКонтакте'}
export const stages = ['Ваша ситуация','Что мешает и что помогает','Как вам легче воспринимать практику','Опыт и личные границы','Комфорт и безопасность','Способ связи']
export const initial = () => ({name:'',phone:'',method:'',contact:'',choice:{},text:{},step:0})
export const single = ['route','practice','adverse','permission']
export const solo = {concerns:[0],exclude:[4],comfort:[0,4]}
export const visual = [0,1,4]
export function phone(v) {
  const p=v.replace(/[\s().-]/g,'').replace(/^[78]/,'+7')
  return /^\+[1-9]\d{6,14}$/.test(p) && (!p.startsWith('+7') || p.length===12) ? p : ''
}
export function contact(d) {
  const v=d.contact.trim()
  if(d.method==='whatsapp') return phone(d.phone)
  if(d.method==='max') return phone(v)
  if(d.method==='telegram') return /^@?[a-z_][a-z_0-9]*$/i.test(v)?'@'+v.replace(/^@/,''):phone(v)
  if(d.method==='vk' && /^@?[a-z0-9_.-]+$/i.test(v) && /[a-z]/i.test(v)) return v
  return ''
}
export function toggle(id,values,i) {
  if(single.includes(id)) return [i]
  if(values.includes(i)) return values.filter(n=>n!==i)
  if(solo[id]?.includes(i)) return [i]
  const keep=values.filter(n=>!solo[id]?.includes(n) && !(id==='recall'&&visual.includes(n)&&visual.includes(i)))
  return id==='guidance' && keep.length>=2 ? values : [...keep,i]
}
// One schema drives the visible controls, persistence and validation on both sides.
export function schema(data,d,voice=[]) {
  const rows=[], has=id=>!!d.text[id]?.trim()||voice.includes(id)
  const picked=(id,...ns)=>(d.choice[id]||[]).some(n=>ns.includes(n))
  let step=0
  function field(id,title,required=false,hints=[]) {
    rows.push({step,id,title,required,hints})
  }
  function pick(id,required=false) {
    const spec=id==='adverse'?{title:'Были ли во время или после практики неприятные ощущения, о которых нам важно знать?',options:['Нет','Да','Предпочитаю обсудить лично']}:data.q[id]
    rows.push({step,id,required,...spec})
    if(id!=='comfort'&&picked(id,5)) field(id+'_other','Уточните свой вариант',true)
  }
  pick('route',true)
  const b=data.branches['ABCDEF'[d.choice.route?.[0]]]
  if(picked('route',2)) field('skill','Какой именно навык или качество вы хотите развить?',true)
  if(b) {
    field('episode',b[0],true,data.q.episode.hints)
    field('episode_add','Какой один момент лучше всего показывает, что тогда происходило?')
    field('response',b[1],true,data.q.response.hints)
    field('response_add','Что вы сделаете первым делом, если это получится?')
  }
  step=1
  if(b) field('barrier',b[2],false,[b[3]])
  pick('concerns')
  if(picked('concerns',1,2,3,4,5)) field('preserve','Что вам особенно важно сохранить в себе или в своей жизни?')
  for(const key of ['experience','support']) field(key,data.q[key].title,false,data.q[key].hints)
  step=2
  pick('recall')
  if(picked('recall',4)) field('recall_help','Что помогает вам представить происходящее без картинки?')
  pick('attention')
  if(!has('support')&&picked('attention',2,3,4)) field('attention_help','Что в такие моменты помогает вам переключиться?')
  pick('guidance')
  step=3
  pick('practice')
  if(picked('practice',1,2,3,4,5)) {
    pick('adverse')
    if(picked('adverse',1)) field('adverse_detail','Что стоит учесть или исключить? Подробности не обязательны')
  }
  pick('exclude')
  if(has('experience')&&!picked('exclude',1)) pick('permission')
  step=4
  pick('comfort',true)
  if(picked('comfort',1,2,3,5)) field('comfort_detail','Можете добавить то, чем вам комфортно поделиться')
  field('extra',data.q.extra.title)
  return rows
}
export function check(data,d,voice=[],only=null) {
  const errors={}
  const err=(id,msg)=>{errors[id]=msg}
  if(only===null||only===0) {
    if(!d.name.trim()) err('name','Укажите имя.')
    if(!phone(d.phone)) err('phone','Проверьте номер телефона с кодом страны.')
  }
  for(const row of schema(data,d,voice)) {
    const {id,options,required}=row
    if(only!==null && only!==row.step) continue
    if(!options) {
      if(required&&!d.text[id]?.trim()&&!voice.includes(id)) err(id,'Добавьте текст или голосовой ответ.')
      continue
    }
    const v=d.choice[id]||[]
    if(required&&!v.length) err(id,'Выберите вариант ответа.')
    if(v.some(n=>!Number.isInteger(n)||n<0||n>=options.length) || new Set(v).size!==v.length ||
      (v.length>1&&(single.includes(id)||v.some(n=>solo[id]?.includes(n)))) ||
      (id==='guidance'&&v.length>2)||(id==='recall'&&v.filter(n=>visual.includes(n)).length>1)||
      (id==='permission'&&v.includes(0)&&d.choice.exclude?.includes(3))) err(id,'Проверьте сочетание вариантов.')
  }
  if(only===null||only===5) {
    if(!Object.hasOwn(channels,d.method)) err('method','Выберите мессенджер.')
    else if(!contact(d)) err('contact','Проверьте контакт для связи.')
  }
  return errors
}
export function clean(data,d,voice=[]) {
  const normalized=initial()
  for(const [k,n] of Object.entries({name:100,phone:32,method:16,contact:160})) {
    if(typeof d[k]!=='string'||d[k].length>n) throw Error('bad identity')
    normalized[k]=d[k]
  }
  if(!Number.isInteger(d.step)||d.step<0||d.step>5) throw Error('step')
  normalized.step=d.step
  for(const v of Object.values(d.choice)) if(!Array.isArray(v)||v.length>6||v.some(n=>!Number.isInteger(n))) throw Error('choice')
  for(const t of Object.values(d.text)) if(typeof t!=='string'||t.length>8000) throw Error('text')
  for(const {id,options} of schema(data,d,voice)) {
    if(options) normalized.choice[id]=d.choice[id]||[]
    else if(d.text[id]) normalized.text[id]=d.text[id]
  }
  return normalized
}
