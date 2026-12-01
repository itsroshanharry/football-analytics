"""The report's written summary: an LLM writes it from the computed facts, and the
agent's verifier checks every number against them (CLAUDE.md rule 1). If it can't be
verified after retries, the report ships without it rather than with a wrong number."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

from faa.agent.verifier import verify
from faa.llm.metered import MeteredClient
from faa.llm.types import LLMProviderError, Message
from faa.report.build import Narrative, Report

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "key_numbers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "value": {"type": "string"}},
                "required": ["label", "value"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "key_numbers"],
    "additionalProperties": False,
}
MAX_RETRIES = 2


def load_prompt() -> str:
    return (resources.files("faa.report") / "prompts" / "narrative.md").read_text(encoding="utf-8")


async def write(report: Report, llm: MeteredClient) -> Narrative:
    """Draft, verify against the report's tool outputs, retry with feedback, or omit."""
    facts = json.dumps(report.facts, ensure_ascii=False)
    messages = [Message("user", f"Match facts:\n{facts}")]
    cost = 0.0
    feedback = ""
    for attempt in range(1, MAX_RETRIES + 2):
        if feedback:
            messages = [Message("user", f"Match facts:\n{facts}\n\nYour previous draft was "
                                        f"rejected. {feedback}")]  # fmt: skip
        try:
            r = await llm.acomplete(
                messages, system=load_prompt(), json_schema=SCHEMA, max_tokens=2048
            )
        except LLMProviderError as e:
            return Narrative(None, [], False, None, attempt, cost, f"provider error: {e}")
        cost += r.cost_usd or 0.0
        try:
            draft = json.loads(r.text)
        except ValueError:
            feedback = "Reply with JSON matching the schema."
            continue
        texts = [str(draft.get("summary", ""))] + [
            str(k.get("value", "")) for k in draft.get("key_numbers", [])
        ]
        # The facts are themselves built from tool outputs; both count as sources.
        report_ok = verify(texts, [report.facts, *report.tool_outputs])
        if report_ok.ok:
            return Narrative(
                str(draft["summary"]), list(draft.get("key_numbers", [])), True,
                f"{llm.provider}:{llm.model}", attempt, round(cost, 6),
            )  # fmt: skip
        feedback = report_ok.feedback()
    return Narrative(
        None, [], False, f"{llm.provider}:{llm.model}", MAX_RETRIES + 1, round(cost, 6),
        "withheld: the summary could not be verified against the computed numbers",
    )  # fmt: skip
