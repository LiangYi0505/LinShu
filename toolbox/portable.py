"""Loopback ComfyUI client shared verbatim with the standalone AstrBot plugin."""
import copy
import http.client
import io
import json
import time
import uuid
from urllib.parse import urlencode

from PIL import Image

HOST = '127.0.0.1'


def _check(token):
    if token.is_set():
        raise InterruptedError('已停止等待，ComfyUI 队列不受影响')


def populate(route, text, seed, negative=''):
    """Only write to slots already resolved at binding time. Input is always literal."""
    if not isinstance(text, str) or not text.strip() or len(text) > 3100:
        raise ValueError('请输入简短的画面描述')
    graph = copy.deepcopy(route['workflow'])
    fields = route['mapping']['fields']
    if 'positive_prompt' not in fields:
        raise ValueError('工作流没有提示词入口')
    for key, value in [('negative_prompt', negative), ('positive_prompt', text.strip()), ('seed', seed)]:
        if key not in fields:
            continue
        slot = fields[key]
        node = graph[slot['node_id']]['inputs']
        field = slot['input_name']
        if field not in ('text','prompt','negative_prompt','seed','noise_seed') or field not in node:
            raise ValueError('提示词映射异常，请重新接入')
        node[field] = value
    return graph


class Client:
    def __init__(self, port):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise ValueError('请填写 1024 到 65535 之间的本机端口')
        self.port = port

    def request(self, path, data=None, *, raw=False, timeout=8):
        conn = http.client.HTTPConnection(HOST, self.port, timeout=timeout)
        try:
            payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
            conn.request(
                'GET' if payload is None else 'POST', path, payload, {'Content-Type': 'application/json'}
            )
            response = conn.getresponse()
            limit = (24 if raw else 4) * 1024**2
            buf = response.read(limit + 1)
            if len(buf) > limit:
                raise ValueError('ComfyUI 响应超过大小限制')
            if response.status != 200:
                reason = '请核对版本、模型及工作流组件'
                try:
                    obj = json.loads(buf)
                    reason = (
                        str(obj.get('error', {}).get('message', reason))
                        + ' '
                        + str(obj.get('node_errors', ''))[:200]
                    )
                except (ValueError, AttributeError):
                    pass
                raise ValueError(f'ComfyUI {response.status}：' + reason)
            return buf if raw else json.loads(buf)
        finally:
            conn.close()

    def check(self):
        stats = self.request('/system_stats', timeout=2)
        if (
            not isinstance(stats, dict)
            or not isinstance(stats.get('system'), dict)
            or not isinstance(stats.get('devices'), list)
        ):
            raise ValueError('这个端口不是可用的 ComfyUI 服务')

    def generate(self, graph, token, report, *, output="9", timeout=1800):
        _check(token)
        result = self.request('/prompt', {'prompt': graph, 'client_id': str(uuid.uuid4())}, timeout=25)
        ident = str(uuid.UUID(result['prompt_id']))
        start = time.monotonic()
        while True:
            if token.wait(0.6):
                _check(token)
            elapsed = int(time.monotonic() - start)
            if elapsed > timeout:
                raise TimeoutError('等待超时，ComfyUI 可能仍在处理，请先查看队列')
            report(f'正在生成 · {elapsed} 秒', 0, 0)
            row = self.request('/history/' + ident).get(ident)
            if not row:
                continue
            if row.get('status', {}).get('status_str') == 'error':
                detail = next(
                    (
                        str(m[1].get('exception_message', ''))
                        for m in row['status'].get('messages', [])
                        if m[0] == 'execution_error'
                    ),
                    '',
                )
                if 'out of memory' in detail.lower():
                    raise ValueError('显存不足，请先释放显存或改用轻量方案')
                raise ValueError('工作流执行失败：' + (detail[:160] or '请核对模型和引擎版本'))
            files = row.get('outputs', {}).get(str(output), {}).get('images', [])
            if not files:
                raise ValueError('任务结束但未返回图片')
            item = files[0]
            args = {k: item.get(k, '') for k in ('filename', 'subfolder', 'type')}
            if args['type'] not in ('temp', 'output'):
                raise ValueError('引擎返回的图片类型无效')
            _check(token)
            buf = self.request('/view?' + urlencode(args), raw=True, timeout=20)
            with Image.open(io.BytesIO(buf)) as im:
                if im.format != 'PNG' or im.width * im.height > 4096**2:
                    raise ValueError('不是受支持的 PNG 图片')
                pixels = im.convert('RGB')
                pixels.info.clear()
                return pixels
