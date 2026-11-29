"""Model fallback (faa.llm.fallback): no network, scripted clients."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from faa.config import Settings
from faa.llm import get_app_llm_client
from faa.llm.fallback import FallbackClient
from faa.llm.types import LLMProviderError, LLMResponse, Message


class Fake:
    def __init__(self, model: str, fail: LLMProviderError | None = None) -> None:
        self.provider, self.model, self.fail, self.calls = "prime", model, fail, 0

    def complete(self, messages: Any, **kwargs: Any) -> LLMResponse:
        self.calls += 1
        if self.fail:
            raise self.fail
        return LLMResponse(text="ok", tool_calls=[], stop_reason="end_turn", model=self.model)

    async def acomplete(self, messages: Any, **kwargs: Any) -> LLMResponse:
        return self.complete(messages, **kwargs)


RATE_LIMIT = LLMProviderError("rate limited", status_code=429, retryable=True)
MSG = [Message("user", "hi")]


def test_falls_back_on_rate_limit_and_stays_there() -> None:
    now = [0.0]
    a, b = Fake("luna", RATE_LIMIT), Fake("oss")
    c = FallbackClient([a, b], cooldown_s=300, clock=lambda: now[0])
    assert c.complete(MSG).model == "oss"
    assert c.model == "oss" and c.switches == ["prime:luna -> prime:oss: rate limited"]
    c.complete(MSG)
    assert a.calls == 1 and b.calls == 2  # no second wait on the failing model
    now[0] = 301.0  # cooldown over: the primary is tried again
    a.fail = None
    assert c.complete(MSG).model == "luna"


def test_chain_of_three_async() -> None:
    down = LLMProviderError("down", status_code=503)
    a, b, g = Fake("luna", RATE_LIMIT), Fake("oss", down), Fake("gem")
    c = FallbackClient([a, b, g])
    assert asyncio.run(c.acomplete(MSG)).model == "gem"
    assert len(c.switches) == 2


def test_bad_request_and_last_model_errors_are_raised() -> None:
    bad = LLMProviderError("bad request", status_code=400)
    c = FallbackClient([Fake("luna", bad), Fake("oss")])
    with pytest.raises(LLMProviderError, match="bad request"):
        c.complete(MSG)
    c = FallbackClient([Fake("luna", RATE_LIMIT), Fake("oss", RATE_LIMIT)])
    with pytest.raises(LLMProviderError, match="rate limited"):
        c.complete(MSG)


def _settings(**env: str) -> Settings:
    return Settings(_env_file=None, PRIME_API_KEY="k", **env)  # type: ignore[call-arg]


def test_app_client_builds_the_chain_without_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    import faa.llm.catalog

    monkeypatch.setattr(faa.llm.catalog, "price_for", lambda spec, settings: None)  # no network
    s = _settings(
        FAA_LLM_MODEL="prime:openai/gpt-oss-120b",
        FAA_LLM_FALLBACK_MODELS="prime:openai/gpt-oss-120b, prime:google/gemini-2.5-flash",
    )
    c = get_app_llm_client(settings=s)
    assert isinstance(c, FallbackClient)
    assert [m.model for m in c.clients] == ["openai/gpt-oss-120b", "google/gemini-2.5-flash"]
    single = get_app_llm_client(settings=_settings(FAA_LLM_FALLBACK_MODELS=""))
    assert not isinstance(single, FallbackClient)
