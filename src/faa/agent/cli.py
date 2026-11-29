"""`faa ask "question"`: run the analyst agent once (or a few questions) and print the answer."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import typer

from faa.agent.graph import AgentAnswer


def _print(a: AgentAnswer) -> None:
    typer.echo(f"\nQ: {a.question}\n[{a.category} -> {a.status}, verified={a.verified}]\n")
    typer.echo(a.answer)
    for k in a.key_numbers:
        typer.echo(f"  - {k['label']}: {k['value']}")
    for e in a.evidence:
        args = json.dumps(e["arguments"], ensure_ascii=False)
        typer.echo(f"  evidence: {e['tool']}({args}) -> {e['n_event_ids']} event ids")
    for c in a.charts:
        typer.echo(f"  chart: {c}")
    if a.tool_errors:
        typer.echo(f"  tool errors fixed along the way: {len(a.tool_errors)}")
    cost = f"${a.cost_usd:.4f}" if a.cost_usd is not None else "unknown"
    typer.echo(
        f"  [{a.llm_calls} LLM calls, {a.input_tokens} in / {a.output_tokens} out tokens, "
        f"{cost}, {a.latency_s}s, verifier attempts {a.verifier_attempts}]"
    )


async def run_questions(
    questions: list[str],
    *,
    backend: str,
    model: str | None,
    budget_usd: float,
    planner_model: str | None = None,
    composer_model: str | None = None,
) -> list[AgentAnswer]:
    from faa.agent.graph import Agent
    from faa.agent.tool_backend import InProcessTools, MCPTools
    from faa.config import get_settings
    from faa.llm import get_app_llm_client
    from faa.llm.metered import CostMeter, JsonlRecorder, MeteredClient
    from faa.tools.context import ToolContext

    s = get_settings()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    calls = JsonlRecorder(s.logs_dir / "agent" / f"llm-calls-{stamp}.jsonl")
    runs = JsonlRecorder(s.logs_dir / "agent" / f"runs-{stamp}.jsonl")
    meter = CostMeter(budget_usd)  # one budget across every role

    def metered(spec: str | None) -> MeteredClient:
        # The app falls back to FAA_LLM_FALLBACK_MODELS if a provider fails (ADR-025).
        inner = get_app_llm_client(spec, settings=s)
        return MeteredClient(inner, meter, calls, s.llm_max_concurrency)

    llm = metered(model)
    planner = metered(planner_model or s.llm_planner_model or model)
    composer = metered(composer_model or s.llm_composer_model or model)
    answers: list[AgentAnswer] = []

    async def ask_all(tools: Any) -> None:
        agent = Agent(llm, tools, recorder=runs, planner_llm=planner, composer_llm=composer)
        for q in questions:
            answers.append(await agent.ask(q))

    if backend == "mcp":
        async with MCPTools() as tools:
            await ask_all(tools)
    else:
        await ask_all(InProcessTools(ToolContext.from_settings()))
    typer.echo(
        f"\nSpent ${llm.meter.spent_usd:.4f} of ${budget_usd:.2f} budget. Traces: {runs.path}"
    )
    return answers


def ask(
    question: list[str] = typer.Argument(..., help="One or more questions"),
    backend: str = typer.Option("mcp", help="mcp (the app: MCP client over stdio) or inprocess"),
    model: str | None = typer.Option(
        None, help="Model spec (default FAA_LLM_MODEL); must be probed first"
    ),
    budget_usd: float = typer.Option(0.10, help="Hard cap on measured spend for this command"),
    as_json: bool = typer.Option(False, "--json", help="Print answers as JSON"),
    planner_model: str | None = typer.Option(None, help="Planner model spec (default: --model)"),
    composer_model: str | None = typer.Option(None, help="Composer model spec (default: --model)"),
) -> None:
    """Ask the analyst agent about the 2022 World Cup."""
    if backend not in ("mcp", "inprocess"):
        raise typer.BadParameter("backend must be mcp or inprocess")
    answers = asyncio.run(
        run_questions(
            question,
            backend=backend,
            model=model,
            budget_usd=budget_usd,
            planner_model=planner_model,
            composer_model=composer_model,
        )
    )
    for a in answers:
        if as_json:
            typer.echo(json.dumps(a.as_dict(), indent=2, ensure_ascii=False))
        else:
            _print(a)
