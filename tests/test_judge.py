"""Offline regression checks for the catalog to local judgment path."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import threading,unittest
import download_nodes as dn,engines as e,inventory,recognize as r
import judge_host as host,model_search as finder,playground as pg,dispatch
from test_machine_fit import hw
from machine_fit import evaluate
J=[v for v in e.RECIPES if v['kind']==r.JUDGE]
class Tests(unittest.TestCase):
    def test_groups_and_aliases(self):
        self.assertEqual(len(J),13)
        self.assertEqual({v['family'] for v in J},set(finder.JUDGE_FAMILIES))
        for term in ('路由判断','判断'):
            self.assertTrue(all(finder.matches(v,term) for v in J))
        self.assertEqual(sum(finder.matches(v,'ONNX') for v in J),12)
        for term in ('Chinese-Emotion-Small','johnson8187 中文','八类情绪','pytorch','八种情绪'):
            self.assertEqual([v['repo'] for v in J if finder.matches(v,term)],['Johnson8187/Chinese-Emotion-Small'])
        self.assertEqual(len(host.ChineseEmotion.labels),8)
        for term,kind in zip(['intent','router','classification','sentiment','moderation'],finder.JUDGE_FAMILIES):
            self.assertIn(kind,{v['family'] for v in J if finder.matches(v,term)})
        self.assertEqual({v['kind'] for v in e.RECIPES if finder.matches(v,'知识库')},{r.EMBED,r.RANK})
        self.assertEqual({v['kind'] for v in e.RECIPES if finder.matches(v,'检索')},{r.EMBED})
        self.assertFalse(any(dn.supports(v,'gh') for v in J))
        self.assertEqual(sum(dn.supports(v,'ms') for v in J),4)
        self.assertEqual(sum(v['kind']==r.JUDGE and v['special'] and dn.supports(v,'ms') for v in finder.OFFICIAL),1)
        self.assertEqual(len([v for v in finder.OFFICIAL if finder.matches(v,'Laya')]),2)
    def test_chinese_dialogue(self):
        import scenes
        self.assertEqual(scenes.recipe('mood',1)['repo'],finder.HORIZON)
        self.assertEqual(scenes.recipe('mood',2)['repo'],finder.HORIZON_BASE)
        self.assertEqual(scenes.recipe('intent',0)['repo'],finder.INTENT)
        self.assertEqual({v['repo'] for v in J if finder.matches(v,'中文情绪')},
            {finder.HORIZON,finder.HORIZON_BASE,'Johnson8187/Chinese-Emotion-Small'})
        self.assertTrue(finder.matches(scenes.recipe('intent',0),'中文决策'))
        labels=['love','gratitude','fear']
        limits=dict(zip(labels,[.6,.7,.5]))
        out=host.multi_result(labels,[2,1,-2],limits)
        self.assertEqual(out['labels'],['喜爱','感激'])
        self.assertGreater(sum(out['scores'].values()),1)
        self.assertEqual(host.multi_result(labels,[-4,-4,-4],limits)['labels'],[])
        with self.assertRaises(ValueError):host.multi_result(labels,[0,float('nan'),1],limits)
        for key in (finder.HORIZON,finder.HORIZON_BASE):
            self.assertIn('thresholds.json',[f['name'] for v in J if v['repo']==key for f in v['files']])

    def test_fit(self):
        for v in J:
            t=evaluate(v,hw(vram=24000,mode='gpu'))
            self.assertEqual(t.level,0)
            self.assertIn('PyTorch' if v.get('runtime')=='emotion' else 'ONNX',t.route)
            self.assertFalse(t.full)
            self.assertEqual(evaluate(v,hw(store=3000)).level,3)
            self.assertTrue(evaluate(v,hw(ready={v.get('runtime','judge')},store=3000)).ready)
            self.assertEqual(evaluate(v,hw(available=200)).level,2)
    def test_library(self):
        def transfer(url,path,*args,**kw):
            path.write_bytes(b'{}' if path.suffix=='.json' else b'example')
        def noop(*args):pass
        for v in J:
            with TemporaryDirectory() as tmp,patch.object(e,'transfer',transfer):
                token=threading.Event()
                lib=inventory.Library(Path(tmp))
                rows,stage,reasons=lib.preview([],{},token,noop,v)
                self.assertEqual(len(rows),1)
                self.assertFalse(reasons)
                it=rows[0]
                self.assertEqual(r.mode(it),v.get('runtime','judge'))
                self.assertNotEqual(it['port'],8000)
                self.assertEqual(r.mode(dict(it,kind=r.EMBED)),'')
                self.assertIn(it['judge_mode'],('fixed','choice'))
                self.assertTrue(lib.install(rows,stage,False,None,{},token,noop)[0][-1])
                inventory.discard(stage)
                saved=inventory.Library(tmp).entries[it['id']]
                self.assertFalse(saved['enabled'])
                folder=Path(saved['path']).parent
                self.assertEqual({p.name for p in folder.iterdir()},{f.get('local',f['name']) for f in v['files']})
                self.assertFalse(r.mode(r.scan(folder,token)[0]))
                cmd=lib.engines.command(saved)
                self.assertIn(saved['path'],cmd)
                self.assertIn(saved['judge_mode'],cmd)
                spec=SimpleNamespace(key=it['id'],command=cmd,port=it['port'],runner='',group='',is_bridge=False,final_category=lambda:r.JUDGE)
                self.assertTrue(dispatch.supported(spec))
                self.assertEqual(e.route(it),'/v1/classify' if it['judge_mode']=='fixed' else '/v1/systemone')
    def test_inference_contract(self):
        item=dict(engine='judge')
        spec=SimpleNamespace(key='ls_test',name='demo',port=9008,final_category=lambda:r.JUDGE)
        for task in ['fixed','choice']:
            classifier=object.__new__(host.Classifier)
            classifier.task=task
            classifier.labels=['positive','neutral','negative']
            classifier.positive,classifier.negative=0,2
            classifier.logits=lambda text,hyp=None:[3,0,-1] if not hyp or 'weather' in hyp else [0,1,4]
            item.update(judge_family='情绪识别' if task=='fixed' else '意图识别',judge_lang='en',judge_mode=task)
            def apply(port,route,body,timeout=4):
                self.assertEqual(e.route(dict(item,kind=r.JUDGE)),route)
                return classifier.predict(body)
            call=pg.Call()
            call.request=apply
            txt=pg.guidance(r.JUDGE,item)[2]
            result,_=call.run(spec,item,txt,[],None,None,None)
            self.assertIn('正面' if task=='fixed' else 'weather',result)
            with self.assertRaises(ValueError):classifier.predict(dict(state=''))
            if task=='choice':
                with self.assertRaises(ValueError):call.run(spec,item,'only one option\nhi',[],None,None,None)
            with patch.object(e,'request',apply):
                self.assertIn('已返回判断',e.verify(dict(item,kind=r.JUDGE,id='ls_test',port=9008)))
if __name__=='__main__':unittest.main(verbosity=2)
