"""MCP server exposing the analyst tools over stdio (`uv run faa tools serve`).

It uses the low-level `mcp.server.Server`, so each tool's input schema is exactly its
pydantic model and the registry stays the single source of truth. Results are JSON
text plus `structuredContent`; charts also return the PNG as image content. A
`ToolError` comes back as `isError` with a message the agent can act on.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import mcp.types as types
from mcp.server import Server, ServerRequestContext

from faa.tools.context import ToolContext, ToolError
from faa.tools.registry import TOOLS, call_tool

INSTRUCTIONS = (
    "Football analyst tools over StatsBomb event data for FIFA World Cup 2022. Every number "
    "comes from tested code; cite the event IDs in each result's provenance. Find match IDs "
    "with list_matches, and metric names with list_metrics. Minutes are elapsed minutes "
    "(minute_to is exclusive). Data: StatsBomb."
)


def build_server(ctx: ToolContext) -> Server[Any]:
    async def on_list_tools(
        _ctx: ServerRequestContext[Any], _params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=t.name,
                    description=t.description,
                    input_schema=t.input_schema(),
                    annotations=types.ToolAnnotations(read_only_hint=True, idempotent_hint=True),
                )
                for t in TOOLS.values()
            ]
        )

    async def on_call_tool(
        _ctx: ServerRequestContext[Any], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        try:
            out = call_tool(ctx, params.name, params.arguments)
        except ToolError as e:
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=str(e))], is_error=True
            )
        content: list[Any] = [types.TextContent(type="text", text=json.dumps(out.data))]
        if out.png is not None:
            content.append(
                types.ImageContent(
                    type="image",
                    data=base64.b64encode(out.png).decode("ascii"),
                    mime_type="image/png",
                )
            )
        return types.CallToolResult(content=content, structured_content=out.data)

    return Server(
        "faa-football-analyst",
        version="0.1.0",
        instructions=INSTRUCTIONS,
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def serve_stdio() -> None:
    from mcp.server.stdio import stdio_server

    ctx = ToolContext.from_settings()
    server = build_server(ctx)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())
