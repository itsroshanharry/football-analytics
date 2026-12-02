"""The exact-match answer cache (faa.api.answer_cache) and its use in the chat."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from faa.agent.tool_backend import InProcessTools
from faa.api.answer_cache import AnswerCache, fingerprint, normalize
from faa.api.app import PUBLIC_ANSWER_FIELDS, Services, create_app
from faa.api.examples import EXAMPLES, warm_questions
from faa.api.limits import Limits, UsageLedger
from faa.llm.fake import ScriptedLLMClient
from faa.tools.context import ToolContext

VERIFIED = {"status": "answered", "verified": True, "answer": "Northland had 1 shot.",
            "key_numbers": [], "evidence": [], "charts": [], "cost_usd": 0.002}  # fmt: skip


def test_normalize_ignores_case_spacing_quotes_and_trailing_punctuation() -> None:
    a = normalize("Show me France" + chr(0x2019) + "s pass network in the final.")
    assert a == normalize("  show me  FRANCE's pass network in the final ") == normalize(a + "?")
    assert normalize("in the final") != normalize("in the semi-final")


def test_only_verified_answers_are_stored() -> None:
    c = AnswerCache(None, "v1")
    assert not c.put("q", {**VERIFIED, "verified": False}, [])
    assert not c.put("q", {**VERIFIED, "status": "refused"}, [])
    assert not c.put("q", {**VERIFIED, "status": "needs_clarification"}, [])
    assert c.put("Q?", VERIFIED, [{"type": "stage", "stage": "planning"}])
    hit = c.get("q")
    assert hit and hit["answer"]["answer"] == VERIFIED["answer"] and hit["events"]
    assert c.get("q", match_id=7) is None  # a match context is part of the key
    assert c.stats() == {"answers": 1, "hits": 1}


def test_a_new_fingerprint_never_serves_old_answers(tmp_path: Path) -> None:
    path = tmp_path / "answers.sqlite"
    AnswerCache(path, "v1").put("q", VERIFIED, [])
    assert AnswerCache(path, "v1").has("q")
    assert not AnswerCache(path, "v2").has("q")  # and v2 pruned the v1 rows
    assert not AnswerCache(path, "v1").has("q")


def test_fingerprint_follows_code_prompts_model_and_data(tmp_path: Path) -> None:
    src = tmp_path / "faa"
    (src / "agent" / "prompts").mkdir(parents=True)
    prompt = src / "agent" / "prompts" / "composer.md"
    prompt.write_text("v1", encoding="utf-8")
    db = tmp_path / "analyst.duckdb"
    db.write_bytes(b"x")
    base = fingerprint(src, db, "prime:a")
    assert fingerprint(src, db, "prime:a") == base
    assert fingerprint(src, db, "prime:b") != base
    prompt.write_text("v2", encoding="utf-8")
    assert fingerprint(src, db, "prime:a") != base
    prompt.write_text("v1", encoding="utf-8")
    db.write_bytes(b"xy")
    assert fingerprint(src, db, "prime:a") != base


def test_warm_questions_are_the_examples_and_reel_questions() -> None:
    qs = warm_questions()
    assert qs[: len(EXAMPLES)] == EXAMPLES and len(qs) == len(set(qs)) == len(EXAMPLES) + 7


def test_chat_serves_a_cached_answer_without_llm_or_limits(
    ctx: ToolContext, tmp_path: Path
) -> None:
    llm = ScriptedLLMClient([])  # fails if the agent runs
    usage = UsageLedger(None, Limits(visitor_per_hour=1))
    usage.start(usage.visitor("testclient"))  # this visitor is out of questions
    cache = AnswerCache(None, "v1")
    cache.put(
        "How many shots did Northland have?", VERIFIED, [{"type": "stage", "stage": "planning"}]
    )
    services = Services(ctx, InProcessTools(ctx), lambda: llm, tmp_path / "reports", usage,
                        None, cache)  # fmt: skip
    with TestClient(create_app(services)) as c, c.websocket_connect("/api/chat") as ws:
        ws.send_json({"question": "how many shots did northland have"})
        assert ws.receive_json() == {"type": "stage", "stage": "planning"}  # replayed
        a = ws.receive_json()["answer"]
        assert a["cached"] and a["answer"] == VERIFIED["answer"]
        assert a.keys() <= set(PUBLIC_ANSWER_FIELDS)  # cost, calls, tokens stay private
        assert a["question"] == "how many shots did northland have"
        ws.send_json({"question": "Something else?"})  # not cached: the limit applies
        assert ws.receive_json()["type"] == "limit"
    assert c.get("/api/examples").json()["examples"] == EXAMPLES
