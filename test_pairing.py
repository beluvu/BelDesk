"""Protocol tests. No network, keyboard, capture or display required."""
import unittest
import beldesk as b

class Pairing(unittest.TestCase):
    def setUp(self):
        b.reset()
        b.failures.clear()
        self.pin=b.state['pin']
        self.host('status')
    def host(self,action,**kw):
        return b.api(True,action,b.HOST,kw,'127.0.0.1')
    def join(self):
        code,r=b.api(False,'join',self.pin,{'offer':{'type':'offer'}},'192.168.1.2')
        self.assertEqual(code,200)
        return r['sid']
    def test_denied(self):
        self.assertEqual(b.api(False,'join','bad',{},'')[0],403)
        self.assertEqual(b.api(True,'status','bad',{},'')[0],403)
        self.assertEqual(b.api(False,'status',b.HOST,{},'')[0],403)
        sid=self.join()
        self.assertEqual(self.host('input',sid=sid,events=[])[0],403)
        self.assertEqual(b.api(False,'answer',sid,{},'')[0],404)
        self.assertIsNone(b.api(False,'poll',sid,{},'')[1]['answer'])
        self.assertEqual(b.api(False,'join',self.pin,{},'')[0],403)
    def test_view(self):
        sid=self.join()
        self.assertEqual(self.host('answer',sid=sid,answer='ok',control=True)[0],200)
        self.assertEqual(b.api(False,'poll',sid,{},'')[1],{'answer':'ok','control':False})
        self.assertEqual(self.host('input',sid=sid,events=[])[0],403)
        self.assertEqual(b.api(False,'leave',sid,{},'')[0],200)
        self.assertEqual(b.api(False,'poll',sid,{},'')[0],403)
        self.assertNotEqual(b.state['pin'],self.pin)
    def test_reject(self):
        sid=self.join()
        self.assertEqual(self.host('stop',sid=sid)[0],200)
        self.assertEqual(self.host('answer',sid=sid,answer='late',control=False)[0],409)
    def test_limit(self):
        for i in range(8): self.assertEqual(b.api(False,'join','bad',{},'')[0],403)
        self.assertEqual(b.api(False,'join','bad',{},'')[0],429)
if __name__=='__main__': unittest.main()
