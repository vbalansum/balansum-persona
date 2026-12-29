import test_live as t
from unittest.mock import patch,MagicMock
from contextlib import nullcontext
import unittest,os,json
import admin_v2
g,c=t.g,t.c
class Pilot(unittest.TestCase):
 def setUp(self):
    env=patch.dict(os.environ,dict(SALES_ENABLED='0',PILOT_ENABLED='1',LIVE_SIGNING_KEY=t.key),clear=True)
    env.start();self.addCleanup(env.stop)
    for name,value in [('TypedValue',lambda v,kind:(v,kind)),('PrimitiveType',t.Box(Uint64='Uint64'))]:
        fix=patch.object(c.ydb,name,value,create=True);fix.start();self.addCleanup(fix.stop)
    self.pool=MagicMock()
    self.pool.execute_with_retries.return_value=[t.Box(rows=[])]
    db=patch.object(g.admin_web,'database',return_value=nullcontext(self.pool))
    db.start();self.addCleanup(db.stop)
 def issue(self,n):
    return g.brief_handler({'action':'pilot_invite','slot':n},None)
 def test_issues(self):
    for n in (1,2,3):
        r=self.issue(n)
        self.assertEqual(r['statusCode'],200)
        ticket=json.loads(r['body'])['url'].split('#pilot=')[1]
        a=g.site.verify(ticket,t.key)
        self.assertEqual(a['order_id'],c.PILOTS[n-1])
        self.assertEqual(self.pool.execute_with_retries.call_args.args[1]['$price'],(10000,'Uint64'))
    for n in (0,4,True,'1'):self.assertEqual(self.issue(n)['statusCode'],400)
    self.pool.execute_with_retries.return_value=[t.Box(rows=[1])]
    self.assertEqual(self.issue(1)['statusCode'],409)
 def test_safe_error(self):
    self.pool.execute_with_retries.side_effect=RuntimeError('sensitive details')
    r=self.issue(1)
    self.assertEqual(r['statusCode'],500)
    self.assertNotIn('sensitive',r['body'])
    self.assertEqual(json.loads(r['body'])['kind'],'RuntimeError')
 def test_public_closed(self):
    self.assertEqual(g.brief_handler(dict(path='/live-brief',httpMethod='GET'),None)['statusCode'],503)
    r=g.brief_handler(dict(path='/live-brief',httpMethod='GET',queryStringParameters={'pilot':'1'}),None)
    self.assertEqual(r['statusCode'],200)
    self.assertIn('100 ₽',r['body']);self.assertNotIn('8 900',r['body'])
    self.assertIn('amount_kopecks!==10000',r['body'])
    self.assertFalse(c.enabled(t.oid))
    os.environ['PILOT_ENABLED']='0'
    self.assertEqual(self.issue(1)['statusCode'],403)
 def test_payment(self):
    for oid in c.PILOTS:
        p=dict(t.provider,metadata=dict(order_id=oid),amount=dict(currency='RUB',value='100.00'))
        t.pay.verify(p,oid,t.pid)
        with self.assertRaises(c.ApiError):t.pay.verify(dict(p,amount=t.provider['amount']),oid,t.pid)
        with self.assertRaises(c.ApiError):t.pay.verify(dict(p,metadata=dict(order_id=t.oid)),t.oid,t.pid)
        a=t.Box(order_id=oid,idempotency_key=t.ret.attempt_key(oid),yookassa_payment_id=None)
        with patch.object(t.v,'reserve',return_value=a),patch.object(c,'atomic',return_value=True),patch.object(t.pay,'api',return_value=p) as api,patch.object(t.pay,'register'):
            t.v.create(None,{});t.v.create(None,{})
            self.assertEqual(*api.call_args_list)
            self.assertEqual(api.call_args.args[2]['amount'],p['amount'])
 def test_list(self):
    rows=[t.Box(order_id=oid,amount_kopecks=amt,client_name='A',paid_at='1',safety_review_required=False) for oid in (t.oid,*c.PILOTS) for amt in [10000,890000]]
    self.pool.execute_with_retries.return_value=[t.Box(rows=rows)]
    self.assertEqual([o['amount_kopecks'] for o in admin_v2.list_orders(self.pool)['orders']],[890000,10000,10000,10000])

