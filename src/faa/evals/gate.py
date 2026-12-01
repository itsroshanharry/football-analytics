"""The eval gate: regression against the baseline plus acceptance thresholds (ADR-034).

- **Baseline:** one full run of the bank on the released code, recorded with each
  question's pass/fail (`faa eval baseline`).
- **Candidate:** a run on a pull request. Usually the fixed, stratified gate subset
  (`faa eval run --subset 60`); before a release, the full bank.
- **Regression:** questions the baseline got right and the candidate gets wrong
  ("flips"), compared question by question. On the full bank, also a drop in any
  category's accuracy.
- **Acceptance:** PLAN.md §1.4's targets. Rates such as numeric accuracy only mean
  something on the full bank (on 60 questions one miss moves them ~2 points), so the
  subset is held to the hard limits: no invented numbers, evidence on every claim,
  cost and latency.
"""

from __future__ import annotations

import operator
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from faa.evals.score import Scored

GATE_SUBSET = 60  # `faa eval run --subset 60`: deterministic, covers every category
MAX_FLIPS = 2  # model sampling varies run to run; more than this is a regression
MAX_CATEGORY_DROP = 0.03  # full runs: a category may not lose more than 3 points
FULL_RUN_MIN = 300  # a candidate with at least this many scored answers is "full"


@dataclass(frozen=True)
class Threshold:
    metric: str  # a key of faa.evals.score.summarize's output
    op: str  # ">=" or "<="
    value: float
    full_only: bool  # rates: too noisy on the subset
    source: str = "PLAN.md §1.4"


# The acceptance contract. Change a value only with a reason in DECISIONS.md.
ACCEPTANCE: tuple[Threshold, ...] = (
    Threshold("numeric_accuracy", ">=", 0.95, full_only=True),
    Threshold("refusal_accuracy", ">=", 0.90, full_only=True),
    Threshold("premise_correction_rate", ">=", 0.90, full_only=True),
    Threshold("hallucinated_number_rate", "<=", 0.0, full_only=False),
    Threshold("evidence_coverage", ">=", 1.0, full_only=False),
    # 15 s in PLAN.md; 20 s from the baseline (ADR-034): the eval runs 8 questions at
    # once on one provider, which inflates latency (a single live question: ~9 s).
    Threshold("latency_p95_non_chart_s", "<=", 20.0, full_only=False, source="ADR-034"),
    Threshold("cost_per_question_usd", "<=", 0.005, full_only=False, source="ADR-034"),
)
_OPS = {">=": operator.ge, "<=": operator.le}


@dataclass
class GateReport:
    full: bool
    flips: list[str] = field(default_factory=list)  # passed in the baseline, fail now
    fixed: list[str] = field(default_factory=list)  # failed in the baseline, pass now
    compared: int = 0
    failures: list[str] = field(default_factory=list)
    passes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


def baseline_record(
    header: dict[str, Any], scored: Sequence[Scored], summary: dict[str, Any]
) -> dict[str, Any]:
    """What `baseline.json` holds: the run's summary and each question's pass/fail (ids
    and booleans only: the answers stay out of git)."""
    return {
        **summary,
        "bank": header.get("bank"),
        "model": header.get("model"),
        "git": header.get("git"),
        "prompts": header.get("prompts"),
        "run_started": header.get("ts"),
        "per_question": {s.id: s.correct for s in scored if s.scored},
    }


def check(
    candidate: Sequence[Scored], summary: dict[str, Any], baseline: dict[str, Any]
) -> GateReport:
    """Compare a scored candidate run with the baseline and the acceptance targets."""
    scored = [s for s in candidate if s.scored]
    report = GateReport(full=len(scored) >= FULL_RUN_MIN)
    before: dict[str, bool] = baseline.get("per_question", {})
    for s in scored:
        if s.id in before:
            report.compared += 1
            if before[s.id] and not s.correct:
                report.flips.append(s.id)
            elif not before[s.id] and s.correct:
                report.fixed.append(s.id)
    if not report.compared:
        report.failures.append("no questions in common with the baseline")
    flips = f"{len(report.flips)} flipped to wrong (max {MAX_FLIPS}), {len(report.fixed)} fixed"
    (report.failures if len(report.flips) > MAX_FLIPS else report.passes).append(flips)

    if report.full:
        old = baseline.get("by_category", {})
        for cat, now in summary.get("by_category", {}).items():
            if cat in old and now["accuracy"] is not None and old[cat]["accuracy"] is not None:
                drop = old[cat]["accuracy"] - now["accuracy"]
                line = f"{cat}: {now['accuracy']:.1%} vs baseline {old[cat]['accuracy']:.1%}"
                (report.failures if drop > MAX_CATEGORY_DROP else report.passes).append(line)

    for t in ACCEPTANCE:
        if t.full_only and not report.full:
            continue
        value = summary.get(t.metric)
        if value is None:
            continue  # e.g. no out-of-scope questions in a tiny run
        line = f"{t.metric} {value} {t.op} {t.value} ({t.source})"
        (report.passes if _OPS[t.op](value, t.value) else report.failures).append(line)
    return report
