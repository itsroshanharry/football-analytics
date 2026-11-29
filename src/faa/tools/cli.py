"""`faa tools ...` commands: run the MCP server, or call a tool from the shell."""

from __future__ import annotations

import json

import typer

app = typer.Typer(help="Analyst tools (MCP server).", no_args_is_help=True)


@app.command("serve")
def serve() -> None:
    """Run the MCP server over stdio (for Claude Desktop, MCP Inspector, the agent)."""
    import anyio

    from faa.tools.server import serve_stdio

    anyio.run(serve_stdio)


@app.command("list")
def list_tools() -> None:
    """List the tools and their descriptions."""
    from faa.tools.registry import TOOLS

    for t in TOOLS.values():
        typer.echo(f"{t.name}: {t.description}")


@app.command("call")
def call(name: str, arguments: str = typer.Argument("{}", help="JSON object of arguments")) -> None:
    """Call one tool directly and print its JSON result (handy for debugging)."""
    from faa.tools.context import ToolContext, ToolError
    from faa.tools.registry import call_tool

    ctx = ToolContext.from_settings()
    try:
        out = call_tool(ctx, name, json.loads(arguments))
    except ToolError as e:
        typer.echo(f"ToolError: {e}", err=True)
        raise typer.Exit(1) from e
    typer.echo(json.dumps(out.data, indent=2, ensure_ascii=False))
