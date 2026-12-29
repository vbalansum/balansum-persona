"""Balansum R7.2 live bundle. Deploy only via gateway_entry handlers."""
import base64
import json
import os
import re
import urllib.request
import urllib.error
import uuid
import index as c

TEST_SHOP='1578675'
OID=re.compile(r'live-brief-[0-9a-f]{32}\Z')
AMOUNT='8900.00'


def credentials():
    shop=os.environ.get('PRODUCTION_SHOP_ID','')
    secret=os.environ.get('PRODUCTION_SECRET_KEY','')
    if not re.fullmatch(r'[0-9]{1,20}',shop) or shop==TEST_SHOP or not secret.startswith('live_') or len(secret)<20:
        raise c.ApiError(503,'Production credentials not configured')
    return shop,secret


def verify_payment(p,oid,pid):
    if not isinstance(oid,str) or not OID.fullmatch(oid):raise c.ApiError(403,'Production order required')
    try:
        if not isinstance(p,dict) or p.get('test') is not False or str(uuid.UUID(pid))!=pid or p.get('id')!=pid or p['metadata']['order_id']!=oid or p['amount']!={'value':c.rub(oid),'currency':'RUB'}:
            raise ValueError()
        if p['status'] not in ('pending','waiting_for_capture','succeeded','canceled') or type(p['paid']) is not bool or (p['status']=='succeeded' and not p['paid']) or (p['status'] in ('pending','canceled') and p['paid']):raise ValueError()
    except (ValueError,TypeError,KeyError,AttributeError):raise c.ApiError(409,'Production payment mismatch') from None
    return {'status':p['status'],'paid':p['paid']}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise c.ApiError(502,'Unexpected provider redirect')


def preflight():
    """GET only: prove credentials authorize list; never emit provider records."""
    shop,secret=credentials()
    req=urllib.request.Request('https://api.yookassa.ru/v3/payments?limit=1',headers={
        'Authorization':'Basic '+base64.b64encode((shop+':'+secret).encode()).decode(),'Accept':'application/json'},method='GET')
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=20) as res:
            payload=json.loads(res.read(262144))
        if not isinstance(payload,dict) or payload.get('type')!='list' or not isinstance(payload.get('items'),list):raise ValueError()
        if any(not isinstance(p,dict) or p.get('test') is not False for p in payload['items']):raise ValueError()
    except urllib.error.HTTPError as e:raise c.ApiError(502,'Provider HTTP '+str(e.code)) from None
    except (OSError,ValueError,TypeError):raise c.ApiError(503,'Provider preflight failed') from None
    return {'credentials_accepted':True,'live_payment_sample_verified':bool(payload['items']),'payment_created':False,'sales_enabled':os.getenv('SALES_ENABLED')=='1'}


