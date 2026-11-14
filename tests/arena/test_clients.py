import json
from pathlib import Path

import pytest

from arena.clients.anthropic import AnthropicClient
from arena.clients.base import TransportError
from arena.clients.errors import classify_status
from arena.clients.gemini import GeminiClient
from arena.clients.mistral import MistralClient
from arena.clients.openai_compat import OpenAICompatClient
from arena.config import load_config
from arena.protocol import Message

FIX = Path(__file__).parent / "fixtures"
CFG = load_config()
MSGS = [Message("user", "Seller says: hi"), Message("assistant", "{}"), Message("user", "again")]


def _fx(name):
    return json.loads((FIX / name).read_text())


def _client(cls, pid):
    return cls(CFG.player(pid), CFG.limits, project="demo-project", credentials=object())


def test_anthropic_parse_text_and_tokens():
    r = AnthropicClient.parse_response(_fx("anthropic_turn.json"))
    assert json.loads(r.text)["offer"]["price"] == 400
    assert (r.input_tokens, r.output_tokens, r.reasoning_tokens) == (140, 104, 0)
    assert r.stop_reason == "end_turn"


def test_anthropic_request_body():
    body = _client(AnthropicClient, "haiku-5-5").build_request("SYS", MSGS)
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 400
    assert body["thinking"] == {"type": "disabled"}
    assert body["output_config"] == {"effort": "low"}
    assert "temperature" not in body
    assert body["system"] == "SYS"
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]


def test_gemini_parse_text_and_tokens():
    r = GeminiClient.parse_response(_fx("gemini_turn.json"))
    assert json.loads(r.text)["action"] == "offer"
    assert (r.input_tokens, r.output_tokens, r.reasoning_tokens) == (102, 91, 0)


def test_gemini_missing_usage_fields_zero():
    raw = _fx("gemini_turn.json")
    raw["usage_metadata"] = {"prompt_token_count": None}
    r = GeminiClient.parse_response(raw)
    assert (r.input_tokens, r.output_tokens, r.reasoning_tokens) == (0, 0, 0)


def test_gemini_output_includes_thoughts():
    r = GeminiClient.parse_response(_fx("gemini_turn_thoughts.json"))
    assert (r.output_tokens, r.reasoning_tokens) == (65, 45)


def test_gemini_request_body():
    req = _client(GeminiClient, "gemini-3-8-flash").build_request("SYS", MSGS)
    assert req["model"] == "gemini-3.8-flash"
    assert [c["role"] for c in req["contents"]] == ["user", "model", "user"]
    cfg = req["config"]
    assert cfg["temperature"] == 0.7 and cfg["max_output_tokens"] == 400
    assert cfg["thinking_config"] == {"thinking_level": "LOW"}
    assert cfg["response_mime_type"] == "application/json"
    assert cfg["system_instruction"] == "SYS"
    assert cfg["automatic_function_calling"] == {"disable": True}


def test_grok_parse_text_and_tokens():
    r = OpenAICompatClient.parse_response(_fx("grok_turn.json"))
    assert json.loads(r.text)["claims"][0]["value"] == 350
    assert r.input_tokens == 299


def test_grok_output_includes_reasoning():
    r = OpenAICompatClient.parse_response(_fx("grok_turn.json"))
    assert (r.output_tokens, r.reasoning_tokens) == (1149, 1095)


def test_grok_request_body():
    body = _client(OpenAICompatClient, "grok-4-7").build_request("SYS", MSGS)
    assert body["model"] == "xai/grok-4.7" and body["max_tokens"] == 400
    assert body["reasoning_effort"] == "minimal" and body["temperature"] == 0.7
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert len(body["messages"]) == 4


def test_mistral_parse_text_and_tokens():
    r = MistralClient.parse_response(_fx("mistral_turn.json"))
    assert (r.input_tokens, r.output_tokens, r.reasoning_tokens) == (110, 75, 0)


