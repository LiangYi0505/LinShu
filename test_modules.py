"""Offline tests for the local drawing adapter. No local services or chat data required."""
import copy
import io
import json
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from drawing import catalog, connector, graphs
from toolbox import bridge, engine, flows, plugins, portable


def sample():
    return graphs.build(catalog.IMAGES['sd15'], 'original', 123, negative='negative')


class Workflow(unittest.TestCase):
    def test_supported_graphs(self):
        for key in flows.PRESETS:
            with self.subTest(key=key):
                doc = graphs.build(catalog.IMAGES[key], 'old', 123)
                route = flows.route(doc)
                graph = portable.populate(route, '松林', 500)
                self.assertIn('松林', json.dumps(graph, ensure_ascii=False))
                self.assertEqual(route, flows.route(route['workflow']))

    def test_canvas_and_output(self):
        graph = sample()
        graph['10'] = graph.pop('9')
        graph['10']['class_type'] = 'SaveImage'
        graph['10']['inputs']['filename_prefix'] = 'do-not-keep'
        canvas = dict(nodes=[], links=[])
        for key, node in graph.items():
            inputs, values = [], []
            for field, value in node['inputs'].items():
                item = {'name': field}
                if isinstance(value, list):
                    item['link'] = len(canvas['links'])
                    canvas['links'].append([item['link'], int(value[0]), value[1], int(key), len(inputs)])
                else:
                    item['widget'] = {'name': field}
                    values.append(value)
                    if field == 'seed':
                        values.append('randomize')
                inputs.append(item)
            canvas['nodes'].append(dict(id=int(key), type=node['class_type'],
                                        inputs=inputs, widgets_values=values))
        original = copy.deepcopy(canvas)
        route = flows.route(canvas)
        self.assertEqual(route['mapping']['output_node'], '10')
        self.assertEqual(route['workflow']['10']['class_type'], 'PreviewImage')
        self.assertNotIn('do-not-keep', str(route))
        self.assertNotIn('original', str(route))
        self.assertEqual(canvas, original)
        self.assertEqual(route, flows.route({'prompt': graph}))

    def test_literal_substitution(self):
        route = flows.route(sample())
        old = copy.deepcopy(route)
        text = '湖水 {"value": "sky"}'
        g = portable.populate(route, text, 998, '雨')
        self.assertEqual(g['4']['inputs']['text'], text)
        self.assertEqual(g['5']['inputs']['text'], '雨')
        self.assertEqual(g['7']['inputs']['seed'], 998)
        self.assertEqual(old, route)
        with self.assertRaises(ValueError):
            portable.populate(route, ' ', 1)

    def test_light_mode(self):
        doc = sample()
        doc['6']['inputs'].update(width=1536, height=1024, batch_size=4)
        sized = flows.route(doc)['workflow']['6']['inputs']
        self.assertEqual(sized, dict(width=768, height=512, batch_size=1))
        self.assertEqual(flows.route(doc, low=False)['workflow']['6']['inputs']['width'], 1536)
        for key, field, value in [('7','steps',61), ('6','height',0), ('6','width',False),
                                  ('6','batch_size',5), ('7','cfg',float('inf'))]:
            other = copy.deepcopy(doc)
            other[key]['inputs'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                flows.route(other)

    def test_only_text_to_image(self):
        for name, kind in [('SaveVideo','视频'),('LoadImage','改图'),('UnknownNode','文生图')]:
            doc = {**sample(), 'extra': dict(class_type=name, inputs={})}
            self.assertEqual(flows.analyze(doc)['kind'],kind)
            with self.assertRaises(ValueError):
                flows.route(doc)

    def test_no_ambiguous_fields_or_invalid_edges(self):
        for key, field, value in [('7','negative',['4',0]), ('8','samples',['9',0]),
                                  ('7','positive',['missing',0]), ('1','ckpt_name','../x.safetensors')]:
            doc = sample()
            doc[key]['inputs'][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                flows.route(doc)
        doc = sample()
        doc['10'] = doc['9']
        with self.assertRaises(ValueError):
            flows.route(doc)

    def test_missing_weights(self):
        doc = sample()
        data = {'CheckpointLoaderSimple': {'input': {'required': {'ckpt_name': [['other.safetensors']]}}}}
        with patch.object(flows, 'schema', return_value={}):
            _, route, errors = flows.inspect(doc, Mock(), data)
        self.assertIsNone(route)
        self.assertTrue(any('缺少模型' in s for s in errors))


class Local(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def test_local_only(self):
        for value in (8188, '8188', 'http://127.0.0.1:8188/', 'http://localhost:8188'):
            self.assertEqual(engine.local_port(value), 8188)
        for value in (None, 80, 65536, 'http://example.org:8888', 'http://127.0.0.1:8188/v1',
                      'https://localhost:8188', 'http://a@localhost:8888', 'http://localhost:8188?x=1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                engine.local_port(value)

    def test_explicit_installation(self):
        root = self.folder / 'ComfyUI'
        (root/'comfy').mkdir(parents=True)
        (root/'main.py').touch()
        with self.assertRaises(ValueError):
            engine.locate(self.folder)
        (root/'models').mkdir()
        self.assertEqual(engine.locate(self.folder),root)
        self.assertIsNone(engine.interpreter(root))

    def test_preferences(self):
        path = self.folder/'modules.json'
        cat = plugins.Catalog(path)
        self.assertEqual(cat.state['enabled'], [])
        cat.enable('comfyui', True)
        cat.set_port('comfyui', 8190)
        saved = plugins.Catalog(path)
        self.assertEqual(saved.state, cat.state)
        with self.assertRaises(ValueError):
            cat.set_port('comfyui', -1)
        self.assertEqual(plugins.Catalog(path).state, saved.state)
        path.write_bytes(b'{')
        self.assertEqual(plugins.Catalog(path).state['enabled'], [])
        self.assertTrue(path.with_name('modules.corrupt.json').exists())

    def test_never_stop_shared_or_busy(self):
        owner = engine.Owner(self.folder)
        with patch.object(owner, '_terminate') as kill:
            with self.assertRaises(ValueError):
                owner.stop()
            owner.port = 8188
            with patch.object(owner,'owns',return_value=True), patch.object(engine,'queue_size',return_value=1):
                with self.assertRaises(ValueError):
                    owner.stop()
            kill.assert_not_called()

    def test_restart_idle_clock_after_short_job(self):
        owner = engine.Owner(self.folder)
        latest = {}
        freed = []
        def request(path, *args, **kwargs):
            if path == '/prompt':
                return {'exec_info': {'queue_remaining':0}}
            if path == '/queue':
                return {'queue_running':[], 'queue_pending':[]}
            if path.startswith('/history'):
                return latest
            self.assertEqual(path,'/free')
            freed.append(args[0])
        with patch.object(owner,'owns',return_value=True), patch.object(engine.comfy,'Client') as client, \
                patch.object(engine.time,'monotonic',side_effect=[5,186,365,367,800]):
            client.return_value.request.side_effect = request
            owner.sweep(180)
            latest['new'] = {}
            owner.sweep(180)
            owner.sweep(180)
            self.assertEqual(freed, [])
            owner.sweep(180)
            owner.sweep(180)
            self.assertEqual(freed, [dict(unload_models=True,free_memory=True)])

    def test_unknown_service_not_associated_with_folder(self):
        with patch.object(engine,'candidates',return_value={self.folder:None}), patch.object(engine,'connect'):
            servers = connector.discover(Mock())
        self.assertTrue(servers[0].online)
        self.assertIsNone(servers[0].root)
        self.assertFalse(servers[1].online)

    def test_import_persists_only_on_matching_server_with_current_nodes(self):
        ep = connector.Endpoint(self.folder,8188,True)
        session = connector.Session(ep,'test',0,{}, {})
        route = flows.route(sample())
        plan = connector.Plan('导入 · tree', 'sd15', route, True)
        imports = [((self.folder,plan.title),plan), ((8189,plan.title),plan)]
        token = threading.Event()
        with patch.object(flows,'inspect',return_value=({},route,[])) as check:
            connector.restore_imports(session,Mock(),imports,token)
            self.assertEqual(session.plans,[plan])
            self.assertEqual(check.call_count,1)
            session.plans.clear()
            check.return_value = ({},None,['模型已移走'])
            connector.restore_imports(session,Mock(),imports,token)
            self.assertFalse(session.plans)
            self.assertIn('模型已移走',session.skipped[0])

    def test_correct_output_node(self):
        client = portable.Client(8188)
        ident = str(uuid.uuid4())
        buf = io.BytesIO()
        Image.new('RGB', (20, 21)).save(buf, format='PNG')
        row = {'outputs':{'98': {'images':[dict(filename='image.png',type='temp')]}}}
        token = Mock()
        token.wait.return_value = token.is_set.return_value = False
        with patch.object(client,'request',side_effect=[dict(prompt_id=ident), {ident:row}, buf.getvalue()]):
            frame = client.generate({}, token, Mock(), output='98')
        self.assertEqual(frame.size,(20,21))

    def bot(self):
        config = self.folder/'core/data/cmd_config.json'
        config.parent.mkdir(parents=True)
        config.write_bytes(b'{"config_version":6,"provider":[],"provider_settings":{}}')
        return bridge.Bot(config,'demo',False)

    def test_install_rebind_disconnect(self):
        bot = self.bot()
        keep = bot.config.read_bytes()
        route = flows.route(sample())
        with patch.object(engine,'connect',side_effect=lambda p: (portable.Client(p),'v1',0)), \
                patch.object(flows,'inspect',return_value=({},route,[])):
            self.assertIn('重启',bridge.bind(bot,8188,'model',route))
            self.assertEqual(bridge.profile(bot)['port'],8188)
            self.assertTrue(all((bot.folder/name).is_file() for name in bridge.FILES))
            bridge.bind(bot,8189,'model',route)
            prev = bot.folder/'binding.previous.json'
            self.assertEqual(json.loads(prev.read_bytes())['port'],8188)
            self.assertEqual(bridge.profile(bot)['port'],8189)
            bridge.disconnect(bot)
            self.assertFalse(bridge.profile(bot)['active'])
            self.assertEqual(json.loads(prev.read_bytes())['port'],8189)
        self.assertEqual(bot.config.read_bytes(),keep)

    def test_preserve_existing_plugin(self):
        bot = self.bot()
        bot.folder.mkdir(parents=True)
        item = bot.folder/'main.py'
        item.write_bytes(b'# a different version')
        with self.assertRaises(ValueError):
            bridge.disconnect(bot)
        self.assertEqual(item.read_bytes(), b'# a different version')


if __name__ == '__main__':
    unittest.main()
