import {mkdirSync,readFileSync,writeFileSync,copyFileSync,constants} from 'node:fs'
import {randomBytes} from 'node:crypto'
const origin=new URL(process.argv[2]||'http://127.0.0.1:4173')
if(origin.origin!==(process.argv[2]||origin.origin)||origin.protocol!=='https:'&&origin.origin!=='http://127.0.0.1:4173')throw Error('Use https://your-domain without slash')
const key=()=>randomBytes(32).toString('hex')
const env=readFileSync('.env.example','utf8')
  .replace(/^ORIGIN=.*$/m,'ORIGIN='+origin.origin)
  .replace(/^DATA_KEY=$/m,'DATA_KEY='+key())
  .replace(/^CONTACT_KEY=$/m,'CONTACT_KEY='+key())
  .replace(/^ADMIN_KEY=$/m,'ADMIN_KEY='+key())
writeFileSync('.env',env,{flag:'wx',mode:0o600})
mkdirSync('private',{recursive:true})
try{copyFileSync('public/documents.json','private/documents.json',constants.COPYFILE_EXCL)}
catch(e){if(e.code!=='EEXIST')throw e}
console.log('Созданы настройки демо. Ключи в .env. Сохраните отдельную защищённую копию.')
