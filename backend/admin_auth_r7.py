"""Balansum R7.3 live bundle. Deploy only via gateway_entry handlers."""
import hashlib
import hmac
import os
import re
import time
import secrets
import index as c

TTL=1800
WINDOW=900
MAX_ATTEMPTS=5
KEY=re.compile(r'[0-9a-f]{64}\Z')
TOKEN=re.compile(r'[0-9a-f]{64}\Z')


def configuration():
    key=os.environ.get('ADMIN_KEY','')
    if not KEY.fullmatch(key):
        raise ValueError('Admin authentication not configured')
    return key


def initial():
    return dict(session_hash='',session_until=0,window_until=0,attempts=0,last_step=0)


def fingerprint(token,key):
    return hmac.new(bytes.fromhex(key),('balansum:r73:admin:'+token).encode(),hashlib.sha256).hexdigest()


def decide(state,supplied,key,now,token):
    """Pure transition, applied inside a serializable transaction."""
    s=dict(state)
    if now>=s['window_until']:
        s.update(window_until=now+WINDOW,attempts=0)
    if s['attempts']>=MAX_ATTEMPTS:return s,429
    s['attempts']+=1
    if not isinstance(supplied,str) or not KEY.fullmatch(supplied) or not hmac.compare_digest(supplied,key):return s,403
    s.update(session_hash=fingerprint(token,key),session_until=now+TTL)
    # Successful login replaces the previous session. Do not clear the attempt budget.
    return s,200


def read(tx):
    rows=c.run(tx,'''SELECT session_hash,session_until,window_until,attempts,last_step
        FROM admin_auth_r7 WHERE admin_id=Utf8("owner");''',{})[0]
    if not rows:return initial()
    r=rows[0];return {k:getattr(r,k) for k in initial()}


def write(tx,s):
    c.run(tx,'''DECLARE $h AS Utf8; DECLARE $u AS Uint64; DECLARE $w AS Uint64;
        DECLARE $a AS Uint32; DECLARE $t AS Uint64;
        UPSERT INTO admin_auth_r7 (admin_id,session_hash,session_until,window_until,attempts,last_step)
        VALUES (Utf8("owner"),$h,$u,$w,$a,$t);''',{
        '$h':s['session_hash'],'$u':c.ydb.TypedValue(s['session_until'],c.ydb.PrimitiveType.Uint64),
        '$w':c.ydb.TypedValue(s['window_until'],c.ydb.PrimitiveType.Uint64),
        '$a':c.uint32(s['attempts']),'$t':c.ydb.TypedValue(s['last_step'],c.ydb.PrimitiveType.Uint64)})


def login(pool,supplied):
    key=configuration();token=secrets.token_hex(32)
    def op(tx):
        s,status=decide(read(tx),supplied,key,int(time.time()),token)
        write(tx,s);return status
    status=c.atomic(pool,op)
    return status,token if status==200 else ''


def remaining(s,token,key,now):
    if not isinstance(token,str) or not TOKEN.fullmatch(token):return 0
    left=s['session_until']-now
    return left if 0<left<=TTL and hmac.compare_digest(s['session_hash'],fingerprint(token,key)) else 0


def check(pool,token):
    key=configuration()
    return c.atomic(pool,lambda tx:remaining(read(tx),token,key,int(time.time())))


def logout(pool,token):
    key=configuration()
    def op(tx):
        s=read(tx)
        if remaining(s,token,key,int(time.time())):
            s.update(session_hash='',session_until=0);write(tx,s)
    c.atomic(pool,op)
