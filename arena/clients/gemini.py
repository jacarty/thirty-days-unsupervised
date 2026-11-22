"""Gemini 3.8 Flash through Vertex (google-genai in Vertex mode)."""

from google import genai
from google.genai import types

from arena.clients._common import TIMEOUT_S, VertexClient, as_int
from arena.clients.base import TurnResult, clean_version


class GeminiClient(VertexClient):
    _sdk: genai.Client | None = None

    def build_request(self, system, messages):
        r = self.player.reasoning
        return {
            "model": self.player.model,
            "contents": [
                {
                    "role": "model" if m.role == "assistant" else "user",
                    "parts": [{"text": m.content}],
                }
                for m in messages
            ],
            "config": {
                "system_instruction": system,
                "temperature": self.player.temperature,
                "max_output_tokens": self.limits.max_output_tokens,
                "response_mime_type": "application/json",
                "thinking_config": {"thinking_level": r["thinking_level"].upper()},
                "automatic_function_calling": {"disable": True},
            },
        }

    def send(self, request):
        if self._sdk is None:
            self._sdk = genai.Client(
                vertexai=True,
                project=self.project,
                location=self.player.location,
                credentials=self.credentials,
                http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000)),
            )
        resp = self._sdk.models.generate_content(
            model=request["model"],
            contents=request["contents"],
            config=types.GenerateContentConfig(**request["config"]),
        )
        return resp.model_dump(mode="json", exclude_none=True)

    @staticmethod
    def parse_response(raw: dict) -> TurnResult:
        usage = raw.get("usage_metadata") or {}
        candidates = raw.get("candidates") or [{}]
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text") or "" for p in parts if not p.get("thought"))
        thoughts = as_int(usage.get("thoughts_token_count"))
        # Gemini reports thinking separately from candidates; both are billed as output.
        return TurnResult(
            text=text,
            input_tokens=as_int(usage.get("prompt_token_count")),
            output_tokens=as_int(usage.get("candidates_token_count")) + thoughts,
            reasoning_tokens=thoughts,
            latency_ms=0,
            stop_reason=candidates[0].get("finish_reason"),
            model_version=clean_version(raw.get("model_version")),
        )
