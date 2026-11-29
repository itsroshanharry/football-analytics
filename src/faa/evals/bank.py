"""Eval bank items: a question plus its ground truth, computed by code from the data.

Banks are versioned JSONL files under `evals/banks/` (PLAN.md §7). They hold aggregate
answers only (counts, xG, names), never event IDs or coordinates (ADR-003).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from faa.config import REPO_ROOT

BANKS_DIR = REPO_ROOT / "evals" / "banks"
RESULTS_DIR = REPO_ROOT / "evals" / "results"

Category = Literal[
    "lookup",
    "metric",
    "comparative",
    "multi_step",
    "chart",
    "false_premise",
    "out_of_scope",
    "ambiguous",
]
Status = Literal["answered", "premise_corrected", "refused", "needs_clarification"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Number(_Model):
    value: float
    tol: float = Field(default=0.4, description="Absolute tolerance (display rounding)")
    label: str = ""


class Chart(_Model):
    chart: str
    match_id: int
    team: str | None = None


class Call(_Model):
    """An expected tool call: one of `tools`, whose arguments include `args`."""

    tools: list[str]
    args: dict[str, Any] = Field(default_factory=dict)


class Expected(_Model):
    status: Status
    numbers: list[Number] = Field(default_factory=list)  # each must appear in the answer
    entity: str | None = None  # the answer's subject ("Argentina pressed more")
    candidates: list[str] = Field(default_factory=list)  # names the subject is chosen among
    yes: bool | None = None  # yes/no questions: the right answer, if the reply leads with one
    entities_all: list[str] = Field(default_factory=list)  # every one must be named
    chart: Chart | None = None
    calls: list[Call] = Field(default_factory=list)  # tool-trajectory check


class Question(_Model):
    id: str
    category: Category
    template: str
    question: str
    expected: Expected
    source: str = "generated"  # generated | handwritten
    notes: str = ""


def bank_path(name: str) -> Path:
    return BANKS_DIR / f"{name}.jsonl"


def save_bank(name: str, questions: list[Question], meta: dict[str, Any]) -> Path:
    """Write the bank (one question per line) and its metadata next to it."""
    path = bank_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    ids = [q.id for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("question ids must be unique")
    path.write_text(
        "".join(q.model_dump_json(exclude_defaults=True) + "\n" for q in questions),
        encoding="utf-8",
    )
    path.with_suffix(".meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def load_bank(name_or_path: str | Path) -> list[Question]:
    path = Path(name_or_path)
    if not path.suffix:
        path = bank_path(str(name_or_path))
    return [
        Question.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def subset(questions: list[Question], n: int | None) -> list[Question]:
    """A stratified, deterministic subset: about `n` questions, spread over categories in
    bank order, so the CI subset always covers every category."""
    if n is None or n >= len(questions):
        return questions
    by_cat: dict[str, list[Question]] = {}
    for q in questions:
        by_cat.setdefault(q.category, []).append(q)
    picked: list[Question] = []
    i = 0
    while len(picked) < n:
        for qs in by_cat.values():
            if i < len(qs) and len(picked) < n:
                picked.append(qs[i])
        i += 1
    order = {q.id: k for k, q in enumerate(questions)}
    return sorted(picked, key=lambda q: order[q.id])
