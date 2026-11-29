"""Score agent answers against a bank's ground truth (PLAN.md §7.3). Pure code, no LLM.

Scoring is separate from running: the runner stores the raw answers, so a change here
can be re-applied to old runs (`faa eval score`) without paying for new LLM calls.
"""

from __future__ import annotations

import re
import statistics
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from faa.agent.verifier import text_numbers
from faa.evals.bank import Call, Question

# Counts the verifier skips ("one", "once") but a goal-count answer needs.
_SMALL = re.compile(r"\b(one|once|a single|no goals|zero)\b", re.IGNORECASE)
_SMALL_VALUES = {"one": 1, "once": 1, "a single": 1, "no goals": 0, "zero": 0}
_HAT_TRICK = re.compile(r"\bhat[- ]trick\b", re.IGNORECASE)
NUMERIC_CATEGORIES = ("lookup", "metric", "comparative", "multi_step")


def _fold(text: str) -> str:
    """Lower case without accents: "Mbappé" matches "Mbappe"."""
    norm = unicodedata.normalize("NFKD", text)
    return "".join(c for c in norm if not unicodedata.combining(c)).lower()


def answer_numbers(text: str) -> list[float]:
    nums = [float(v) for _, v in text_numbers(text)]
    nums += [float(_SMALL_VALUES[m.group(1).lower()]) for m in _SMALL.finditer(text)]
    nums += [3.0 for _ in _HAT_TRICK.finditer(text)]
    return nums


def _aliases(name: str) -> list[str]:
    parts = name.split()
    out = [_fold(name)]
    if len(parts) > 1 and len(parts[-1]) >= 4:
        out.append(_fold(parts[-1]))  # surname
    return out


def first_mention(text: str, name: str) -> int | None:
    """Position of the first mention of `name` (full name or surname), or None."""
    hay = _fold(text)
    hits = [
        m.start()
        for alias in _aliases(name)
        for m in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", hay)
    ]
    return min(hits) if hits else None


def _arg_match(got: Any, want: Any) -> bool:
    if isinstance(want, str) and isinstance(got, str):
        return _fold(got) == _fold(want)
    return bool(got == want)


def call_matches(call: Call, evidence: Sequence[dict[str, Any]]) -> bool:
    return any(
        e["tool"] in call.tools
        and all(_arg_match(e["arguments"].get(k), v) for k, v in call.args.items())
        for e in evidence
    )


@dataclass
class Scored:
    id: str
    category: str
    template: str
    status: str
    expected_status: str
    scored: bool  # False for provider errors and budget stops: not answers
    correct: bool
    checks: dict[str, bool] = field(default_factory=dict)
    tool_calls_ok: bool | None = None
    numbers_in_answer: int = 0
    unsupported_in_answer: int = 0  # re-verified against the re-run tool outputs
    draft_unsupported: int = 0  # numbers the verifier rejected in earlier drafts
    evidence_ok: bool = True  # an answered numeric claim has evidence attached
    truncated_calls: int = 0
    latency_s: float | None = None
    cost_usd: float | None = None
    llm_calls: int = 0
    tokens: int = 0
    judged: bool = False  # a disputed miss the LLM judge overturned (faa.evals.judge)
    quality: int | None = None  # judge's 1-5 quality grade, if requested


NOT_ANSWERS = ("provider_error", "budget_exhausted", "crash")


