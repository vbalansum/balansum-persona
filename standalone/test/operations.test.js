import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtempSync,readFileSync,cpSync,rmSync,writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {execFileSync,spawnSync} from 'node:child_process'
import {openStore} from '../lib/store.js'
import {randomBytes} from 'node:crypto'

function temp(t){
  const dir=mkdtempSync(join(tmpdir(),'persona-check-'))
  t.after(()=>rmSync(dir,{recursive:true,force:true}))
  return dir
}
test('инициализация не перезаписывает ключи, запуск с заглушками запрещён',t=>{
  const cwd=temp(t)
  for(const name of ['.env.example','setup.js','public','lib','package.json'])cpSync(name,join(cwd,name),{recursive:true})
  const cmd=['setup.js','https://example.org']
  execFileSync(process.execPath,cmd,{cwd})
  const raw=()=>readFileSync(join(cwd,'.env'),'utf8')
  const before=raw()
  assert.match(before,/DATA_KEY=[a-f0-9]{64}/)
  assert.notEqual(spawnSync(process.execPath,cmd,{cwd}).status,0)
  assert.equal(raw(),before)
  const script="import {config} from './lib/config.js';config({...process.env,MODE:'live',STORAGE_COUNTRY:'RU',EMAIL:'test@example.org',AUTHOR:'Пример',DOCS_APPROVED:'yes',SHOP_ID:'42',SHOP_SECRET:'live_simulated_for_tests'})"
  const check=()=>spawnSync(process.execPath,['--env-file=.env','--input-type=module','-e',script],{cwd,env:{}})
  assert.match(check().stderr.toString(),/Complete and approve/)
  const file=join(cwd,'private/documents.json')
  writeFileSync(file,readFileSync(file,'utf8').replace(/\[(АВТОР|АДРЕС|ИНН|EMAIL)\]/g,'Демо'))
  assert.equal(check().status,0)
})
test('резервная копия открывается с исходным ключом и сохраняет данные',t=>{
  const dir=temp(t),key=randomBytes(32).toString('hex')
  cpSync('backup.js',join(dir,'backup.js'))
  cpSync('package.json',join(dir,'package.json'))
  const {mkdirSync}=process.getBuiltinModule('node:fs')
  mkdirSync(join(dir,'data'))
  const db=openStore(join(dir,'data/persona.sqlite'),key,'production')
  db.run('INSERT INTO redeemed VALUES(?,?)','example',1)
  const path=execFileSync(process.execPath,['backup.js'],{cwd:dir,env:{MODE:'closed'}}).toString().trim()
  db.close()
  const copy=openStore(join(dir,path),key,'production')
  assert.equal(copy.one('SELECT digest FROM redeemed').digest,'example')
  copy.close()
})
test('команды запуска с подменой Docker и сети — демо, проверка, закрытие, запрет отката и аварийная пауза',{skip:process.platform==='win32'},t=>{
  const cwd=temp(t)
  for(const name of ['deploy.js','.env.example','setup.js','public','lib','package.json'])cpSync(name,join(cwd,name),{recursive:true})
  writeFileSync(join(cwd,'docker'),`#!/bin/sh
[ "$1" = compose ] || exit 2
echo "$2 $PERSONA_MODE" >> commands
if [ "$2" = up ]; then
  [ "$PERSONA_MODE" != live ] || exit 12
  echo "$PERSONA_MODE" > running
fi
`,{mode:0o700})
  writeFileSync(join(cwd,'offline.mjs'),`
    import {readFileSync} from 'node:fs'
    globalThis.fetch=async(url,opts)=>{
      if(url==='https://api.yookassa.ru/v3/me'&&opts.method==='GET')
        return Response.json({account_id:'42',payment_methods:['sbp'],test:false,status:'enabled'})
      if(url!=='https://persona.invalid/api/state')throw Error()
      const mode=readFileSync('running','utf8').trim()
      return Response.json({mode,open:mode==='demo',price:890000})
    }`)
  const run=(...args)=>spawnSync(process.execPath,['--import','./offline.mjs','deploy.js',...args],{cwd,timeout:6000,encoding:'utf8',env:{PATH:cwd+':/usr/bin:/bin'}})
  assert.equal(run('demo','https://persona.example.org').status,1)
  assert.equal(run('demo','https://persona.invalid').status,0)
  const file=join(cwd,'private/documents.json')
  writeFileSync(file,readFileSync(file,'utf8').replace(/\[(АВТОР|АДРЕС|ИНН|EMAIL)\]/g,'Демо'))
  const env=join(cwd,'.env')
  writeFileSync(env,readFileSync(env,'utf8').replace('AUTHOR=','AUTHOR=Тест').replace('EMAIL=','EMAIL=demo@example.org')
    .replace('DOCS_APPROVED=no','DOCS_APPROVED=yes').replace('STORAGE_COUNTRY=','STORAGE_COUNTRY=RU')
    .replace('SHOP_ID=','SHOP_ID=42').replace('SHOP_SECRET=','SHOP_SECRET=live_simulated_for_tests'))
  const check=run('check')
  assert.equal(check.status,0)
  assert.doesNotMatch(check.stdout+check.stderr,/live_simulated/)
  assert.equal(readFileSync(join(cwd,'commands'),'utf8'),'config demo\nup demo\nconfig live\n')
  assert.equal(run('closed').status,0)
  assert.equal(run('demo').status,1)
  assert.equal(run('live').status,1)
  assert.match(readFileSync(join(cwd,'private/PAUSE'),'utf8'),/paused/)
})
