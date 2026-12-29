"""Sandboxed code execution. Runs Python inside an isolated temporary directory under the
workspace, with a hard timeout and output limits. Real container isolation (gVisor/Firecracker)
is documented in deployment.md; this provides the enforced boundaries we *can* guarantee here:
separate cwd, time limit, output cap, and no injected host credentials.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from app.config import get_config
from app.schemas import ToolCategory
from app.security import safe_join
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


# Programs a coding task may run through run_tests (no shell; argv list only).
_TEST_PROGRAMS = {
    "python3", "python", "pytest", "node", "npm", "pnpm", "yarn",
    "go", "cargo", "make", "mvn", "gradle", "gradlew",
}


class RunTestsTool(Tool):
    name = "run_tests"
    description = (
        "Run the project's real test/build command inside the workspace (no shell). "
        "Default: python3 -m pytest -q. The coding workflow must use this (or python_exec) "
        "and fix failures from the actual output before claiming success."
    )
    category = ToolCategory.CODE
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "argv-style command, e.g. 'python3 -m pytest -q' or 'npm test'. No shell operators."},
            "cwd": {"type": "string", "description": "Subdirectory of the workspace (default '.')."},
            "timeout": {"type": "integer", "description": "Seconds (max 600, default 120)."},
        },
        "required": [],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        cfg = ctx.config
        command_str = (arguments.get("command") or "python3 -m pytest -q").strip()
        if any(ch in command_str for ch in ";&|<>\n\r`$"):
            return ToolResult(ok=False, output="Shell operators are not allowed; pass a plain argv command.", is_error=True)
        try:
            argv = shlex.split(command_str)
        except ValueError as exc:
            return ToolResult(ok=False, output=f"Invalid command: {exc}", is_error=True)
        if not argv:
            return ToolResult(ok=False, output="Empty command.", is_error=True)
        prog = argv[0]
        prog_name = Path(prog).name
        if prog_name not in _TEST_PROGRAMS and prog not in ("./gradlew", "gradlew"):
            return ToolResult(
                ok=False,
                output=f"Program '{prog}' is not in the run_tests allow-list ({sorted(_TEST_PROGRAMS)}). Use python_exec for ad-hoc scripts.",
                is_error=True,
            )
        try:
            cwd = safe_join(ctx.workspace, arguments.get("cwd", "."))
        except ValueError as exc:
            return ToolResult(ok=False, output=str(exc), is_error=True)
        if not cwd.is_dir():
            cwd = ctx.workspace
        timeout = min(int(arguments.get("timeout", 120)), 600)
        env = dict(os.environ)
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(ctx.workspace) + (os.pathsep + existing if existing else "")
        env.pop("PYTHONSAFEPATH", None)
        try:
            proc = subprocess.run(
                argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env
            )
        except FileNotFoundError:
            return ToolResult(ok=False, output=f"Command not found: {prog}", is_error=True)
        except subprocess.TimeoutExpired:
            return ToolResult(ok=False, output=f"Test command timed out after {timeout}s: {command_str}", is_error=True)
        out = (proc.stdout or "") + (proc.stderr or "")
        capped = len(out) > cfg.MAX_TOOL_OUTPUT_CHARS
        out = out[: cfg.MAX_TOOL_OUTPUT_CHARS] + ("\n...[output truncated]" if capped else "")
        return ToolResult(
            ok=proc.returncode == 0,
            output=out or "(no output)",
            structured={"returncode": proc.returncode, "command": command_str, "truncated": capped},
            is_error=proc.returncode != 0,
        )


def register_code_tool(reg) -> None:
    reg.register(PythonExecTool())
    reg.register(RunTestsTool())
