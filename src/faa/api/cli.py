"""`faa api serve`: run the FastAPI backend for the UI."""

from __future__ import annotations

import typer

app = typer.Typer(help="Backend API for the UI (PLAN.md section 6.7).", no_args_is_help=True)


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address (local only by default)"),
    port: int = typer.Option(8000, help="Port"),
) -> None:
    """Serve the API; it starts the MCP tool server for the agent."""
    import uvicorn

    uvicorn.run("faa.api.app:create_app", factory=True, host=host, port=port)


@app.command("warm-cache")
def warm_cache(
    budget_usd: float = typer.Option(0.10, help="Hard stop on measured spend for the run"),
    dry_run: bool = typer.Option(False, help="List what would be asked; no LLM calls"),
) -> None:
    """Pre-warm the answer cache with the start screen's examples and the moments'
    questions (ADR-033). Already cached questions are skipped. Run where the cache
    lives: on the server, `docker compose exec app faa api warm-cache`."""
    import asyncio
    from typing import Any

    from faa.agent.graph import Agent
    from faa.agent.tool_backend import InProcessTools
    from faa.api.answer_cache import AnswerCache
    from faa.api.app import _chart_url, cache_version
    from faa.api.examples import warm_questions
    from faa.config import get_settings
    from faa.llm import get_app_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient
    from faa.tools.context import ToolContext

    s = get_settings()
    cache = AnswerCache(s.data_dir / "cache" / "answers.sqlite", cache_version(s))
    todo = [q for q in warm_questions() if not cache.has(q)]
    typer.echo(f"{len(todo)} to ask, {len(warm_questions()) - len(todo)} already cached")
    if dry_run or not todo:
        for q in todo:
            typer.echo(f"  {q}")
        return

    ctx = ToolContext.from_settings()
    tools = InProcessTools(ctx)
    recorder = JsonlRecorder(s.logs_dir / "api" / "warm-cache.jsonl")

    async def run() -> float:
        spent = 0.0
        for q in todo:
            if spent >= budget_usd:
                typer.echo(f"budget reached (${spent:.4f}); stopping")
                break
            events: list[dict[str, Any]] = []
            llm = MeteredClient(get_app_llm_client(settings=s),
                                CostMeter(s.chat_question_usd), recorder)  # fmt: skip
            agent = Agent(llm, tools, on_event=events.append)
            a = (await agent.ask(q)).as_dict()
            a["question"] = q
            a["charts"] = [_chart_url(c) for c in a["charts"]]
            spent += a.get("cost_usd") or 0.0
            stored = cache.put(q, a, events)
            typer.echo(f"  {'cached' if stored else 'NOT cached (' + a['status'] + ')'}"
                       f"  ${a.get('cost_usd') or 0:.4f}  {q}")  # fmt: skip
        return spent

    typer.echo(f"spent ${asyncio.run(run()):.4f}; cache now {cache.stats()}")
