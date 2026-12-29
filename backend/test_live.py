import sys,types,os,uuid,json,unittest
from unittest.mock import patch
from types import SimpleNamespace as Box
from contextlib import nullcontext
y=types.ModuleType('ydb');y.iam=types.ModuleType('ydb.iam')
sys.modules.update({'ydb':y,'ydb.iam':y.iam})
import gateway_entry as g, payment_v2 as v, payment_entry as pay, index as c, cleanup_entry as cleanup, return_v2 as ret
oid='live-brief-'+uuid.uuid4().hex
pid=str(uuid.uuid4())
key='K'*48
provider=dict(test=False,id=pid,amount=dict(value='8900.00',currency='RUB'),metadata=dict(order_id=oid),status='succeeded',paid=True)
class Live(unittest.TestCase):
 def setUp(self):
    p=patch.dict(os.environ,{'LIVE_SIGNING_KEY':key},clear=True);p.start();self.addCleanup(p.stop)
 def test_closed(self):
    self.assertEqual(g.brief_handler(dict(path='/live-brief',httpMethod='GET'),None)['statusCode'],503)
    self.assertEqual(g.payment_handler(dict(path='/payment'),None)['statusCode'],404)
    with self.assertRaises(c.ApiError):v.require_store()
 def test_page(self):
    os.environ['SALES_ENABLED']='1'
    r=g.brief_handler(dict(path='/live-brief',httpMethod='GET'),None)
    self.assertEqual(r['statusCode'],200)
    self.assertNotIn('тестов',r['body'].lower())
 def test_begin(self):
    os.environ['SALES_ENABLED']='1'
    headers={'origin':g.site.ORIGIN,'content-type':'application/json'}
    e=dict(path='/live-brief',httpMethod='POST',headers=headers,body='{"action":"begin"}')
    auth=dict(order_id=oid,access_token='A'*43)
    with patch.object(g.admin_web,'database',return_value=nullcontext(None)),patch.object(g.site.p,'start',return_value=auth):
        ticket=json.loads(g.brief_handler(e,None)['body'])['ticket']
    headers['x-balansum-site-invite']=ticket
    e['body']=json.dumps(dict(action='v2_legal_accept',adult=True,personal_data=True,legal_version=g.site.legal.VERSION))
    data=g.site.decode(e,key,g.site.BRIEF)
    self.assertEqual(data['order_id'],oid)
    with self.assertRaises(c.ApiError):g.site.verify(ticket+'x',key)
    with self.assertRaises(c.ApiError):g.site.decode(e,key,g.site.PAYMENT)
 def test_validation(self):
    self.assertEqual(pay.verify(provider,oid,pid),provider)
    for d in [dict(test=True),dict(amount=dict(value='1.00',currency='RUB')),dict(amount=dict(value='8900.00',currency='USD')),dict(id=str(uuid.uuid4())),dict(paid=False),dict(metadata={})]:
        with self.assertRaises(c.ApiError):pay.verify(dict(provider,**d),oid,pid)
 def test_return(self):
    t=ret.link(oid,key).split('#receipt=')[1]
    self.assertEqual(ret.verify_ticket(t,key),oid)
    with self.assertRaises(c.ApiError):ret.verify_ticket(t.replace('live','test'),key)
 def test_cleanup(self):
    order=Box(order_id=oid,status='paid',paid_at=None,expired=True,amount_kopecks=890000,tariff=1)
    self.assertEqual(cleanup.decision(order,[],None)[0],'paid_protected')
    order.status='awaiting_payment'
    self.assertEqual(cleanup.decision(order,[],None)[0],'unknown_payment')
    a=Box(yookassa_payment_id=pid,order_id=oid,amount_kopecks=890000,currency='RUB',status='pending',paid_at=None)
    self.assertEqual(cleanup.decision(order,[a],lambda _:provider)[0],'reconcile_paid')
    self.assertEqual(cleanup.decision(order,[a],lambda _:None)[0],'unknown_payment')
 def test_retry(self):
    a=Box(order_id=oid,idempotency_key=ret.attempt_key(oid),yookassa_payment_id=None)
    with patch.object(v,'reserve',return_value=a),patch.object(c,'atomic',return_value=True),patch.object(pay,'api',return_value=provider) as api,patch.object(pay,'register'):
        v.create(None,{});v.create(None,{})
        self.assertEqual(*api.call_args_list)
        self.assertEqual(api.call_args.args[3],a.idempotency_key)
        self.assertNotIn('receipt',api.call_args.args[2])
        a.yookassa_payment_id=pid;v.create(None,{})
        self.assertEqual(api.call_args.args[0],'GET')
if __name__=='__main__':unittest.main()
