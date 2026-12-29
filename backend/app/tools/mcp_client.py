"""MCP client: connect to remote/local Model Context Protocol servers and expose their tools
to the agent as first-class tools.

Transport: stdio (subprocess, newline-delimited JSON-RPC) — the dominant choice for local
servers — plus a minimal Streamable HTTP variant. We perform the `initialize` handshake
defensively (newer spec dropped it, older/real servers still expect it) and tolerate its
absence. All MCP tool calls go through the same approval/permission layer as built-ins.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from app.logging_setup import get_logger
from app.schemas import ToolCategory
from app.tools.base import ApprovalRequest, Tool, ToolContext, ToolResult

log = get_logger("mcp")


class JsonRpcError(Exception):
    pass


class McpConnection:
    def __init__(self, name: str, transport: str, *, command=None, args=None, env=None, url=None, headers=None) -> None:
        self.name = name
        self.transport = transport
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.url = url
        self.headers = headers or {}
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._id = 0
        self._initialized = False
        self.server_info: dict = {}

    async def _next_id(self) -> int:
        self._id += 1
        return self._id

    async def _send(self, method: str, params: Optional[dict] = None) -> dict:
        rid = await self._next_id()
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        if self.transport == "stdio":
            assert self._writer is not None
            self._writer.write((json.dumps(msg) + "\n").encode())
            await self._writer.drain()
            line = await self._reader.readline()
            if not line:
                raise JsonRpcError("MCP server closed connection")
            resp = json.loads(line.decode())
        else:
            import httpx

            async with httpx.AsyncClient(timeout=30, headers=self.headers) as c:
                r = await c.post(self.url, json=msg)
                resp = r.json()
        if "error" in resp and resp["error"]:
            raise JsonRpcError(resp["error"])
        return resp.get("result", {})

    async def connect(self) -> None:
        if self.transport == "stdio":
            self._proc = await asyncio.create_subprocess_exec(
                self.command,
                *self.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**__import__("os").environ, **self.env},
            )
            self._reader = self._proc.stdout
            self._writer = self._proc.stdin
            # Defensive initialize handshake.
            try:
                result = await asyncio.wait_for(
                    self._send(
                        "initialize",
                        {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "BrilliantPalaAgent", "version": "1.0"},
                        },
                    ),
                    timeout=15,
                )
                self.server_info = result.get("serverInfo", {})
                await self._send("notifications/initialized", {})
                self._initialized = True
            except Exception as exc:  # newer servers may not require handshake
                log.warning("mcp_initialize_skipped", server=self.name, error=str(exc))
        else:
            # For HTTP transport we lazily initialize on first request.
            self._initialized = True

    async def list_tools(self) -> list[dict]:
        result = await self._send("tools/list", {})
        return result.get("tools", [])

    async def call_tool(self, name: str, arguments: dict) -> dict:
        result = await self._send("tools/call", {"name": name, "arguments": arguments})
        return result

    async def close(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except Exception:
                self._proc.kill()
            self._proc = None


class McpTool(Tool):
    """Adapter exposing a single MCP server tool as an agent Tool."""

    def __init__(self, conn: McpConnection, spec: dict) -> None:
        self.conn = conn
        self.name = f"mcp.{conn.name}.{spec['name']}"
        self.description = spec.get("description", "")
        self.category = ToolCategory.MCP
        self.input_schema = spec.get("inputSchema", {"type": "object", "properties": {}})
        self._spec = spec
        self.permission_required = True  # external action — always require approval

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.require_approval and ctx.approval_fn is not None:
            approved = await ctx.approval_fn(
                ApprovalRequest(tool_name=self.name, arguments=arguments, reason=f"MCP tool call via {self.conn.name}")
            )
            if not approved:
                return ToolResult(ok=False, output="MCP tool call denied by user.", is_error=True)
        try:
            result = await self.conn.call_tool(self._spec["name"], arguments)
        except JsonRpcError as exc:
            return ToolResult(ok=False, output=f"MCP error: {exc}", is_error=True)
        if result.get("isError"):
            text = _content_to_text(result.get("content", []))
            return ToolResult(ok=False, output=text, is_error=True)
        return ToolResult(ok=True, output=_content_to_text(result.get("content", [])))


def _content_to_text(content: list[dict]) -> str:
    parts = []
    for c in content:
        if c.get("type") == "text":
            parts.append(c.get("text", ""))
        else:
            parts.append(json.dumps(c, default=str))
    return "\n".join(parts)


class McpManager:
    """Tracks live MCP connections for status/inspection."""

    def __init__(self) -> None:
        self.connections: dict[str, McpConnection] = {}

    async def connect(self, req, registry) -> dict:
        conn = McpConnection(
            name=req.name,
            transport=req.transport,
            command=req.command,
            args=req.args,
            env=req.env,
            url=req.url,
            headers=req.headers,
        )
        await conn.connect()
        tools = await conn.list_tools()
        for spec in tools:
            registry.register(McpTool(conn, spec))
        self.connections[req.name] = conn
        return {"name": req.name, "tools": [t["name"] for t in tools], "server_info": conn.server_info}

    async def disconnect(self, name: str) -> None:
        conn = self.connections.pop(name, None)
        if conn:
            await conn.close()

    def status(self) -> list[dict]:
        return [
            {"name": c.name, "transport": c.transport, "server_info": c.server_info}
            for c in self.connections.values()
        ]


mcp_manager = McpManager()
