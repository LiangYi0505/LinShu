"""A one-result, page-local model index, independent of canvas geometry and hover."""

from dataclasses import dataclass
from urllib.parse import quote

import download_nodes as dn
import engines as e
import machine_fit as mf
import model_search as finder
import recognize as r
from drawing import catalog

ROW = 122
DETAIL = 70


@dataclass
class Results:
    rows: list
    counts: tuple
    suitable: int
    total: int
    installed: set
    other_nodes: bool
    options: tuple = ()
    hidden_refs: bool = False

    def __post_init__(self):
        # Expandable entries come from the unique-repo model inventory. A drawing
        # collection can contain several presets for the same repo and has no expander.
        self.positions = {
            v['repo']: i
            for i, (v, t, _) in enumerate(self.rows)
            if t is not None and v.get('kind') != r.IMAGE
        }

    def height(self, expanded):
        return ROW * len(self.rows) + DETAIL * (expanded in self.positions)

    def visible(self, y, lo, hi, expanded):
        """Jump to the viewport in constant time, even with one expanded row."""
        opened = self.positions.get(expanded, len(self.rows))
        start = max(0, (lo - y - DETAIL) // ROW)
        y += ROW * start + DETAIL * (opened < start)
        for j in range(start, len(self.rows)):
            if y >= hi:
                break
            h = ROW + DETAIL * (j == opened)
            if y + h > lo:
                yield j, y, self.rows[j]
            y += h


def compact(rows, installed, picks):
    """Only group filtered GGUF siblings. Never hide a whole family on a specific search."""
    groups = {}
    for row in rows:
        v,t,_ = row
        if t and v['kind'] in (r.CHAT,r.EMBED,r.RANK) and v.get('sources')!=['gh']:
            groups.setdefault(v['repo'].partition('#')[0], []).append(row)
    variants = {key:sorted(group,key=lambda row:row[0]['size'])
                for key,group in groups.items() if len(group)>1}
    seen=set()
    output=[]
    for row in rows:
        key=row[0]['repo'].partition('#')[0]
        if key in variants and row[1] and row[0].get('sources')!=['gh']:
            if key in seen:
                continue
            seen.add(key)
            def priority(candidate):
                v,fit,lead=candidate
                return (v['repo']!=picks.get(key),v['repo'] not in installed,
                        fit.level,not lead,'Q4_K_M' not in v['name'],fit.need)
            row=min(variants[key],key=priority)
        output.append(row)
    return output,variants


class Index:
    def __init__(self):
        self.key = self.result = None
        self.picks = {}
        self.variants = {}

    def select(self, page):
        node = page.nodes.choice
        gh = node == 'gh'
        query = page.keywords.get().strip()
        kind = page.focus_kind
        install = getattr(page, 'install_only', False)
        scope = 'all' if install else page.gh_scope
        facets = getattr(page,'market_facets',{})
        simple = not gh and getattr(getattr(page,'app',None),'simple',False) and not getattr(page,'market_more',False)
        key = (
            node, simple, tuple(self.picks.items()),
            query,
            kind,
            page.judge_family,
            scope,
            page.fit_view,
            install, tuple(sorted(facets.items())),
            page.fit_time,
            id(page.fit_data),
            page.fit_data.get('store'),
            id(page.lib.entries),
            len(page.lib.entries),
            id(e.RECIPES[0]),
            len(e.RECIPES),
            catalog.REVISION,
        )
        if key == self.key:
            return self.result

        def matches(v):
            if v.get('history') and '1017' not in query:
                return False
            if not finder.matches(v, query):
                return False
            if kind is None:
                return True
            if kind in (r.JUDGE,'判断与分类') and page.judge_family:
                return v['kind'] == r.JUDGE and v['family'] == page.judge_family
            if kind in finder.MARKET_GROUPS:
                return finder.in_market_group(v, kind)
            if kind == r.CHAT:
                return v['family']=='日常对话' or (not simple and v['family']=='角色扮演')
            return kind in (v['kind'], v['family'])

        # Resolve inventory, search and node once per cache key, before applying
        # the optional filters. A GitHub project alone cannot provide weights.
        explicit_quant = any(k in query.casefold() for k in ('8gb', '量化', 'int4', 'gguf', 'compact'))
        show_refs = kind in (r.IMAGE, '绘图') or explicit_quant or facets.get('quant') or facets.get('format') == 'GGUF'
        def allowed(v):
            return not install or (not v.get('special') and bool(v.get('files')))

        recipes = [v for v in e.RECIPES if allowed(v) and matches(v)]
        refs = [v for v in finder.OFFICIAL + catalog.LINKS
                if (v['kind'] != r.IMAGE or show_refs) and matches(v)]
        drawings = [v for v in catalog.IMAGES.values() if matches(v)]
        pool = [v for v in recipes if (gh and not install) or dn.supports(v, node)]
        extras = [] if gh else [v for v in refs + drawings if allowed(v) and dn.supports(v, node)]
        visible = [v for v in pool if not gh or scope == 'all' or
                   (scope == 'direct') == dn.supports(v, 'gh')]
        items = [v for v in pool if finder.accepts(v, facets)]
        direct = [v for v in items if dn.supports(v, 'gh')] if gh else []
        installed = {it.get('repo') for it in page.lib.entries.values()}

        def rank(group):
            return mf.ranked(
                group, page.fit_data, 'all' if page.fit_view == 'all' else 'smart', installed
            )

        if gh:
            rows = [] if scope == 'project' else rank(direct)
            if scope != 'direct':
                rows.extend(rank([v for v in items if not dn.supports(v, 'gh')]))
        else:
            rows = rank(items)
        for v in extras:
            if not finder.accepts(v, facets):
                continue
            if v.get('special'):
                rows.append((v, None, False))
            else:
                level, tag = catalog.level(v, page.fit_data)
                fit = mf.Fit(level, tag, 'ComfyUI', v['description'], '', '', False, 0, False)
                rows.append((v, fit, False))
        total = len(rows)
        suitable = sum(bool(t and not t.level) for _, t, _ in rows)
        candidates = visible + extras
        if page.fit_view == 'fit' and page.fit_time:
            # Keep alternative values switchable but never offer choices with
            # zero hardware matches. Reuse all scores already produced above.
            scores = {id(v): t for v, t, _ in rows}
            def fits(v):
                if v.get('special'):
                    return False
                if id(v) in scores:
                    return not scores[id(v)].level
                if v['kind'] == r.IMAGE:
                    return not catalog.level(v, page.fit_data)[0]
                return not mf.evaluate(v, page.fit_data).level
            candidates = [v for v in candidates if fits(v)]
            rows = [row for row in rows if row[1] and not row[1].level]
        options = finder.options_for(kind, candidates, facets)
        if page.fit_view != 'smart':
            rows.sort(key=finder.newest, reverse=True)
        elif not gh:
            rows.sort(key=lambda row: row[1].level if row[1] else 3)
        self.variants={}
        if simple:
            rows,self.variants=compact(rows,installed,self.picks)
        if finder.fold(query).startswith('kimi'):
            rows.sort(key=lambda row:row[0].get('special')!='云端 API')
        if finder.fold(query) in ('角色扮演','中文角色扮演','陪聊'):
            rows.sort(key=lambda row:row[0]['family']!='角色扮演')
        other = bool(
            not total
            and node != 'auto'
            and any(not dn.supports(v, node) and finder.accepts(v, facets)
                    for v in recipes + drawings + ([] if install else refs))
        )
        hidden_refs = bool(install and not total and any(
            dn.supports(v, node) and finder.accepts(v, facets) for v in refs
        ))
        self.key = key
        self.result = Results(rows, (len(items), len(direct)), suitable, total, installed, other, options, hidden_refs)
        return self.result


def online(query):
    q = quote(query.strip()[:160], safe='')
    return [
        ('Hugging Face', 'https://huggingface.co/models?search=' + q),
        ('ModelScope 魔搭', 'https://modelscope.cn/models?name=' + q),
        ('GitHub', 'https://github.com/search?type=repositories&q=' + q),
        ('Civitai · 绘画', 'https://civitai.com/search/models?query=' + q),
    ]
