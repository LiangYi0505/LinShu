"""Local experiments: correctness, isolation, persistence and cancellation."""
import tempfile,unittest,json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import lab_work as w,recognize as r,playground as pg
from test_dispatch import spec

def response(n=2):
    return dict(data=[dict(index=i,embedding=[3.,4.] if i==0 else [0.,1.]) for i in reversed(range(n))])
def fake(kind=r.EMBED):
    return NS(kind=kind,post=Mock(return_value=response()),key='private-model-key',item={},call=pg.Call(),origin='已加载')

class Speed(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
    def test_first_separate(self):
        client=fake()
        with patch.object(w.time,'perf_counter',side_effect=[0,2,2,2.04,3,3.02,4,4.1]):
            row=w.bench(client,3,Mock())
        self.assertEqual(client.post.call_count,4)
        self.assertEqual(row['samples'],[2000,40,20,100])
        self.assertEqual(w.median(row),40)
        self.assertNotIn(client.key,w.summary(row))
        self.assertEqual(row['output'],2)
    def test_order(self):
        self.assertEqual(w.vectors(fake(),['A','B']),[[.6,.8],[0.,1.]])
        for bad in ([0,0],[float('nan')],[1,2,3],[True,1],None):
            client=fake()
            client.post.return_value['data'][0]['embedding']=bad
            with self.assertRaises(w.Problem):w.vectors(client,['a','b'])
        for ids in ([0,0],[0,2],[1,True],[0]):
            with self.assertRaises(w.Problem):w.ordered([dict(index=i) for i in ids],2,'score')
    def test_stop(self):
        client=fake()
        def interrupt(*args):client.call.cancel()
        with self.assertRaises(InterruptedError):w.bench(client,5,interrupt)
        self.assertEqual(client.post.call_count,0)
    def test_record(self):
        client=fake();row=w.bench(client,3,Mock())
        history=w.History(self.root)
        history.save([row]*45)
        self.assertNotIn(client.key,history.path.read_text('utf8'))
        self.assertEqual(len(w.History(self.root).past(client.key)),40)
        history.path.write_text('not json')
        history.add(row)
        self.assertTrue(history.warning)
        self.assertEqual(history.path.read_text(),'not json')
        self.assertEqual(w.History(self.root).rows,[])
    def test_owner(self):
        s=spec('test',9111)
        rt=NS(state='running',adopted=False,proc=None)
        app=NS(specs={'test':s},runtimes={'test':rt},library=NS(entries={}),manager=NS(host=None))
        local=w.Local(app,'test',Mock())
        with self.assertRaises(w.Problem):local.post('/v1/chat/completions')
        local.call.request.assert_not_called()
    def test_formats(self):
        client=fake(r.RANK)
        client.post.return_value=dict(results=[dict(index=i,relevance_score=i*.5) for i in (1,0,2)])
        self.assertEqual(w.probe(client),3)
        client.kind=r.CHAT
        client.post.return_value=dict(choices=[dict(message=dict(content='你好'))])
        self.assertEqual(w.probe(client),2)
        client.kind=r.JUDGE
        client.post.return_value=dict(answers=dict(intent=dict(choice=0)))
        self.assertEqual(w.probe(client),1)
        client.post.return_value=dict(answers=dict(intent=dict(choice='2')))
        with self.assertRaises(w.Problem):w.probe(client)

import retrieval as lab

class Retrieval(unittest.TestCase):
    def test_parse(self):
        for s in lab.SAMPLES:
            q,docs,star=lab.parse(s)
            self.assertTrue(q and 0<=star<len(docs))
            self.assertNotIn('★',''.join(docs))
        self.assertEqual(lab.parse('问\r\n  \n★ A \nA'),('问',['A','A'],0))
        for s in ('','问\nA','问\n★\nB','问\n★a\n★b','问\n'+('a\n'*41),'问\nA\n'+'B'*281):
            with self.assertRaises(w.Problem):lab.parse(s)
    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            file=Path(d)/'文档.md'
            file.write_text(lab.EXAMPLE,encoding='utf-8-sig',newline='')
            self.assertEqual(lab.load_text(file),lab.EXAMPLE)
            for raw in (b'\xff',b'\x00x',b'x'*65537):
                file.write_bytes(raw)
                with self.assertRaises(w.Problem):lab.load_text(file)
    def search(self,answer,expected=1,n=2):
        a=fake();b=fake(r.RANK)
        a.post.side_effect=[response(1),response(2),dict(data=[dict(embedding=[-3.,-4.])])]
        b.post.return_value=answer
        result=lab.search([a,b],('问',['甲','乙','丙'],expected),n,Mock())
        b.post.assert_called_once_with('/v1/rerank',query='问',documents=['甲','乙'],top_n=2)
        return result
    def test_two_stages(self):
        result=self.search(dict(results=[dict(index=1,relevance_score=.9),dict(index=0,relevance_score=.1)]))
        self.assertEqual((result['before'],result['after']),(2,1))
        self.assertEqual([v['id'] for v in result['rows']],[1,0])
        self.assertAlmostEqual(result['rows'][0]['cos'],.8)
        self.assertIn('乙',lab.report(result))
        self.assertNotIn('丙',lab.report(result))
    def test_miss(self):
        result=self.search(dict(results=[dict(index=i,score=0) for i in (0,1)]),2)
        self.assertIn('未召回',lab.outcome(result))
        self.assertIsNone(result['after'])
    def test_rank_failure(self):
        result=self.search(dict(results=[dict(index=5,relevance_score=float('inf'))]))
        self.assertFalse(result['ranked'])
        self.assertTrue(result['error'])
        self.assertTrue(all(row['rerank'] is None for row in result['rows']))
    def test_no_rank(self):
        a=fake();a.post.side_effect=[response(1),response(2)]
        result=lab.search([a],lab.parse('问\n一\n二'),5,Mock())
        self.assertEqual(len(result['rows']),2)
        self.assertEqual(result['error'],'')
        self.assertFalse(result['ranked'])
    def test_cancel(self):
        a=fake();a.call.cancel()
        with self.assertRaises(InterruptedError):lab.search([a],lab.parse('问\n一\n二'),5,Mock())
        a.post.assert_not_called()
