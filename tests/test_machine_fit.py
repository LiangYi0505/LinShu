"""Deterministic hardware tiers. No network, model installs or user configuration."""
import unittest
from pathlib import Path
import engines as e,machine_fit as mf,recognize as r
R=e.RECIPES

def hw(ram=8192,available=5600,cores=4,vram=0,**updates):
    gpu=dict(free=vram,total=vram,name='NVIDIA RTX',id='CUDA0') if vram else None
    d=dict(ram=ram,available=available,cores=cores,gpu=gpu,mode='auto',profile='balanced',store=100000,runtime=100000,same=True,ready={'llama'})
    d.update(updates)
    return d

def lead(d,category='日常对话'):
    return next((v for v,t,p in mf.ranked(R,d) if p and v['family']==category),None)
class Tests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(R),114)
        self.assertEqual(len({item['repo'] for item in R}),len(R))
        for model in R:
            self.assertTrue(model['scale']>0)
            if model['kind'] not in (r.TTS,r.ASR,r.JUDGE):
                if model.get('architecture') in ('bert','nomic-bert-moe','eurobert'):
                    self.assertEqual(model['kv_per_token'],0)
                    self.assertIn(model['context'],[512,2048])
                else:self.assertGreater(model['kv_per_token'],0)
                self.assertTrue(model['layers']>0)
                self.assertEqual(len(model['files']),{'Qwen/Qwen3-VL-2B-Instruct':2,'Qwen/Qwen4-35B-A3B':2,'Qwen/Qwen3.8-Flash-Next':4}.get(model['original'],1))
                self.assertTrue(model['files'][0]['name'].endswith('.gguf'))
    def test_cpu(self):
        self.assertEqual(lead(hw(ram=4096,available=2450,cores=2,profile='eco')),R[26])
        self.assertEqual(lead(hw(profile='eco')),R[27])
        self.assertEqual(lead(hw(16384,10500,8)),R[38])
        self.assertEqual(lead(hw(32768,18600,12)),R[39])
    def test_gpu(self):
        self.assertEqual(lead(hw(24576,12100,8,7100)),R[9])
        self.assertEqual(lead(hw(65536,42100,12,23500)),R[37])
        self.assertEqual(lead(hw(24576,12100,8,7100,mode='cpu')),R[38])
        self.assertEqual(lead(hw(24576,12100,8,6100)),R[38])
        self.assertIsNone(lead(hw(mode='gpu')))
        self.assertIn('CPU + GPU',mf.evaluate(R[9],hw(vram=3900)).route)
    def test_shared(self):
        d=hw(ram=8192,available=3400,gpu=dict(id='Vulkan0',free=8000,name='Integrated Graphics'))
        self.assertEqual(mf.evaluate(R[9],d).label,'内存不足')
    def test_changes(self):
        self.assertIsNone(lead(hw(32768,1250,10,16000)))
        self.assertIsNone(lead(hw(available=None)))
        self.assertIsNone(lead(hw(store=None)))
        self.assertIsNone(lead(hw(failed=True)))
        self.assertFalse(mf.ranked(R,hw(store=60),'fit'))
        self.assertEqual(lead(hw(store=640)),R[26])
        self.assertEqual(mf.evaluate(R[11],hw()).level,2)
    def test_voice(self):
        self.assertEqual(mf.evaluate(R[7],hw(store=3000)).level,3)
        self.assertEqual(mf.evaluate(R[7],hw(cores=6,store=3000,same=False,runtime=4096)).level,0)
        self.assertEqual(mf.evaluate(R[7],hw(same=False,runtime=3000)).level,3)
        self.assertEqual(mf.evaluate(R[7],hw(cores=6,ready={'asr'},store=800)).level,0)
        self.assertFalse(mf.evaluate(R[6],hw(vram=32000)).full)
        self.assertEqual(lead(hw(4096,2700,2),'语音识别'),R[17])
    def test_views(self):
        d=hw(16384,11500,8,8000)
        self.assertEqual([v for v,t,p in mf.ranked(R,d,'all')],R)
        self.assertTrue(all(not t.level for v,t,p in mf.ranked(R,d,'fit')))
        self.assertNotIn(R[9],[v for v,t,p in mf.ranked(R,d,installed={R[9]['repo']}) if p])
        self.assertEqual(len({v['family'] for v,t,p in mf.ranked(R,d) if p}),13)
        self.assertEqual(mf.ranked([],d),[])
    def test_dispatch_reserve(self):
        self.assertIsNone(lead(hw(65536,3000,8)))
        self.assertIsNotNone(lead(hw(65536,3000,8,profile='off')))
    def test_same_context_as_engine(self):
        engine=e.Engines(Path('temp'))
        args=engine.command(dict(id='a',path='a.gguf',engine='gguf',kind=r.CHAT,port=9032))
        self.assertEqual(int(args[args.index('-c')+1]),mf.CONTEXT)
        for v in R:
            if v.get('architecture')!='bert':continue
            args=engine.command(dict(id='b',path='b.gguf',engine='gguf',kind=r.EMBED,port=9033,catalog_ctx=v['context'],name=v['name'],why='GGUF'))
            self.assertIn('--embedding',args)
            self.assertEqual(int(args[args.index('-c')+1]),v['context'])
if __name__=='__main__':unittest.main(verbosity=2)
