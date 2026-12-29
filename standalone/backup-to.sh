#!/bin/sh
# Run on the trusted Docker host. The destination should be encrypted, separate
# from the server and protected from accidental removal by the application.
set -eu
umask 077
cd "$(dirname "$0")"
dest=${1:?Provide an absolute destination directory}
case "$dest" in /*) ;; *) exit 2 ;; esac
[ -d "$dest" ] && [ -f "$dest/.persona-backups" ] || { echo "Backup volume not mounted or missing .persona-backups" >&2; exit 1; }
snapshot=$(docker compose exec -T persona node backup.js)
case "$snapshot" in data/persona-*.sqlite) ;; *) echo "Expected production snapshot" >&2; exit 1 ;; esac
name=${snapshot#data/}
case "$name" in *[!a-z0-9.-]*) exit 1 ;; esac
temp=$(mktemp -d "$dest/.staging.XXXXXX")
docker compose cp "persona:/app/$snapshot" "$temp/$name"
chmod 600 "$temp/$name"
node --input-type=module - "$temp/$name" <<'JS'
import {DatabaseSync} from 'node:sqlite'
import {readFileSync} from 'node:fs'
import {parseEnv} from 'node:util'
import {createDecipheriv} from 'node:crypto'
const db=new DatabaseSync(process.argv[2],{readOnly:true})
try {
  if(db.prepare('PRAGMA integrity_check').get().integrity_check!=='ok')throw Error('Invalid snapshot')
  const keys=parseEnv(readFileSync('.env','utf8'))
  for(const [id,aad,key] of [[1,'identity',keys.DATA_KEY],[2,'contact-check',keys.CONTACT_KEY]]){
    const blob=db.prepare('SELECT proof FROM meta WHERE id=?').get(id).proof
    const decipher=createDecipheriv('aes-256-gcm',Buffer.from(key,'hex'),blob.slice(0,12))
    decipher.setAAD(Buffer.from(aad))
    decipher.setAuthTag(blob.slice(-16))
    if(JSON.parse(Buffer.concat([decipher.update(blob.slice(12,-16)),decipher.final()]).toString())!=='production')
      throw Error('Wrong namespace')
  }
} finally {db.close()}
JS
[ ! -e "$dest/$name" ]
mv "$temp/$name" "$dest/$name"
rmdir "$temp"
docker compose exec -T persona rm "/app/$snapshot"
echo "Backup checked: $name"
