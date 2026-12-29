"""Filesystem tool: read/write/list/edit files inside an isolated workspace.

Path traversal is blocked by `safe_join`. Edits use Aider-style SEARCH/REPLACE so the model
cannot silently overwrite files; deletes require approval.
"""
from __future__ import annotations

import difflib
import fnmatch
import json
import os
import re
from pathlib import Path
from typing import Any

from app.schemas import ToolCategory
from app.security import safe_join
from app.tools.base import Tool, ToolContext, ToolResult


class ReadFileTool(Tool):
    name = "read_file"
    description = "Read a UTF-8 text file from the workspace. Returns the file contents."
    category = ToolCategory.FILESYSTEM
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative path inside the workspace."},
            "limit": {"type": "integer", "description": "Max lines to return (default 2000)."},
        },
        "required": ["path"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            target = safe_join(ctx.workspace, arguments["path"])
        except ValueError as exc:
            return ToolResult(ok=False, output=str(exc), is_error=True)
        if not target.exists():
            return ToolResult(ok=False, output=f"File not found: {arguments['path']}", is_error=True)
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ToolResult(ok=False, output=f"Cannot read: {exc}", is_error=True)
        limit = int(arguments.get("limit", 2000))
        lines = text.splitlines()
        if len(lines) > limit:
            text = "\n".join(lines[:limit]) + f"\n... ({len(lines) - limit} more lines truncated)"
        return ToolResult(ok=True, output=text, structured={"path": str(target), "bytes": target.stat().st_size})


class ListFilesTool(Tool):
    name = "list_files"
    description = "List files and directories under a workspace path (recursive, depth-limited)."
    category = ToolCategory.FILESYSTEM
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative directory (default '.')."},
            "depth": {"type": "integer", "description": "Max recursion depth (default 3)."},
        },
        "required": [],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        base = safe_join(ctx.workspace, arguments.get("path", "."))
        depth = int(arguments.get("depth", 3))
        entries = []
        try:
            for root, dirs, files in os.walk(base):
                level = Path(root).relative_to(base).parts.__len__()
                if level >= depth:
                    dirs[:] = []
                for f in files:
                    entries.append(os.path.join(Path(root).relative_to(base).as_posix(), f))
        except Exception as exc:
            return ToolResult(ok=False, output=str(exc), is_error=True)
        return ToolResult(ok=True, output="\n".join(entries) or "(empty)", structured={"count": len(entries)})


