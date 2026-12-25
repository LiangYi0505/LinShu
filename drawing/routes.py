"""Drawing downloads use the same nodes as the model hub, but not its installer."""

from browser_links import open_url

import download_nodes as dn

SHORT = {'auto': '自动优选', 'ms': '魔搭', 'mirror': 'HF 镜像', 'hf': 'HF 原站', 'gh': 'GitHub'}


def selected(nodes, card, override=None):
    """Per-card choice beats the global preference. Never invent a missing source."""
    node = nodes.choice if override is None else override
    if node == 'auto' or dn.supports(card, node):
        return node
    if override is not None:
        raise ValueError('该模型没有这个下载来源。')
    return 'auto'


def resolve(nodes, card, override=None):
    node = selected(nodes, card, override)
    return nodes.order(card) if node == 'auto' else [node]


def options(nodes, card, override=None):
    current = selected(nodes, card, override)
    items = [('auto', '自动优选 · 按测速排序，失败时换源')]
    for node in nodes.order(card):
        result = nodes.results.get(node)
        latency = str(result) + ' ms' if type(result) is int else result or (
            '测速中' if nodes.testing else '未测速'
        )
        spec = card.get('source_files', {}).get(node, card)
        items.append((node, f"{dn.LABEL[node]} · {latency} · {spec['rev'][:12]}"))
    return [(key, ('✓  ' if key == current else '    ') + title) for key, title in items]


def source_menu(page, card):
    """Selecting a repository opens the drawing page; installation still needs consent."""
    if not card.get('files'):
        return reference_menu(page, card)

    def choose(key):
        if key == 'license':
            return open_url(page.app,'https://huggingface.co/' + card['original'])
        drawing = page.app.open_drawing(card['key'])
        if drawing and not drawing.busy:
            drawing.select_source(key)

    items = options(page.nodes, card)
    items.append(('license', '查看原模型与许可 ↗'))
    page.menu(items, choose)


def reference_menu(page, card):
    """External model pages are *not* installable, even if one is on ModelScope."""
    items = [(k, '打开 ' + dn.LABEL[k] + ' 模型页 ↗') for k in page.nodes.order(card)]
    if not items:
        return page.app.toast('暂无可用模型页面。', 'error')
    page.menu(items, lambda k: open_url(page.app,dn.page(card, k)))
