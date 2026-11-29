"""The MCP server, exercised through a real in-process MCP client (mcp.Client)."""

from __future__ import annotations

import asyncio

from faa.tools.context import ToolContext
from faa.tools.registry import TOOLS


def test_mcp_server_end_to_end(ctx: ToolContext) -> None:
    from mcp import Client

    from faa.tools.server import build_server

    async def run() -> None:
        async with Client(build_server(ctx)) as client:
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == set(TOOLS)
            schema = next(t for t in tools if t.name == "query_events").input_schema
            assert schema["additionalProperties"] is False and "sql" not in schema["properties"]

            ok = await client.call_tool("list_matches", {"stage": "Group Stage"})
            assert not ok.is_error
            assert ok.structured_content["result"]["count"] == 2

            bad = await client.call_tool("compute_metric", {"name": "shots", "match_id": 9})
            assert bad.is_error and "Unknown match_id" in bad.content[0].text

            chart = await client.call_tool("make_chart", {"chart": "xg_timeline", "match_id": 1001})
            assert [c.type for c in chart.content] == ["text", "image"]

    asyncio.run(run())
