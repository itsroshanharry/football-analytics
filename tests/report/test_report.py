"""The post-match report on the invented tool database (no API calls)."""

from __future__ import annotations

import asyncio
import json

from faa.attribution import ATTRIBUTION_TEXT
from faa.llm.fake import ScriptedLLMClient
from faa.llm.metered import CostMeter, MeteredClient
from faa.llm.types import LLMResponse
from faa.report.build import build_report
from faa.report.narrative import MAX_RETRIES, write
from faa.report.render import render_html
from faa.tools.context import ToolContext
from tests.tools.conftest import ctx  # noqa: F401


def _draft(summary: str, value: str) -> LLMResponse:
    body = json.dumps({"summary": summary, "key_numbers": [{"label": "x", "value": value}]})
    return LLMResponse(text=body, tool_calls=[], stop_reason="end_turn", model="fake")


def test_report_sections_facts_and_html(ctx: ToolContext) -> None:  # noqa: F811
    r = build_report(ctx, 1001)
    assert [s.id for s in r.sections] == [
        "headline", "chances", "passing", "pressing", "set_pieces", "performers",
    ]  # fmt: skip
    head = r.sections[0].tables[0]
    assert head["rows"][1] == ["Shots", 1, 0]  # the fixture: one Northland shot
    assert r.facts["stats"]["Northland"]["shots"] == 1
    assert all(s.evidence for s in r.sections)  # provenance on every section
    assert any(s.charts for s in r.sections)
    html = render_html(r)
    assert ATTRIBUTION_TEXT in html and "data:image/png;base64," in html
    assert "<script" not in html  # a static, self-contained page


def test_narrative_is_verified_or_withheld(ctx: ToolContext) -> None:  # noqa: F811
    r = build_report(ctx, 1001)
    good = ScriptedLLMClient([_draft("Northland had 1 shot to Southland's 0.", "1")])
    n = asyncio.run(write(r, MeteredClient(good, CostMeter(1.0))))
    assert n.verified and n.text and n.attempts == 1
    # An invented number every time: the report ships without a summary.
    bad = ScriptedLLMClient([_draft("Northland had 4711 shots.", "4711")] * (MAX_RETRIES + 1))
    n = asyncio.run(write(r, MeteredClient(bad, CostMeter(1.0))))
    assert not n.verified and n.text is None and "withheld" in n.note
    r.narrative = n
    assert "withheld" in render_html(r)
