import asyncio
from types import SimpleNamespace
from typing import Any

import httpx2
import openai
import pytest

from faa.llm import (
    GenerationDefaults,
    LLMProviderError,
    Message,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from faa.llm.openai_compat import (
    OpenAICompatClient,
    parse_response,
    parse_usage,
    to_openai_messages,
    to_openai_tools,
)
from faa.llm.pricing import ModelPricing


def _usage(prompt: int = 100, completion: int = 50, reasoning: int = 30, cached: int = 0) -> Any:
    return SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
    )


def _response(content: str | None = "hi", tool_calls: Any = None, finish: str = "stop") -> Any:
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=msg, finish_reason=finish)],
        usage=_usage(),
        model="openai/gpt-oss-120b",
    )


def _tc(id_: str, name: str, args: str) -> Any:
    return SimpleNamespace(id=id_, function=SimpleNamespace(name=name, arguments=args))


class _FakeSDK:
    """Stands in for openai.OpenAI / AsyncOpenAI; records the create() kwargs."""

    def __init__(
        self, response: Any = None, error: Exception | None = None, is_async: bool = False
    ):
        self.kwargs: dict[str, Any] = {}
        self._response, self._error = response, error
        create = self._acreate if is_async else self._create
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))

    def _create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self._error:
            raise self._error
        return self._response

    async def _acreate(self, **kwargs: Any) -> Any:
        return self._create(**kwargs)


def _client(sdk: Any = None, asdk: Any = None, **kw: Any) -> OpenAICompatClient:
    args: dict[str, Any] = {"provider": "prime", "model": "m", "base_url": "x", "api_key": "k"}
    return OpenAICompatClient(**(args | kw), sdk_client=sdk, async_sdk_client=asdk)


def test_to_openai_messages_full_tool_turn() -> None:
    msgs = [
        Message("user", "Q?"),
        Message("assistant", [TextPart("checking"), ToolCall("c1", "compute_metric", {"a": 1})]),
        Message("user", [ToolResult("c1", '{"v": 7}'), ToolResult("c2", "boom", is_error=True)]),
    ]
    out = to_openai_messages(msgs, system="sys")
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[2]["tool_calls"][0]["function"] == {
        "name": "compute_metric",
        "arguments": '{"a": 1}',
    }
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"v": 7}'}
    assert out[4]["content"].startswith("ERROR:")


def test_to_openai_tools() -> None:
    defs = to_openai_tools([ToolSpec("t", "d", {"type": "object"}, strict=True)])
    assert defs[0]["function"] == {
        "name": "t",
        "description": "d",
        "parameters": {"type": "object"},
        "strict": True,
    }


def test_parse_usage_excludes_cached_from_input() -> None:
    u = parse_usage(_usage(prompt=100, completion=40, reasoning=25, cached=60))
    assert (u.input_tokens, u.cache_read_input_tokens, u.output_tokens, u.reasoning_tokens) == (
        40,
        60,
        40,
        25,
    )
    assert parse_usage(None).input_tokens == 0


def test_parse_response_truncation_and_bad_tool_json() -> None:
    calls = [_tc("a", "compute_metric", '{"name": "xg"}'), _tc("b", "list_matches", "{oops")]
    r = parse_response(_response(None, calls, finish="length"))
    assert r.truncated
    assert r.tool_calls[0].arguments == {"name": "xg"}
    assert r.tool_calls[1].parse_error and r.tool_calls[1].arguments == {}


def test_complete_adds_cost_latency_provider() -> None:
    client = _client(_FakeSDK(_response("ok")), pricing=ModelPricing(0.35, 0.75))
    r = client.complete([Message("user", "hi")])
    assert (r.text, r.provider) == ("ok", "prime")
    assert r.latency_s is not None
    assert r.cost_usd == pytest.approx((100 * 0.35 + 50 * 0.75) / 1e6)


def test_complete_sends_explicit_caps_and_effort() -> None:
    sdk = _FakeSDK(_response("ok"))
    defaults = GenerationDefaults(max_tokens=777, temperature=0.0, effort="xhigh")
    _client(sdk, defaults=defaults).complete(
        [Message("user", "hi")], json_schema={"type": "object"}
    )
    assert sdk.kwargs["max_tokens"] == 777
    assert sdk.kwargs["temperature"] == 0.0  # always explicit
    assert sdk.kwargs["extra_body"] == {"reasoning_effort": "high"}
    assert sdk.kwargs["response_format"]["type"] == "json_schema"
    assert "tools" not in sdk.kwargs


def test_complete_uses_provider_max_tokens_param() -> None:
    sdk = _FakeSDK(_response("ok"))
    client = _client(sdk, max_tokens_param="max_completion_tokens")
    client.complete([Message("user", "hi")], max_tokens=50, temperature=0.5)
    assert sdk.kwargs["max_completion_tokens"] == 50
    assert sdk.kwargs["temperature"] == 0.5
    assert "max_tokens" not in sdk.kwargs


def test_sdk_errors_become_provider_errors() -> None:
    err = openai.APIConnectionError(request=httpx2.Request("POST", "http://x"))
    with pytest.raises(LLMProviderError) as exc:
        _client(_FakeSDK(error=err)).complete([Message("user", "hi")])
    assert exc.value.retryable


def test_acomplete_uses_async_sdk() -> None:
    asdk = _FakeSDK(_response("async ok"), is_async=True)
    r = asyncio.run(_client(asdk=asdk).acomplete([Message("user", "hi")], max_tokens=9))
    assert r.text == "async ok"
    assert asdk.kwargs["max_tokens"] == 9
