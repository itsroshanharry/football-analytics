"""The agent graph end to end with a scripted LLM (no API calls), over the invented tool
database (tests/tools/conftest.py): match 1001, Northland 1 shot ("1001-ev-0001")."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from faa.agent.graph import FAIL_SAFE, Agent
from faa.agent.tool_backend import InProcessTools, MCPTools
from faa.llm.fake import ScriptedLLMClient
from faa.llm.metered import JsonlRecorder
from faa.llm.types import LLMResponse, ToolCall
from faa.tools.context import ToolContext
from faa.tools.server import build_server

QUESTION = "How many shots did Northland have in match 1001?"


def text(obj: Any) -> LLMResponse:
    body = obj if isinstance(obj, str) else json.dumps(obj)
    return LLMResponse(
        text=body, tool_calls=[], stop_reason="end_turn", model="fake", cost_usd=0.001
    )


def tools(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(
        text="", tool_calls=list(calls), stop_reason="tool_use", model="fake", cost_usd=0.001
    )


PLAN = text(
    {
        "category": "metric",
        "plan": ["compute_metric shots"],
        "clarifying_question": "",
        "reason": "",
    }
)
SHOTS = ToolCall("c1", "compute_metric", {"name": "shots", "match_id": 1001, "team": "Northland"})


def answer(sentence: str, value: str, status: str = "answered") -> LLMResponse:
    return text(
        {"status": status, "answer": sentence, "key_numbers": [{"label": "shots", "value": value}]}
    )


def _ask(agent: Agent, question: str = QUESTION) -> Any:
    return asyncio.run(agent.ask(question))


def test_verifier_blocks_injected_wrong_number_then_accepts_fix(
    ctx: ToolContext, tmp_path: Path
) -> None:
    llm = ScriptedLLMClient(
        [
            PLAN,
            tools(SHOTS),
            text("done"),
            answer("Northland had 5 shots.", "5"),  # injected wrong number
            answer("Northland had 1 shot.", "1"),  # corrected after feedback
        ]
    )
    log = tmp_path / "runs.jsonl"
    a = _ask(Agent(llm, InProcessTools(ctx), recorder=JsonlRecorder(log)))
    assert a.verified and a.status == "answered"
    assert a.answer == "Northland had 1 shot."
    assert (a.verifier_attempts, a.unsupported_numbers) == (2, ["5"])
    assert a.evidence[0]["tool"] == "compute_metric" and a.evidence[0]["event_ids"] == [
        "1001-ev-0001"
    ]
    assert "not in any tool result" in llm.calls[4].messages[0].content[0].text  # type: ignore[index, union-attr]
    run = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert run["event"] == "agent_run" and run["llm_calls"] == 5 and run["cost_usd"] == 0.005


def test_fail_safe_after_retries(ctx: ToolContext) -> None:
    wrong = [answer("Northland had 7 shots.", "7")] * 3
    a = _ask(
        Agent(ScriptedLLMClient([PLAN, tools(SHOTS), text("done"), *wrong]), InProcessTools(ctx))
    )
    assert a.status == "unverified" and a.answer == FAIL_SAFE and not a.verified
    assert a.verifier_attempts == 3


def test_out_of_scope_skips_tools(ctx: ToolContext) -> None:
    plan = text(
        {
            "category": "out_of_scope",
            "plan": [],
            "clarifying_question": "",
            "reason": "needs tracking data",
        }
    )
    refusal = text(
        {
            "status": "refused",
            "answer": "Sprint speed needs tracking data, which event data doesn't include.",
            "key_numbers": [],
        }
    )
    llm = ScriptedLLMClient([plan, refusal])
    a = _ask(Agent(llm, InProcessTools(ctx)), "How fast was Player 10 sprinting?")
    assert a.status == "refused" and a.verified and a.evidence == []
    assert len(llm.calls) == 2  # planner + composer, no executor


def test_executor_recovers_from_tool_error(ctx: ToolContext) -> None:
    bad = ToolCall(
        "c1", "compute_metric", {"name": "shots", "match_id": 1001, "team": "Northlandd"}
    )
    llm = ScriptedLLMClient(
        [PLAN, tools(bad), tools(SHOTS), text("done"), answer("Northland had 1 shot.", "1")]
    )
    a = _ask(Agent(llm, InProcessTools(ctx)))
    assert a.verified and a.tool_errors and "Valid teams" in a.tool_errors[0]
    # The executor saw the error message and fixed the call.
    tool_turn = llm.calls[2].messages[-1].content[0]  # type: ignore[index]
    assert tool_turn.is_error and "Valid teams" in tool_turn.content  # type: ignore[union-attr]


def test_agent_over_mcp_backend(ctx: ToolContext) -> None:
    llm = ScriptedLLMClient(
        [PLAN, tools(SHOTS), text("done"), answer("Northland had 1 shot.", "1")]
    )

    async def run() -> Any:
        async with MCPTools(build_server(ctx)) as backend:
            return await Agent(llm, backend).ask(QUESTION)

    a = asyncio.run(run())
    assert a.verified and a.evidence[0]["event_ids"] == ["1001-ev-0001"]


def test_executor_is_nudged_once_after_discovery_only(ctx: ToolContext) -> None:
    lookup = ToolCall("c0", "list_matches", {})
    llm = ScriptedLLMClient(
        [
            PLAN,
            tools(lookup),
            text("done"),
            tools(SHOTS),
            text("done"),
            answer("Northland had 1 shot.", "1"),
        ]
    )
    a = _ask(Agent(llm, InProcessTools(ctx)))
    assert a.verified and [e["tool"] for e in a.evidence] == ["list_matches", "compute_metric"]
    assert "only looked up IDs" in llm.calls[3].messages[-1].content  # type: ignore[operator]


def test_scope_facts_are_allowed_in_a_clarifying_question(ctx: ToolContext) -> None:
    plan = text(
        {"category": "ambiguous", "plan": [], "clarifying_question": "Which match?", "reason": ""}
    )
    ask = text(
        {
            "status": "needs_clarification",
            "answer": "Which of the 64 matches of the World Cup 2022 do you mean?",
            "key_numbers": [],
        }
    )
    a = _ask(Agent(ScriptedLLMClient([plan, ask]), InProcessTools(ctx)), "How did we do?")
    assert a.verified and a.status == "needs_clarification"


def test_provider_error_is_recorded_not_raised(ctx: ToolContext) -> None:
    from faa.llm.types import LLMProviderError

    class RateLimited(ScriptedLLMClient):
        async def acomplete(self, *a: Any, **k: Any) -> LLMResponse:
            raise LLMProviderError(
                "prime: rate limited after retries", status_code=429, retryable=True
            )

    a = _ask(Agent(RateLimited([]), InProcessTools(ctx)))
    assert a.status == "provider_error" and not a.verified
    assert "not an answer" in a.answer and "rate limited" in a.answer


def test_roles_can_use_different_models(ctx: ToolContext) -> None:
    planner = ScriptedLLMClient([PLAN], model="small")
    executor = ScriptedLLMClient([tools(SHOTS), text("done")], model="big")
    composer = ScriptedLLMClient([answer("Northland had 1 shot.", "1")], model="mid")
    agent = Agent(executor, InProcessTools(ctx), planner_llm=planner, composer_llm=composer)
    a = _ask(agent)
    assert a.verified
    assert (len(planner.calls), len(executor.calls), len(composer.calls)) == (1, 2, 1)


def test_missing_filter_triggers_one_coverage_nudge(ctx: ToolContext) -> None:
    plan = text(
        {
            "category": "metric",
            "plan": ["compute_metric shots, first 30 minutes"],
            "filters": {"team": "Northland", "player": None, "period": None,
                        "minute_from": 0, "minute_to": 30, "zone": None},
            "clarifying_question": "",
            "reason": "",
        }
    )  # fmt: skip
    windowed = ToolCall(
        "c2",
        "compute_metric",
        {"name": "shots", "match_id": 1001, "team": "Northland", "minute_from": 0, "minute_to": 30},
    )
    llm = ScriptedLLMClient(
        [plan, tools(SHOTS), text("done"), tools(windowed), text("done"),
         answer("Northland had 1 shot.", "1")]
    )  # fmt: skip
    a = _ask(Agent(llm, InProcessTools(ctx)))
    nudge = llm.calls[3].messages[-1].content
    assert "minute_from=0" in nudge and "minute_to=30" in nudge  # type: ignore[operator]
    assert "team=" not in nudge  # type: ignore[operator]  # team was applied
    assert a.nudges == ["filters"] and a.verified


def test_missing_filters_matches_names_loosely_and_compare_sides() -> None:
    from faa.agent.graph import missing_filters
    from faa.agent.tool_backend import ToolResult

    data = {"result": {}, "provenance": {}}
    xt = ToolResult("compute_metric", {"name": "xt_added", "player": "Lionel Messi"}, data)
    assert missing_filters({"player": "Messi", "team": None}, [xt]) == []
    assert missing_filters({"team": "Argentina"}, [xt]) == ["team=Argentina"]
    cmp = ToolResult("compare_metric", {"a": {"minute_to": 60}, "b": {"minute_from": 60}}, data)
    assert missing_filters({"minute_from": 60}, [cmp]) == []
    assert missing_filters({"team": "Argentina"}, []) == []  # no data call: other nudge
