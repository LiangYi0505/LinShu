"""OpenAI-compatible local engines use the same reader and ownership policy."""
from .base import register
from .local_process import LocalProcessRunner

@register()
class OpenAICompatRunner(LocalProcessRunner):
    runner_type = "openai-compat"
