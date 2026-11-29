"""Bank generation, storage and the runner, on the invented tool database (no API)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from faa.evals import bank as bank_mod
from faa.evals.bank import Question, load_bank, save_bank, subset
from faa.evals.generate import generate, pos, slug
from faa.evals.run import load_answers, run_bank, score_run
from faa.evals.score import summarize
from faa.llm.fake import ScriptedLLMClient
from faa.llm.types import LLMResponse, ToolCall
from faa.tools.context import ToolContext
from tests.tools.conftest import ctx  # noqa: F401


def test_helpers() -> None:
    assert pos("Spain") == "Spain's" and pos("United States") == "United States'"
    assert slug("multi", 1, "Ángel Di María") == "multi-1-ángel_di_maría"


def test_generate_on_fixture_db(ctx: ToolContext) -> None:  # noqa: F811
    qs = generate(ctx, seed=1)
    assert qs and len({q.id for q in qs}) == len(qs)
    cats = {q.category for q in qs}
    assert {"lookup", "metric", "chart", "out_of_scope", "ambiguous"} <= cats
    shots = next(q for q in qs if q.template == "lookup.shots" and "did Northland" in q.question)
    assert shots.expected.numbers[0].value == 1  # the fixture's one Northland shot
    assert generate(ctx, seed=1) == qs  # reproducible


def _qs() -> list[Question]:
    return [
        Question.model_validate(
            {
                "id": f"{c}-{i}",
                "category": c,
                "template": c,
                "question": "?",
                "expected": {"status": "answered"},
            }
        )
        for c in ("lookup", "metric", "chart")
        for i in range(4)
    ]


def test_save_load_and_stratified_subset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bank_mod, "BANKS_DIR", tmp_path)
    qs = _qs()
    path = save_bank("t", qs, {"n": len(qs)})
    assert load_bank("t") == qs and json.loads(path.with_suffix(".meta.json").read_text())
    sub = subset(qs, 6)
    assert len(sub) == 6 and {q.category for q in sub} == {"lookup", "metric", "chart"}
    assert subset(qs, None) == qs
    with pytest.raises(ValueError):
        save_bank("t", qs + qs[:1], {})


def _text(obj: object) -> LLMResponse:
    body = obj if isinstance(obj, str) else json.dumps(obj)
    return LLMResponse(text=body, tool_calls=[], stop_reason="end_turn", model="fake")


def test_runner_end_to_end(ctx: ToolContext, tmp_path: Path) -> None:  # noqa: F811
    q = Question.model_validate(
        {"id": "shots", "category": "lookup", "template": "lookup.shots",
         "question": "How many shots did Northland have in match 1001?",
         "expected": {"status": "answered", "numbers": [{"value": 1}],
                      "calls": [{"tools": ["compute_metric"]}]}}
    )  # fmt: skip
    plan = _text({"category": "metric", "plan": ["compute_metric"], "clarifying_question": "",
                  "reason": "", "filters": {"team": None, "player": None, "period": None,
                  "minute_from": None, "minute_to": None, "zone": None}})  # fmt: skip
    call = ToolCall(
        "c1", "compute_metric", {"name": "shots", "match_id": 1001, "team": "Northland"}
    )
    llm = ScriptedLLMClient(
        [
            plan,
            LLMResponse(text="", tool_calls=[call], stop_reason="tool_use", model="fake"),
            _text("done"),
            _text({"status": "answered", "answer": "Northland had 1 shot.",
                   "key_numbers": [{"label": "shots", "value": "1"}]}),
        ]
    )  # fmt: skip
    out = tmp_path / "run.jsonl"
    asyncio.run(run_bank([q], bank="t", model="fake:m", llm=llm, budget_usd=1.0, out=out, ctx=ctx))
    header, answers = load_answers(out)
    assert header["model"] == "fake:m" and answers["shots"]["unsupported_final"] == 0
    _, scored = score_run([q], out)
    s = summarize(scored)
    assert s["accuracy"] == 1.0 and s["tool_call_accuracy"] == 1.0
    assert s["hallucinated_number_rate"] == 0.0
    # A resumed run skips questions already answered: no LLM calls needed.
    asyncio.run(
        run_bank([q], bank="t", model="fake:m", llm=ScriptedLLMClient([]), budget_usd=1.0,
                 out=out, ctx=ctx)
    )  # fmt: skip
    assert len(load_answers(out)[1]) == 1
