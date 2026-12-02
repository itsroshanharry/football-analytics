"""The example questions on the start screen (served by GET /api/examples) and the
questions the answer cache is pre-warmed with (ADR-033)."""

from __future__ import annotations

from faa.api.moments import MOMENTS

INTRO_MOMENT = "final-winning-penalty"

EXAMPLES = [
    "Who pressed more intensely in the final, by PPDA?",
    # Worded as in the eval bank: without "by PPDA" the agent ranked raw pressures.
    "Which team pressed most intensely across the whole World Cup, by PPDA?",
    "Show me France's pass network in the final.",
    "Why did Mbappé score four goals in the final?",
    "Which team made the most box entries per possession across the World Cup?",
]


def warm_questions() -> list[str]:
    """The start screen's examples and every moment's "Ask about this" question: the
    same text every time, so exact-match caching covers them."""
    out: list[str] = []
    reel = [m.question for m in MOMENTS if m.id != INTRO_MOMENT]  # the intro isn't in the reel
    for q in [*EXAMPLES, *reel]:
        if q not in out:
            out.append(q)
    return out
