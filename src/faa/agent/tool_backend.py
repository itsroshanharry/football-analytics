"""How the agent reaches the analyst tools (ADR-020).

`ToolBackend` has two implementations with identical behaviour, because both end in
`faa.tools.registry.call_tool`:
- `MCPTools`: an MCP client. The app launches `faa tools serve` and talks over stdio
  (or connects to a `Server` object in tests).
- `InProcessTools`: calls the registry directly. Used by tests and eval runs.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Protocol

from faa.llm.types import ToolSpec


@dataclass(frozen=True)
class ToolResult:
    name: str
    arguments: dict[str, Any]
    data: dict[str, Any] | None  # {"result": ..., "provenance": ...} on success
    error: str | None = None
    latency_s: float = 0.0
    image_ref: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def event_ids(self) -> list[str]:
        prov = (self.data or {}).get("provenance", {})
        return [str(i) for i in prov.get("event_ids", [])]


class ToolBackend(Protocol):
    def specs(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...


def registry_specs() -> list[ToolSpec]:
    from faa.tools.registry import TOOLS

    return [ToolSpec(t.name, t.description, t.input_schema()) for t in TOOLS.values()]


@dataclass
class InProcessTools:
    """Tests and eval runs: call the registry in this process."""

    ctx: Any  # faa.tools.context.ToolContext
    _specs: list[ToolSpec] = field(default_factory=registry_specs)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def specs(self) -> list[ToolSpec]:
        return self._specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        from faa.tools.context import ToolError
        from faa.tools.registry import call_tool

        started = time.perf_counter()
        try:
            # In a worker thread, so a slow tool (a 64-match ranking) doesn't stall other
            # questions' LLM calls; one tool at a time, since the DuckDB connection is shared.
            async with self._lock:
                out = await asyncio.to_thread(call_tool, self.ctx, name, arguments)
        except ToolError as e:
            return ToolResult(name, arguments, None, str(e), time.perf_counter() - started)
        image = out.data.get("result", {}).get("image_ref")
        return ToolResult(name, arguments, out.data, None, time.perf_counter() - started, image)


class MCPTools:
    """The app: an MCP client. `target` is a `StdioServerParameters` (launch the server
    as a subprocess) or an MCP `Server` object (in-process, for tests).

    Use as an async context manager: the connection stays open across calls."""

    def __init__(self, target: Any | None = None) -> None:
        self._target = target
        self._stack: AsyncExitStack | None = None
        self._client: Any = None
        self._specs: list[ToolSpec] = []

    @staticmethod
    def stdio_target() -> Any:
        """Launch `faa tools serve` with this Python, from the repo root."""
        import os

        from mcp import StdioServerParameters

        from faa.config import REPO_ROOT

        return StdioServerParameters(
            command=sys.executable,
            args=["-m", "faa.cli", "tools", "serve"],
            cwd=str(REPO_ROOT),
            env={**os.environ, "PYTHONUTF8": "1"},
        )

    async def __aenter__(self) -> MCPTools:
        from mcp import Client

        self._stack = AsyncExitStack()
        target = self._target if self._target is not None else self.stdio_target()
        self._client = await self._stack.enter_async_context(
            Client(target, read_timeout_seconds=120)
        )
        tools = (await self._client.list_tools()).tools
        self._specs = [ToolSpec(t.name, t.description or "", dict(t.input_schema)) for t in tools]
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._stack is not None:
            await self._stack.aclose()

    def specs(self) -> list[ToolSpec]:
        return self._specs

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        started = time.perf_counter()
        r = await self._client.call_tool(name, arguments)
        latency = time.perf_counter() - started
        if r.is_error:
            text = " ".join(getattr(c, "text", "") for c in r.content)
            return ToolResult(name, arguments, None, text or "tool error", latency)
        data = r.structured_content
        if data is None:  # fall back to the JSON text block
            data = json.loads(next(c.text for c in r.content if getattr(c, "type", "") == "text"))
        image = data.get("result", {}).get("image_ref") if isinstance(data, dict) else None
        return ToolResult(name, arguments, data, None, latency, image)
