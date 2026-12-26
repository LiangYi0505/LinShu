"""Track transport state; upstream readiness is displayed separately."""
from .base import register
from .openai_compat import OpenAICompatRunner

@register()
class HttpBridgeRunner(OpenAICompatRunner):
    runner_type = "http-bridge"
