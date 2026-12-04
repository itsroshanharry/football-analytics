"""Replies to a clarifying question (ADR-036).

Each chat question is answered on its own, so a reply such as "player" to "Do you mean
the player, team or single shot?" would reach the agent with no question behind it.
When the last answer asked for clarification, the UI sends that exchange as `thread`:
the turns from the original question up to the clarifying question, oldest first. The
agent then gets one self-contained question: the original, what was asked, and the
replies. The thread is user input like the question itself, so it is capped in turns
and length; nothing in it is trusted beyond that.
"""

from __future__ import annotations

from typing import Any

MAX_TURNS = 3
MAX_TURN_CHARS = 500


def parse_thread(raw: Any) -> list[dict[str, str]]:
    """The last MAX_TURNS well-formed {question, answer} turns of `raw`, each field
    trimmed to MAX_TURN_CHARS. Anything malformed is dropped; [] if none are left."""
    if not isinstance(raw, list):
        return []
    turns = []
    for t in raw:
        if not isinstance(t, dict):
            continue
        q, a = t.get("question"), t.get("answer")
        if isinstance(q, str) and isinstance(a, str) and q.strip() and a.strip():
            turns.append({"question": q.strip()[:MAX_TURN_CHARS],
                          "answer": a.strip()[:MAX_TURN_CHARS]})  # fmt: skip
    return turns[-MAX_TURNS:]


def with_thread(question: str, thread: list[dict[str, str]]) -> str:
    """One self-contained question from a clarification thread and the latest reply."""
    if not thread:
        return question
    lines = [f"Original question: {thread[0]['question']}"]
    for i, t in enumerate(thread):
        lines.append(f"The assistant asked: {t['answer']}")
        reply = thread[i + 1]["question"] if i + 1 < len(thread) else question
        lines.append(f"The user replied: {reply}")
    lines.append("Answer the original question, using the user's replies to the assistant's "
                 "questions.")  # fmt: skip
    return "\n".join(lines)
