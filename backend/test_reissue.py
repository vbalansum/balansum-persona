import test_pilot as t
import unittest,os,json
from unittest.mock import patch
from contextlib import nullcontext
class Reissue(unittest.TestCase):
 def test_rotate(self):
    c,g=t.c,t.g
    event={'action':'pilot_reissue','slot':2}
    row=t.t.Box(status='draft',brief_status=g.site.p.NEW,tariff=1,amount_kopecks=10000,site_legal_at=None,site_offer_at=None,site_audio_at=None,consent_at=None,audio_consent_at=None,submitted_at=None,paid_at=None)
    with patch.dict(os.environ,dict(SALES_ENABLED='0',PILOT_ENABLED='1',LIVE_SIGNING_KEY=t.t.key)),patch.object(g.admin_web,'database',return_value=nullcontext(None)),patch.object(c,'atomic',side_effect=lambda pool,op:op(None)),patch.object(c,'run') as run:
        for i in [1,3]:
            self.assertNotEqual(g.brief_handler(dict(event,slot=i),None)['statusCode'],200)
        run.assert_not_called()
        for attr,val in [('status','paid'),('site_legal_at',1),('submitted_at',1),('amount_kopecks',890000)]:
            with patch.object(row,attr,val):
                run.side_effect=[[[row]]]
                self.assertEqual(g.brief_handler(event,None)['statusCode'],409)
        run.side_effect=[[[row]],[[1]]]
        self.assertEqual(g.brief_handler(event,None)['statusCode'],409)
        for _ in range(2):
            run.side_effect=[[[row]],[[]],[]]
            r=g.brief_handler(event,None)
            self.assertEqual(r['statusCode'],200)
            a=g.site.verify(json.loads(r['body'])['url'].split('#pilot=')[1],t.t.key)
            self.assertEqual(a['order_id'],c.PILOTS[1])
            self.assertEqual(run.call_args.args[2],{'$id':c.PILOTS[1],'$hash':c.digest(a['access_token'])})
        self.assertNotEqual(run.call_args_list[-1].args[2],run.call_args_list[-4].args[2])
