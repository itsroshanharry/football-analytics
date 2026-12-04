"""FastAPI backend for the UI (PLAN.md §6.7).

- `GET  /api/matches`, `/api/matches/{id}`: the 64 WC 2022 matches and one match's summary.
- `GET  /api/report/{id}`: the post-match report as HTML (cached under data/reports;
  rebuilt for free with the stored summary when the layout changes).
- `GET  /api/evidence/{event_id}`, `POST /api/evidence`: the StatsBomb events behind a claim.
- `GET  /api/charts/{name}`: chart PNGs the agent made.
- `GET  /api/teams`, `/api/flags/{code}.svg`: the 32 teams' flags and kit colours.
- `GET  /api/usage`: this visitor's remaining questions (the chat's limits, ADR-032).
- `GET  /api/examples`: the start screen's example questions.
- `WS   /api/chat`: ask the agent; streams progress (stages, tool calls, verifier) and
  then the verified answer with its evidence.

The agent reaches the tools through the MCP client (ADR-020). The read-only endpoints
call the tool registry directly: same code, no LLM.
"""

from __future__ import annotations

import asyncio
import functools
import re
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from faa.agent.graph import Agent
from faa.agent.tool_backend import ToolBackend
from faa.api.answer_cache import AnswerCache, fingerprint
from faa.api.followup import parse_thread, with_thread
from faa.api.limits import LimitError, Limits, UsageLedger, client_ip
from faa.config import REPO_ROOT
from faa.tools.context import MAX_GET_EVENTS, ToolContext, ToolError
from faa.tools.registry import call_tool

MAX_QUESTION_CHARS = 1000
# What the browser gets: only the fields the UI shows (an allow-list, so a new internal
# field is private by default). Cost, model calls, tokens and the agent's debugging
# fields stay on the server: they would only tell a visitor how to run the bill up
# (ADR-035). The server still measures them for the limits, the cache and the logs.
PUBLIC_ANSWER_FIELDS = (
    "question", "status", "answer", "key_numbers", "category", "evidence", "charts",
    "verified", "latency_s", "cached", "cached_at",
)  # fmt: skip


def public_answer(answer: dict[str, Any]) -> dict[str, Any]:
    """The answer as sent to the browser: the allow-listed fields only."""
    return {k: v for k, v in answer.items() if k in PUBLIC_ANSWER_FIELDS}


# Gap between a cached answer's replayed progress events: about 3-4 s for a typical
# answer, so the move reads like a real run (live answers are paced by the agent).
REPLAY_STEP_S = 0.4
EVIDENCE_FIELDS = ("id", "match_id", "period", "minute", "second", "type", "team", "player",
                   "position", "outcome", "play_pattern")  # fmt: skip
_CHART_NAME = re.compile(r"^[\w.-]+\.png$")
UI_DIR = REPO_ROOT / "frontend" / "out"  # `npm run build` in frontend/ (a static export)


@dataclass
class Services:
    ctx: ToolContext
    tools: ToolBackend
    # One metered client per question: (executor, planner, composer) share a budget.
    llm_for_question: Callable[[], Any]
    reports_dir: Path
    usage: UsageLedger = field(default_factory=lambda: UsageLedger(None, Limits()))
    client_ip_header: str | None = None
    cache: AnswerCache = field(default_factory=lambda: AnswerCache(None, "test"))


class EvidenceIn(BaseModel):
    event_ids: list[str] = Field(max_length=MAX_GET_EVENTS)


def _real_services() -> tuple[Services, Any]:
    from faa.agent.tool_backend import MCPTools
    from faa.config import get_settings
    from faa.llm import get_app_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient

    s = get_settings()
    recorder = JsonlRecorder(s.logs_dir / "api" / "llm-calls.jsonl")

    limits = Limits(
        per_question_usd=s.chat_question_usd,
        visitor_daily_usd=s.chat_visitor_daily_usd,
        visitor_per_hour=s.chat_visitor_per_hour,
        site_daily_usd=s.chat_site_daily_usd,
        max_concurrent=s.chat_max_concurrent,
    )

    def llm() -> Any:
        return MeteredClient(
            get_app_llm_client(settings=s), CostMeter(limits.per_question_usd), recorder
        )

    tools = MCPTools()
    usage = UsageLedger(s.data_dir / "usage" / "chat.sqlite", limits)
    cache = AnswerCache(s.data_dir / "cache" / "answers.sqlite", cache_version(s))
    svc = Services(ToolContext.from_settings(), tools, llm, s.data_dir / "reports", usage,
                   s.client_ip_header, cache)  # fmt: skip
    return svc, tools


def cache_version(s: Any) -> str:
    """The answer cache's fingerprint: code, prompts, model chain, database (ADR-033)."""
    return fingerprint(REPO_ROOT / "src" / "faa", s.analyst_db_path,
                       f"{s.llm_model}|{s.llm_fallback_models}|{s.llm_effort}")  # fmt: skip


