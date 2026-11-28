from types import SimpleNamespace
from typing import Any

from faa.llm import Message, TextPart, ToolCall, ToolResult, ToolSpec
from faa.llm.anthropic_client import (
    FALLBACK_BETA,
    AnthropicClient,
    parse_response,
    to_anthropic_messages,
    to_anthropic_tools,
)
from faa.llm.pricing import STATIC_PRICES


def _sdk_response(blocks: list[Any], stop_reason: str = "end_turn") -> SimpleNamespace:
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop_reason,
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


class _FakeSDK:
    """Stands in for anthropic.Anthropic; records the create() kwargs."""

    def __init__(self, response: SimpleNamespace) -> None:
        self.kwargs: dict[str, Any] = {}
        self._response = response
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        self.kwargs = kwargs
        return self._response


def _client(sdk: _FakeSDK) -> AnthropicClient:
    return AnthropicClient("claude-opus-5-5", sdk_client=sdk)


def test_to_anthropic_messages_neutral_parts() -> None:
    msgs = [
        Message("user", "How many shots?"),
        Message("assistant", [TextPart("Checking."), ToolCall("t1", "compute_metric", {"a": 1})]),
        Message("user", [ToolResult("t1", '{"value": 12}')]),
    ]
    out = to_anthropic_messages(msgs)
    assert out[0] == {"role": "user", "content": "How many shots?"}
    assert out[1]["content"][1] == {
        "type": "tool_use",
        "id": "t1",
        "name": "compute_metric",
        "input": {"a": 1},
    }
    assert out[2]["content"][0]["tool_use_id"] == "t1"


def test_raw_assistant_content_is_replayed_unchanged() -> None:
    raw = [SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text="hi")]
    out = to_anthropic_messages([Message("assistant", [TextPart("hi")], raw_content=raw)])
    assert out[0]["content"] == raw


def test_to_anthropic_tools_strict_flag() -> None:
    spec = ToolSpec("list_matches", "List matches", {"type": "object"}, strict=True)
    assert to_anthropic_tools([spec])[0]["strict"] is True
    assert "strict" not in to_anthropic_tools([ToolSpec("x", "y", {})])[0]


def test_parse_response_text_tools_and_raw_blocks() -> None:
    blocks = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text="Spain had "),
        SimpleNamespace(type="tool_use", id="t9", name="compute_metric", input={"name": "shots"}),
    ]
    r = parse_response(_sdk_response(blocks, stop_reason="tool_use"))
    assert r.text == "Spain had "
    assert r.tool_calls == [ToolCall("t9", "compute_metric", {"name": "shots"})]
    assert r.stop_reason == "tool_use"
    assert r.to_message().raw_content == blocks


def test_complete_sends_fallbacks_effort_and_no_temperature() -> None:
    sdk = _FakeSDK(_sdk_response([SimpleNamespace(type="text", text="{}")]))
    client = AnthropicClient(
        "claude-opus-5-5", sdk_client=sdk, pricing=STATIC_PRICES["anthropic:claude-opus-5-5"]
    )
    r = client.complete(
        [Message("user", "x")], system="sys", effort="low", temperature=0.7, json_schema={}
    )
    assert sdk.kwargs["betas"] == [FALLBACK_BETA]
    assert sdk.kwargs["fallbacks"] == "default"
    assert sdk.kwargs["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": {}},
    }
    assert sdk.kwargs["system"] == "sys"
    assert sdk.kwargs["max_tokens"] == 4096
    assert "temperature" not in sdk.kwargs
    assert r.provider == "anthropic" and r.cost_usd is not None


def test_refusal_is_returned_not_raised() -> None:
    r = _client(_FakeSDK(_sdk_response([], stop_reason="refusal"))).complete([Message("user", "x")])
    assert r.stop_reason == "refusal"
