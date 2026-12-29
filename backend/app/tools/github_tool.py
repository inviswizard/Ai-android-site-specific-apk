"""GitHub tools. Connect with a GitHub App (preferred, least-privilege) or a PAT (stored
encrypted in the backend secret store — never returned to the client). Destructive / externally
visible operations (push, PR creation, delete) require explicit approval.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from app.config import get_config
from app.logging_setup import get_logger
from app.schemas import ToolCategory
from app.security import get_secret_store
from app.tools.base import ApprovalRequest, Tool, ToolContext, ToolResult

log = get_logger("github")


class GitHubConnector:
    """Per-user GitHub connection. Holds a PyGithub client; tokens live in the secret store."""

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        self._client = None

    async def connect_pat(self, pat: str) -> dict:
        from github import Github  # PyGithub

        self._client = Github(pat)
        user = self._client.get_user().login
        get_secret_store().put(f"github_pat_{self.user_id}", pat)
        return {"user": user}

    def client(self):
        if self._client is None:
            from github import Github

            pat = get_secret_store().get(f"github_pat_{self.user_id}")
            if not pat:
                raise RuntimeError("GitHub not connected for this user")
            self._client = Github(pat)
        return self._client

    async def connect_app(self) -> dict:
        cfg = get_config()
        # GitHub App auth: mint an installation token via JWT + app private key.
        import time
        import jwt
        from github import Github
        from github.Auth import AppAuth

        if not (cfg.GITHUB_APP_ID and cfg.GITHUB_APP_PRIVATE_KEY):
            raise RuntimeError("GitHub App credentials not configured on backend")
        auth = AppAuth(cfg.GITHUB_APP_ID, cfg.GITHUB_APP_PRIVATE_KEY)
        gh = Github(auth=auth)
        # Use the first installation we can see.
        installations = list(gh.get_app().get_installations())
        if not installations:
            raise RuntimeError("No GitHub App installations found")
        inst = installations[0]
        # Exchange the app JWT for a short-lived installation token:
        auth = auth.get_installation_auth(inst.id)
        self._client = Github(auth=auth)
        return {"installation": inst.account.login}


_connections: dict[str, GitHubConnector] = {}


def get_connector(user_id: str) -> GitHubConnector:
    return _connections.setdefault(user_id, GitHubConnector(user_id))


class GitHubListReposTool(Tool):
    name = "github_list_repositories"
    description = "List repositories the connected GitHub account can access."
    category = ToolCategory.GITHUB
    input_schema = {"type": "object", "properties": {"limit": {"type": "integer"}}, "required": []}

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        conn = get_connector(ctx.user_id)
        try:
            repos = conn.client().get_user().get_repos()[: int(arguments.get("limit", 30))]
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        lines = [f"{r.full_name} (default branch: {r.default_branch})" for r in repos]
        return ToolResult(ok=True, output="\n".join(lines) or "(none)", structured={"repos": [r.full_name for r in repos]})


class GitHubReadFileTool(Tool):
    name = "github_read_file"
    description = "Read a file from a repository at a given ref (branch/tag/sha)."
    category = ToolCategory.GITHUB
    input_schema = {
        "type": "object",
        "properties": {
            "repo": {"type": "string", "description": "owner/name"},
            "path": {"type": "string"},
            "ref": {"type": "string", "description": "branch/ref (default default branch)"},
        },
        "required": ["repo", "path"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        conn = get_connector(ctx.user_id)
        try:
            repo = conn.client().get_repo(arguments["repo"])
            ref = arguments.get("ref") or repo.default_branch
            contents = repo.get_contents(arguments["path"], ref=ref)
            text = contents.decoded_content.decode("utf-8", "replace")
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        return ToolResult(ok=True, output=text[: ctx.config.MAX_TOOL_OUTPUT_CHARS])


class GitHubCreateBranchTool(Tool):
    name = "github_create_branch"
    description = "Create a new branch from a base branch in a repository."
    category = ToolCategory.GITHUB
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "repo": {"type": "string"},
            "branch": {"type": "string"},
            "base": {"type": "string", "description": "Source branch (default default branch)."},
        },
        "required": ["repo", "branch"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.require_approval and ctx.approval_fn is not None:
            if not await ctx.approval_fn(ApprovalRequest(tool_name=self.name, arguments=arguments, reason="Create branch")):
                return ToolResult(ok=False, output="Denied", is_error=True)
        conn = get_connector(ctx.user_id)
        try:
            repo = conn.client().get_repo(arguments["repo"])
            base = arguments.get("base") or repo.default_branch
            src = repo.get_branch(base)
            repo.create_git_ref(f"refs/heads/{arguments['branch']}", src.commit.sha)
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        return ToolResult(ok=True, output=f"Branch {arguments['branch']} created from {base}")


class GitHubCommitTool(Tool):
    name = "github_commit_file"
    description = "Create or update a file on a branch and commit it (optionally in a new branch)."
    category = ToolCategory.GITHUB
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "repo": {"type": "string"},
            "path": {"type": "string"},
            "content": {"type": "string"},
            "message": {"type": "string"},
            "branch": {"type": "string"},
        },
        "required": ["repo", "path", "content", "message", "branch"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.require_approval and ctx.approval_fn is not None:
            if not await ctx.approval_fn(ApprovalRequest(tool_name=self.name, arguments=arguments, reason="Commit file to GitHub")):
                return ToolResult(ok=False, output="Denied", is_error=True)
        conn = get_connector(ctx.user_id)
        try:
            repo = conn.client().get_repo(arguments["repo"])
            try:
                existing = repo.get_contents(arguments["path"], ref=arguments["branch"])
                repo.update_file(
                    arguments["path"], arguments["message"], arguments["content"],
                    existing.sha, branch=arguments["branch"],
                )
            except Exception:
                repo.create_file(
                    arguments["path"], arguments["message"], arguments["content"], branch=arguments["branch"]
                )
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        return ToolResult(ok=True, output=f"Committed {arguments['path']} to {arguments['branch']}")


class GitHubCreatePRTool(Tool):
    name = "github_create_pull_request"
    description = "Open a pull request from a head branch into the base branch."
    category = ToolCategory.GITHUB
    permission_required = True
    input_schema = {
        "type": "object",
        "properties": {
            "repo": {"type": "string"},
            "title": {"type": "string"},
            "body": {"type": "string"},
            "head": {"type": "string"},
            "base": {"type": "string", "description": "Target branch (default default branch)."},
        },
        "required": ["repo", "title", "head"],
    }

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.require_approval and ctx.approval_fn is not None:
            if not await ctx.approval_fn(ApprovalRequest(tool_name=self.name, arguments=arguments, reason="Open GitHub PR")):
                return ToolResult(ok=False, output="Denied", is_error=True)
        conn = get_connector(ctx.user_id)
        try:
            repo = conn.client().get_repo(arguments["repo"])
            base = arguments.get("base") or repo.default_branch
            pr = repo.create_pull(title=arguments["title"], body=arguments.get("body", ""), head=arguments["head"], base=base)
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        return ToolResult(ok=True, output=f"PR #{pr.number} created: {pr.html_url}", structured={"pr_number": pr.number, "url": pr.html_url})


class GitHubListPRsTool(Tool):
    name = "github_list_pull_requests"
    description = "List open pull requests for a repository."
    category = ToolCategory.GITHUB
    input_schema = {"type": "object", "properties": {"repo": {"type": "string"}, "state": {"type": "string"}}, "required": ["repo"]}

    async def run(self, arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
        conn = get_connector(ctx.user_id)
        try:
            repo = conn.client().get_repo(arguments["repo"])
            prs = repo.get_pulls(state=arguments.get("state", "open"))[:20]
        except Exception as exc:
            return ToolResult(ok=False, output=f"GitHub error: {exc}", is_error=True)
        lines = [f"#{p.number} {p.title} ({p.state}) -> {p.html_url}" for p in prs]
        return ToolResult(ok=True, output="\n".join(lines) or "(none)")


def register_github_tools(reg) -> None:
    for t in (
        GitHubListReposTool(),
        GitHubReadFileTool(),
        GitHubCreateBranchTool(),
        GitHubCommitTool(),
        GitHubCreatePRTool(),
        GitHubListPRsTool(),
    ):
        reg.register(t)
