"""Mistral Medium 3 through Vertex rawPredict on its regional endpoint (httpx)."""

import httpx

from arena.clients._common import TIMEOUT_S, VertexClient
from arena.clients.auth import bearer
from arena.clients.base import TurnResult
from arena.clients.errors import classify_status
from arena.clients.openai_compat import OpenAICompatClient


class MistralClient(VertexClient):
    @property
    def url(self) -> str:
        loc = self.player.location
        return (
            f"https://{loc}-aiplatform.googleapis.com/v1/projects/{self.project}/locations/{loc}"
            f"/publishers/mistralai/models/{self.player.model}:rawPredict"
        )

    def build_request(self, system, messages):
        body = {
            "model": self.player.model,
            "stream": False,
            "max_tokens": self.limits.max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}]
            + [{"role": m.role, "content": m.content} for m in messages],
        }
        if self.player.temperature is not None:
            body["temperature"] = self.player.temperature
        return body

    def send(self, request):
        headers = {
            "Authorization": f"Bearer {bearer(self.credentials)}",
            "x-goog-user-project": self.project,
        }
        resp = httpx.post(self.url, json=request, headers=headers, timeout=TIMEOUT_S)
        if resp.status_code != 200:
            raise classify_status(
                resp.status_code, f"HTTP {resp.status_code}", resp.headers.get("retry-after")
            )
        return resp.json()

    @staticmethod
    def parse_response(raw: dict) -> TurnResult:
        # The response is chat-completions shaped; Mistral Medium 3 has no reasoning tokens.
        return OpenAICompatClient.parse_response(raw)
