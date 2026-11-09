"""Build the right client for each pinned player."""

from typing import Any

from arena.clients._common import VertexClient
from arena.clients.anthropic import AnthropicClient
from arena.clients.gemini import GeminiClient
from arena.clients.mistral import MistralClient
from arena.clients.openai_compat import OpenAICompatClient
from arena.config import Config, Player

_BY_PROVIDER: dict[str, type[VertexClient]] = {
    "anthropic": AnthropicClient,
    "google": GeminiClient,
    "openai-compat": OpenAICompatClient,
    "mistral-rawpredict": MistralClient,
}


def make_client(p: Player, cfg: Config, project: str, credentials: Any) -> VertexClient:
    return _BY_PROVIDER[p.provider](p, cfg.limits, project, credentials)
