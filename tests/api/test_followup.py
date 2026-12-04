"""Replies to a clarifying question reach the agent with the question behind them."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from faa.agent.tool_backend import InProcessTools
from faa.api.answer_cache import AnswerCache
from faa.api.app import Services, create_app
from faa.api.followup import MAX_TURN_CHARS, MAX_TURNS, parse_thread, with_thread
from faa.llm.fake import ScriptedLLMClient
from faa.llm.types import LLMResponse, ToolCall
from faa.tools.context import ToolContext

BEST = "Who was the best player?"
WHAT = "What should best mean, for example most goals or highest xG?"
WHICH = "Do you mean the player, team or single shot with the highest xG?"


def test_with_thread_spells_out_the_whole_exchange() -> None:
    thread = [{"question": BEST, "answer": WHAT}, {"question": "highest xG", "answer": WHICH}]
    assert with_thread("player", thread) == "\n".join([
        f"Original question: {BEST}",
        f"The assistant asked: {WHAT}",
        "The user replied: highest xG",
        f"The assistant asked: {WHICH}",
        "The user replied: player",
        "Answer the original question, using the user's replies to the assistant's questions.",
    ])  # fmt: skip
    assert with_thread("How many shots?", []) == "How many shots?"


def test_parse_thread_drops_malformed_turns_and_caps_size() -> None:
    assert parse_thread("not a list") == parse_thread(None) == []
    assert parse_thread([{"question": "q"}, 5, {"question": " ", "answer": "a"}]) == []
    long = [{"question": f"q{i}", "answer": "a" * (MAX_TURN_CHARS + 50)} for i in range(5)]
    turns = parse_thread(long)
    assert [t["question"] for t in turns] == [f"q{i}" for i in range(5 - MAX_TURNS, 5)]
    assert all(len(t["answer"]) == MAX_TURN_CHARS for t in turns)


def _text(obj: Any) -> LLMResponse:
    body = obj if isinstance(obj, str) else json.dumps(obj)
    return LLMResponse(text=body, tool_calls=[], stop_reason="end_turn", model="fake")


def test_a_reply_is_asked_with_its_thread_and_never_cached(
    ctx: ToolContext, tmp_path: Path
) -> None:
    plan = _text({"category": "metric", "plan": ["compute_metric shots"], "clarifying_question": "",
                  "reason": "", "filters": {"team": "Northland", "player": None, "period": None,
                  "minute_from": None, "minute_to": None, "zone": None}})  # fmt: skip
    call = ToolCall(
        "c1", "compute_metric", {"name": "shots", "match_id": 1001, "team": "Northland"}
    )
    llm = ScriptedLLMClient([
        plan,
        LLMResponse(text="", tool_calls=[call], stop_reason="tool_use", model="fake"),
        _text("done"),
        _text({"status": "answered", "answer": "Northland had 1 shot.",
               "key_numbers": [{"label": "shots", "value": "1"}]}),
    ])  # fmt: skip
    cache = AnswerCache(None, "v1")
    # A verified answer to the bare reply exists, but a reply means something else here.
    cache.put("Northland", {"status": "answered", "verified": True, "answer": "Other.",
                            "key_numbers": [], "evidence": [], "charts": []}, [])  # fmt: skip
    services = Services(ctx, InProcessTools(ctx), lambda: llm, tmp_path / "reports", cache=cache)
    thread = [{"question": "How many shots did they have in match 1001?",
               "answer": "Which team do you mean, Northland or Southland?"}]  # fmt: skip
    with TestClient(create_app(services)) as c, c.websocket_connect("/api/chat") as ws:
        ws.send_json({"question": "Northland", "thread": thread})
        while (e := ws.receive_json())["type"] != "answer":
            pass
    assert e["answer"]["answer"] == "Northland had 1 shot." and not e["answer"].get("cached")
    assert e["answer"]["question"] == "Northland"  # what the user typed
    asked = str(llm.calls[0].messages[0].content)
    assert "Original question: How many shots did they have in match 1001?" in asked
    assert "The user replied: Northland" in asked
    assert cache.stats()["answers"] == 1  # the reply's answer was not stored
