"""The API over the invented tool database, with a scripted LLM (no API calls)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from faa.agent.tool_backend import InProcessTools
from faa.api.app import Services, create_app
from faa.llm.fake import ScriptedLLMClient
from faa.llm.types import LLMResponse, ToolCall
from faa.tools.context import ToolContext


def _text(obj: Any) -> LLMResponse:
    body = obj if isinstance(obj, str) else json.dumps(obj)
    return LLMResponse(text=body, tool_calls=[], stop_reason="end_turn", model="fake")


def _client(
    context: ToolContext, tmp_path: Path, script: list[LLMResponse] | None = None
) -> TestClient:
    llm = ScriptedLLMClient(script or [])
    services = Services(context, InProcessTools(context), lambda: llm, tmp_path / "reports")
    return TestClient(create_app(services))


def test_read_endpoints(ctx: ToolContext, tmp_path: Path) -> None:
    with _client(ctx, tmp_path) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        assert [m["match_id"] for m in c.get("/api/matches").json()["matches"]] == [1001, 1002]
        assert c.get("/api/matches/1001").json()["result"]["score"]["Northland"] == 1
        assert c.get("/api/matches/9").status_code == 404
        ev = c.get("/api/evidence/1001-ev-0001").json()
        assert ev["type"] == "Shot" and ev["clock_minute"] == 1 and "details" not in ev
        many = c.post("/api/evidence", json={"event_ids": ["1001-ev-0001", "nope"]}).json()
        assert len(many["events"]) == 1
        assert c.get("/api/charts/..%2F..%2Fsecret.png").status_code == 404


def test_report_is_built_once_then_cached(ctx: ToolContext, tmp_path: Path) -> None:
    with _client(ctx, tmp_path) as c:
        r = c.get("/api/report/1001")
        assert r.status_code == 200 and "Data: StatsBomb" in r.text
        assert (tmp_path / "reports" / "1001.html").exists()
        assert c.get("/api/report/1001").text == r.text


def test_chat_streams_progress_then_a_verified_answer(ctx: ToolContext, tmp_path: Path) -> None:
    plan = _text({"category": "metric", "plan": ["compute_metric shots"], "clarifying_question": "",
                  "reason": "", "filters": {"team": "Northland", "player": None, "period": None,
                  "minute_from": None, "minute_to": None, "zone": None}})  # fmt: skip
    call = ToolCall(
        "c1", "compute_metric", {"name": "shots", "match_id": 1001, "team": "Northland"}
    )
    script = [
        plan,
        LLMResponse(text="", tool_calls=[call], stop_reason="tool_use", model="fake"),
        _text("done"),
        _text({"status": "answered", "answer": "Northland had 1 shot.",
               "key_numbers": [{"label": "shots", "value": "1"}]}),
    ]  # fmt: skip
    with _client(ctx, tmp_path, script) as c, c.websocket_connect("/api/chat") as ws:
        ws.send_json({"question": "How many shots did Northland have?", "match_id": 1001})
        events = []
        while True:
            e = ws.receive_json()
            events.append(e)
            if e["type"] == "answer":
                break
    kinds = [e["type"] for e in events]
    assert kinds[0] == "stage" and "tool_call" in kinds and "verifier" in kinds
    answer = events[-1]["answer"]
    assert answer["verified"] and answer["answer"] == "Northland had 1 shot."
    assert answer["question"] == "How many shots did Northland have?"  # context not echoed
    assert answer["evidence"][0]["tool"] == "compute_metric"


def test_concurrent_requests_share_the_connection_safely(ctx: ToolContext, tmp_path: Path) -> None:
    """Regression: parallel requests on one DuckDB connection raised "connection is busy"."""
    from concurrent.futures import ThreadPoolExecutor

    with _client(ctx, tmp_path) as c, ThreadPoolExecutor(8) as pool:
        paths = ["/api/matches", "/api/moments", "/api/matches/1001"] * 6
        codes = list(pool.map(lambda path: c.get(path).status_code, paths))
    assert set(codes) == {200}
