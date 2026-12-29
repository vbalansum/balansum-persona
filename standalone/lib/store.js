import {DatabaseSync} from 'node:sqlite'
import {randomBytes, createCipheriv, createDecipheriv,createHash,createHmac,hkdfSync} from 'node:crypto'

export const digest=s=>createHash('sha256').update(s).digest('hex')
export const day=86400000
export function openStore(file,key,namespace,identityKey) {
  if(!/^[0-9a-f]{64}$/i.test(key)) throw Error('DATA_KEY must contain 32 random bytes in hex')
  const secret=Buffer.from(key,'hex')
  if(identityKey!==undefined&&(!/^[0-9a-f]{64}$/i.test(identityKey)||identityKey.toLowerCase()===key.toLowerCase()))throw Error('Use a separate CONTACT_KEY')
  const contactKey=identityKey?Buffer.from(identityKey,'hex'):Buffer.from(hkdfSync('sha256',secret,'persona','demo-contacts',32))
  const fingerprint=value=>createHmac('sha256',contactKey).update(value).digest('hex')
  const db=new DatabaseSync(file)
  const version=db.prepare('PRAGMA user_version').get().user_version
  if(version>2) {
    db.close()
    throw Error('Unsupported schema version')
  }
  db.exec(`
    PRAGMA foreign_keys=ON;
    PRAGMA secure_delete=ON;
    PRAGMA busy_timeout=5000;
    PRAGMA journal_mode=DELETE;
    CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY, proof BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS orders(
      id TEXT PRIMARY KEY, owner TEXT UNIQUE, status TEXT NOT NULL, price INTEGER NOT NULL,
      created INTEGER NOT NULL, deadline INTEGER NOT NULL, revision INTEGER DEFAULT 0,last_save TEXT,
      payload BLOB NOT NULL, consent BLOB NOT NULL, voice_at INTEGER,
      attempt TEXT UNIQUE, started INTEGER, provider TEXT UNIQUE, url BLOB,
      checked INTEGER DEFAULT 0, pilot TEXT UNIQUE, paid_at INTEGER);
    CREATE INDEX IF NOT EXISTS by_status ON orders(status,checked);
    CREATE TABLE IF NOT EXISTS clips(
      oid TEXT REFERENCES orders(id) ON DELETE CASCADE, field TEXT, created INTEGER, blob BLOB NOT NULL,
      PRIMARY KEY(oid,field));
    CREATE TABLE IF NOT EXISTS redeemed(digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS identities(
      oid TEXT PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE, cipher BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS permits(code TEXT PRIMARY KEY, evidence BLOB NOT NULL, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, at INTEGER NOT NULL,
      event TEXT NOT NULL, subject TEXT NOT NULL, actor TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS audit_time ON audit(at);`)
  function pack(id,value,k=secret) {
    const iv=randomBytes(12), cipher=createCipheriv('aes-256-gcm',k,iv)
    cipher.setAAD(Buffer.from(id))
    return Buffer.concat([iv,cipher.update(JSON.stringify(value),'utf8'),cipher.final(),cipher.getAuthTag()])
  }
  function unpack(id,bytes,k=secret) {
    const decipher=createDecipheriv('aes-256-gcm',k,bytes.slice(0,12))
    decipher.setAAD(Buffer.from(id))
    decipher.setAuthTag(bytes.slice(-16))
    return JSON.parse(Buffer.concat([decipher.update(bytes.slice(12,-16)),decipher.final()]).toString())
  }
  const one=(sql,...args)=>db.prepare(sql).get(...args)
  const run=(sql,...args)=>db.prepare(sql).run(...args)
  const all=(sql,...args)=>db.prepare(sql).all(...args)
  function transaction(fn) {
    db.exec('BEGIN IMMEDIATE')
    try { const result=fn(); db.exec('COMMIT'); return result }
    catch(e) { db.exec('ROLLBACK'); throw e }
  }
  run('INSERT OR IGNORE INTO meta VALUES(1,?)',pack('identity',namespace))
  try{
    if(unpack('identity',one('SELECT proof FROM meta WHERE id=1').proof)!==namespace)throw Error()
  }catch{
    db.close()
    throw Error('Database key or environment mismatch')
  }
  function audit(at,event,id='',actor='system'){
    run('INSERT INTO audit(at,event,subject,actor) VALUES(?,?,?,?)',at,event,id?fingerprint('audit:'+id):'',actor)
  }
  function separate(id,data){
    const {name,phone,method,contact,...answers}=data
    run('INSERT OR REPLACE INTO identities(oid,cipher) VALUES(?,?)',id,pack(id+':contact',{name,phone,method,contact},contactKey))
    return pack(id,answers)
  }
  function joinPayload(row){
    const record=one('SELECT cipher FROM identities WHERE oid=?',row.id)
    const answers=unpack(row.id,row.payload)
    return record?{...answers,...unpack(row.id+':contact',record.cipher,contactKey)}:answers
  }
  try{
    transaction(()=>{
      if(version<2)run('INSERT OR IGNORE INTO meta VALUES(2,?)',pack('contact-check',namespace,contactKey))
      if(unpack('contact-check',one('SELECT proof FROM meta WHERE id=2').proof,contactKey)!==namespace)throw Error()
      if(version<2){
        for(const row of all("SELECT id,payload FROM orders WHERE status!='finished'")){
          const old=unpack(row.id,row.payload)
          run('UPDATE orders SET payload=?,last_save=NULL WHERE id=?',separate(row.id,old),row.id)
        }
        db.exec('PRAGMA user_version=2')
      }
    })
  }catch{
    db.close()
    throw Error('Check CONTACT_KEY and database migration')
  }
  function purge(now,demo=false) {
    transaction(()=>{
      run('DELETE FROM sessions WHERE expires<=?',now)
      run('DELETE FROM redeemed WHERE expires<=?',now)
      run('DELETE FROM permits WHERE expires<=?',now)
      for(const row of all('SELECT DISTINCT oid FROM clips WHERE created<=?',now-30*day))audit(now,'voice_expired',row.oid)
      run('DELETE FROM clips WHERE created<=?',now-30*day)
      const expired=all("SELECT id,status FROM orders WHERE deadline<=? AND (status IN ('draft','canceled','lead') OR ?=1)",now,Number(demo))
      for(const row of expired){
        audit(now,'expired_'+row.status,row.id)
        run('DELETE FROM orders WHERE id=?',row.id)
      }
      run("DELETE FROM audit WHERE at<CAST(strftime('%s',?/1000,'unixepoch','-3 years') AS INTEGER)*1000",now)
    })
  }
  return {one,run,all,transaction,pack,unpack,purge,joinPayload,separate,fingerprint,audit,close:()=>db.close()}
}
