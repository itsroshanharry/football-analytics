import pytest

from faa.config import Settings
from faa.llm import Usage, parse_model_spec
from faa.llm.catalog import parse_catalog, price_for
from faa.llm.pricing import STATIC_PRICES, ModelPricing


def test_pricing_cost() -> None:
    p = ModelPricing(input_per_mtok=1.0, output_per_mtok=2.0, cache_read_per_mtok=0.1)
    u = Usage(input_tokens=1_000_000, output_tokens=500_000, cache_read_input_tokens=1_000_000)
    assert p.cost(u) == pytest.approx(1.0 + 1.0 + 0.1)
    # No cache price: cache reads are billed at the input price.
    assert ModelPricing(1.0, 2.0).cost(Usage(cache_read_input_tokens=1_000_000)) == 1.0


def test_parse_catalog_prime_shape() -> None:
    items = [
        {
            "id": "openai/gpt-oss-120b",
            "serving": "hosted",
            "pricing": {"input_usd_per_mtok": 0.35, "output_usd_per_mtok": 0.75},
            "specs": {"supports_reasoning": True},
            "context_window": 131072,
            "supported_parameters": ["tools", "response_format"],
        },
        {"id": "x/no-price", "supported_parameters": []},
    ]
    a, b = parse_catalog(items)
    assert a.pricing == ModelPricing(0.35, 0.75)
    assert (a.serving, a.supports_tools, a.supports_json, a.supports_reasoning) == (
        "hosted",
        True,
        True,
        True,
    )
    assert b.pricing is None and not b.supports_tools


def test_price_for_static_needs_no_network() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    spec = parse_model_spec("anthropic:claude-opus-5-5")
    assert price_for(spec, s) == STATIC_PRICES["anthropic:claude-opus-5-5"]
    assert price_for(parse_model_spec("groq:some-model"), s) is None
