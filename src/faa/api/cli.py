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
