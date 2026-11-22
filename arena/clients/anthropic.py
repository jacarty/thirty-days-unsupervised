"""Claude Haiku 5.5 through Vertex (anthropic[vertex])."""

from anthropic import AnthropicVertex

from arena.clients._common import TIMEOUT_S, VertexClient, as_int
from arena.clients.base import TurnResult, clean_version


class AnthropicClient(VertexClient):
    _sdk: AnthropicVertex | None = None

    def build_request(self, system, messages):
        r = self.player.reasoning
        body = {
            "model": self.player.model,
            "max_tokens": self.limits.max_output_tokens,
            "system": system,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "thinking": {"type": r["thinking"]},
            "output_config": {"effort": r["effort"]},
        }
        if self.player.temperature is not None:
            body["temperature"] = self.player.temperature
        return body

    def send(self, request):
        if self._sdk is None:
            self._sdk = AnthropicVertex(
                region=self.player.location,
                project_id=self.project,
                credentials=self.credentials,
                max_retries=0,
                timeout=TIMEOUT_S,
            )
        return self._sdk.messages.create(**request).model_dump(mode="json")

    @staticmethod
    def parse_response(raw: dict) -> TurnResult:
        usage = raw.get("usage") or {}
        details = usage.get("output_tokens_details") or {}
        text = "".join(
            b.get("text") or "" for b in raw.get("content") or [] if b.get("type") == "text"
        )
        # Claude's output_tokens already include thinking tokens.
        return TurnResult(
            text=text,
            input_tokens=as_int(usage.get("input_tokens")),
            output_tokens=as_int(usage.get("output_tokens")),
            reasoning_tokens=as_int(details.get("thinking_tokens")),
            latency_ms=0,
            stop_reason=raw.get("stop_reason"),
            model_version=clean_version(raw.get("model")),
        )
