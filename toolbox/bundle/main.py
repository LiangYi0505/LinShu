"""AstrBot v4: command and LLM tool. Never starts services or executes workflows from chat."""
import asyncio
import http.client
import io
import json
import secrets
import threading
from pathlib import Path

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Image
from astrbot.api.star import Star

from .portable import Client, populate

PROFILE = Path(__file__).with_name('binding.json')


def _profile():
    if not PROFILE.is_file() or PROFILE.stat().st_size > 524288:
        raise ValueError('请在林枢 → AI 绘画 → ComfyUI 接入中绑定此实例。')
    obj = json.loads(PROFILE.read_bytes())
    if obj.get('schema') != 1 or not obj.get('active'):
        raise ValueError('林枢绘画已断开，请重新接入。')
    client = Client(obj['port'])
    client.check()
    return obj, client


def status():
    binding, client = _profile()
    q = client.request('/queue', timeout=4)
    jobs = len(q['queue_running']) + len(q['queue_pending'])
    return f"已连接 ComfyUI · {binding['title']} · 队列 {jobs}\n发送 /林枢画图 湖边的松林"


def render(prompt, token):
    binding, client = _profile()
    route = binding['route']
    graph = populate(route, prompt, secrets.randbits(52))
    frame = client.generate(graph, token, lambda *args: None,
                            output=route['mapping']['output_node'], timeout=600)
    out = io.BytesIO()
    frame.save(out, format='PNG')
    return out.getvalue()


def failure(exc):
    if isinstance(exc, TimeoutError):
        return '等待 ComfyUI 超时。请在 ComfyUI 查看队列，避免重复提交。'
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return 'ComfyUI 未连接。请打开林枢 → AI 绘画 → ComfyUI 接入，启动并确认地址。'
    if '显存不足' in str(exc):
        return '显存不足。请在林枢切换到较小的绘画模型后重新接入。'
    if isinstance(exc, ValueError) and str(exc).startswith(('林枢绘画已断开', '请在林枢')):
        return str(exc)
    return '绘画失败，请在林枢检查模型和工作流后重新接入。'


class LinShuDrawing(Star):
    def __init__(self, context, config=None):
        super().__init__(context)
        self.settings = config or {}
        self.task = None
        self.cancel = None

    def allowed(self, event):
        return self.settings.get('admin_only', True) is False or event.is_admin()

    @filter.command('林枢状态')
    async def query(self, event: AstrMessageEvent):
        """检查本机 ComfyUI 与队列。"""
        if not self.allowed(event):
            yield event.plain_result('林枢绘画仅对管理员开放。')
            return
        try:
            result = await asyncio.to_thread(status)
        except Exception as exc:
            result = failure(exc)
        yield event.plain_result(result)

    async def draw(self, event, prompt):
        if not self.allowed(event):
            return '林枢绘画仅对管理员开放。'
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 2000:
            return '请用 1–2000 字描述画面，例如：/林枢画图 夕阳下的湖边木屋'
        if self.task and not self.task.done():
            return '上一张图还在生成，请稍后再试。'
        self.cancel = threading.Event()
        self.task = asyncio.create_task(asyncio.to_thread(render, prompt.strip(), self.cancel))
        try:
            image = await asyncio.shield(self.task)
            await event.send(event.chain_result([Image.fromBytes(image)]))
            return None
        except asyncio.CancelledError:
            self.cancel.set()
            raise
        except Exception as exc:
            return failure(exc)

    @filter.command('林枢画图')
    async def command(self, event: AstrMessageEvent):
        """本机文生图：/林枢画图 描述"""
        prompt = event.get_message_str().partition('林枢画图')[2].strip()
        problem = await self.draw(event, prompt)
        if problem:
            yield event.plain_result(problem)
        event.stop_event()

    @filter.llm_tool(name='linshu_draw')
    async def generate_picture(self, event: AstrMessageEvent, prompt: str):
        """仅当用户明确要求绘制一张图片时调用。结果直接发到本次会话，不要重复调用。

        Args:
            prompt(string): 一张图片的完整画面描述，不含指令前缀。
        """
        if self.settings.get('enable_tool', True) is not True:
            return '自动绘图已关闭，请用 /林枢画图 手动生成。'
        return await self.draw(event, prompt) or '图片已直接发到本次会话。'

    async def terminate(self):
        if self.cancel:
            self.cancel.set()
