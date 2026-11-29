"""The real MCP server as a subprocess over stdio (how Claude Desktop and MCP Inspector
launch it), against the real WC 2022 database. Skips when the local data is absent."""

from __future__ import annotations

import asyncio
import os
import sys

import pytest

from faa.config import REPO_ROOT, get_settings
from faa.tools.registry import TOOLS

pytestmark = pytest.mark.skipif(
    not (
        get_settings().analyst_db_path.exists() and (REPO_ROOT / "artifacts/xt/grid.json").exists()
    ),
    reason="needs data/analyst.duckdb and the xT grid",
)

FINAL = 3869685


def test_stdio_server_answers_real_questions() -> None:
    from mcp import Client, StdioServerParameters

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "faa.cli", "tools", "serve"],
        cwd=str(REPO_ROOT),
        env={**os.environ, "PYTHONUTF8": "1"},
    )

    async def run() -> None:
        async with Client(params, read_timeout_seconds=120) as client:
            assert len((await client.list_tools()).tools) == len(TOOLS)
            r = await client.call_tool("get_match_summary", {"match_id": FINAL})
            summary = r.structured_content["result"]
            assert summary["score"] == {"Argentina": 3, "France": 3}
            assert summary["stats"]["Argentina"]["shots"] == 20
            r = await client.call_tool(
                "query_events",
                {"match_id": FINAL, "event_types": ["Shot"], "player": "Messi", "outcome": "Goal"},
            )
            assert r.structured_content["result"]["total_matching"] == 2  # 23' pen, 108'
            r = await client.call_tool(
                "compute_metric", {"name": "xg", "match_id": FINAL, "team": "Brasil"}
            )
            assert r.is_error

    asyncio.run(run())
