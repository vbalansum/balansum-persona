import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {runInNewContext} from 'node:vm'
import {startPage,landing} from '../public/landing.js'
import {content} from '../lib/config.js'
test('лендинг, ссылки, темы и цена без Tilda',()=>{
  const info={author:'<name>',price:890000,leads:true,open:true}
  for(const html of [landing(content,info),startPage(content,info)]){
    assert.doesNotMatch(html,/undefined|tildacdn|iframe|<name>|\[АВТОР\]/)
    assert.match(html,/8.900 ₽/)
  }
  assert.match(startPage(content,{...info,open:false}),/Приём заказов приостановлен/)
  assert.doesNotMatch(startPage(content,{...info,open:false}),/#agree/)
})
test('сборка демо, отрисовка всех этапов и тестовая оплата без сети',async()=>{
  execFileSync(process.execPath,['preview.js'])
  const html=readFileSync('dist/Persona-demo.html','utf8')
  const js=html.split('<script>')[1].split('</script>')[0]
  const element=()=>({innerHTML:'',addEventListener(){},querySelectorAll(){return []},focus(){}})
  const nodes=Object.fromEntries(['#head','#foot','#app','#modal','#notice'].map(k=>[k,element()]))
  const ctx={clearTimeout,setTimeout,document:{querySelector:s=>nodes[s],addEventListener(){}},window:{scrollTo(){},addEventListener(){}},location:{hash:'',pathname:'/'}}
  const r=await runInNewContext(js.replace(/boot\(\)\s*$/,'')+`
    ;(async()=>{
      await boot()
      const pages=[main.innerHTML,agree(),landing(content,info),requestForm(2)]
      order=await api('begin');d=order.d;d.choice.route=[2];d.choice.comfort=[0];d.text.episode='<script>'
      for(let i=0;i<6;i++){d.step=i;pages.push(brief())}
      order=await api('checkout');pages.push(complete())
      order=await api('simulate',{result:'paid'});pages.push(complete())
      return pages
    })()`,ctx)
  assert.match(r[0],/Начнём создание/)
  assert.match(r[4],/навык или качество вы хотите/)
  assert.match(r[9],/WhatsApp/)
  assert.match(r.at(-1),/Демо завершено/)
  for(const page of r)assert.doesNotMatch(page,/undefined|<script>|<iframe|\[object Object\]/)
})

// Drive the event handlers installed by the exact offline bundle. The small DOM
// double only implements the controls used by this test. Real engines run in e2e.
test('автономный файл — нажатия, 6 вариантов, возврат и завершение через обработчики',async()=>{
  const js=readFileSync('dist/Persona-demo.html','utf8').split('<script>')[1].split('</script>')[0]
  const nodes={},events={},inputs=new Map(),options=[]
  function element(key){
    return {
      dataset:{},key,html:'',value:'',checked:false,
      addEventListener(name,f){events[key+name]=f},
      get innerHTML(){return this.html},
      set innerHTML(value){
        this.html=value
        if(key==='#app'){
          inputs.clear();options.length=0
          for(const k of Object.keys(nodes))if(!['#app','#foot','#head','#modal','#notice'].includes(k))delete nodes[k]
        }
        if(key==='#branch-fields')for(const [k,t] of inputs)if(t.dataset.field)inputs.delete(k)
        for(const m of value.matchAll(/\sid="([\w-]+)"/g))nodes['#'+m[1]]=element('#'+m[1])
        for(const m of value.matchAll(/<input [^>]*id="([^"]+)"[^>]*value="([^"]*)"/g)){
          const t=nodes['#'+m[1]]
          t.id=m[1];t.value=m[2];inputs.set(t.id,t)
        }
        for(const m of value.matchAll(/<textarea [^>]*data-field="([^"]+)"[^>]*>(.*?)<\/textarea>/gs)){
          const t=element(m[1]);t.dataset.field=m[1];t.value=m[2];inputs.set(m[1],t)
        }
        for(const m of value.matchAll(/<button [^>]*aria-checked="(true|false)"\s+data-choice="(\w+)" value="(\w+)"/g)){
          const t=element(m[2]);t.dataset.choice=m[2];t.value=m[3];t['aria-checked']=m[1];options.push(t)
        }
      },
      querySelector:s=>s==='form'?nodes['#brief-form']:null,
      querySelectorAll:s=>s==='input,textarea'?[...inputs.values()]:s==='button[data-choice]'?options:[],
      setAttribute(k,v){this[k]=v},removeAttribute(k){delete this[k]},
      focus(){},scrollIntoView(){},
      closest(s){return s==='#brief-form'?nodes[s]:s==='button[data-choice]'&&this.dataset.choice?this:null}
    }
  }
  for(const id of ['#head','#foot','#app','#modal','#notice'])nodes[id]=element(id)
  const doc=element('doc');doc.querySelector=s=>nodes[s]
  const ctx={document:doc,window:{scrollTo(){},addEventListener(){}},location:Object.freeze({hash:'',pathname:'/'}),
    setTimeout:()=>1,clearTimeout(){}}
  await runInNewContext(js,ctx)
  const tick=()=>new Promise(done=>setImmediate(done))
  await tick()
  const html=()=>nodes['#app'].innerHTML
  async function action(act){
    assert.ok(html().includes('data-act="'+act+'"'),act)
    await events.docclick({target:{closest:s=>s==='[data-act]'?{dataset:{act}}:null},preventDefault(){}})
    await tick()
    assert.equal(nodes['#notice'].hidden,true,nodes['#notice'].textContent)
  }
  async function pick(group,index){
    const t=options.find(x=>x.dataset.choice===group&&x.value===String(index))
    assert.ok(t,group)
    await events['#appclick']({target:{closest:s=>t.closest(s)},preventDefault(){}})
    assert.equal(nodes['#notice'].hidden,true,nodes['#notice'].textContent)
  }
  function fill(k,value){
    const t=inputs.get(k)
    assert.ok(t,k)
    t.value=value;events['#appinput']({target:t})
  }
  assert.match(html(),/href="#agree"/)
  await events.docclick({target:{closest:s=>s==='a[href^="#"]'?{getAttribute:()=>'#agree'}:null},preventDefault(){}})
  for(const k of ['privacy','personal','adult'])nodes['#'+k].checked=true
  await action('begin')
  fill('name','Пример');fill('phone','89991234567')
  const first=inputs.get('name')
  for(const n of [0,1,2,3,4,5,0]){
    await pick('route',n)
    assert.equal(inputs.get('name'),first)
    assert.equal(inputs.get('phone').value,'89991234567')
    assert.ok(inputs.has('episode')&&inputs.has('response'))
    assert.equal(inputs.has('skill'),n===2)
    assert.equal(inputs.has('route_other'),n===5)
    assert.deepEqual(options.filter(x=>x['aria-checked']==='true').map(x=>x.value),[String(n)])
  }
  fill('episode','Пример ситуации');fill('response','Ответ')
  await action('next')
  assert.match(html(),/Шаг 2 из 5/)
  await action('back')
  assert.equal(inputs.get('episode').value,'Пример ситуации')
  assert.equal(inputs.get('name').value,'Пример')
  for(let n=2;n<=5;n++){
    await action('next')
    assert.ok(html().includes('Шаг '+n+' из 5'))
  }
  await pick('comfort',0);await action('next');await pick('method','whatsapp')
  await action('next')
  assert.match(html(),/Ожидаем оплату/)
  await action('simulate')
  assert.match(html(),/Демо завершено/)
  await action('forget')
  assert.match(html(),/Начнём создание/)
})
