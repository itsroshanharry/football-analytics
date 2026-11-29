"""The verifier: every number in a draft answer must come from a tool result (CLAUDE.md
rule 1). Deterministic code, no LLM.

A number in the answer is *supported* when some number in the tool results (or the
question itself) matches it at the answer's own precision. For example, tool 3.106
supports "3.1" and "3.11" but not "3.2". Only display rounding is allowed, never
arithmetic: a sum or difference the tools didn't return is unsupported. Two
conventions:
- a tool `minute` (elapsed) also supports minute + 1, the match-clock minute ("23'");
- ordinals are checked ("the 23rd minute"), and event UUIDs in the text are ignored;
- number words two..twenty and "twice" are checked too ("scored twice"). "one" and
  "once" are skipped, because they are usually not counts ("one of the best").
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Digits, optionally an ordinal ("23rd"), not part of a longer token.
_NUMBER = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?:st|nd|rd|th)?(?![\w])")
_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)
_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "twice": 2,
}  # fmt: skip
_WORD = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.IGNORECASE)


@dataclass(frozen=True)
class VerifierReport:
    ok: bool
    checked: list[str]
    unsupported: list[str] = field(default_factory=list)

    def feedback(self) -> str:
        return (
            f"These numbers are not in any tool result: {self.unsupported}. Remove them, or "
            "replace them with values exactly as the tools returned them (rounding for display "
            "is fine; calculating new numbers is not)."
        )


def tool_numbers(obj: Any, key: str | None = None) -> set[Decimal]:
    """Every numeric value inside tool output (dict/list/scalars). Booleans are not numbers."""
    out: set[Decimal] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out |= tool_numbers(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            out |= tool_numbers(v, key)
    elif isinstance(obj, int | float) and not isinstance(obj, bool):
        d = Decimal(str(obj))
        out.add(d)
        if key == "minute":
            out.add(d + 1)  # match-clock minute
    return out


def text_numbers(text: str) -> list[tuple[str, Decimal]]:
    """(as written, value) for every number in `text`: digits, ordinals, number words.
    Event UUIDs are removed first, since their digit groups are not claims."""
    text = _UUID.sub(" ", text)
    found = [(m, Decimal(m)) for m in _NUMBER.findall(text)]
    found += [(w, Decimal(_WORDS[w.lower()])) for w in _WORD.findall(text)]
    return found


def _supported(value: Decimal, written: str, pool: set[Decimal]) -> bool:
    places = -value.as_tuple().exponent if "." in written else 0  # type: ignore[operator]
    quantum = Decimal(1).scaleb(-places)
    return any(s.quantize(quantum, rounding=ROUND_HALF_UP) == value for s in pool)


def verify(
    answer_texts: Iterable[str], tool_outputs: Iterable[Any], question: str = ""
) -> VerifierReport:
    """Check every number in `answer_texts` against the tool outputs and the question."""
    pool: set[Decimal] = set()
    for out in tool_outputs:
        pool |= tool_numbers(out)
    pool |= {v for _, v in text_numbers(question)}
    checked, unsupported = [], []
    for text in answer_texts:
        for written, value in text_numbers(text):
            checked.append(written)
            if not _supported(value, written, pool):
                unsupported.append(written)
    return VerifierReport(not unsupported, checked, list(dict.fromkeys(unsupported)))
