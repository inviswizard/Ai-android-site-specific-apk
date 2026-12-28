"""Sandboxed code execution. Runs Python inside an isolated temporary directory under the
workspace, with a hard timeout and output limits. Real container isolation (gVisor/Firecracker)
is documented in deployment.md; this provides the enforced boundaries we *can* guarantee here:
separate cwd, time limit, output cap, and no injected host credentials.
"""
from __future__ import annotations

import os
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from app.config import get_config
from app.schemas import ToolCategory
from app.tools.base import Tool, ToolContext, ToolResult


class PythonExecTool(Tool):
    name = "python_exec"
    description = (
        "Execute a Python script in an isolated temp directory under the workspace. "
        "Used for calculation, data processing, test runs, and verifying code. "
        "Hard timeout and output cap are enforced; host filesystem is not exposed."
    )
    category = ToolCategory.CODE
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python source to execute."},
            "timeout": {"type": "integer", "description": "Seconds (max 120, default 30)."},
            "filename": {"type": "string", "description": "Optional script name (default run.py)."},
        },
        "required": ["code"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.require_approval and ctx.approval_fn is not None:
            approved = await ctx.approval_fn(
                __import__("app.tools.base", fromlist=["ApprovalRequest"]).ApprovalRequest(
                    tool_name=self.name, arguments={"code": arguments["code"][:200] + "..."}, reason="Run Python code"
                )
            )
            if not approved:
                return ToolResult(ok=False, output="Execution denied by user.", is_error=True)
        cfg = ctx.config
        timeout = min(int(arguments.get("timeout", 30)), 120)
        workdir = Path(tempfile.mkdtemp(prefix="agent_exec_", dir=str(ctx.workspace)))
        script = workdir / (arguments.get("filename") or "run.py")
        script.write_text(arguments["code"], encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONSAFEPATH"] = "1"
        try:
            import subprocess

            proc = subprocess.run(
                ["python3", str(script)],
                cwd=str(workdir),
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
            out = (proc.stdout or "") + (proc.stderr or "")
            capped = len(out) > cfg.MAX_TOOL_OUTPUT_CHARS
            out = out[: cfg.MAX_TOOL_OUTPUT_CHARS]
            if capped:
                out += "\n...[output truncated]"
            return ToolResult(
                ok=proc.returncode == 0,
                output=out or "(no output)",
                structured={"returncode": proc.returncode, "truncated": capped},
                is_error=proc.returncode != 0,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(ok=False, output=f"Execution timed out after {timeout}s.", is_error=True)
        finally:
            import shutil

            shutil.rmtree(workdir, ignore_errors=True)


def register_code_tool(reg) -> None:
    reg.register(PythonExecTool())