class WriteFileTool(Tool):
    name = "write_file"
    description = "Create or overwrite a file in the workspace with the given text content."
    category = ToolCategory.FILESYSTEM
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        target = safe_join(ctx.workspace, arguments["path"])
        if ctx.require_approval and ctx.approval_fn is not None:
            approved = await ctx.approval_fn(
                __import__("app.tools.base", fromlist=["ApprovalRequest"]).ApprovalRequest(
                    tool_name=self.name,
                    arguments=arguments,
                    reason=f"Write file {arguments['path']}",
                )
            )
            if not approved:
                return ToolResult(ok=False, output="Write denied by user.", is_error=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(arguments["content"], encoding="utf-8")
        return ToolResult(ok=True, output=f"Wrote {len(arguments['content'])} chars to {arguments['path']}")


class EditFileTool(Tool):
    name = "edit_file"
    description = (
        "Apply a SEARCH/REPLACE edit to a file. `old_text` must match exactly one location; "
        "`new_text` replaces it. Safe, reviewable file modification."
    )
    category = ToolCategory.FILESYSTEM
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_text": {"type": "string", "description": "Exact text to replace."},
            "new_text": {"type": "string", "description": "Replacement text."},
        },
        "required": ["path", "old_text", "new_text"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        target = safe_join(ctx.workspace, arguments["path"])
        if not target.exists():
            return ToolResult(ok=False, output=f"File not found: {arguments['path']}", is_error=True)
        text = target.read_text(encoding="utf-8")
        old = arguments["old_text"]
        new = arguments["new_text"]
        count = text.count(old)
        if count == 0:
            return ToolResult(ok=False, output="old_text not found in file.", is_error=True)
        if count > 1:
            return ToolResult(ok=False, output=f"old_text matches {count} locations; make it unique.", is_error=True)
        if ctx.require_approval and ctx.approval_fn is not None:
            approved = await ctx.approval_fn(
                __import__("app.tools.base", fromlist=["ApprovalRequest"]).ApprovalRequest(
                    tool_name=self.name, arguments=arguments, reason=f"Edit file {arguments['path']}"
                )
            )
            if not approved:
                return ToolResult(ok=False, output="Edit denied by user.", is_error=True)
        text = text.replace(old, new, 1)
        target.write_text(text, encoding="utf-8")
        return ToolResult(ok=True, output=f"Applied edit to {arguments['path']}")


class DeleteFileTool(Tool):
    name = "delete_file"
    description = "Delete a file from the workspace. Destructive — requires approval."
    category = ToolCategory.FILESYSTEM
    permission_required = True
    input_schema = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        target = safe_join(ctx.workspace, arguments["path"])
        if ctx.require_approval and ctx.approval_fn is not None:
            approved = await ctx.approval_fn(
                __import__("app.tools.base", fromlist=["ApprovalRequest"]).ApprovalRequest(
                    tool_name=self.name, arguments=arguments, reason=f"Delete file {arguments['path']}"
                )
            )
            if not approved:
                return ToolResult(ok=False, output="Delete denied by user.", is_error=True)
        target.unlink(missing_ok=True)
        return ToolResult(ok=True, output=f"Deleted {arguments['path']}")


class GlobFilesTool(Tool):
    name = "glob_files"
    description = "Find workspace files matching a glob pattern (e.g. 'src/**/*.py' or '*.md')."
    category = ToolCategory.FILESYSTEM
    input_schema = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob pattern (fnmatch syntax)."},
            "path": {"type": "string", "description": "Directory to search from (default '.')."},
        },
        "required": ["pattern"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            base = safe_join(ctx.workspace, arguments.get("path", "."))
        except ValueError as exc:
            return ToolResult(ok=False, output=str(exc), is_error=True)
        pattern = arguments["pattern"]
        matches: list[str] = []
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
            rel_root = Path(root).relative_to(base).as_posix()
            for f in files:
                rel = f if rel_root == "." else f"{rel_root}/{f}"
                if fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(f, pattern):
                    matches.append(rel)
                if len(matches) >= 500:
                    break
            if len(matches) >= 500:
                break
        matches.sort()
        return ToolResult(
            ok=True,
            output="\n".join(matches) or "(no matches)",
            structured={"count": len(matches), "truncated": len(matches) >= 500},
        )


_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".zip", ".gz", ".tar", ".xz",
    ".mp3", ".mp4", ".mov", ".woff", ".woff2", ".ttf", ".otf", ".exe", ".so", ".dll",
    ".pyc", ".class", ".jar", ".whl", ".db", ".sqlite",
}


class SearchFilesTool(Tool):
    name = "search_files"
    description = (
        "Search workspace text files for a string (or regex with regex=true) and return matching "
        "lines as path:line:text. Use to locate definitions, TODOs, and usages before editing."
    )
    category = ToolCategory.FILESYSTEM
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "path": {"type": "string", "description": "File or directory to search (default '.')."},
            "regex": {"type": "boolean", "description": "Treat query as a regular expression (default false)."},
            "max_results": {"type": "integer", "description": "Max matching lines (default 50, cap 200)."},
        },
        "required": ["query"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            base = safe_join(ctx.workspace, arguments.get("path", "."))
        except ValueError as exc:
            return ToolResult(ok=False, output=str(exc), is_error=True)
        query = arguments["query"]
        limit = max(1, min(int(arguments.get("max_results", 50)), 200))
        use_regex = bool(arguments.get("regex", False))
        pattern = None
        needle = query.lower()
        if use_regex:
            try:
                pattern = re.compile(query, re.IGNORECASE)
            except re.error as exc:
                return ToolResult(ok=False, output=f"Invalid regex: {exc}", is_error=True)
        files: list[Path] = []
        if base.is_file():
            files = [base]
        elif base.is_dir():
            for root, dirs, fs in os.walk(base):
                dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
                for f in fs:
                    if Path(f).suffix.lower() in _BINARY_EXTS:
                        continue
                    files.append(Path(root) / f)
        hits: list[str] = []
        for path in files:
            if len(hits) >= limit:
                break
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            rel = path.relative_to(ctx.workspace).as_posix() if path.is_relative_to(ctx.workspace) else path.name
            for i, line in enumerate(text.splitlines(), start=1):
                matched = bool(pattern.search(line)) if pattern else needle in line.lower()
                if matched:
                    hits.append(f"{rel}:{i}: {line.strip()[:200]}")
                    if len(hits) >= limit:
                        break
        return ToolResult(
            ok=True,
            output="\n".join(hits) or "(no matches)",
            structured={"count": len(hits), "truncated": len(hits) >= limit},
        )


def register_filesystem_tools(reg) -> None:
    for t in (ReadFileTool(), ListFilesTool(), WriteFileTool(), EditFileTool(), DeleteFileTool(), GlobFilesTool(), SearchFilesTool()):
        reg.register(t)
