import {execFileSync} from 'node:child_process'
import {readFileSync,existsSync,writeFileSync} from 'node:fs'
import {parseEnv} from 'node:util'
import {fileURLToPath} from 'node:url'
import {config} from './lib/config.js'
import {shopCredentials,checkShop} from './lib/preflight.js'

process.chdir(fileURLToPath(new URL('.',import.meta.url)))
let opening=false
try{
  const [command,origin]=process.argv.slice(2)
  if(command==='pause'){
    writeFileSync('private/PAUSE','paused\n',{mode:0o600})
    console.log('Установлен флаг паузы. Проверьте отказ в приёме новых заказов на сервере.')
    process.exit(0)
  }
  if(!['demo','closed','pilot','live','check'].includes(command))throw Error('Укажите demo, closed, pilot, live или check.')
  if(!existsSync('.env')){
    if(command!=='demo'||!origin)throw Error('Сначала запустите node deploy.js demo https://ваш-домен')
    if(!origin.startsWith('https://')||origin.endsWith('.example.org'))throw Error('Замените пример адреса своим HTTPS-доменом.')
    execFileSync(process.execPath,['setup.js',origin],{stdio:'inherit'})
  }
  const env=parseEnv(readFileSync('.env','utf8'))
  if(!env.ORIGIN?.startsWith('https://')||env.ORIGIN.endsWith('.example.org')||(origin&&origin!==env.ORIGIN))
    throw Error('Укажите свой HTTPS-домен в ORIGIN. Без пути и завершающего слеша.')
  if(command==='demo'&&(env.MODE!=='demo'||existsSync('private/.production')))throw Error('Для остановки приёма заказов используйте closed.')
  const mode=command==='check'?'live':command
  const vars={...env,MODE:mode}
  if(mode==='pilot'&&!Object.values(JSON.parse(env.PILOTS||'{}')).some(issued=>issued<=Date.now()&&issued>Date.now()-7200000))
    throw Error('Нет действующего приглашения новой установки. Старые ссылки не перевыпускайте.')
  let shopInfo
  if(mode!=='demo'){
    const credentials=shopCredentials({...env,
      PRODUCTION_SHOP_ID:process.env.PRODUCTION_SHOP_ID||env.PRODUCTION_SHOP_ID,
      PRODUCTION_SECRET_KEY:process.env.PRODUCTION_SECRET_KEY||env.PRODUCTION_SECRET_KEY})
    Object.assign(vars,{SHOP_ID:credentials.shop,SHOP_SECRET:credentials.secret})
    if(mode!=='closed'){
      shopInfo=await checkShop(credentials)
      console.log('Магазин подтверждён без создания платежа. СБП в настройках:',shopInfo.sbp?'да':'нет')
    }
  }
  const checked=config(vars)
  if(checked.paused()&&['live','pilot','demo'].includes(command))throw Error('Сайт на паузе. Проверьте private/PAUSE.')
  console.log('Конфигурация проверена.')
  const compose=(...args)=>execFileSync('docker',['compose',...args],{
    stdio:'inherit',env:{...process.env,ORIGIN:vars.ORIGIN,PERSONA_MODE:mode,
      PERSONA_SHOP:vars.SHOP_ID||'',PERSONA_SECRET:vars.SHOP_SECRET||''}})
  compose('config','--quiet')
  if(command!=='check'){
    if(mode!=='demo')writeFileSync('private/.production','production\n',{mode:0o600})
    opening=mode==='live'||mode==='pilot'
    compose('up','-d','--build','--wait','--wait-timeout','180')
    console.log('Контейнеры запущены.',mode,vars.ORIGIN)
    let ready=false
    for(let n=0;n<12&&!ready;n++){
      try{
        const res=await fetch(vars.ORIGIN+'/api/state',{method:'POST',redirect:'error',signal:AbortSignal.timeout(5000),
          headers:{'Content-Type':'application/json',Origin:vars.ORIGIN},body:'{}'})
        const state=await res.json()
        ready=res.ok&&state.mode===mode&&state.open===(mode==='demo'||mode==='live')&&state.price===890000
      }catch{}
      if(!ready)await new Promise(ok=>setTimeout(ok,2500))
    }
    if(!ready)throw Error('Контейнеры запущены, но проверка сайта снаружи не прошла. Проверьте DNS, TLS и /api/state.')
    console.log('HTTPS и режим приёма проверены. Реальных операций не выполнялось.')
  }
}catch(e){
  if(opening){
    try{
      writeFileSync('private/PAUSE','paused\n',{mode:0o600})
      console.error('Запуск не подтверждён. Включена пауза. Проверьте режим и доступность сайта.')
    }catch{console.error('Не удалось включить паузу. Немедленно проверьте доступность оплаты.')}
  }
  console.error(e.code||e.status||e instanceof SyntaxError?'Ошибка настройки или запуска. Проверьте конфигурацию и доступность Docker.':e.message)
  process.exitCode=1
}
