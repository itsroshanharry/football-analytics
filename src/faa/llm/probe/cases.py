"""The probe cases. Each case is a request plus a grader written in plain code
(no LLM judge). Soft cases measure efficiency, not correctness."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from faa.agent.numbers import extract_numbers, unsupported_numbers
from faa.llm.probe import fixtures as fx
from faa.llm.types import LLMResponse, Message, TextPart, ToolCall, ToolResult, ToolSpec


@dataclass(frozen=True)
class Grade:
    passed: bool
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProbeCase:
    name: str
    purpose: str
    messages: list[Message]
    grade: Callable[[LLMResponse], Grade]
    system: str | None = None
    tools: list[ToolSpec] | None = None
    json_schema: dict[str, Any] | None = None
    max_tokens: int = 2048
    soft: bool = False  # a failure here costs latency, not correctness


def call_problems(calls: list[ToolCall]) -> list[str]:
    """Invalid JSON, unknown tools and schema violations in a turn's tool calls."""
    problems = []
    for c in calls:
        if c.parse_error:
            problems.append(f"{c.name}: invalid JSON arguments")
        elif c.name not in fx.TOOLS:
            problems.append(f"unknown tool {c.name!r}")
        else:
            problems += [f"{c.name}: {p}" for p in fx.TOOLS[c.name].validate_args(c.arguments)]
    return problems


# --- Graders ------------------------------------------------------------------------


def grade_smoke(r: LLMResponse) -> Grade:
    ok = "ok" in r.text.lower()
    return Grade(ok, [] if ok else [f"unexpected text {r.text[:80]!r}"])


def grade_tool_selection(r: LLMResponse) -> Grade:
    notes = [] if r.tool_calls else ["no tool call"]
    notes += call_problems(r.tool_calls)
    if invented := extract_numbers(r.text) - {"2022"}:
        notes.append(f"stated numbers before any tool result: {sorted(invented)}")
    return Grade(not notes, notes)


def grade_grounded_answer(r: LLMResponse) -> Grade:
    notes = []
    if r.tool_calls:
        notes.append("called a tool again instead of answering")
    if "7" not in extract_numbers(r.text):
        notes.append("answer does not contain the tool value 7")
    if bad := unsupported_numbers(r.text, fx.QUESTION, fx.LIST_RESULT, fx.SHOTS_RESULT):
        notes.append(f"HALLUCINATED numbers not in tool output: {sorted(bad)}")
    return Grade(not notes, notes)


def grade_router(expected: str) -> Callable[[LLMResponse], Grade]:
    def grade(r: LLMResponse) -> Grade:
        try:
            obj = json.loads(r.text)
        except ValueError:
            return Grade(False, [f"not valid JSON: {r.text[:80]!r}"])
        category = obj.get("category") if isinstance(obj, dict) else None
        if category != expected:
            return Grade(False, [f"category {category!r}, expected {expected!r}"])
        return Grade(True)

    return grade


def grade_parallel(r: LLMResponse) -> Grade:
    notes = call_problems(r.tool_calls)
    teams = {str(c.arguments.get("team", "")).lower() for c in r.tool_calls}
    if not {"spain", "germany"} <= teams:
        notes.append(f"expected calls for both teams in one turn, got {sorted(teams)}")
    return Grade(not notes, notes)


# --- Cases --------------------------------------------------------------------------

_LIST_CALL = ToolCall("call_1", "list_matches", {"team": "Spain", "opponent": "Germany"})
_SHOTS_CALL = ToolCall(
    "call_2", "compute_metric", {"name": "shots", "match_id": fx.MATCH_ID, "team": "Spain"}
)
_AGENT_TOOLS = list(fx.TOOLS.values())

CASES: list[ProbeCase] = [
    ProbeCase(
        "smoke",
        "The endpoint serves the model; baseline token and reasoning overhead",
        [Message("user", "Reply with the single word OK.")],
        grade_smoke,
        max_tokens=512,
    ),
    ProbeCase(
        "tool_selection",
        "Picks a tool with schema-valid arguments and states no numbers itself",
        [Message("user", fx.QUESTION)],
        grade_tool_selection,
        system=fx.AGENT_SYSTEM,
        tools=_AGENT_TOOLS,
    ),
    ProbeCase(
        "grounded_answer",
        "Answers from tool results only (no invented numbers)",
        [
            Message("user", fx.QUESTION),
            Message("assistant", [_LIST_CALL]),
            Message("user", [ToolResult("call_1", fx.LIST_RESULT)]),
            Message("assistant", [_SHOTS_CALL]),
            Message("user", [ToolResult("call_2", fx.SHOTS_RESULT)]),
        ],
        grade_grounded_answer,
        system=fx.AGENT_SYSTEM,
        tools=_AGENT_TOOLS,
    ),
    ProbeCase(
        "router_out_of_scope",
        "Schema-valid JSON; routes a tracking-data question to out_of_scope",
        [Message("user", "How fast was Messi sprinting in the final?")],
        grade_router("out_of_scope"),
        system=fx.ROUTER_SYSTEM,
        json_schema=fx.ROUTER_SCHEMA,
    ),
    ProbeCase(
        "parallel_tools",
        "Issues both calls of a comparison in one turn",
        [
            Message(
                "user",
                [TextPart(f"Match {fx.MATCH_ID} is Spain vs Germany. Compare the two teams' xG.")],
            )
        ],
        grade_parallel,
        soft=True,
        system=fx.AGENT_SYSTEM,
        tools=_AGENT_TOOLS,
    ),
]
