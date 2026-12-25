"""Persistent registry for optional integrations; no module starts by registration."""
import json,os
from pathlib import Path
from .protocol import Capability,Module,Registry

class Catalog:
    def __init__(self,path):
        self.path=Path(path)
        self.registry=Registry()
        self.registry.register(Module('comfyui','选择本机引擎','绘画引擎',
          '接入已有 ComfyUI、官方便携版或绘世整合包，复用本机模型与工作流。',
          settings=('本机目录','本机端口','资源隔离','低显存','空闲卸载')))
        self.registry.register(Module('astrbot','AstrBot · 林枢绘画','应用接入',
          '将确认过的 ComfyUI 文生图工作流接入指定 AstrBot 实例。',
          settings=('实例','绘画工作流','低显存','备份','验证')))
        self.modules={x['id']:x for x in [m.describe() for m in self.registry.all()]}
        self.state={'schema':1,'enabled':[],'preferred':{'comfyui':8188},'instances':{}}
        self._load()
    def _load(self):
        try:
            if self.path.stat().st_size>65536:raise ValueError('module state too large')
            d=json.loads(self.path.read_bytes())
            if (type(d) is not dict or d.get('schema')!=1 or
                type(d.get('enabled')) is not list or type(d.get('preferred')) is not dict or
                type(d.get('instances')) is not dict):raise ValueError('invalid module state')
            self.state=d
        except FileNotFoundError: pass
        except (OSError,ValueError,TypeError,RecursionError):
            try:os.replace(self.path,self.path.with_name('modules.corrupt.json'))
            except OSError:pass
    def update(self, mutator):
        import copy,tempfile
        proposed=copy.deepcopy(self.state);mutator(proposed)
        if len(json.dumps(proposed))>65536:raise ValueError('模块设置过多')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='.modules-',dir=self.path.parent)
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:json.dump(proposed,f,ensure_ascii=False,indent=2)
            Path(tmp).replace(self.path)
        finally:Path(tmp).unlink(missing_ok=True)
        self.state=proposed
    def enable(self,key,value):
        if key not in self.modules:raise ValueError('未知模块')
        def change(d):
            row=d['enabled']
            if value and key not in row:row.append(key)
            elif not value and key in row:row.remove(key)
        self.update(change)
    def set_port(self,key,port):
        if key not in ('comfyui','astrbot') or type(port)!=int or not 1024<=port<=65535:raise ValueError('端口无效')
        self.update(lambda d:d['preferred'].__setitem__(key,port))
    def set_instance(self,module,slot,row):
        if module not in self.modules or len(slot)>64 or len(json.dumps(row))>8192:raise ValueError('实例设置无效')
        self.update(lambda d:d['instances'].__setitem__(module+':'+slot,row))

# A directory is the identity of a local install. Port alone only identifies
# a manually supplied, directory-less API; unrelated servers often share 8188.
def slot(root, port):
    import hashlib
    target = 'dir:' + os.path.normcase(os.path.normpath(str(root))) if root else 'api:' + str(port)
    return 'comfyui:' + hashlib.sha256(target.encode('utf8')).hexdigest()[:32]


class Profiles:
    def __init__(self, catalog):
        self.catalog = catalog

    @staticmethod
    def _port(value):
        return value if type(value) is int and 1024 <= value <= 65535 else 8188

    def records(self):
        state = self.catalog.state
        results = {}
        for key, row in state['instances'].items():
            if not key.startswith('comfyui:') or not isinstance(row, dict):
                continue
            root = row.get('root')
            if not isinstance(root, str) or (root and (not Path(root).is_absolute()
                    or Path(root).drive.startswith(chr(92)) or len(root) > 2048)):
                continue
            port = self._port(row.get('port', state['preferred'].get('comfyui')))
            identifier = slot(root, port)
            if key != identifier and (key != 'comfyui:local' or identifier in results):
                continue
            results[identifier] = dict(row, port=port)
        return results

    def active(self):
        preferred = self.catalog.state['preferred']
        current = preferred.get('comfyui_active')
        records = self.records()
        if isinstance(current, str) and current in records:
            return records[current]
        return next(iter(records.values()), {})

    def lookup(self, ep):
        return self.records().get(slot(ep.root, ep.port), {})

    def remember(self, ep, plan=None, enabled=None):
        from . import flows
        key = slot(ep.root, ep.port)
        record = dict(self.lookup(ep), root=str(ep.root or ''), port=ep.port)
        if plan is not None:
            record.update(plan=plan.title, digest=flows.digest(plan.route))
            if plan.custom and plan.title.startswith('导入 · '):
                self._save_import(record, plan)
                record['imported'] = True
            else:
                record.pop('imported', None)

        def change(state):
            rows = state['instances']
            previous = rows.get('comfyui:local')
            if isinstance(previous, dict) and 'root' in previous:
                # Freeze the legacy record's old port before changing the preference.
                previous.setdefault('port', self._port(state['preferred'].get('comfyui')))
            rows[key] = record
            state['preferred'].update(comfyui=ep.port, comfyui_active=key)
            if enabled is not None:
                state['enabled'] = [k for k in state['enabled'] if k != 'comfyui']
                if enabled:
                    state['enabled'].append('comfyui')
        self.catalog.update(change)

    def _file(self, record):
        key = slot(record['root'], record['port']).split(':')[1]
        return self.catalog.path.parent / 'workflows' / (key + '.json')

    def _save_import(self, record, plan):
        # Only the normalized, allowlisted graph; no original file or prompt.
        from downloads import atomic
        from recognize import linked
        path = self._file(record)
        raw = json.dumps(plan.route['workflow'], ensure_ascii=False, allow_nan=False).encode('utf8')
        if len(raw) > 524288:
            raise ValueError('导入的工作流过大，无法记住此方案。')
        path.parent.mkdir(parents=True, exist_ok=True)
        if linked(path.parent) or (path.exists() and linked(path)):
            raise ValueError('工作流记录目录为链接，未写入。')
        atomic(path, raw)

    def imported(self, ep):
        # Caller must additionally validate the graph against the current API.
        from . import flows
        from drawing.connector import Plan
        from recognize import linked
        row = self.lookup(ep)
        if not row.get('imported') or not isinstance(row.get('plan'),str):
            return None
        path = self._file(row)
        try:
            if linked(path.parent) or linked(path) or path.stat().st_size > 524288:
                return None
            route = flows.route(json.loads(path.read_bytes()), low=False)
            if flows.digest(route) == row.get('digest'):
                return Plan(row['plan'], 'sd15', route, True)
        except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, AttributeError):
            pass
        return None
