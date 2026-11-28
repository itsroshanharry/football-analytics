"""Find numbers in an answer that no tool output supports.

The core check behind the rule "the LLM never states a number it did not receive
from a tool". The model probe uses it today; the Phase 4 verifier builds on it
(adding rounding tolerance and units).
"""

from __future__ import annotations

import re

# A standalone number: not part of an identifier such as a UUID or "a1".
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")


def extract_numbers(text: str) -> set[str]:
    """Standalone numbers in `text`, normalised so that "7.0" and "7" match."""
    out = set()
    for token in _NUMBER.findall(text):
        value = float(token)
        out.add(str(int(value)) if value.is_integer() else str(value))
    return out


def unsupported_numbers(answer: str, *sources: str) -> set[str]:
    """Numbers in `answer` that appear in none of `sources` (question, tool outputs)."""
    supported: set[str] = set()
    for source in sources:
        supported |= extract_numbers(source)
    return extract_numbers(answer) - supported
