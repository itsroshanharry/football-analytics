"""An LLM judge for the cases code scoring can misread (ADR-027).

Code stays the primary scorer. The judge sees only:
- **disputed misses:** answers whose *only* failed check is the entity check
  (wording such as "France were out-pressed by Argentina" names the wrong team first);
- optionally, **quality** (1-5) of answered questions, reported separately.

The judge can turn a disputed miss into a pass, never a pass into a miss, and every
overturn is listed for a human to read. Verdicts are cached in `<results>.judge.jsonl`
by question id and answer text, so re-scoring never pays twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import Any

from faa.evals.bank import Question
from faa.evals.score import Scored
from faa.llm.metered import MeteredClient
from faa.llm.types import Message

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "correctness": {"type": "string", "enum": ["correct", "incorrect", "unsure"]},
        "quality": {"type": "integer"},
        "reason": {"type": "string"},
    },
    "required": ["correctness", "quality", "reason"],
    "additionalProperties": False,
}


def load_judge_prompt() -> str:
    return (resources.files("faa.evals") / "prompts" / "judge.md").read_text(encoding="utf-8")


def disputed(item: Scored) -> bool:
    """A miss that only the wording-sensitive entity check failed."""
    failed = [k for k, ok in item.checks.items() if not ok]
    return item.scored and not item.correct and failed == ["entity"]


def ground_truth(q: Question) -> str:
    ex = q.expected
    parts = [f"Expected status: {ex.status}."]
    if ex.entity:
        among = f" (chosen among {', '.join(ex.candidates)})" if ex.candidates else ""
        parts.append(f"Expected answer: {ex.entity}{among}.")
    if ex.yes is not None:
        parts.append(f"The correct yes/no answer is: {'yes' if ex.yes else 'no'}.")
    if ex.numbers:
        nums = ", ".join(f"{n.label or 'value'} = {n.value:g}" for n in ex.numbers)
        parts.append(f"Expected numbers: {nums}.")
    return " ".join(parts)


def _key(qid: str, answer: str, quality: bool) -> str:
    return hashlib.sha1(f"{qid}\n{answer}\n{quality}".encode()).hexdigest()[:16]


def load_cache(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {r["key"]: r for r in rows}


async def judge_items(
    jobs: Sequence[tuple[Question, dict[str, Any], bool]],
    llm: MeteredClient,
    cache_path: Path,
    concurrency: int = 4,
) -> dict[str, dict[str, Any]]:
    """Judge (question, raw answer, want_quality) jobs; returns question id -> verdict."""
    cache = load_cache(cache_path)
    prompt = load_judge_prompt()
    slots = asyncio.Semaphore(concurrency)
    out: dict[str, dict[str, Any]] = {}

    async def one(q: Question, answer: dict[str, Any], quality: bool) -> None:
        text = str(answer.get("answer", ""))
        key = _key(q.id, text, quality)
        if key in cache:
            out[q.id] = cache[key]
            return
        user = (
            f"Question: {q.question}\n\nGround truth: {ground_truth(q)}\n\n"
            f"Assistant's answer (status {answer.get('status')}): {text}\n\n"
            f"Grade quality: {'yes' if quality else 'no'}"
        )
        async with slots:
            r = await llm.acomplete(
                [Message("user", user)],
                system=prompt,
                json_schema=JUDGE_SCHEMA,
                max_tokens=1024,
                log={"question_id": q.id},
            )
        try:
            verdict = json.loads(r.text)
        except ValueError:
            verdict = {"correctness": "unsure", "quality": 0, "reason": "unparsed judge reply"}
        row = {"key": key, "id": q.id, **verdict, "judge": f"{llm.provider}:{llm.model}"}
        with cache_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        out[q.id] = row

    await asyncio.gather(*(one(q, a, w) for q, a, w in jobs))
    return out


def cached_verdicts(
    cache_path: Path, answers: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Verdicts already in the cache for these exact answers (quality-graded ones first)."""
    cache = load_cache(cache_path)
    out: dict[str, dict[str, Any]] = {}
    for qid, rec in answers.items():
        text = str(rec["answer"].get("answer", ""))
        for quality in (True, False):
            if (row := cache.get(_key(qid, text, quality))) is not None:
                out[qid] = row
                break
    return out


def apply_verdicts(items: Sequence[Scored], verdicts: dict[str, dict[str, Any]]) -> list[str]:
    """Turn disputed misses the judge calls correct into passes. Returns the overturned
    ids, for a human to read. Never turns a pass into a miss."""
    overturned = []
    for item in items:
        v = verdicts.get(item.id)
        if v and disputed(item) and v.get("correctness") == "correct":
            item.correct = True
            item.checks["entity"] = True
            item.judged = True
            overturned.append(item.id)
    for item in items:
        v = verdicts.get(item.id)
        if v and v.get("quality"):
            item.quality = int(v["quality"])
    return overturned
