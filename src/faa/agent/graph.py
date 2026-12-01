"""The analyst agent (PLAN.md §6.5): planner -> executor -> composer -> verifier.

- planner: classifies the question and drafts a plan (structured output; no numbers).
- executor: a bounded tool-calling loop over the analyst tools (`ToolBackend`).
- composer: writes the answer from the tool results only (structured output).
- verifier: deterministic code. Every number must appear in a tool result. If not, the
  composer retries with feedback; after `max_retries` the agent fails safe.

Evidence (tool calls, parameters, event IDs, charts) is attached by code from the tool
results, not written by the LLM, so it can't be invented.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from importlib import resources
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from faa.agent.tool_backend import ToolBackend, ToolResult
from faa.agent.verifier import VerifierReport, verify
from faa.llm.base import LLMClient
from faa.llm.metered import MeteredClient
from faa.llm.types import LLMProviderError, LLMResponse, Message, TextPart, ToolCall
from faa.llm.types import ToolResult as LLMToolResult

CATEGORIES = [
    "lookup",
    "metric",
    "comparative",
    "multi_step",
    "chart",
    "false_premise",
    "out_of_scope",
    "ambiguous",
]
FILTER_NAMES = ("team", "player", "period", "minute_from", "minute_to", "zone")
PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "plan": {"type": "array", "items": {"type": "string"}},
        # Filters the question itself imposes; code checks the executor applied them.
        "filters": {
            "type": "object",
            "properties": {
                "team": {"type": ["string", "null"]},
                "player": {"type": ["string", "null"]},
                "period": {"type": ["integer", "null"]},
                "minute_from": {"type": ["integer", "null"]},
                "minute_to": {"type": ["integer", "null"]},
                "zone": {"type": ["string", "null"]},
            },
            "required": list(FILTER_NAMES),
            "additionalProperties": False,
        },
        "clarifying_question": {"type": "string"},
        "reason": {"type": "string"},
    },
    "required": ["category", "plan", "filters", "clarifying_question", "reason"],
    "additionalProperties": False,
}
STATUSES = ["answered", "premise_corrected", "refused", "needs_clarification"]
ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": STATUSES},
        "answer": {"type": "string"},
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
    "required": ["status", "answer", "key_numbers"],
    "additionalProperties": False,
}
NO_TOOLS = ("out_of_scope", "ambiguous")
DISCOVERY_TOOLS = {"list_matches", "list_metrics"}
FETCH_NUDGE = (
    "You have only looked up IDs or metric names so far. Now call the tools that return the "
    "facts this question needs (get_match_summary, compute_metric or query_events), then stop."
)
# Tools whose arguments carry the question's filters.
FILTERED_TOOLS = {
    "compute_metric",
    "compare_metric",
    "tournament_metric",
    "query_events",
    "make_chart",
}
COVERAGE_NUDGE = (
    "The question restricts the data by {missing}, but none of your calls used that. If the "
    "question needs it, call the tool again with that filter; otherwise stop."
)
# The product scope is a fixed fact the agent may always state (CLAUDE.md rule 9).
SCOPE_FACTS = "FIFA World Cup 2022, 64 matches"
TOOL_RESULT_CHARS = 6000  # per tool result shown to the LLM
PROVIDER_ERROR = "The language-model provider failed ({}). This is not an answer; please retry."
FAIL_SAFE = (
    "I couldn't verify every number in my draft answer against the tool results, so I'm not "
    "giving it. Try asking for one specific metric, team or time window."
)


def load_prompt(name: str) -> str:
    return (resources.files("faa.agent") / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def for_llm(r: ToolResult) -> str:
    """Tool result as the LLM sees it: errors verbatim; data without the long event-ID
    lists (the code keeps them for evidence), capped in size."""
    if not r.ok:
        return f"ERROR: {r.error}"
    data = json.loads(json.dumps(r.data))
    prov = data.get("provenance", {})
    prov.pop("event_ids", None)
    text = json.dumps(data, ensure_ascii=False)
    if len(text) > TOOL_RESULT_CHARS:
        text = (
            text[:TOOL_RESULT_CHARS] + ' ... [truncated: ask a narrower question or use filters]"'
        )
    return text


def _same(got: Any, want: Any) -> bool:
    if isinstance(want, str) and isinstance(got, str):
        a, b = got.strip().lower(), want.strip().lower()
        return a == b or a in b or b in a  # "Messi" vs "Lionel Messi"
    return bool(got == want)


def missing_filters(required: dict[str, Any] | None, results: list[ToolResult]) -> list[str]:
    """Filters the planner says the question imposes ("first 30 minutes", "which
    Argentina player") that no successful data call used. Empty if nothing is required
    or no data call was made (the discovery nudge covers that case)."""
    want = {k: v for k, v in (required or {}).items() if k in FILTER_NAMES and v not in (None, "")}
    calls: list[dict[str, Any]] = []
    for r in results:
        if r.ok and r.name in FILTERED_TOOLS:
            calls.append(r.arguments)
            calls += [v for v in r.arguments.values() if isinstance(v, dict)]  # compare sides
    if not want or not calls:
        return []
    return [f"{k}={v}" for k, v in want.items() if not any(_same(c.get(k), v) for c in calls)]


def _json(r: LLMResponse) -> dict[str, Any] | None:
    try:
        obj = json.loads(r.text)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


class State(TypedDict, total=False):
    question: str
    plan: dict[str, Any]
    tool_results: list[ToolResult]
    nudges: list[str]
    draft: dict[str, Any]
    reports: list[VerifierReport]
    attempts: int
    final: dict[str, Any]


@dataclass
class AgentAnswer:
    question: str
    # answered | premise_corrected | refused | needs_clarification | unverified | provider_error
    status: str
    answer: str
    key_numbers: list[dict[str, str]]
    category: str
    plan: list[str]
    evidence: list[dict[str, Any]]  # one entry per successful tool call
    charts: list[str]
    verified: bool
    verifier_attempts: int
    unsupported_numbers: list[str]
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    latency_s: float
    tool_errors: list[str] = field(default_factory=list)
    nudges: list[str] = field(default_factory=list)  # executor nudges sent (discovery, filters)
    truncated_calls: int = 0  # LLM calls cut off at max_tokens (never scored as normal)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class Agent:
    def __init__(
        self,
        llm: LLMClient | MeteredClient,
        tools: ToolBackend,
        *,
        max_tool_rounds: int = 6,
        max_retries: int = 2,
        recorder: Any = None,  # faa.llm.metered.JsonlRecorder for run traces
        planner_llm: LLMClient | MeteredClient | None = None,
        composer_llm: LLMClient | MeteredClient | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ) -> None:
        """`llm` runs the executor (the hardest, tool-using role). The planner and composer
        default to the same model, or take their own (ADR-022)."""
        self.llm, self.tools = llm, tools
        # Progress events for a UI (stage changes, tool calls, verifier verdicts). The
        # final answer is the return value of `ask`, not an event.
        self.on_event = on_event
        self.role_llm = {
            "planner": planner_llm or llm,
            "executor": llm,
            "composer": composer_llm or llm,
        }
        self.max_tool_rounds, self.max_retries = max_tool_rounds, max_retries
        self.recorder = recorder
        self.prompts = {n: load_prompt(n) for n in ("planner", "executor", "composer")}
        self._responses: list[LLMResponse] = []
        self.graph = self._build()

    # --- LLM helper -------------------------------------------------------------------

    async def _llm(self, role: str, messages: list[Message], **kwargs: Any) -> LLMResponse:
        r = await self.role_llm[role].acomplete(messages, **kwargs)
        self._responses.append(r)
        return r

    # --- nodes ------------------------------------------------------------------------

    async def _emit(self, kind: str, **data: Any) -> None:
        if self.on_event is not None:
            res = self.on_event({"type": kind, **data})
            if res is not None:
                await res

    async def plan(self, s: State) -> State:
        await self._emit("stage", stage="planning")
        r = await self._llm(
            "planner",
            [Message("user", s["question"])],
            system=self.prompts["planner"],
            json_schema=PLAN_SCHEMA,
            max_tokens=2048,
        )
        plan = _json(r) or {
            "category": "lookup",
            "plan": [],
            "clarifying_question": "",
            "reason": "unparsed",
        }
        await self._emit("plan", category=plan.get("category"), steps=plan.get("plan", []))
        return {"plan": plan, "tool_results": [], "reports": [], "attempts": 0}

    async def execute(self, s: State) -> State:
        await self._emit("stage", stage="fetching data")
        plan = s["plan"]
        brief = "\n".join(f"- {step}" for step in plan.get("plan", []))
        messages = [
            Message(
                "user", f"Question: {s['question']}\nCategory: {plan['category']}\nPlan:\n{brief}"
            )
        ]
        results: list[ToolResult] = []
        specs = self.tools.specs()
        nudges: list[str] = []
        for _ in range(self.max_tool_rounds):
            r = await self._llm(
                "executor", messages, system=self.prompts["executor"], tools=specs, max_tokens=4096
            )
            messages.append(r.to_message())
            if not r.tool_calls:
                # Each nudge is sent at most once; then the executor's stop stands.
                if "fetch" not in nudges and all(t.name in DISCOVERY_TOOLS for t in results):
                    # Stopping after only discovery calls means the facts were never fetched.
                    nudges.append("fetch")
                    messages.append(Message("user", FETCH_NUDGE))
                    continue
                missing = missing_filters(plan.get("filters"), results)
                if missing and "filters" not in nudges:
                    nudges.append("filters")
                    text = COVERAGE_NUDGE.format(missing=", ".join(missing))
                    messages.append(Message("user", text))
                    continue
                break
            for tc in r.tool_calls:
                await self._emit("tool_call", tool=tc.name, arguments=tc.arguments)
            outcomes = await asyncio.gather(*(self._run_tool(tc) for tc in r.tool_calls))
            for o in outcomes:
                n = (o.data or {}).get("provenance", {}).get("n_event_ids", 0)
                await self._emit("tool_result", tool=o.name, ok=o.ok, error=o.error, n_event_ids=n)
            results += outcomes
            messages.append(
                Message(
                    "user",
                    [
                        LLMToolResult(tc.id, for_llm(o), not o.ok)
                        for tc, o in zip(r.tool_calls, outcomes, strict=True)
                    ],
                )
            )
        return {"tool_results": results, "nudges": nudges}

    async def _run_tool(self, tc: ToolCall) -> ToolResult:
        if tc.parse_error:
            return ToolResult(tc.name, {}, None, f"Invalid JSON arguments: {tc.parse_error}")
        return await self.tools.call(tc.name, tc.arguments)

    async def compose(self, s: State) -> State:
        await self._emit("stage", stage="writing the answer")
        results = s.get("tool_results", [])
        shown = "\n\n".join(
            f"[{i}] {r.name}({json.dumps(r.arguments, ensure_ascii=False)})\n{for_llm(r)}"
            for i, r in enumerate(results, 1)
        )
        plan = s["plan"]
        parts = [f"Question: {s['question']}", f"Category: {plan['category']}"]
        if plan["category"] == "ambiguous" and plan.get("clarifying_question"):
            parts.append(f"Suggested clarifying question: {plan['clarifying_question']}")
        if plan["category"] == "out_of_scope":
            parts.append(f"Planner's reason it is out of scope: {plan.get('reason', '')}")
        parts.append(f"Tool results:\n{shown or '(none)'}")
        if s.get("reports") and not s["reports"][-1].ok:
            parts.append(f"Your previous draft was rejected. {s['reports'][-1].feedback()}")
        r = await self._llm(
            "composer",
            [Message("user", [TextPart("\n\n".join(parts))])],
            system=self.prompts["composer"],
            json_schema=ANSWER_SCHEMA,
            max_tokens=4096,
        )
        draft = _json(r) or {"status": "answered", "answer": r.text or "", "key_numbers": []}
        return {"draft": draft, "attempts": s.get("attempts", 0) + 1}

    async def check(self, s: State) -> State:
        d = s["draft"]
        texts = [str(d.get("answer", ""))] + [
            str(k.get("value", "")) for k in d.get("key_numbers", [])
        ]
        outputs = [r.data for r in s.get("tool_results", []) if r.ok]
        report = verify(
            texts,
            outputs,
            question=f"{s['question']} ({SCOPE_FACTS})",
            number_words=d.get("status") != "needs_clarification",  # "which two teams?"
        )
        state: State = {"reports": [*s.get("reports", []), report]}
        await self._emit(
            "verifier", ok=report.ok, unsupported=report.unsupported,
            misattributed=report.misattributed, contradictions=report.contradictions,
        )  # fmt: skip
        if report.ok:
            state["final"] = d
        elif s["attempts"] > self.max_retries:
            state["final"] = {"status": "unverified", "answer": FAIL_SAFE, "key_numbers": []}
        return state

    # --- graph ------------------------------------------------------------------------

    def _build(self) -> Any:
        # LangGraph's add_node overloads don't accept bound async methods; type loosely.
        g: Any = StateGraph(State)
        g.add_node("plan", self.plan)
        g.add_node("execute", self.execute)
        g.add_node("compose", self.compose)
        g.add_node("verify", self.check)
        g.add_edge(START, "plan")
        g.add_conditional_edges(
            "plan", lambda s: "compose" if s["plan"]["category"] in NO_TOOLS else "execute"
        )
        g.add_edge("execute", "compose")
        g.add_edge("compose", "verify")
        g.add_conditional_edges("verify", lambda s: END if "final" in s else "compose")
        return g.compile()

    # --- entry point ------------------------------------------------------------------

    async def ask(self, question: str) -> AgentAnswer:
        started = time.perf_counter()
        self._responses = []
        try:
            s: State = await self.graph.ainvoke({"question": question})
        except LLMProviderError as e:
            # A provider failure (rate limit, outage) is not an answer: record it as an
            # error, never as a wrong answer (docs/LLM_PROVIDERS.md rule 7).
            s = {
                "question": question,
                "plan": {"category": "unknown", "plan": []},
                "final": {
                    "status": "provider_error",
                    "answer": PROVIDER_ERROR.format(e),
                    "key_numbers": [],
                },
            }
        final, plan = s["final"], s["plan"]
        results = s.get("tool_results", [])
        reports = s.get("reports", [])
        costs = [r.cost_usd for r in self._responses]
        answer = AgentAnswer(
            question=question,
            status=str(final.get("status", "answered")),
            answer=str(final.get("answer", "")),
            key_numbers=list(final.get("key_numbers", [])),
            category=str(plan.get("category")),
            plan=list(plan.get("plan", [])),
            evidence=[
                {
                    "tool": r.name,
                    "arguments": r.arguments,
                    "event_ids": r.event_ids,
                    "n_event_ids": (r.data or {}).get("provenance", {}).get("n_event_ids", 0),
                }
                for r in results
                if r.ok
            ],
            charts=[r.image_ref for r in results if r.image_ref],
            verified=bool(reports and reports[-1].ok),
            verifier_attempts=len(reports),
            unsupported_numbers=[n for rep in reports for n in rep.unsupported],
            llm_calls=len(self._responses),
            input_tokens=sum(
                r.usage.input_tokens + r.usage.cache_read_input_tokens for r in self._responses
            ),
            output_tokens=sum(r.usage.output_tokens for r in self._responses),
            cost_usd=None
            if any(c is None for c in costs)
            else round(sum(c or 0 for c in costs), 6),
            latency_s=round(time.perf_counter() - started, 2),
            tool_errors=[f"{r.name}: {r.error}" for r in results if not r.ok],
            nudges=list(s.get("nudges", [])),
            truncated_calls=sum(r.truncated for r in self._responses),
        )
        if self.recorder is not None:
            self.recorder.write(
                {
                    "event": "agent_run",
                    "model": f"{self.llm.provider}:{self.llm.model}",
                    "models": {k: f"{v.provider}:{v.model}" for k, v in self.role_llm.items()},
                    **answer.as_dict(),
                    "tool_calls": [
                        {
                            "tool": r.name,
                            "arguments": r.arguments,
                            "ok": r.ok,
                            "error": r.error,
                            "latency_s": round(r.latency_s, 3),
                        }
                        for r in results
                    ],
                    "verifier": [asdict(rep) for rep in reports],
                    "draft": s.get("draft"),
                }
            )
        return answer
