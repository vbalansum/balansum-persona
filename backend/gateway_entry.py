"""Balansum R7.2. Dedicated live functions only. No fallback to staging actions."""
import os, json, base64
import index as core
import admin_web, site_v2 as site, return_v2, production_r7, cleanup_entry

def response(code, body):
    return {'statusCode':code,'headers':{'Content-Type':'application/json; charset=utf-8',
        'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Access-Control-Allow-Origin':site.PARENT,'Access-Control-Allow-Headers':'Content-Type,X-Balansum-Receipt',
        'Access-Control-Allow-Methods':'POST, OPTIONS'},'body':json.dumps(body,ensure_ascii=False) if code!=204 else ''}

def handle(event,context,brief):
    pilot_stage=None
    try:
        if not brief and event=={'action':'preflight_production_shop','confirm':'read-only'}:
            return response(200,production_r7.preflight())
        if not brief and (event=={'action':'maintenance'} or
                (set(event)=={'messages'} and len(event['messages'])==1 and
                 event['messages'][0]['details']['trigger_id']==os.environ['LIVE_TIMER_ID'] and
                 json.loads(event['messages'][0]['details']['payload'])=={'action':'maintenance'} and
                 event['messages'][0]['event_metadata']['event_type']=='yandex.cloud.events.serverless.triggers.TimerMessage')):
            production_r7.credentials()
            with admin_web.database() as pool:
                report=cleanup_entry.batch(pool,context,dry=os.getenv('CLEANUP_ENABLED')!='1')
            print(json.dumps(report))
            return response(200,report)
        # Only a private direct Cloud Functions invocation, never an HTTP body.
        if brief and event=={'action':'pilot_reissue','slot':2} and type(event['slot']) is int:
            pilot_stage='reissue'
            with admin_web.database() as pool:
                ticket=site.reissue_two(pool,os.environ['LIVE_SIGNING_KEY'])
            return response(200,{'url':site.PARENT+'/persona-start#pilot='+ticket,'valid_seconds':site.TTL})
        if brief and set(event)=={'action','slot'} and event['action']=='pilot_invite':
            slot=event['slot']
            if type(slot) is not int or not 1<=slot<=3:return response(400,{})
            if not core.enabled(core.PILOTS[slot-1]):return response(403,{})
            pilot_stage='connect'
            with admin_web.database() as pool:
                pilot_stage='mint'
                ticket=site.mint(pool,os.environ['LIVE_SIGNING_KEY'],slot)
            return response(200,{'url':site.PARENT+'/persona-start#pilot='+ticket,'valid_seconds':site.TTL})
        path=event.get('path')
        if brief and path=='/admin':return admin_web.handle(event,context)
        if path!=('/live-brief' if brief else '/live-payment'):return response(404,{})
        headers={k.lower():v for k,v in (event.get('headers') or {}).items()}
        method=event.get('httpMethod')
        opened=os.getenv('SALES_ENABLED')=='1'
        key=os.getenv('LIVE_SIGNING_KEY','')
        site.signature('config',key)
        if brief and method=='GET':
            if (event.get('queryStringParameters') or {}).get('pilot')=='1' and core.enabled(core.PILOTS[0]):
                result=site.page()
                result['body']=result['body'].replace('8 900 ₽','100 ₽').replace('!==890000','!==10000').replace('let siteTicket=null;',"""let siteTicket=location.hash.startsWith('#pilot=')?location.hash.slice(7):null;
if(!siteTicket)throw Error('Invitation required');""")
                return result
            if not opened:return response(503,{'error':'Приём заказов приостановлен'})
            return site.page()
        if not brief and method=='OPTIONS':return response(204,{})
        if method!='POST':return response(405,{})
        if not brief and headers.get('origin')==site.PARENT:
            oid=return_v2.verify_ticket(headers.get('x-balansum-receipt'),key)
            with admin_web.database() as pool:
                return response(200,return_v2.check(pool,oid))
        if headers.get('origin')!=site.ORIGIN:return response(403,{})
        if not opened and brief and 'x-balansum-site-invite' not in headers:return response(503,{'error':'Приём заказов приостановлен'})
        if brief and 'x-balansum-site-invite' not in headers:
            raw=event.get('body','')
            if len(raw)>128 or headers.get('content-type','').split(';')[0]!='application/json':return response(400,{})
            if event.get('isBase64Encoded'):raw=base64.b64decode(raw,validate=True)
            if json.loads(raw)!={'action':'begin'}:return response(403,{})
            with admin_web.database() as pool:
                return response(200,{'ticket':site.mint(pool,key)})
        data=site.decode(event,key,site.BRIEF if brief else site.PAYMENT)
        if not data:return response(403,{})
        if not core.enabled(data['order_id']) and data['action']!='v2_check_payment':return response(503,{'error':'Продажи приостановлены'})
        with admin_web.database() as pool:
            return response(200,site.invoke(pool,data,context,brief))
    except core.ApiError as e:return response(e.code,{'error':e.message})
    except (ValueError,TypeError,KeyError,AttributeError):return response(400,{'error':'Invalid request'})
    except Exception as exc:
        if pilot_stage:
            import traceback
            frames=traceback.extract_tb(exc.__traceback__)
            step=next((str(f.lineno) for f in reversed(frames) if f.filename.endswith('persistence_v2.py')), '-')
            return response(500,{'error':'Pilot failed','stage':pilot_stage,'line':step,'kind':type(exc).__name__})
        return response(500,{'error':'Internal error'})

def brief_handler(event,context):return handle(event,context,True)
def payment_handler(event,context):return handle(event,context,False)
