"""The verifier: every number in a draft answer must come from a tool result (CLAUDE.md
rule 1), attached to the right team or player. Deterministic code, no LLM.

Three checks:

1. **Support.** A number is supported when some number in the tool results (or the
   question, or the fixed product scope) matches it at the answer's own precision. Tool
   3.106 supports "3.1" and "3.11" but not "3.2". Only display rounding is allowed,
   never arithmetic. Pitch coordinates (x, y, location_x, end_y, ...) are not facts and
   never support a number: "120 progressive passes" must not pass because the pitch is
   120 long.
   Conventions: a tool `minute` (elapsed) also supports minute + 1 (the match clock,
   "23'"); ordinals are checked ("the 23rd minute"); number words two..twenty and
   "twice" are checked; "one"/"once" are skipped (usually not counts); event UUIDs are
   ignored.
2. **Attribution.** Each tool number is indexed by the teams and players it belongs to
   (dict keys such as `values.Argentina`, or `team` / `player` fields in the same row).
   A number written next to a team or player (the nearest name before it in the same
   clause, else the nearest after it; inside brackets, only names in the brackets) must
   belong to that name in some tool result.
   "France 9.77" fails when 9.77 is Argentina's value. Numbers with no name nearby,
   minutes ("against Argentina in the 80th minute"), and values that also appear
   without any owner (a total, the question) pass.
3. **Pressing direction.** When a tool result names `leader.most_intense_press` (lowest
   PPDA), a sentence claiming another team pressed more is rejected.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# Digits, optionally with thousands separators ("1,085") or an ordinal ("23rd"), not
# part of a longer token.
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:st|nd|rd|th)?(?![\w])"
)
# Rate units, not claims: the 90 in "per 90", "per-90", "p90", "/90".
_PER_90 = re.compile(r"\bper[\s-]?90\b|\bp90\b|/\s?90\b", re.IGNORECASE)
_UUID = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE)
_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "twice": 2,
}  # fmt: skip
_WORD = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.IGNORECASE)
# Keys whose numbers are pitch coordinates, not facts.
_COORD = re.compile(r"^(x|y|.*_(x|y)|.*location.*)$")
# Fields whose string value names the team or player a row belongs to.
_OWNER_FIELDS = frozenset(
    {"team", "player", "passer", "recipient", "pass_recipient", "key", "a_key", "b_key"}
)
_NAME_FIELDS = _OWNER_FIELDS | {"home_team", "away_team", "highest", "lowest"}
# String fields whose embedded numbers are facts ("Round of 16", "2022-12-18").
_TEXT_FIELDS = frozenset({"stage", "match_date", "date", "title", "label", "kind"})
# "3-0" (hyphen or en dash): a scoreline pairs two teams' numbers, so neither is
# attributed alone.
_SCORELINE = re.compile(r"\d+(?:\.\d+)?\s*[-\u2013]\s*\d+(?:\.\d+)?")
# Dicts whose keys are teams or players.
_KEYED_BY_NAME = frozenset({"values", "score", "stats", "lineups", "counts"})
# Where a clause ends, for attaching a number to the nearest name.
_CLAUSE = re.compile(
    r"(?<!\d)[.;:!?](?!\d)|,|\n|\b(?:and|while|whereas|but|vs|versus|compared|than|to)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<!\d)[.;!?](?!\d)|\n")
_PRESSED_MORE = re.compile(
    r"press(?:ed|es|ing)?\s+(?:more|harder|higher)|more\s+intense(?:ly)?|"
    r"(?:more|most)\s+aggressive(?:ly)?|out-?press",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Fact:
    value: Decimal
    owners: frozenset[str]  # teams / players the number belongs to; empty = no owner
    minute: bool = False  # a time, not a quantity: exempt from the attribution check


@dataclass(frozen=True)
class VerifierReport:
    ok: bool
    checked: list[str]
    unsupported: list[str] = field(default_factory=list)
    misattributed: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)

    def feedback(self) -> str:
        parts = []
        if self.unsupported:
            parts.append(
                f"These numbers are not in any tool result: {self.unsupported}. Remove them, "
                "or replace them with values exactly as the tools returned them (rounding for "
                "display is fine; calculating new numbers is not)."
            )
        if self.misattributed:
            parts.append(
                f"These numbers are attached to the wrong team or player: {self.misattributed}."
                " Write each value right after the name it belongs to, e.g. 'TeamA 1.5, "
                "TeamB 0.8'."
            )
        if self.contradictions:
            parts.append(" ".join(self.contradictions))
        return " ".join(parts)


# --- tool side -----------------------------------------------------------------------


def _names(obj: Any, parent: str | None = None) -> set[str]:
    """Team and player names mentioned in tool output."""
    out: set[str] = set()
    if isinstance(obj, dict):
        if parent in _KEYED_BY_NAME:
            out |= {str(k) for k in obj}
        for k, v in obj.items():
            if k in _NAME_FIELDS and isinstance(v, str):
                out.add(v)
            out |= _names(v, str(k))
    elif isinstance(obj, list):
        for v in obj:
            out |= _names(v, parent)
    return out


def _facts(obj: Any, names: set[str], owners: frozenset[str], key: str | None) -> list[Fact]:
    if isinstance(obj, dict):
        local = {v for k, v in obj.items() if k in _OWNER_FIELDS and isinstance(v, str)}
        owners = owners | (local & names)
        out: list[Fact] = []
        for k, v in obj.items():
            k = str(k)
            if _COORD.match(k):
                continue
            out += _facts(v, names, owners | {k} if k in names else owners, k)
        return out
    if isinstance(obj, list):
        return [f for v in obj for f in _facts(v, names, owners, key)]
    if isinstance(obj, int | float) and not isinstance(obj, bool):
        d = Decimal(str(obj))
        if key == "minute":  # elapsed, and the match-clock minute ("23'")
            return [Fact(d, owners, True), Fact(d + 1, owners, True)]
        # A negative change also supports its size: b_minus_a -7.95 is "fell by 7.95".
        return [Fact(d, owners)] + ([Fact(-d, owners)] if d < 0 else [])
    if isinstance(obj, str) and key in _TEXT_FIELDS:
        # Numbers inside names the tools return: "Round of 16", "3rd Place Final", dates.
        return [Fact(v, frozenset()) for _, v, _ in _numbers_at(obj)]
    return []


def tool_numbers(obj: Any) -> set[Decimal]:
    """Every factual number inside tool output. Booleans and coordinates are not facts."""
    return {f.value for f in _facts(obj, _names(obj), frozenset(), None)}


# --- text side -----------------------------------------------------------------------


def text_numbers(text: str) -> list[tuple[str, Decimal]]:
    """(as written, value) for every number in `text`: digits, ordinals, number words.
    Event UUIDs are removed first, since their digit groups are not claims."""
    return [(w, v) for w, v, _ in _numbers_at(_UUID.sub(" ", text))]


def _numbers_at(text: str) -> list[tuple[str, Decimal, int]]:
    # Mask rate units with same-length filler, so positions (for attribution) hold.
    text = _PER_90.sub(lambda m: "_" * len(m.group()), text)
    found = [
        (m.group(1), Decimal(m.group(1).replace(",", "")), m.start())
        for m in _NUMBER.finditer(text)
    ]
    for m in _WORD.finditer(text):
        found.append((m.group(1), Decimal(_WORDS[m.group(1).lower()]), m.start()))
    return sorted(found, key=lambda t: t[2])


def _aliases(names: set[str]) -> dict[str, set[str]]:
    """Text form -> names it may refer to: the full name, and for multi-word names the
    surname ("Montiel" for "Gonzalo Montiel")."""
    out: dict[str, set[str]] = {}
    for n in names:
        out.setdefault(n.lower(), set()).add(n)
        parts = n.split()
        if len(parts) > 1 and len(parts[-1]) >= 4:
            out.setdefault(parts[-1].lower(), set()).add(n)
    return out


def _mentions(text: str, aliases: dict[str, set[str]]) -> list[tuple[int, int, set[str]]]:
    """(start, end, names) for every name mention, longest alias first, no overlaps."""
    taken: list[tuple[int, int, set[str]]] = []
    for alias in sorted(aliases, key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text, re.IGNORECASE):
            if all(m.end() <= s or m.start() >= e for s, e, _ in taken):
                taken.append((m.start(), m.end(), aliases[alias]))
    return sorted(taken)


def _segments(text: str, pattern: re.Pattern[str]) -> list[tuple[int, int]]:
    cuts = [0, *[m.start() for m in pattern.finditer(text)], len(text)]
    return list(itertools.pairwise(cuts))


Mention = tuple[int, int, set[str]]


# "9.77 for Argentina", "0.12 xT by Montiel": a name after the number owns it only
# when joined by "for" or "by" ("21.33 after it against Portugal" is not Portugal's).
_OWNER_AFTER = re.compile(r"\s*(?:[\w%'\u2019.-]+\s+){0,3}?(?:for|by)\s+(?:the\s+)?", re.I)


def _owner_near(
    text: str, pos: int, end: int, mentions: list[Mention], seg: tuple[int, int]
) -> set[str] | None:
    """Names a number may belong to: every name before it in the clause ("Belgium's PPDA
    against Croatia was 21.39"; "Argentina's shots included Tagliafico at 0.49"), else a
    name right after it joined by "for"/"by". None if neither: the check is skipped."""
    inside = [m for m in mentions if seg[0] <= m[0] < seg[1]]
    before = [m for m in inside if m[1] <= pos]
    if before:
        return set().union(*(m[2] for m in before))
    after = [m for m in inside if m[0] >= end]
    if after and _OWNER_AFTER.fullmatch(text[end : after[0][0]]):
        return after[0][2]
    return None


def _matches(value: Decimal, written: str, pool: Iterable[Fact]) -> list[Fact]:
    places = -value.as_tuple().exponent if "." in written else 0  # type: ignore[operator]
    quantum = Decimal(1).scaleb(-places)
    return [f for f in pool if f.value.quantize(quantum, rounding=ROUND_HALF_UP) == value]


def _press_leaders(obj: Any) -> list[tuple[str, set[str]]]:
    """(leader, teams compared) for every PPDA result that names a most intense press."""
    out = []
    if isinstance(obj, dict):
        lead = obj.get("leader")
        if isinstance(lead, dict) and "most_intense_press" in lead:
            out.append((str(lead["most_intense_press"]), {str(k) for k in obj.get("values", {})}))
        for v in obj.values():
            out += _press_leaders(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _press_leaders(v)
    return out


# --- entry point ---------------------------------------------------------------------


def verify(
    answer_texts: Iterable[str],
    tool_outputs: Iterable[Any],
    question: str = "",
    *,
    number_words: bool = True,
) -> VerifierReport:
    """Check every number in `answer_texts` against the tool outputs and the question.
    `number_words=False` skips words like "two" (a clarifying question's "which two
    teams?" is not a claim); digits are always checked."""
    outputs = list(tool_outputs)
    names: set[str] = set()
    for out in outputs:
        names |= _names(out)
    pool: list[Fact] = []
    for out in outputs:
        pool += _facts(out, names, frozenset(), None)
    pool += [Fact(v, frozenset()) for _, v in text_numbers(question)]
    aliases = _aliases(names)
    leaders = [lead for out in outputs for lead in _press_leaders(out)]

    checked: list[str] = []
    unsupported: list[str] = []
    misattributed: list[str] = []
    contradictions: list[str] = []
    for raw in answer_texts:
        text = _UUID.sub(" ", raw)
        mentions = _mentions(text, aliases)
        clauses = _segments(text, _CLAUSE)
        brackets = [(m.start(), m.end()) for m in re.finditer(r"\([^()]*\)", text)]
        scorelines = [(m.start(), m.end()) for m in _SCORELINE.finditer(text)]
        for written, value, pos in _numbers_at(text):
            if not number_words and not written[0].isdigit():
                continue
            checked.append(written)
            hits = _matches(value, written, pool)
            if not hits:
                unsupported.append(written)
                continue
            if any(not f.owners or f.minute for f in hits):
                continue  # also a value with no owner (a total, the question), or a time
            if any(a <= pos < b for a, b in scorelines):
                continue  # part of a scoreline such as "3-0"
            seg = next(c for c in clauses if c[0] <= pos < c[1])
            paren = next((b for b in brackets if b[0] < pos < b[1]), None)
            if paren:  # "(9.77 vs 11.73)": only names inside the brackets count
                seg = (max(seg[0], paren[0]), min(seg[1], paren[1]))
            owner = _owner_near(text, pos, pos + len(written), mentions, seg)
            if owner is not None and not any(f.owners & owner for f in hits):
                belongs = sorted({o for f in hits for o in f.owners})
                misattributed.append(f"{written} (written next to {sorted(owner)[0]}; "
                                     f"the tools give it for {belongs})")  # fmt: skip
        for start, end in _segments(text, _SENTENCE):
            sentence = text[start:end]
            claim = _PRESSED_MORE.search(sentence)
            if not claim:
                continue
            before = [m for m in mentions if start <= m[0] and m[1] <= start + claim.start()]
            subject = before[-1][2] if before else None  # who "pressed more"
            for lead, teams in leaders:
                if subject and lead not in subject and subject & teams:
                    contradictions.append(
                        f"The tools say {lead} pressed most intensely (lowest PPDA), but the "
                        f"answer says {sorted(subject)[0]} pressed more. Lower PPDA means a "
                        "more intense press."
                    )
    return VerifierReport(
        not (unsupported or misattributed or contradictions),
        checked,
        list(dict.fromkeys(unsupported)),
        list(dict.fromkeys(misattributed)),
        list(dict.fromkeys(contradictions)),
    )