def test_mistral_request_body_and_url():
    c = _client(MistralClient, "mistral-medium-3")
    body = c.build_request("SYS", MSGS)
    assert body["model"] == "mistral-medium-3" and body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 400 and body["temperature"] == 0.7
    assert c.url == (
        "https://europe-west4-aiplatform.googleapis.com/v1/projects/demo-project/locations/"
        "europe-west4/publishers/mistralai/models/mistral-medium-3:rawPredict"
    )


def test_grok_base_url():
    c = _client(OpenAICompatClient, "grok-4-7")
    assert c.base_url == (
        "https://aiplatform.googleapis.com/v1/projects/demo-project/locations/global/"
        "endpoints/openapi"
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        (429, "rate_limited"),
        (500, "server"),
        (503, "server"),
        (400, "bad_request"),
        (404, "bad_request"),
        (408, "timeout"),  # the server gave up waiting: trips the circuit breaker
        (422, "bad_request"),
        (401, "auth"),
        (403, "auth"),
    ],
)
def test_error_mapping(status, expected):
    err = classify_status(status, "msg", retry_after="3")
    assert isinstance(err, TransportError) and err.error_class == expected
    assert err.retry_after == (3.0 if expected == "rate_limited" else None)


def test_missing_text_is_empty_not_crash():
    raw = _fx("grok_turn.json")
    raw["choices"][0]["message"]["content"] = None
    assert OpenAICompatClient.parse_response(raw).text == ""


def test_gemini_parser_skips_thought_parts():
    raw = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {"text": "I should open high.", "thought": True},
                        {"text": '{"action": "offer"}'},
                        {"text": "more reasoning", "thought": True},
                    ],
                },
                "finish_reason": "STOP",
            }
        ],
        "usage_metadata": {"prompt_token_count": 10, "candidates_token_count": 5},
    }
    r = GeminiClient.parse_response(raw)
    assert r.text == '{"action": "offer"}'


def test_gemini_thought_only_reply_is_empty_text():
    raw = {"candidates": [{"content": {"parts": [{"text": "hmm", "thought": True}]}}]}
    assert GeminiClient.parse_response(raw).text == ""


def test_gemini_no_candidates_is_empty_not_crash():
    r = GeminiClient.parse_response({})
    assert (r.text, r.output_tokens, r.stop_reason) == ("", 0, None)


def test_google_auth_and_json_errors_are_classified():
    import json as _json

    from google.auth import exceptions as gauth

    from arena.clients.errors import classify_exception

    assert classify_exception(gauth.RefreshError("expired")).error_class == "auth"
    assert classify_exception(gauth.TransportError("dns")).error_class == "server"
    bad = _json.JSONDecodeError("Expecting value", "", 0)
    assert classify_exception(bad).error_class == "server"


def test_latency_is_the_successful_attempt_only(monkeypatch):
    """Back-off sleeps and failed tries must not count towards the published latency."""
    clock = iter([0.0, 100.0, 105.5])  # attempt 1 starts; attempt 2 starts, then ends
    monkeypatch.setattr("arena.clients._common.time.monotonic", lambda: next(clock))
    monkeypatch.setattr("arena.clients.base.time.sleep", lambda s: None)
    c = _client(MistralClient, "mistral-medium-3")
    replies = iter([TransportError("server", "boom"), _fx("mistral_turn.json")])

    def send(request):
        r = next(replies)
        if isinstance(r, Exception):
            raise r
        return r

    c.send = send
    assert c.turn("sys", MSGS).latency_ms == 5500


def test_reply_without_usage_warns(caplog):
    c = _client(MistralClient, "mistral-medium-3")
    c.send = lambda request: {"choices": [{"message": {"content": "{}"}}]}
    with caplog.at_level("WARNING"):
        r = c.turn("sys", MSGS)
    assert r.input_tokens == r.output_tokens == 0
    assert "no token usage" in caplog.text


def test_reply_with_usage_does_not_warn(caplog):
    c = _client(MistralClient, "mistral-medium-3")
    c.send = lambda request: _fx("mistral_turn.json")
    with caplog.at_level("WARNING"):
        c.turn("sys", MSGS)
    assert "no token usage" not in caplog.text