def _evidence_rows(ctx: ToolContext, ids: list[str]) -> list[dict[str, Any]]:
    """Only the fields needed to back a claim, not the raw event JSON (ADR-003)."""
    out = call_tool(ctx, "get_events", {"event_ids": ids}).data["result"]
    rows = []
    for e in out["events"]:
        row = {k: e.get(k) for k in EVIDENCE_FIELDS}
        row["clock_minute"] = (e.get("minute") or 0) + 1
        rows.append(row)
    return rows


def _chart_url(image_ref: str) -> str:
    return f"/api/charts/{Path(image_ref).name}"


def create_app(
    services: Services | None = None,
    *,
    cors_origins: list[str] | None = None,
    ui_dir: Path | None = UI_DIR,
) -> FastAPI:
    """The app. Tests pass `services` (in-process tools, a scripted LLM); otherwise the
    lifespan starts the MCP tool server and builds the real clients."""
    state: dict[str, Services] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if services is not None:
            state["s"] = services
            yield
            return
        svc, mcp = _real_services()
        async with mcp:
            state["s"] = svc
            # Build one client now, so the first question doesn't wait for the price
            # catalogue (a network call cached per process).
            await asyncio.to_thread(svc.llm_for_question)
            yield

    app = FastAPI(title="Football Analyst Agent", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins or ["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    def svc() -> Services:
        return state["s"]

    # Sync handlers run in a thread pool, and one DuckDB connection serves them all: a
    # second concurrent query fails ("connection is busy"), so they take turns.
    db_lock = threading.Lock()

    def serialized(fn: Any) -> Any:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            with db_lock:
                return fn(*args, **kwargs)

        return wrapper

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "data": "StatsBomb open data, FIFA World Cup 2022"}

    @app.get("/api/matches")
    @serialized
    def matches() -> dict[str, Any]:
        result: dict[str, Any] = call_tool(svc().ctx, "list_matches", {}).data["result"]
        return result

    @app.get("/api/matches/{match_id}")
    @serialized
    def match(match_id: int) -> dict[str, Any]:
        try:
            out: dict[str, Any] = call_tool(
                svc().ctx, "get_match_summary", {"match_id": match_id}
            ).data
        except ToolError as e:
            raise HTTPException(404, str(e)) from e
        return out

    @app.get("/api/report/{match_id}", response_class=HTMLResponse)
    @serialized
    def report(match_id: int, refresh: bool = False) -> HTMLResponse:
        """The cached report if it is current; else rebuilt from the data (no LLM) with
        the stored summary, if `faa report` wrote one (ADR-031)."""
        from faa.report import store
        from faa.report.build import build_report

        reports = svc().reports_dir
        path = store.html_path(reports, match_id)
        if path.exists() and not refresh:
            cached = path.read_text(encoding="utf-8")
            if store.is_current(cached):
                return HTMLResponse(cached)
        try:
            r = build_report(svc().ctx, match_id)
        except ToolError as e:
            raise HTTPException(404, str(e)) from e
        r.narrative = store.load_narrative(reports, match_id)
        return HTMLResponse(store.save(r, reports, match_id).read_text(encoding="utf-8"))

    @app.get("/api/evidence/{event_id}")
    @serialized
    def evidence_one(event_id: str) -> dict[str, Any]:
        rows = _evidence_rows(svc().ctx, [event_id])
        if not rows:
            raise HTTPException(404, f"no event {event_id}")
        return rows[0]

    @app.post("/api/evidence")
    @serialized
    def evidence_many(body: EvidenceIn) -> dict[str, Any]:
        return {"events": _evidence_rows(svc().ctx, body.event_ids) if body.event_ids else []}

    moments_cache: list[dict[str, Any]] = []

    @app.get("/api/moments")
    @serialized
    def moments() -> dict[str, Any]:
        """Great moments replayed from the event data (build-up and positions), for the
        intro and the moments reel. Resolved once, then cached."""
        from faa.api.moments import MOMENTS, resolve

        if not moments_cache:
            moments_cache.extend(m for spec in MOMENTS if (m := resolve(svc().ctx, spec)))
        return {"moments": moments_cache, "source": "Data: StatsBomb"}

    @app.get("/api/teams")
    def teams() -> dict[str, Any]:
        from faa.teams import public_table

        return {"teams": public_table()}

    @app.get("/api/flags/{name}")
    def flag(name: str) -> FileResponse:
        from faa.teams import flag_path

        path = flag_path(name.removesuffix(".svg")) if name.endswith(".svg") else None
        if path is None:
            raise HTTPException(404, f"no flag {name}")
        return FileResponse(
            path, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"}
        )

    @app.get("/api/charts/{name}")
    def chart(name: str) -> FileResponse:
        path = svc().ctx.charts_dir / name
        if not _CHART_NAME.match(name) or not path.is_file():
            raise HTTPException(404, "no such chart")
        return FileResponse(path, media_type="image/png")

    @app.get("/api/examples")
    def examples() -> dict[str, Any]:
        from faa.api.examples import EXAMPLES

        return {"examples": EXAMPLES}

    @app.get("/api/usage")
    def usage(request: Request) -> dict[str, Any]:
        s = svc()
        peer = request.client.host if request.client else None
        return s.usage.status(s.usage.visitor(client_ip(request.headers, peer, s.client_ip_header)))

    @app.websocket("/api/chat")
    async def chat(ws: WebSocket) -> None:
        """Client sends {"question": str, "match_id": int | null, "thread": [...] | null};
        server sends progress events, then {"type": "answer", "answer": {...}}, or
        {"type": "limit", ...} when a spend or rate limit applies (ADR-032). One question
        at a time. `thread` is the clarification exchange a reply answers (ADR-036)."""
        await ws.accept()
        s = svc()
        peer = ws.client.host if ws.client else None
        visitor = s.usage.visitor(client_ip(ws.headers, peer, s.client_ip_header))
        try:
            while True:
                msg = await ws.receive_json()
                question = str(msg.get("question", "")).strip()
                if not question:
                    await ws.send_json({"type": "error", "message": "empty question"})
                    continue
                if len(question) > MAX_QUESTION_CHARS:
                    await ws.send_json({"type": "error", "message":
                                        f"Please keep questions under {MAX_QUESTION_CHARS} "
                                        "characters."})  # fmt: skip
                    continue
                mid = _match_id(msg)
                # A reply to a clarifying question means nothing on its own, so it is
                # asked with its thread and never served from, or stored in, the cache.
                thread = parse_thread(msg.get("thread"))
                if not thread and (hit := s.cache.get(question, mid)) is not None:
                    # A verified answer to the same question: no LLM call, no limit used.
                    await _replay(ws, question, hit)
                    continue
                try:
                    reservation = s.usage.start(visitor)
                except LimitError as d:
                    await ws.send_json(d.as_event())
                    continue
                cost: float | None = None
                events: list[dict[str, Any]] = []
                try:
                    answer = await _ask(ws, question, msg, events, with_thread(question, thread))
                    cost = answer.get("cost_usd")
                finally:
                    s.usage.finish(reservation, cost)
                if not thread:
                    s.cache.put(question, answer, events, mid)
                await ws.send_json({"type": "answer", "answer": public_answer(answer)})
        except WebSocketDisconnect:
            return

    def _match_id(msg: dict[str, Any]) -> int | None:
        try:
            return int(msg["match_id"]) if msg.get("match_id") is not None else None
        except (TypeError, ValueError):
            return None

    async def _replay(ws: WebSocket, question: str, hit: dict[str, Any]) -> None:
        """Send a cached answer: its recorded progress (so the UI's move still plays, at
        REPLAY_STEP_S per step), then the answer, marked as cached and free."""
        started = time.perf_counter()
        for event in hit["events"]:
            await ws.send_json(event)
            await asyncio.sleep(REPLAY_STEP_S)
        answer = {**hit["answer"], "question": question, "cached": True,
                  "cached_at": hit["created"],
                  "latency_s": round(time.perf_counter() - started, 2)}  # fmt: skip
        await ws.send_json({"type": "answer", "answer": public_answer(answer)})

    async def _ask(
        ws: WebSocket,
        question: str,
        msg: dict[str, Any],
        events: list[dict[str, Any]],
        asked: str,
    ) -> dict[str, Any]:
        """Run the agent on `asked` (the question, or a reply spelled out with its
        thread); the answer records `question`, what the user typed."""
        s = svc()
        context = ""
        if (mid := msg.get("match_id")) is not None:
            try:
                m = s.ctx.match(int(mid))
                context = (f"\n[The user is looking at match_id {m['match_id']}: "
                           f"{m['home_team']} vs {m['away_team']}, {m['stage']}.]")  # fmt: skip
            except (ToolError, ValueError):
                pass
        await ws.send_json({"type": "stage", "stage": "received"})
        llm = await asyncio.to_thread(s.llm_for_question)

        async def forward(event: dict[str, Any]) -> None:
            events.append(event)
            await ws.send_json(event)

        agent = Agent(llm, s.tools, on_event=forward)
        a = (await agent.ask(asked + context)).as_dict()
        a["question"] = question
        a["charts"] = [_chart_url(c) for c in a["charts"]]
        return a

    # The built UI, on the same origin as the API (mounted last, so /api wins).
    if ui_dir is not None and ui_dir.is_dir():
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")
    return app
