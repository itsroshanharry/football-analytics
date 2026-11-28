from typing import Any

import pytest

from faa.config import Settings
from faa.llm import LLMClient, LLMResponse, Message, get_llm_client, parse_model_spec
from faa.llm.anthropic_client import AnthropicClient
from faa.llm.fake import ScriptedLLMClient
from faa.llm.openai_compat import OpenAICompatClient
from faa.llm.pricing import ModelPricing

PRICE = ModelPricing(0.35, 0.75)


def _settings(**env: Any) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for var in list(os.environ):
        if var.startswith("FAA_LLM_") or var.endswith("_API_KEY"):
            monkeypatch.delenv(var, raising=False)


def test_parse_model_spec() -> None:
    ms = parse_model_spec("prime:openai/gpt-oss-120b")
    assert (ms.provider, ms.model) == ("prime", "openai/gpt-oss-120b")
    assert str(ms) == "prime:openai/gpt-oss-120b"
    assert parse_model_spec("custom:org/model:v2").model == "org/model:v2"


@pytest.mark.parametrize("bad", ["gpt-4o", "nope:model", "prime:", ":model"])
def test_parse_model_spec_rejects(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_model_spec(bad)


def test_default_model_is_prime_openai_compat() -> None:
    client = get_llm_client(settings=_settings(PRIME_API_KEY="k"), pricing=PRICE)
    assert isinstance(client, OpenAICompatClient)
    assert client.provider == "prime"
    assert client.model == "openai/gpt-oss-120b"


def test_switch_provider_by_spec_only() -> None:
    s = _settings(ANTHROPIC_API_KEY="k", OPENAI_API_KEY="k2")
    claude = get_llm_client("anthropic:claude-opus-5-5", settings=s)
    assert isinstance(claude, AnthropicClient)
    assert claude.pricing is not None  # static price table
    oai = get_llm_client("openai:gpt-5-mini", settings=s, pricing=PRICE)
    assert isinstance(oai, OpenAICompatClient)
    assert oai.max_tokens_param == "max_completion_tokens"


def test_generation_defaults_come_from_settings() -> None:
    s = _settings(PRIME_API_KEY="k", FAA_LLM_MAX_TOKENS=1000, FAA_LLM_TEMPERATURE=0.3)
    client = get_llm_client(settings=s, pricing=PRICE)
    assert isinstance(client, OpenAICompatClient)
    assert client.defaults.max_tokens == 1000
    assert client.defaults.temperature == 0.3


def test_blank_effort_means_none() -> None:
    assert _settings(FAA_LLM_EFFORT="").llm_effort is None
    assert _settings(FAA_LLM_EFFORT="none").llm_effort is None
    assert _settings().llm_effort == "low"


def test_missing_key_is_a_clear_error() -> None:
    with pytest.raises(ValueError, match="PRIME_API_KEY"):
        get_llm_client("prime:openai/gpt-oss-20b", settings=_settings(), pricing=PRICE)


def test_custom_provider_needs_base_url() -> None:
    with pytest.raises(ValueError, match="CUSTOM_LLM_BASE_URL"):
        get_llm_client("custom:m", settings=_settings(CUSTOM_LLM_API_KEY="k"), pricing=PRICE)
    client = get_llm_client(
        "custom:m",
        settings=_settings(CUSTOM_LLM_API_KEY="k", CUSTOM_LLM_BASE_URL="http://localhost:8000/v1"),
        pricing=PRICE,
    )
    assert client.provider == "custom"


def test_prime_team_header() -> None:
    from faa.llm.providers import resolve_endpoint

    ep = resolve_endpoint("prime", _settings(PRIME_API_KEY="k", PRIME_TEAM_ID="team1"))
    assert ep.headers == {"X-Prime-Team-ID": "team1"}
    assert ep.base_url == "https://api.pinference.ai/api/v1"
    assert resolve_endpoint("prime", _settings(PRIME_API_KEY="k")).headers == {}


def test_scripted_client_satisfies_protocol() -> None:
    resp = LLMResponse(text="12", tool_calls=[], stop_reason="end_turn", model="fake")
    client = ScriptedLLMClient([resp])
    assert isinstance(client, LLMClient)
    assert client.complete([Message("user", "q")], system="s").text == "12"
    assert client.calls[0].system == "s"
    with pytest.raises(RuntimeError):
        client.complete([Message("user", "again")])
