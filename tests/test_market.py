"""Offline cross-filter, portable-engine storage and upgrade compatibility."""
from pathlib import Path
from types import SimpleNamespace as NS
import tempfile
import unittest
import threading
from unittest.mock import Mock, patch
import download_nodes as dn
import engines
import model_feed
import market_index
import model_search as f
from drawing import assets, catalog
from test_machine_fit import hw


class Market(unittest.TestCase):
    def setUp(self):
        self.page=NS(nodes=NS(choice='auto'), keywords=NS(get=lambda:''),
                     focus_kind=None,judge_family=None,gh_scope='all',fit_view='all',
                     fit_time=1,fit_data=hw(),lib=NS(entries={}),install_only=False,market_facets={})
        self.idx=market_index.Index()

    def test_catalog_102(self):
        import downloads
        p=self.page
        p.app=NS(simple=True)
        for query in ('Kimi 3.2flash','kimi-k3.2-flash','Kimi'):
            p.keywords.get=lambda:query
            v,t,_=self.idx.select(p).rows[0]
            self.assertEqual(v['special'],'云端 API')
            self.assertIsNone(t)
            self.assertNotIn('files',v)
            p.install_only=True
            self.assertFalse(self.idx.select(p).rows)
            p.install_only=False
        p.keywords.get=lambda:'角色扮演'
        self.assertEqual(self.idx.select(p).rows[0][0]['family'],'角色扮演')
        p.focus_kind='角色扮演'
        self.assertEqual(len(self.idx.select(p).rows),2)
        for v in engines.RECIPES[114:]:
            model_feed.valid(v)
            for f in v['files']:
                self.assertTrue(f['sha256'])
                url=dn.link(v,'hf',f)
                self.assertEqual(downloads.parse_link(url,engines.RECIPES),('hf',[v]))
        shard=next(v for v in engines.RECIPES if 'Qwen4-' in v['repo'] and '#Q3' in v['repo'])
        with self.assertRaises(ValueError):model_feed.valid(dict(shard,repo=shard['repo'].replace('Q3_K_XL','Q5_K_M')))

    def test_signature_and_groups(self):
        _,rows=model_feed.unpack(model_feed.BUNDLE.read_bytes())
        self.assertGreaterEqual(len(rows),len(engines.RECIPES))
        for v in [*rows,*f.OFFICIAL,*catalog.IMAGES.values(),*catalog.LINKS]:
            self.assertEqual(sum(f.in_market_group(v,k) for k in f.MARKET_GROUPS),1,v['name'])

    def test_install_filters_reference_entries_not_licenses(self):
        p=self.page
        p.install_only=True
        p.lib.entries={'local':engines.RECIPES[0]}
        res=self.idx.select(p)
        self.assertEqual(res.total,len(engines.RECIPES)+len(catalog.IMAGES))
        self.assertTrue(all(v.get('files') and not v.get('special') and fit for v,fit,_ in res.rows))
        self.assertIn(engines.RECIPES[0]['repo'],res.installed)
        self.assertIs(res,self.idx.select(p))
        p.focus_kind='绘图'
        self.assertEqual(self.idx.select(p).total,len(catalog.IMAGES))
        p.install_only=False
        self.assertGreater(self.idx.select(p).total,len(catalog.IMAGES))

    def test_install_gh_direct_and_other_nodes(self):
        p=self.page
        p.nodes.choice='gh'
        all_count,direct=self.idx.select(p).counts
        self.assertGreater(all_count,direct)
        p.gh_scope='project'
        p.install_only=True
        res=self.idx.select(p)
        self.assertEqual(res.counts,(direct,direct))
        self.assertEqual(len(res.rows),direct)
        self.assertTrue(all(dn.supports(v,'gh') for v,_,_ in res.rows))
        p.focus_kind='语音'
        res=self.idx.select(p)
        self.assertFalse(res.rows)
        self.assertTrue(res.other_nodes)
        p.nodes.choice='auto'
        self.assertTrue(self.idx.select(p).rows)
        p.keywords.get=lambda:'CosyVoice'
        self.assertFalse(self.idx.select(p).rows)
        self.assertTrue(self.idx.select(p).hidden_refs)
        p.keywords.get=lambda:'unlisted-model-55555'
        self.assertFalse(self.idx.select(p).hidden_refs)
        p.keywords.get=lambda:'CosyVoice'
        p.nodes.choice='ms'
        self.assertFalse(self.idx.select(p).other_nodes)

    def test_hardware_options_follow_visible_candidates(self):
        p=self.page
        p.fit_view='fit'
        for kind in f.GROUP_FILTERS:
            p.focus_kind=kind
            p.market_facets={}
            result=self.idx.select(p)
            for key,options in result.options:
                for option in options:
                    p.market_facets={key:option}
                    res=self.idx.select(p)
                    self.assertTrue(res.rows,(kind,key,option))
                    self.assertIn(option,dict(res.options)[key])
        p.fit_view='all'
        p.market_facets={}
        p.focus_kind='绘图'
        p.install_only=True
        self.assertIn('支持参考图',dict(self.idx.select(p).options)['workflow'])

    def test_options_by_use_case(self):
        p=self.page
        for kind,keys in f.GROUP_FILTERS.items():
            p.focus_kind=kind
            result=self.idx.select(p)
            self.assertEqual(tuple(dict(result.options)),keys)
            for key,options in result.options:
                for option in options:
                    p.market_facets={key:option}
                    res=self.idx.select(p)
                    self.assertGreater(res.total,0,(kind,key,option))
                    self.assertLess(res.total,result.total,(kind,key,option))
                    self.assertIn(option,dict(res.options)[key])
            p.market_facets={}
        p.keywords.get=lambda:'sdxl turbo'
        self.assertFalse(self.idx.select(p).options)

    def test_voice_and_judge_traits(self):
        p=self.page
        p.focus_kind='语音'
        p.market_facets={'voice':'声音克隆'}
        rows=self.idx.select(p).rows
        self.assertEqual(len(rows),1)
        self.assertIn('CosyVoice',rows[0][0]['name'])
        p.install_only=True
        result=self.idx.select(p)
        self.assertFalse(result.rows)
        self.assertIn('声音克隆',dict(result.options)['voice'])
        p.market_facets={'voice':'音色设计'}
        self.assertIn('VoiceDesign',self.idx.select(p).rows[0][0]['name'])
        p.market_facets={'language':'中文优化'}
        self.assertIn('Belle',self.idx.select(p).rows[0][0]['name'])
        p.focus_kind='判断与分类'
        p.judge_family='情绪识别'
        p.market_facets['labels']='固定标签'
        self.assertEqual({v['repo'] for v,_,_ in self.idx.select(p).rows},{'Johnson8187/Chinese-Emotion-Small'})
        self.assertFalse(f.accepts({'name':'中文','original':'other/unknown'}, {'language':'中文优化'}))

    def test_retrieval_and_drawing_rules(self):
        p=self.page
        p.focus_kind='检索与排序'
        p.market_facets={'language':'中文优化'}
        self.assertIn('BGE Small',self.idx.select(p).rows[0][0]['name'])
        p.focus_kind='绘图'
        p.market_facets={'workflow':'支持参考图'}
        self.assertEqual({v['graph'] for v,_,_ in self.idx.select(p).rows},catalog.CHECKPOINTS)
        p.market_facets={'series':'MOSS','workflow':'需额外环境'}
        rows=self.idx.select(p).rows
        self.assertEqual(len(rows),4)
        self.assertTrue(all(t is None for v,t,_ in rows))

    def test_moss_reference_visibility(self):
        p=self.page
        p.focus_kind='绘图'
        p.keywords.get=lambda:'moss'
        self.assertEqual(len(self.idx.select(p).rows),6)
        p.market_facets['vram']='8 GB'
        rows=self.idx.select(p).rows
        self.assertTrue(rows)
        self.assertTrue(all(t is None and v.get('quantized') for v,t,_ in rows))
        p.market_facets['format']='GGUF'
        rows=self.idx.select(p).rows
        self.assertTrue(rows)
        self.assertTrue(all(t is None and 'GGUF' in v['name'] for v,t,_ in rows))

    def test_search_facet_composition(self):
        p=self.page
        p.keywords.get=lambda:'千问'
        p.market_facets={'format':'GGUF','quant':'4 位','vram':'4 GB'}
        rows=self.idx.select(p).rows
        self.assertTrue(rows)
        for v,_,_ in rows:
            self.assertEqual(f.file_traits(v),('GGUF','4 位'))
            self.assertLessEqual(f.vram_budget(v),4)
        self.assertFalse(f.accepts({'name':'unknown'},facets={'vram':'8 GB'}))
        self.assertTrue(f.accepts({'name':'unknown'},facets={'vram':'未标明'}))


