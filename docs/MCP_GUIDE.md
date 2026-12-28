# MCP plugin guide

The agent consumes third-party tools over the **Model Context Protocol** (MCP, JSON-RPC 2.0):
**stdio** servers launched on the backend host, and **Streamable HTTP** servers. Remote tools are
namespaced `mcp.<server>.<tool>`, registered into the same tool registry as built-ins, and —
like GitHub mutations — **every remote tool call passes the approval gate**.

## Connecting a server

In the app: **Plugins tab** → server name + stdio command/args (or Streamable HTTP URL) → Connect.
Or via API:

```json
POST /plugins/mcp/connect
{ "name": "fs", "transport": "stdio",
  "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/srv/data"], "env": {} }
```
```json
POST /plugins/mcp/connect
{ "name": "remote", "transport": "http", "url": "https://mcp.example.com/mcp", "headers": {} }
```

```bash
curl http://localhost:8000/plugins/mcp          # connection status
curl http://localhost:8000/plugins              # all tools incl. mcp.* namespaced tools
curl -X POST http://localhost:8000/plugins/mcp/fs/disconnect
```

Handshake: `initialize` → `notifications/initialized` → `tools/list`; calls use `tools/call`.
Response `content[]` text is flattened into the tool result; `isError` maps to a failed result.

## Writing an MCP server (minimal, Python)

Any MCP SDK server works — the backend only needs the standard handshake. Sketch with the
official Python SDK semantics:

```python
# server.py  — run via: python server.py   (stdio transport)
# Implements: initialize, notifications/initialized, tools/list, tools/call over JSON-RPC stdio.
# Advertise one tool, e.g. {"name": "echo", "description": "...", "inputSchema": {...}}.
```

Keep servers least-privilege: scope filesystem roots, use read-only tokens where possible, and
remember the user approves each call — design tool descriptions so the approval dialog is meaningful.

## Security notes

- Stdio commands execute **on the backend host** with its environment: only connect servers you trust.
- HTTP endpoints must be `https://` in production (the SSRF guard blocks private egress for tools;
  MCP HTTP targets go through the same safe-URL checks at connect time — verify your URL is public).
- Approval: MCP tools are registered with `permission_required=True`, so the agent pauses before
  every remote call unless the task explicitly disables approvals (not recommended).
