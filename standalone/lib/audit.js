// Run on the server with restricted stdout. Never export identifiable contact values.
import {DatabaseSync} from 'node:sqlite'
import {createHmac} from 'node:crypto'
const env=process.env
if(!['closed','pilot','live'].includes(env.MODE))throw Error('Production service only')
const id=process.argv[2]
if(!id||!/^[a-f0-9-]{32,64}$/.test(id))throw Error('Pass one order ID')
const subject=createHmac('sha256',Buffer.from(env.CONTACT_KEY,'hex')).update('audit:'+id).digest('hex')
const db=new DatabaseSync('data/persona.sqlite',{readOnly:true})
try {
  const rows=db.prepare('SELECT seq,at,event,subject,actor FROM audit WHERE subject=? ORDER BY seq').all(subject)
  console.log(JSON.stringify({system:'Persona',events:rows.map(r=>({...r,at:new Date(r.at).toISOString()}))},null,2))
}finally{db.close()}
