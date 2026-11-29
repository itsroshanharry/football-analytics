"""The LLM judge only rescues disputed misses, never fails a pass, and caches. No API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from faa.evals.bank import Question
from faa.evals.judge import apply_verdicts, cached_verdicts, disputed, ground_truth, judge_items
from faa.evals.score import score_one
from faa.llm.fake import ScriptedLLMClient
from faa.llm.metered import CostMeter, MeteredClient
from faa.llm.types import LLMResponse

CMP = Question.model_validate(
    {"id": "c1", "category": "comparative", "template": "t",
     "question": "Who pressed more intensely in the final, by PPDA?",
     "expected": {"status": "answered", "entity": "Argentina",
                  "candidates": ["Argentina", "France"]}}
)  # fmt: skip


def answer(text: str) -> dict[str, Any]:
    return {"status": "answered", "answer": text, "key_numbers": [], "evidence": []}


def verdict(correctness: str) -> LLMResponse:
    body = json.dumps({"correctness": correctness, "quality": 0, "reason": "r"})
    return LLMResponse(text=body, tool_calls=[], stop_reason="end_turn", model="judge")


def test_only_entity_only_misses_are_disputed() -> None:
    passive = score_one(CMP, answer("France were out-pressed by Argentina."))
    assert disputed(passive)
    assert not disputed(score_one(CMP, answer("Argentina pressed more.")))  # already a pass
    wrong_status = score_one(CMP, {**answer("France pressed more."), "status": "refused"})
    assert not disputed(wrong_status)  # status failed too: code's verdict stands
    assert "Expected answer: Argentina (chosen among Argentina, France)." in ground_truth(CMP)


def test_judge_overturns_and_caches(tmp_path: Path) -> None:
    cache = tmp_path / "run.judge.jsonl"
    a = answer("France were out-pressed by Argentina.")
    judge = ScriptedLLMClient([verdict("correct")], model="judge")
    llm = MeteredClient(judge, CostMeter(1.0))
    asyncio.run(judge_items([(CMP, a, False)], llm, cache))
    # Cached: a second pass needs no response from the scripted client.
    asyncio.run(
        judge_items([(CMP, a, False)], MeteredClient(ScriptedLLMClient([]), CostMeter(1.0)), cache)
    )
    item = score_one(CMP, a)
    overturned = apply_verdicts([item], cached_verdicts(cache, {"c1": {"answer": a}}))
    assert overturned == ["c1"] and item.correct and item.judged


def test_judge_never_fails_a_pass() -> None:
    item = score_one(CMP, answer("Argentina pressed more."))
    assert apply_verdicts([item], {"c1": {"correctness": "incorrect"}}) == []
    assert item.correct
    miss = score_one(CMP, answer("France pressed more."))
    assert apply_verdicts([miss], {"c1": {"correctness": "incorrect"}}) == [] and not miss.correct