class Portable(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.lib=NS(engines=NS(home=self.base/'data/runtime'),store=self.base/'models')
        self.dest=self.base/'引擎 目录'
        self.dest.mkdir()

    def test_remember_only_engine_location(self):
        old=assets.Storage.from_library(self.lib)
        new=assets.Storage.set_install_dir(self.lib,self.dest)
        self.assertEqual(new.home,old.home)
        self.assertEqual(new.outputs,old.outputs)
        self.assertEqual(new.models,old.models)
        self.assertEqual(new.archive.parent,self.dest)
        self.assertEqual(assets.Storage.from_library(self.lib),new)
        with patch('drawing.assets.obtain') as download, patch('drawing.assets.unpack') as unpack, \
                patch('drawing.assets.shutil.disk_usage',return_value=NS(free=2**40)):
            new.ensure_engine(threading.Event(), Mock())
            download.assert_called_once()
            self.assertEqual(download.call_args.args[1:4],([assets.URL],assets.SIZE,assets.SHA))
            unpack.assert_called_once()
            self.assertEqual(unpack.call_args.args[1],new.engine)
            self.assertFalse(new.models.exists())

    def test_no_move_no_overwrite(self):
        old=assets.Storage.from_library(self.lib)
        engine=self.dest/old.engine.name
        engine.mkdir()
        (engine/'keep').write_bytes(b'keep')
        with self.assertRaises(ValueError):assets.Storage.set_install_dir(self.lib,self.dest)
        self.assertEqual((engine/'keep').read_bytes(),b'keep')
        self.assertEqual(old,assets.Storage.from_library(self.lib))
        with self.assertRaises(ValueError):assets.Storage.set_install_dir(self.lib,'relative')

if __name__=='__main__':unittest.main()
