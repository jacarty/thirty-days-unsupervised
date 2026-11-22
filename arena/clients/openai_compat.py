"""Grok 4.7 through Vertex's OpenAI-compatible endpoint (openai client, Google token)."""

from openai import OpenAI

from arena.clients._common import TIMEOUT_S, VertexClient, as_int
from arena.clients.auth import bearer
from arena.clients.base import TurnResult, clean_version


class OpenAICompatClient(VertexClient):
    @property
    def base_url(self) -> str:
        loc = self.player.location
        host = (
            "aiplatform.googleapis.com" if loc == "global" else f"{loc}-aiplatform.googleapis.com"
        )
        return f"https://{host}/v1/projects/{self.project}/locations/{loc}/endpoints/openapi"

    def build_request(self, system, messages):
        body = {
            "model": self.player.model,
            "max_tokens": self.limits.max_output_tokens,
            "messages": [{"role": "system", "content": system}]
            + [{"role": m.role, "content": m.content} for m in messages],
            **self.player.reasoning,
        }
        if self.player.temperature is not None:
            body["temperature"] = self.player.temperature
        return body

    def send(self, request):
        # A fresh client per call carries a fresh token; the token is refreshed only on expiry.
        sdk = OpenAI(
            base_url=self.base_url,
            api_key=bearer(self.credentials),
            default_headers={"x-goog-user-project": self.project},
            max_retries=0,
            timeout=TIMEOUT_S,
        )
        return sdk.chat.completions.create(**request).model_dump(mode="json")

    @staticmethod
    def parse_response(raw: dict) -> TurnResult:
        usage = raw.get("usage") or {}
        reasoning = as_int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
        choice = (raw.get("choices") or [{}])[0]
        # Grok's reasoning tokens are outside completion_tokens and not capped by max_tokens.
        return TurnResult(
            text=(choice.get("message") or {}).get("content") or "",
            input_tokens=as_int(usage.get("prompt_tokens")),
            output_tokens=as_int(usage.get("completion_tokens")) + reasoning,
            reasoning_tokens=reasoning,
            latency_ms=0,
            stop_reason=choice.get("finish_reason"),
            model_version=clean_version(raw.get("model")),
        )
