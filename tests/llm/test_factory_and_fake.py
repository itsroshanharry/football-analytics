from typing import Any

import pytest

from faa.config import Settings
from faa.llm import LLMClient, LLMResponse, Message, get_llm_client
from faa.llm.anthropic_client import AnthropicClient
from faa.llm.fake import ScriptedLLMClient


def _settings(**env: Any) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("FAA_LLM_PROVIDER", "FAA_LLM_MODEL", "FAA_LLM_EVAL_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_factory_default_is_anthropic() -> None:
    client = get_llm_client(_settings(ANTHROPIC_API_KEY="test-key"))
    assert isinstance(client, AnthropicClient)
    assert client.model == "claude-opus-5-5"


def test_factory_eval_model() -> None:
    client = get_llm_client(_settings(ANTHROPIC_API_KEY="test-key"), for_evals=True)
    assert client.model == "claude-sonnet-5-5"


def test_factory_unimplemented_provider() -> None:
    with pytest.raises(NotImplementedError):
        get_llm_client(_settings(FAA_LLM_PROVIDER="groq"))


def test_scripted_client_satisfies_protocol() -> None:
    resp = LLMResponse(text="12", tool_calls=[], stop_reason="end_turn", model="fake")
    client = ScriptedLLMClient([resp])
    assert isinstance(client, LLMClient)
    assert client.complete([Message("user", "q")], system="s").text == "12"
    assert client.calls[0].system == "s"
    with pytest.raises(RuntimeError):
        client.complete([Message("user", "again")])
