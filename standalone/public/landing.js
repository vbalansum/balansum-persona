export const esc=value=>String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))
export const money=n=>new Intl.NumberFormat('ru-RU').format(n/100)+' ₽'
export const link=(page,label,cls='')=>`<a class="${cls}" href="#${page}">${label}</a>`
export const picture=n=>`<img alt="" src="${globalThis.PICTURES?.[n]||'/stage'+n+'.png'}" width="360" height="360">`
export const logo=`<svg viewBox="0 0 44 44" aria-hidden="true" width="38" height="38"><circle cx="22" cy="22" r="22" fill="#472253"/><path d="M10 20v4m6-10v16m6-22v28m6-20v12m6-9v6" stroke="#ffdda7" stroke-linecap="round" stroke-width="3"/></svg>БалансУм`
export function header(demo,offline) {
  return `<div class="wrap top">${link('start',logo,'logo')}<nav>${link('persona','Об услуге')}${link('plans','Тарифы')}${link('faq','Вопросы')}</nav>${demo?'<span class="tag">Демо · без списаний</span>':link('start','Оформление','quiet')}</div>`
}
export function footer(info,offline){
  return `<div class="wrap bottom">${link('privacy','Политика конфиденциальности')}${link('consent','Обработка данных')}${link('offer','Оферта')}${info.email?`<a href="mailto:${esc(info.email)}">${esc(info.email)}</a>`:''}${offline||!info.cabinet?'':link('admin','Кабинет')}</div>`
}
function art(){
  const paths=Array.from({length:32},(_,i)=>`<path d="M-40 ${180+i*3} C 150 ${470-i*5}, 360 ${-80+i*11}, 800 ${212+i*4} S 1250 ${380-i*7}, 1530 ${90+i*4}"/>`).join('')
  return `<svg aria-hidden="true" class="waves" viewBox="0 0 1440 420" preserveAspectRatio="none"><g fill="none" stroke="currentColor" stroke-width=".9">${paths}</g></svg>`
}
export function startPage(c,info,order) {
  const active=order||info.open
  const label=order?(order.status==='draft'?'Продолжить заполнение':'Статус заказа'):'Перейти к заполнению брифа'
  const cta=active?link(order?(order.status==='draft'?'brief':'complete'):'agree',label,'btn'):info.leads?link('request0','Оставить заявку без оплаты','btn'):''
  return `<div class="hero">${art()}<div class="wrap heroBody">
    <div><h1>Начнём создание вашей <em>персональной аудиопрактики</em></h1>
    <p>Пять шагов от вашего запроса до готовой аудиозаписи</p>
    <div class="cta">${cta}<div class="amount"><b>${money(order?.price||info.price)}</b><small>${active?'Оплата после заполнения брифа':'Онлайн-оплата пока отключена'}</small></div></div>
    ${!active?'<p role="status">Приём заказов приостановлен.</p>':''}</div>
    <div class="art">${picture(5)}</div></div></div>
    <section class="wrap steps" aria-label="Этапы заказа"><h2>Как это работает</h2>
    <ol>${c.steps.map(([title,text],i)=>`<li>${picture(i+1)}<h3>${esc(title)}</h3><p>${esc(text)}</p></li>`).join('')}</ol>
    ${link('persona','К описанию услуги','quiet')}</section>`
}
export function landing(c,info) {
  const [title,subtitle,body,action]=c.hero, t=c.tariffs, s=c.science, a=c.approach
  const p=x=>`<p>${esc(x).replace('[АВТОР]',esc(info.author))}</p>`
  const h=x=>`<h2>${esc(x)}</h2>`
  const fold=(title,body)=>`<details><summary>${esc(title)}</summary>${body}</details>`
  const section=(body,id='')=>`<section class="wrap block" id="${id}">${body}</section>`
  const list=arr=>`<ul>${arr.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`
  const plans=[[2,9],[11,18],[20,26]].map(([i,k],index)=>{
    const features=t.slice(i+2,k)
    if(index) features.splice(0,2,features.slice(0,2).join(' '))
    return `<article><h3>${t[i]}</h3>${p(t[i+1])}${list(features)}<b>${index? t[k]:money(info.price)}</b>
      ${index&&!info.leads?'Приём заявок приостановлен':link(index?'request'+index:'start',t[k+1],'btn')}</article>`
  }).join('')
  const cards=[2,10,18,26].map((v,i)=>fold(c.topics[v],list(c.topics.slice(v+1,[10,18,26,33][i])))).join('')
  const research=[2,7,12,17,22,27].map((v,i)=>fold(s[v],p(s[v+1])+p(s[v+2])+`<a target="_blank" rel="noreferrer" href="${esc(c.research[i])}">${s[v+4]}</a>`)).join('')
  const faq=Array.from({length:8},(_,i)=>fold(c.faq[1+i*2],p(c.faq[2+i*2]))).join('')
  const compare=c.compare
  return `<div class="hero">${art()}<div class="wrap heroBody"><div><h1>${title}</h1>${p(subtitle)}${p(body)}${link('plans',action,'btn')}</div><div class="art">${picture(4)}</div></div></div>
    <div class="story">
    ${section(p(c.stats.join(' · '))+h(c.intro[2])+c.intro.slice(0,2).map(p).join(''))}
    ${section(h(c.topics[0])+p(c.topics[1])+cards)}
    ${section(h(c.sample[0])+c.sample.slice(1,4).map(p).join('')+(info.sample?'<audio controls preload="none" src="/sample.mp3" aria-label="Слушать фрагмент"></audio>':'<small>Аудиофрагмент пока недоступен.</small>')+p(c.sample[10]))}
    ${section(h(a[0])+p(a[1])+[2,4,8,10].map(i=>fold(i===4?a.slice(4,7).join(' '):a[i],p(a[i===4?7:i+1]))).join(''))}
    ${section(h(c.changes[0])+p(c.changes[1])+p(c.changes[2])+list(c.changes.slice(3,11))+c.changes.slice(11).map(p).join(''))}
    ${section(h(c.team[0])+p(c.team[1])+[2,10].map(i=>fold(i===10?info.author:c.team[i],p(c.team[i+1])+list(c.team.slice(i+2,i+7))+p(c.team[i+7]))).join(''))}
    ${section(h(t[0])+p(t[1])+`<div class="plans">${plans}</div>`,'plans')}
    ${section(h(compare[0])+p(compare[1])+fold(compare.slice(2,4).join(' '),list([compare[6],compare[11]]))+fold(compare.slice(4,6).join(' '),list(compare.slice(7,11)))+p(compare[12]))}
    ${section(h(c.results[0])+p(c.results[1])+[2,4,6,8,10].map(i=>fold(c.results[i],p(c.results[i+1]))).join(''))}
    ${section(h(c.customers[0])+p(c.customers[1]))}
    ${section(h(s[0])+p(s[1])+research+p(s.at(-1)))}
    ${section(h(c.faq[0])+faq+link('plans',t[0],'btn'),'faq')}</div>`
}
