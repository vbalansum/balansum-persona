from test_live import *
import admin_auth_r7 as a,admin_web as w
from urllib.parse import urlencode
class Admin(unittest.TestCase):
 def setUp(self):
    self.key='b'*64
    self.url='https://example.apigw.yandexcloud.net'
    self.headers={'host':self.url[8:],'origin':self.url,'content-type':'application/x-www-form-urlencoded'}
    self.state=a.initial()
    for p in (patch.dict(os.environ,dict(ADMIN_KEY=self.key,ADMIN_ORIGIN=self.url),clear=True),patch.object(w,'database',lambda:nullcontext(None)),patch.object(c,'atomic',lambda pool,op:op(None)),patch.object(a,'read',lambda tx:self.state),patch.object(a,'write',lambda tx,s:self.state.update(s))):
        p.start();self.addCleanup(p.stop)
 def call(self,body=None):
    return g.brief_handler(dict(path='/admin',headers=self.headers,httpMethod='POST' if body else 'GET',body=body),None)
 def login(self,k):
    return self.call(urlencode(dict(action='login',username='admin',key=k)))
 def test_key(self):
    self.assertNotIn('otp',self.call()['body'])
    self.assertEqual(self.login('c'*64)['statusCode'],403)
    r=self.login(self.key);self.assertEqual(r['statusCode'],303)
    cookie=r['headers']['Set-Cookie'];self.assertIn('HttpOnly',cookie)
    self.headers['cookie']=cookie.split(';')[0]
    self.assertNotEqual(self.call()['body'],w.LOGIN)
    self.call('action=logout')
    self.assertEqual(self.call()['body'],w.LOGIN)
 def test_limit(self):
    for i in range(5):self.assertEqual(self.login('c'*64)['statusCode'],403)
    self.assertEqual(self.login(self.key)['statusCode'],429)
 def test_session(self):
    _,t=a.login(None,self.key)
    self.assertGreater(a.check(None,t),0)
    a.login(None,self.key)
    self.assertEqual(a.check(None,t),0)
    with patch.object(a.time,'time',return_value=2000):
        self.state=a.initial();_,t=a.login(None,self.key)
    self.assertEqual(a.check(None,t),0)
 def test_origin(self):
    self.headers['origin']='https://example.org'
    self.assertEqual(self.login(self.key)['statusCode'],403)
 def test_missing(self):
    del os.environ['ADMIN_KEY']
    self.assertNotEqual(self.call()['statusCode'],200)
