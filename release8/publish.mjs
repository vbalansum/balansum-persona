// Publishes only the embedded patch to a fresh branch. Never copies a local
// working tree or pushes main. Run with Node 24 and authenticated Git.
import {execFileSync} from 'node:child_process'
import {mkdtempSync,readFileSync,readdirSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'

const remote='https://github.com/vbalansum/balansum-persona.git'
const base='41932a53f96e11f528fa7e6d1d61b1c8b70f254c'
const branch='feature/persona-standalone'
const root=fileURLToPath(new URL('.',import.meta.url))
const patch=join(root,'Persona.patch')
const fail=msg=>{throw new Error(msg)}
try{
  if(process.argv[2]!=='--push'||process.argv.length!==3)fail('Для отправки новой ветки выполните node publish.mjs --push')
  if(Number(process.versions.node.split('.')[0])<24)fail('Нужен Node.js 24.')
  if(createHash('sha256').update(readFileSync(patch)).digest('hex')!=='7ccd99220041e5376747b64c64955d0be2cb0a5d28a5896b2ed16a1e89459d8b')fail('Файл Persona.patch изменён.')
  const folder=mkdtempSync(join(root,'persona-git-'))
  console.log('Новая рабочая копия',folder)
  const git=(...args)=>execFileSync('git',['-c','core.autocrlf=false','-C',folder,...args],
    {encoding:'utf8',stdio:['inherit','pipe','inherit']}).trim()
  git('clone','--no-checkout',remote,'.')
  if(git('rev-parse','origin/main')!==base)fail('main изменилась. Перед публикацией проверьте совместимость.')
  if(git('ls-remote','--heads','origin','refs/heads/'+branch))fail('Ветка существует. Сравните её с поставкой.')
  git('switch','-c',branch,base)
  git('apply','--check',patch)
  git('-c','user.name=Codex','-c','user.email=codex@localhost','am',patch)
  if(git('rev-parse','HEAD:standalone')!=='b260edeb362fad6c500aff547236464cefaab9d4')fail('Дерево исходников отличается от проверенного.')
  const cwd=join(folder,'standalone')
  execFileSync(process.execPath,['--test',...readdirSync(join(cwd,'test')).filter(f=>f.endsWith('.test.js')).map(f=>'test/'+f)],{cwd,stdio:'inherit'})
  if(git('status','--porcelain'))fail('После проверки появились изменения.')
  git('push','-u','origin','HEAD:refs/heads/'+branch)
  if(git('ls-remote','--heads','origin','refs/heads/'+branch).split(/\s/)[0]!==git('rev-parse','HEAD'))fail('Не удалось подтвердить публикацию.')
  console.log('Ветка проверена:',remote.replace(/\.git$/,'')+'/tree/'+branch)
}catch(e){
  console.error(e.status||e.code?'Проверьте сообщение выше, доступ к GitHub и статус ветки.':e.message)
  process.exitCode=1
}
