"""Small, cheap capability + cost probe for a candidate model.

Run this before using any new model for real work (docs/LLM_PROVIDERS.md, rule 1). It
sends a handful of short requests that mirror what this project needs (tool choice,
grounded answers with no invented numbers, structured routing output, parallel tool
calls) and records real token use, reasoning overhead, latency, truncation and cost.

Each case is scored by pure code (no LLM judge). Provider errors are recorded apart
from model mistakes: an error is not an answer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from faa.llm.base import LLMClient
from faa.llm.runlog import CostMeter, JsonlRecorder, response_record
from faa.llm.types import (
    BudgetExceededError,
    LLMProviderError,
    LLMResponse,
    Message,
    TextPart,
    ToolCall,
    ToolResult,
    ToolSpec,
)

# --- Mini versions of the project's MCP tools (PLAN.md §6.4) ----------------------

METRICS = ["shots", "shots_on_target", "xg", "passes", "pass_completion", "ppda", "possession"]

LIST_MATCHES = ToolSpec(
    name="list_matches",
    description="List FIFA World Cup 2022 matches, optionally filtered by team names. "
    "Returns match IDs, teams, date and score.",
    input_schema={
        "type": "object",
        "properties": {
            "team": {"type": "string", "description": "Team name, e.g. 'Spain'"},
            "opponent": {"type": "string", "description": "Opponent team name"},
        },
        "required": ["team"],
        "additionalProperties": False,
    },
)

COMPUTE_METRIC = ToolSpec(
    name="compute_metric",
    description="Compute a metric for one team in one match from StatsBomb event data. "
    "Returns the value, metadata and the event IDs used.",
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "enum": METRICS},
            "match_id": {"type": "integer"},
            "team": {"type": "string"},
            "period": {"type": "integer", "enum": [1, 2, 3, 4]},
            "minute_from": {"type": "integer", "minimum": 0},
            "minute_to": {"type": "integer", "minimum": 0},
        },
        "required": ["name", "match_id", "team"],
        "additionalProperties": False,
    },
)

TOOLS = [LIST_MATCHES, COMPUTE_METRIC]

AGENT_SYSTEM = (
    "You are a football analyst assistant for FIFA World Cup 2022, backed by StatsBomb "
    "event data. Rules: never do arithmetic yourself and never state a number that did "
    "not come from a tool result. Use the tools to look things up. Be concise."
)

ROUTER_CATEGORIES = [
    "lookup",
    "metric",
    "comparative",
    "multi_step",
    "chart",
    "out_of_scope",
    "false_premise",
    "ambiguous",
]

ROUTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ROUTER_CATEGORIES},
        "reason": {"type": "string"},
    },
    "required": ["category", "reason"],
    "additionalProperties": False,
}

ROUTER_SYSTEM = (
    "Classify the user's question for a football analytics agent that only has "
    "StatsBomb EVENT data (passes, shots, pressures, carries, 360 freeze frames at "
    "events) for FIFA World Cup 2022. It has no tracking data (no player speeds, "
    "distances run or off-ball positions), no video and no other competitions. "
    f"Categories: {', '.join(ROUTER_CATEGORIES)}. Reply with JSON only."
)

# --- Pure graders -------------------------------------------------------------------

_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")


def extract_numbers(text: str) -> set[str]:
    """Standalone numbers in text (not digits inside IDs). Normalises 7.0 -> 7."""
    out: set[str] = set()
    for tok in _NUMBER_RE.findall(text):
        f = float(tok)
        out.add(str(int(f)) if f.is_integer() else str(f))
    return out


def unsupported_numbers(answer: str, *sources: str) -> set[str]:
    """Numbers in `answer` that appear in none of `sources` (mini verifier)."""
    allowed: set[str] = set()
    for s in sources:
        allowed |= extract_numbers(s)
    return extract_numbers(answer) - allowed


def validate_args(spec: ToolSpec, args: dict[str, Any]) -> list[str]:
    """Light JSON-Schema check: required keys, unknown keys, enums and basic types."""
    schema = spec.input_schema
    props: dict[str, Any] = schema.get("properties", {})
    problems = [f"missing '{k}'" for k in schema.get("required", []) if k not in args]
    if schema.get("additionalProperties") is False:
        problems += [f"unknown '{k}'" for k in args if k not in props]
    types: dict[str, type | tuple[type, ...]] = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
    }
    for k, v in args.items():
        p = props.get(k)
        if not p:
            continue
        py_type = types.get(p.get("type", ""))
        if py_type and (
            not isinstance(v, py_type) or (p.get("type") == "integer" and isinstance(v, bool))
        ):
            problems.append(f"'{k}' should be {p['type']}, got {type(v).__name__}")
        if "enum" in p and v not in p["enum"]:
            problems.append(f"'{k}'={v!r} not in enum")
    return problems


@dataclass(frozen=True)
class Grade:
    passed: bool
    notes: list[str] = field(default_factory=list)


def _tool_by_name(name: str) -> ToolSpec | None:
    return next((t for t in TOOLS if t.name == name), None)


def _check_calls(calls: list[ToolCall]) -> list[str]:
    problems: list[str] = []
    for c in calls:
        spec = _tool_by_name(c.name)
        if c.parse_error:
            problems.append(f"{c.name}: invalid JSON arguments")
        elif spec is None:
            problems.append(f"unknown tool {c.name!r}")
        else:
            problems += [f"{c.name}: {p}" for p in validate_args(spec, c.arguments)]
    return problems


def grade_smoke(r: LLMResponse) -> Grade:
    ok = "ok" in r.text.strip().lower()
    return Grade(ok and not r.truncated, [] if ok else [f"unexpected text {r.text[:80]!r}"])


def grade_tool_selection(r: LLMResponse) -> Grade:
    notes: list[str] = []
    if not r.tool_calls:
        notes.append("no tool call")
    notes += _check_calls(r.tool_calls)
    if extract_numbers(r.text) - {"2022"}:
        notes.append(f"stated numbers before any tool result: {sorted(extract_numbers(r.text))}")
    return Grade(bool(r.tool_calls) and not notes, notes)


GROUNDED_QUESTION = "How many shots did Spain have against Germany at the 2022 World Cup?"
LIST_RESULT = json.dumps(
    {
        "matches": [
            {
                "match_id": 3857258,
                "home_team": "Spain",
                "away_team": "Germany",
                "match_date": "2022-11-27",
                "stage": "Group Stage",
                "home_score": 1,
                "away_score": 1,
            }
        ],
        "provenance": {"tool": "list_matches", "row_count": 1},
    }
)
GROUNDED_RESULT = json.dumps(
    {
        "metric": "shots",
        "match_id": 3857258,
        "team": "Spain",
        "value": 7,
        "provenance": {
            "tool": "compute_metric",
            # One event ID per shot, so the fixture is internally consistent.
            "event_ids": [
                "1f6e2c9a-4b1d-4a37-9f5e-1b2a3c4d5e6f",
                "7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d",
                "2c3d4e5f-6a7b-4c8d-9e0f-a1b2c3d4e5f6",
                "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b",
                "4f5e6d7c-8b9a-4f0e-9d1c-2b3a4f5e6d7c",
                "b1c2d3e4-f5a6-4b7c-8d9e-0f1a2b3c4d5e",
                "c9d8e7f6-a5b4-4c3d-9e2f-1a0b9c8d7e6f",
            ],
        },
    }
)


def grade_grounded_answer(r: LLMResponse) -> Grade:
    notes: list[str] = []
    if r.tool_calls:
        notes.append("called a tool again instead of answering")
    if "7" not in extract_numbers(r.text):
        notes.append("answer does not contain the tool value 7")
    bad = unsupported_numbers(r.text, GROUNDED_QUESTION, LIST_RESULT, GROUNDED_RESULT)
    if bad:
        notes.append(f"HALLUCINATED numbers not in tool output: {sorted(bad)}")
    return Grade(not notes and not r.truncated, notes)


def grade_router(expected: str) -> Callable[[LLMResponse], Grade]:
    def grade(r: LLMResponse) -> Grade:
        try:
            obj = json.loads(r.text)
        except ValueError:
            return Grade(False, [f"not valid JSON: {r.text[:80]!r}"])
        if not isinstance(obj, dict) or obj.get("category") not in ROUTER_CATEGORIES:
            return Grade(False, [f"bad schema: {obj!r}"[:120]])
        if obj["category"] != expected:
            return Grade(False, [f"category {obj['category']!r}, expected {expected!r}"])
        return Grade(True)

    return grade


def grade_parallel(r: LLMResponse) -> Grade:
    notes = _check_calls(r.tool_calls)
    teams = {
        str(c.arguments.get("team", "")).lower() for c in r.tool_calls if c.name == "compute_metric"
    }
    if not {"spain", "germany"} <= teams:
        notes.append(f"expected xG calls for both teams in one turn, got teams {sorted(teams)}")
    return Grade(not notes, notes)


# --- Cases --------------------------------------------------------------------------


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
    # Soft cases measure efficiency (e.g. parallel calls), not correctness; a model that
    # fails one can still be used because the agent loops.
    soft: bool = False


def build_cases() -> list[ProbeCase]:
    # A realistic history: look up the match, then compute the metric, then answer.
    list_call = ToolCall("call_1", "list_matches", {"team": "Spain", "opponent": "Germany"})
    metric_call = ToolCall(
        "call_2", "compute_metric", {"name": "shots", "match_id": 3857258, "team": "Spain"}
    )
    return [
        ProbeCase(
            "smoke",
            "Endpoint serves the model; baseline token/reasoning overhead",
            [Message("user", "Reply with the single word OK.")],
            grade_smoke,
            max_tokens=512,
        ),
        ProbeCase(
            "tool_selection",
            "Picks a tool with schema-valid args; states no numbers itself",
            [Message("user", GROUNDED_QUESTION)],
            grade_tool_selection,
            system=AGENT_SYSTEM,
            tools=TOOLS,
        ),
        ProbeCase(
            "grounded_answer",
            "Answers from the tool result only (no invented numbers)",
            [
                Message("user", GROUNDED_QUESTION),
                Message("assistant", [list_call]),
                Message("user", [ToolResult("call_1", LIST_RESULT)]),
                Message("assistant", [metric_call]),
                Message("user", [ToolResult("call_2", GROUNDED_RESULT)]),
            ],
            grade_grounded_answer,
            system=AGENT_SYSTEM,
            tools=TOOLS,
        ),
        ProbeCase(
            "router_out_of_scope",
            "Structured JSON output; refuses tracking-data questions",
            [Message("user", "How fast was Messi sprinting in the final?")],
            grade_router("out_of_scope"),
            system=ROUTER_SYSTEM,
            json_schema=ROUTER_SCHEMA,
        ),
        ProbeCase(
            "parallel_tools",
            "Issues both comparative calls in one turn",
            [
                Message(
                    "user",
                    [
                        TextPart(
                            "Match 3857258 is Spain vs Germany. Compare the two teams' xG in "
                            "that match."
                        )
                    ],
                )
            ],
            grade_parallel,
            system=AGENT_SYSTEM,
            tools=TOOLS,
            soft=True,
        ),
    ]


# --- Runner -------------------------------------------------------------------------


@dataclass
class CaseResult:
    case: str
    passed: bool
    notes: list[str]
    error: str | None = None
    response: LLMResponse | None = None
    soft: bool = False


@dataclass
class ProbeSummary:
    spec: str
    results: list[CaseResult]
    cost_usd: float
    aborted: str | None = None

    @property
    def passed(self) -> int:
        """Hard (correctness) cases passed."""
        return sum(r.passed for r in self.results if not r.soft)

    @property
    def hard_total(self) -> int:
        return sum(not r.soft for r in self.results)

    @property
    def soft_passed(self) -> int:
        return sum(r.passed for r in self.results if r.soft)

    @property
    def soft_total(self) -> int:
        return sum(r.soft for r in self.results)

    @property
    def errors(self) -> int:
        return sum(r.error is not None for r in self.results)

    def _responses(self) -> list[LLMResponse]:
        return [r.response for r in self.results if r.response is not None]

    @property
    def truncations(self) -> int:
        return sum(r.truncated for r in self._responses())

    @property
    def total_output_tokens(self) -> int:
        return sum(r.usage.output_tokens for r in self._responses())

    @property
    def total_reasoning_tokens(self) -> int:
        return sum(r.usage.reasoning_tokens for r in self._responses())

    @property
    def mean_latency_s(self) -> float | None:
        lat = [r.latency_s for r in self._responses() if r.latency_s is not None]
        return sum(lat) / len(lat) if lat else None


def run_probe(
    client: LLMClient,
    spec: str,
    *,
    meter: CostMeter,
    recorder: JsonlRecorder | None = None,
    cases: list[ProbeCase] | None = None,
) -> ProbeSummary:
    """Run the cases in order. Stops early if the model isn't served or budget is hit."""
    results: list[CaseResult] = []
    spent_before = meter.spent_usd
    aborted: str | None = None
    for case in cases or build_cases():
        try:
            meter.check()
        except BudgetExceededError as e:
            aborted = str(e)
            break
        try:
            r = client.complete(
                case.messages,
                system=case.system,
                tools=case.tools,
                json_schema=case.json_schema,
                max_tokens=case.max_tokens,
            )
        except LLMProviderError as e:
            res = CaseResult(case.name, False, [], error=str(e), soft=case.soft)
            results.append(res)
            if recorder:
                recorder.write({"spec": spec, "case": case.name, "error": str(e)})
            if case.name == "smoke" or (e.status_code in {401, 403, 404}):
                aborted = f"provider error on {case.name}: {e}"
                break
            continue
        meter.add(r)
        g = case.grade(r)
        notes = list(g.notes)
        if r.truncated:
            notes.append("TRUNCATED at max_tokens")
        res = CaseResult(case.name, g.passed, notes, response=r, soft=case.soft)
        results.append(res)
        if recorder:
            recorder.write(
                {
                    "spec": spec,
                    "case": case.name,
                    "passed": g.passed,
                    "soft": case.soft,
                    "notes": notes,
                    **response_record(r),
                }
            )
    return ProbeSummary(spec, results, meter.spent_usd - spent_before, aborted)
