"""ComfyUI adapter: discover installations, turn live schemas into usable drawing plans."""
from __future__ import annotations

import http.client
from dataclasses import dataclass, field
from pathlib import Path

import recognize
from toolbox import engine, flows, portable
from . import graphs


@dataclass(frozen=True)
class Endpoint:
    root: Path | None
    port: int
    online: bool

    @property
    def label(self):
        if not self.root:
            return f'本机 API · {self.port}'
        prefix = '绘世' if engine.launcher(self.root) or 'aki' in str(self.root).lower() else 'ComfyUI'
        return f'{prefix} · {self.root.parent.name} · ' + (str(self.port) if self.online else '待启动')


@dataclass(frozen=True)
class Plan:
    title: str
    key: str
    route: dict
    custom: bool = False

    @property
    def size(self):
        for node in self.route['workflow'].values():
            a = node['inputs']
            if 'width' in a and 'height' in a:
                return f"{a['width']} × {a['height']}"
        return '按工作流'


@dataclass
class Session:
    endpoint: Endpoint
    version: str
    queued: int
    models: dict
    cache: dict
    plans: list = field(default_factory=list)
    skipped: list = field(default_factory=list)

    @property
    def url(self):
        return f'http://127.0.0.1:{self.endpoint.port}'


@dataclass(frozen=True)
class Selection:
    port: int
    plan: Plan

    def render(self, params, token, report):
        client, _, _ = engine.connect(self.port)
        plan = self.plan
        # Confirm the selected endpoint still has the exact nodes and files before submission.
        _, route, errors = flows.inspect(plan.route['workflow'], client, {}, low=False)
        if not route:
            raise ValueError('服务或模型已变化，请重新检测：' + '；'.join(errors[:2]))
        text = ', '.join(filter(None, (params['prompt'].strip(), graphs.STYLES[params['style']])))
        g = portable.populate(route, text, params['seed'], params['negative'])
        if not plan.custom:
            width, height = graphs.RATIOS[params['ratio']]
            if plan.key not in ('sd15', 'turbo'):
                factor = min(1.5, 768/max(width, height))
                width, height = [int(n*factor)//16*16 for n in (width, height)]
            for n in g.values():
                args = n['inputs']
                if 'width' in args and 'height' in args:
                    args.update(width=width, height=height)
                if params['steps'] and 'steps' in args:
                    args['steps'] = params['steps']
        return client.generate(g, token, report, output=route['mapping']['output_node'])


def discover(storage, saved=None, preferred=8188):
    port = engine.local_port(preferred)
    roots = engine.candidates(saved, storage)
    servers = [Endpoint(root, current or port, bool(current)) for root, current in roots.items()]
    if not any(ep.online and ep.port == port for ep in servers):
        try:
            engine.connect(port)
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            pass
        else:
            # Never associate a server of unknown origin with a folder just because ports match.
            servers.append(Endpoint(None, port, True))
    return sorted(servers, key=lambda ep: (not ep.online, str(ep.root) != saved, ep.port != port))


def import_plan(session, path):
    doc = flows.parse(path)
    info, route, errors = flows.inspect(doc, engine.connect(session.endpoint.port)[0],
                                        session.cache, low=True)
    if not route:
        raise ValueError(info['kind'] + ' · ' + '；'.join(errors[:4]))
    return Plan('导入 · ' + path.stem, 'sd15', route, True)


def restore_imports(session, client, imports, token):
    """Revalidate sanitized routes for this endpoint without rereading the original."""
    for (target, _), plan in imports:
        if target != (session.endpoint.root or session.endpoint.port):
            continue
        recognize.check(token)
        _, checked, errors = flows.inspect(plan.route['workflow'], client, session.cache, low=False)
        if checked:
            session.plans.append(Plan(plan.title, plan.key, checked, True))
        else:
            session.skipped.append(plan.title+'：'+'；'.join(errors[:2]))


def attach(endpoint, token, report, imports=()):
    client, version, jobs = engine.connect(endpoint.port)
    report('正在核对 ComfyUI 模型和节点')
    models, cache = engine.inspect(client)
    session = Session(endpoint, version, jobs, models, cache)
    lookup = {label: key for key, label in flows.PRESETS.items()}
    issues = (ValueError, TypeError, LookupError, AttributeError, RecursionError)
    for title, doc in flows.presets(models).items():
        recognize.check(token)
        try:
            _, route, errors = flows.inspect(doc, client, cache, low=True)
            if route:
                session.plans.append(Plan(title, lookup[title.split(' · ')[0]], route))
            else:
                session.skipped.append(title+'：'+'；'.join(errors[:2]))
        except issues as exc:
            session.skipped.append(title+'：'+str(exc)[:120])
    if endpoint.root:
        folder = endpoint.root / 'user/default/workflows'
        report('识别本机工作流 · 跳过视频和改图')
        # Never traverse nested assets or send workflow text to other services.
        for idx, path in enumerate(folder.glob('*.json')):
            recognize.check(token)
            if idx >= 48:
                break
            try:
                if recognize.linked(path):
                    continue
                doc = flows.parse(path)
                kind = flows.analyze(doc)['kind']
                if kind != '文生图':
                    session.skipped.append(f'{kind} · {path.stem}')
                    continue
                flows.route(doc)  # Reject unknown nodes before making schema requests.
                _, route, errors = flows.inspect(doc, client, cache)
                if route:
                    session.plans.append(Plan('工作流 · '+path.stem, 'sd15', route, True))
                else:
                    session.skipped.append(path.stem+'：'+'；'.join(errors[:2]))
            except issues + (OSError,) as exc:
                session.skipped.append(path.stem+'：'+str(exc)[:120])
    restore_imports(session, client, imports, token)
    return session
