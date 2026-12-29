import {chromium,webkit} from 'playwright'
import {spawn} from 'node:child_process'
import {randomBytes} from 'node:crypto'
import {mkdtempSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join,resolve} from 'node:path'
import {once} from 'node:events'
import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
execFileSync(process.execPath,['preview.js'])
const standalone=readFileSync('dist/Persona-demo.html','utf8')
async function exercisePreview(page){
  // No native confirmation boxes, navigation, forms or persistent storage.
  await page.setContent('<iframe title="demo" sandbox="allow-scripts" style="width:100%;height:760px;border:0"></iframe>')
  await page.locator('iframe').evaluate((el,html)=>{el.srcdoc=html},standalone)
  const f=page.frameLocator('iframe')
  const click=act=>f.locator('[data-act="'+act+'"]').click()
  const pick=(id,v)=>f.locator('[data-choice="'+id+'"][value="'+v+'"]')
  await f.getByRole('link',{name:'Перейти к заполнению брифа'}).click()
  for(const k of ['privacy','personal','adult'])await f.locator('#'+k).check()
  await click('begin')
  await f.locator('#name').fill('Пример')
  await f.locator('#phone').fill('+7 999 123 45 67')
  for(let n=0;n<6;n++){
    await pick('route',n).locator('span').last().click()
    assert.equal(await pick('route',n).getAttribute('aria-checked'),'true')
    assert.equal(await f.locator('[data-choice=route][aria-checked=true]').count(),1)
    assert.equal(await f.locator('#name').inputValue(),'Пример')
    assert.equal(await f.locator('[data-field=skill]').count(),Number(n===2))
    assert.equal(await f.locator('[data-field=route_other]').count(),Number(n===5))
  }
  await pick('route',5).press('Home')
  await click('next')
  await f.locator('#row-episode .error').waitFor()
  await f.locator('[data-field=episode]').fill('Пример ситуации')
  await pick('route',1).click()
  await f.locator('#no').click()
  assert.equal(await f.locator('[data-field=episode]').inputValue(),'Пример ситуации')
  await f.locator('[data-field=response]').fill('Пример ответа')
  await click('next')
  await f.getByText('Шаг 2 из 5').waitFor()
  await click('back')
  assert.equal(await pick('route',0).getAttribute('aria-checked'),'true')
  for(let n=2;n<=5;n++){
    await click('next')
    await f.getByText('Шаг '+n+' из 5').waitFor()
  }
  await pick('comfort',0).click()
  await click('next')
  await pick('method','whatsapp').click()
  await click('next')
  await click('simulate')
  await f.getByText('Демо завершено').waitFor()
}
const key=randomBytes(32).toString('hex')
const origin='http://127.0.0.1:4183'
const dir=mkdtempSync(join(tmpdir(),'persona-'))
const app=spawn(process.execPath,[resolve('server.js')],{cwd:dir,env:{...process.env,MODE:'demo',ADMIN_KEY:key,HOST:'127.0.0.1',PORT:'4183',ORIGIN:origin}})
try{
  await Promise.race([once(app.stdout,'data'),once(app,'exit').then(()=>{throw Error('Server exited')})])
  for(const engine of [chromium,webkit]){
    const browser=await engine.launch()
    try {
      const page=await browser.newPage({viewport:engine===webkit?{width:375,height:812}:{width:1366,height:840}})
      const errors=[]
      page.on('pageerror',e=>errors.push(e.message))
      const click=name=>page.getByRole('button',{name,exact:true}).click()
      await exercisePreview(page)
      await page.goto(origin+'/persona-start')
      await page.getByRole('link',{name:'Перейти к заполнению брифа'}).click()
      await click('политикой обработки персональных данных')
      await page.keyboard.press('Escape')
      for(const id of ['privacy','personal','adult'])await page.locator('#'+id).check()
      await click('Начать заполнение')
      await page.locator('#name').fill('Пример')
      await page.locator('#phone').fill('+7 999 123 45 67')
      await page.locator('[data-choice=route][value="0"]').click()
      await page.locator('[data-field=episode]').fill('Ситуация')
      await page.locator('[data-field=response]').fill('Действие')
      const saved=page.waitForResponse(r=>r.url().endsWith('/api/save')&&r.request().postDataJSON().d.step===1)
      await click('Продолжить')
      await saved
      await page.reload()
      await page.getByText('Шаг 2 из 5').waitFor()
      for(const step of [3,4,5]){
        await click('Продолжить')
        await page.getByText('Шаг '+step+' из 5').waitFor()
      }
      await page.locator('[data-choice=comfort][value="0"]').click()
      await click('Выбрать способ связи')
      await page.locator('[data-choice=method][value=whatsapp]').click()
      await page.getByRole('button',{name:/Тестовая оплата/}).click()
      await click('Подтвердить тестовую оплату')
      await page.getByText('Демо завершено').waitFor()
      await page.goto(origin+'/admin')
      await page.locator('#key').fill(key)
      await click('Войти')
      await page.locator('button[data-act^="item:"]').click()
      await page.getByText('Ситуация',{exact:true}).waitFor()
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
      assert.deepEqual(errors,[])
      console.log(engine.name(),'OK')
    }finally{await browser.close()}
  }
}finally{
  if(app.exitCode===null){app.kill();await once(app,'exit')}
  rmSync(dir,{recursive:true,force:true})
}
