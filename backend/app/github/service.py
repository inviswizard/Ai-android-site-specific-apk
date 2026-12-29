"""GitHub service facade. Thin layer over the connector used by the API; destructive operations
require an explicit `approved=True` passed by the API only after the user has authorised the action.
"""
from __future__ import annotations

from typing import Any

from app.tools.github_tool import GitHubConnector, get_connector


class GitHubService:
    async def connect_pat(self, user_id: str, pat: str) -> dict:
        return await get_connector(user_id).connect_pat(pat)

    async def connect_app(self, user_id: str) -> dict:
        return await get_connector(user_id).connect_app()

    def is_connected(self, user_id: str) -> bool:
        from app.security import get_secret_store

        return get_secret_store().exists(f"github_pat_{user_id}")

    def list_repositories(self, user_id: str, limit: int = 30) -> dict:
        conn = get_connector(user_id)
        repos = conn.client().get_user().get_repos()[:limit]
        return {"repos": [{"full_name": r.full_name, "default_branch": r.default_branch} for r in repos]}

    def read_file(self, user_id: str, repo: str, path: str, ref: str | None = None) -> dict:
        conn = get_connector(user_id)
        r = conn.client().get_repo(repo)
        contents = r.get_contents(path, ref=ref or r.default_branch)
        return {"content": contents.decoded_content.decode("utf-8", "replace")}

    def create_branch(self, user_id: str, repo: str, branch: str, base: str | None, approved: bool) -> dict:
        if not approved:
            return {"ok": False, "error": "not approved"}
        conn = get_connector(user_id)
        r = conn.client().get_repo(repo)
        src = r.get_branch(base or r.default_branch)
        r.create_git_ref(f"refs/heads/{branch}", src.commit.sha)
        return {"ok": True, "branch": branch}

    def commit_file(self, user_id: str, repo: str, path: str, content: str, message: str, branch: str, approved: bool) -> dict:
        if not approved:
            return {"ok": False, "error": "not approved"}
        conn = get_connector(user_id)
        r = conn.client().get_repo(repo)
        try:
            existing = r.get_contents(path, ref=branch)
            r.update_file(path, message, content, existing.sha, branch=branch)
        except Exception:
            r.create_file(path, message, content, branch=branch)
        return {"ok": True, "path": path, "branch": branch}

    def create_pull_request(self, user_id: str, repo: str, title: str, body: str, head: str, base: str | None, approved: bool) -> dict:
        if not approved:
            return {"ok": False, "error": "not approved"}
        conn = get_connector(user_id)
        r = conn.client().get_repo(repo)
        pr = r.create_pull(title=title, body=body, head=head, base=base or r.default_branch)
        return {"ok": True, "pr_number": pr.number, "url": pr.html_url}

    def list_pull_requests(self, user_id: str, repo: str, state: str = "open") -> dict:
        conn = get_connector(user_id)
        r = conn.client().get_repo(repo)
        prs = r.get_pulls(state=state)[:20]
        return {"prs": [{"number": p.number, "title": p.title, "state": p.state, "url": p.html_url} for p in prs]}


def _run(coro):
    import asyncio

    return asyncio.get_event_loop().run_until_complete(coro)


github_service = GitHubService()
