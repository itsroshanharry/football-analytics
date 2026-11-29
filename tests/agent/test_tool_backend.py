"""Both tool backends return the same results (they share the registry)."""

from __future__ import annotations

import asyncio

from faa.agent.tool_backend import InProcessTools, MCPTools
from faa.tools.context import ToolContext
from faa.tools.server import build_server
from tests.tools.conftest import ctx  # noqa: F401  (pytest fixture)


def test_in_process_and_mcp_backends_agree(ctx: ToolContext) -> None:  # noqa: F811
    args = {"name": "shots", "match_id": 1001}

    async def run() -> None:
        local = InProcessTools(ctx)
        a = await local.call("compute_metric", args)
        async with MCPTools(build_server(ctx)) as remote:
            assert [s.name for s in remote.specs()] == [s.name for s in local.specs()]
            b = await remote.call("compute_metric", args)
            bad = await remote.call("compute_metric", {"name": "shots", "match_id": 9})
        assert a.ok and b.ok
        assert a.data == b.data
        assert a.event_ids == b.event_ids == ["1001-ev-0001"]
        assert not bad.ok and "Unknown match_id" in (bad.error or "")
        local_bad = await local.call("compute_metric", {"name": "shots", "match_id": 9})
        assert local_bad.error == bad.error

    asyncio.run(run())