def score_one(q: Question, a: dict[str, Any], unsupported: int = 0) -> Scored:
    """Score one raw agent answer (`AgentAnswer.as_dict()`). `unsupported` is the count of
    final-answer numbers that no re-run tool output supports (see the runner)."""
    ex = q.expected
    status = str(a.get("status", ""))
    text = " ".join(
        [str(a.get("answer", ""))] + [str(k.get("value", "")) for k in a.get("key_numbers", [])]
    )
    labels = " ".join(str(k.get("label", "")) for k in a.get("key_numbers", []))
    nums = answer_numbers(text)
    evidence = a.get("evidence", [])
    checks: dict[str, bool] = {"status": status == ex.status}
    if ex.numbers:
        checks["numbers"] = all(any(abs(n - e.value) <= e.tol for n in nums) for e in ex.numbers)
    lead = re.match(r"\W*(yes|no)\b", str(a.get("answer", "")), re.IGNORECASE)
    if ex.yes is not None and lead:
        checks["entity"] = (lead.group(1).lower() == "yes") == ex.yes
    elif ex.entity:
        full = f"{text} {labels}"
        if ex.candidates:
            pos = {c: first_mention(full, c) for c in ex.candidates}
            seen = {c: p for c, p in pos.items() if p is not None}
            checks["entity"] = bool(seen) and min(seen, key=lambda c: seen[c]) == ex.entity
        else:
            checks["entity"] = first_mention(full, ex.entity) is not None
    if ex.entities_all:
        checks["entities_all"] = all(first_mention(text, n) is not None for n in ex.entities_all)
    if ex.chart:
        c = ex.chart
        checks["chart"] = bool(a.get("charts")) and any(
            e["tool"] == "make_chart"
            and e["arguments"].get("chart") == c.chart
            and e["arguments"].get("match_id") == c.match_id
            and (c.team is None or _arg_match(e["arguments"].get("team"), c.team))
            for e in evidence
        )
    tool_ok = all(call_matches(c, evidence) for c in ex.calls) if ex.calls else None
    is_answer = not any(status.startswith(s) for s in NOT_ANSWERS)
    claims_numbers = status == "answered" and bool(text_numbers(str(a.get("answer", ""))))
    return Scored(
        id=q.id,
        category=q.category,
        template=q.template,
        status=status,
        expected_status=ex.status,
        scored=is_answer,
        correct=is_answer and all(checks.values()),
        checks=checks,
        tool_calls_ok=tool_ok,
        numbers_in_answer=len(text_numbers(text)),
        unsupported_in_answer=unsupported,
        draft_unsupported=len(a.get("unsupported_numbers", [])),
        evidence_ok=not claims_numbers or bool(evidence),
        truncated_calls=int(a.get("truncated_calls", 0)),
        latency_s=a.get("latency_s"),
        cost_usd=a.get("cost_usd"),
        llm_calls=int(a.get("llm_calls", 0)),
        tokens=int(a.get("input_tokens", 0)) + int(a.get("output_tokens", 0)),
    )


def _rate(hits: Iterable[bool]) -> float | None:
    xs = list(hits)
    return round(sum(xs) / len(xs), 4) if xs else None


def _pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 2)


def summarize(items: Sequence[Scored]) -> dict[str, Any]:
    """The run's headline metrics (PLAN.md §1.4 targets in comments)."""
    s = [i for i in items if i.scored]
    by_cat = {c: [i for i in s if i.category == c] for c in sorted({i.category for i in s})}
    lat = [i.latency_s for i in s if i.latency_s is not None]
    lat_nc = [i.latency_s for i in s if i.latency_s is not None and i.category != "chart"]
    costs = [i.cost_usd for i in s if i.cost_usd is not None]
    numbers = sum(i.numbers_in_answer for i in s)
    return {
        "questions": len(items),
        "scored": len(s),
        "not_scored": {st: sum(i.status.startswith(st) for i in items) for st in NOT_ANSWERS},
        "accuracy": _rate(i.correct for i in s),
        "numeric_accuracy": _rate(
            i.correct for i in s if i.category in NUMERIC_CATEGORIES
        ),  # >= 95%
        "hallucinated_number_rate": round(sum(i.unsupported_in_answer for i in s) / numbers, 4)
        if numbers
        else 0.0,  # 0%
        "questions_with_rejected_drafts": sum(i.draft_unsupported > 0 for i in s),
        "refusal_accuracy": _rate(i.correct for i in by_cat.get("out_of_scope", [])),  # >= 90%
        "premise_correction_rate": _rate(
            i.correct for i in by_cat.get("false_premise", [])
        ),  # >= 90%
        "clarification_rate": _rate(i.correct for i in by_cat.get("ambiguous", [])),
        "chart_correctness": _rate(i.correct for i in by_cat.get("chart", [])),
        "tool_call_accuracy": _rate(i.tool_calls_ok for i in s if i.tool_calls_ok is not None),
        "evidence_coverage": _rate(i.evidence_ok for i in s),  # 100%
        "unverified_fail_safe": sum(i.status == "unverified" for i in s),
        "truncated_calls": sum(i.truncated_calls for i in s),
        "latency_p50_s": _pct(lat, 0.5),
        "latency_p95_s": _pct(lat, 0.95),
        "latency_p95_non_chart_s": _pct(lat_nc, 0.95),  # < 15 s
        "cost_total_usd": round(sum(costs), 4),
        "cost_per_question_usd": round(statistics.mean(costs), 5) if costs else None,
        "tokens_per_question": round(statistics.mean(i.tokens for i in s)) if s else None,
        "judge_overturned": sum(i.judged for i in s),
        "quality_mean": round(statistics.mean(qs), 2)
        if (qs := [i.quality for i in s if i.quality])
        else None,
        "by_category": {
            c: {"n": len(v), "accuracy": _rate(i.correct for i in v)} for c, v in by_cat.items()
        },
        "by_template": {
            t: _rate(i.correct for i in s if i.template == t)
            for t in sorted({i.template for i in s})
        },
    }


def as_dicts(items: Sequence[Scored]) -> list[dict[str, Any]]:
    return [asdict(i) for i in items]
