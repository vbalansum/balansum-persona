import {DatabaseSync} from 'node:sqlite'
const mode=process.env.MODE||'demo'
const db=new DatabaseSync(mode==='demo'?'data/demo.sqlite':'data/persona.sqlite',{readOnly:true})
try{
  console.table(db.prepare('SELECT status,count(*) AS total FROM orders GROUP BY status').all())
  const pending=db.prepare("SELECT id,provider,price,datetime(started/1000,'unixepoch') AS started_utc FROM orders WHERE status='pending' AND started<? ORDER BY started LIMIT 100").all(Date.now()-60*60000)
  if(pending.length)console.table(pending)
}finally{db.close()}
