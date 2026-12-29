import {DatabaseSync,backup} from 'node:sqlite'
import {existsSync} from 'node:fs'
process.umask(0o077)
const filename=process.env.MODE&&process.env.MODE!=='demo'?'persona':'demo'
const dest='data/'+filename+'-'+Date.now()+'.sqlite'
if(existsSync(dest))throw Error('Destination exists')
const db=new DatabaseSync('data/'+filename+'.sqlite',{readOnly:true})
try{await backup(db,dest)}finally{db.close()}
const copy=new DatabaseSync(dest,{readOnly:true})
try{
  if(copy.prepare('PRAGMA integrity_check').get().integrity_check!=='ok')throw Error('Invalid backup')
  console.log(dest)
}finally{copy.close()}
