"""Skills: reusable instruction bundles (Kelivo-style SKILL.md) that steer a task.

A skill is a system-prompt addition plus an optional specialist override and tool allow-list.
Built-in skills are free and always available; users can import their own from pasted Markdown
or a public GitHub SKILL.md URL. Imported skills persist in DATA_DIR/skills.json.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.config import get_config
from app.logging_setup import get_logger, log_event

log = get_logger("skills")


@dataclass
class Skill:
    id: str
    name: str
    description: str = ""
    specialist: Optional[str] = None
    system_prompt: str = ""
    allow_tools: Optional[list[str]] = None
    builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_FS_TOOLS = ["list_files", "read_file", "glob_files", "search_files"]
_CODE_TOOLS = _FS_TOOLS + ["write_file", "edit_file", "python_exec", "run_tests"]
_MEM_TOOLS = ["search_memory", "store_memory"]

BUILTIN_SKILLS: list[Skill] = [
    Skill(
        id="coding-pro",
        name="Coding Pro",
        description="Explore → plan → edit → run real tests → fix from output → summarise diff.",
        specialist="coder",
        system_prompt=(
            "Coding workflow (mandatory): 1) explore with list_files/glob_files/search_files and read the "
            "relevant files before editing; 2) state a short plan; 3) make the smallest correct edit with "
            "edit_file/write_file; 4) run the project's tests with run_tests (or python_exec) and read the "
            "real output; 5) if tests fail, fix the root cause and re-run until green; 6) re-read your diff "
            "and check edge cases. Never claim success without a passing test run in this task."
        ),
        allow_tools=_CODE_TOOLS + _MEM_TOOLS,
        builtin=True,
    ),
    Skill(
        id="deep-research",
        name="Deep Research",
        description="Search, fetch primary sources, compare, and answer with verifiable citations.",
        specialist="researcher",
        system_prompt=(
            "Research workflow: issue several distinct web_search queries, web_fetch the most authoritative "
            "sources (docs, primary publications), cross-check conflicts, and cite every factual claim with "
            "its source URL. Prefer storing durable findings with store_memory (type=knowledge)."
        ),
        allow_tools=["web_search", "web_fetch"] + _MEM_TOOLS,
        builtin=True,
    ),
    Skill(
        id="repo-review",
        name="Repo Review",
        description="Read-only codebase audit: structure, risks, bugs, and improvement plan.",
        specialist="repo_analyst",
        system_prompt=(
            "Review workflow: map structure with list_files/glob_files, search for risky patterns with "
            "search_files (TODOs, error handling, secrets, unsafe APIs), read key files, then report "
            "findings by severity with file references. Do not modify files."
        ),
        allow_tools=_FS_TOOLS + ["search_memory"],
        builtin=True,
    ),
    Skill(
        id="github-flow",
        name="GitHub Flow",
        description="Work on a branch, commit reviewed changes, and open a PR (approval-gated).",
        specialist="general",
        system_prompt=(
            "GitHub workflow: list/read the repo first, create a descriptive branch, commit small reviewed "
            "changes with clear messages, then open a pull request summarising what changed and how it was "
            "tested. Branch/commit/PR actions require user approval — proceed only after it is granted."
        ),
        allow_tools=[
            "github_list_repositories", "github_read_file", "github_create_branch",
            "github_commit_file", "github_create_pull_request", "github_list_pull_requests",
            "list_files", "read_file",
        ],
        builtin=True,
    ),
    Skill(
        id="data-lab",
        name="Data Lab",
        description="Analyse data with Python in the sandbox; show numbers, not guesses.",
        specialist="coder",
        system_prompt=(
            "Data workflow: inspect the data first (read_file/python_exec), compute with Python code you "
            "execute in the sandbox, sanity-check magnitudes and missing values, and report concrete "
            "numbers with the method used. Save reusable scripts with write_file."
        ),
        allow_tools=["list_files", "read_file", "write_file", "python_exec"] + _MEM_TOOLS,
        builtin=True,
    ),
    Skill(
        id="skill-creator",
        name="Skill Creator",
        description="Write a new SKILL.md skill (frontmatter + instructions) in the workspace.",
        specialist="general",
        system_prompt=(
            "You are creating a reusable skill. Write a SKILL.md file with YAML frontmatter "
            "(---\\nname: <slug>\\ndescription: <when to use>\\n---) followed by clear instructions: goal, "
            "workflow steps, tools to prefer, constraints, and a verification step. Keep it concise and "
            "actionable. Save it with write_file, then present the full SKILL.md in your final answer so "
            "the user can import it via Plugins → Skills import."
        ),
        allow_tools=["list_files", "read_file", "write_file", "edit_file"],
        builtin=True,
    ),
]


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text or "").strip("-").lower()
    return slug[:60] or "skill"


def parse_skill_markdown(content: str, *, fallback_name: Optional[str] = None) -> Skill:
    """Parse SKILL.md-style markdown: optional --- frontmatter --- then body instructions."""
    meta: dict[str, str] = {}
    body = (content or "").strip()
    if body.startswith("---"):
        end = body.find("\n---", 3)
        if end != -1:
            fm = body[3:end]
            body = body[end + 4:].strip()
            for line in fm.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip()
    heading = ""
    for line in body.splitlines():
        if line.strip().startswith("# "):
            heading = line.strip()[2:].strip()
            break
    name = meta.get("name") or heading or fallback_name or "Imported skill"
    description = meta.get("description", "")
    specialist = meta.get("specialist") or None
    tools_raw = meta.get("tools") or meta.get("allow_tools") or ""
    allow_tools = [t.strip() for t in tools_raw.split(",") if t.strip()] or None
    return Skill(
        id=_slugify(name),
        name=name,
        description=description,
        specialist=specialist,
        system_prompt=body,
        allow_tools=allow_tools,
        builtin=False,
    )


def _store_path() -> Path:
    return get_config().DATA_DIR / "skills.json"


def _load_imported() -> list[Skill]:
    path = _store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Skill(**d) for d in data if isinstance(d, dict)]
    except Exception as exc:  # pragma: no cover
        log.warning("skills_load_failed", error=str(exc))
        return []


def _save_imported(skills: list[Skill]) -> None:
    _store_path().write_text(json.dumps([s.to_dict() for s in skills], indent=2), encoding="utf-8")


def list_skills() -> list[Skill]:
    imported = _load_imported()
    by_id = {s.id: s for s in imported}
    merged = list(BUILTIN_SKILLS)
    for s in imported:
        if s.id not in {b.id for b in BUILTIN_SKILLS}:
            merged.append(s)
    return merged


def get_skill(skill_id: Optional[str]) -> Optional[Skill]:
    if not skill_id:
        return None
    for s in list_skills():
        if s.id == skill_id:
            return s
    return None


def import_skill_markdown(content: str, *, fallback_name: Optional[str] = None) -> Skill:
    skill = parse_skill_markdown(content, fallback_name=fallback_name)
    imported = [s for s in _load_imported() if s.id != skill.id]
    # avoid shadowing a built-in id
    if skill.id in {b.id for b in BUILTIN_SKILLS}:
        skill.id = f"{skill.id}-custom"
    imported.append(skill)
    _save_imported(imported)
    log_event(log, "skill_imported", skill=skill.id)
    return skill


def delete_imported_skill(skill_id: str) -> bool:
    if skill_id in {b.id for b in BUILTIN_SKILLS}:
        return False
    imported = _load_imported()
    kept = [s for s in imported if s.id != skill_id]
    if len(kept) == len(imported):
        return False
    _save_imported(kept)
    return True


def _github_raw_candidates(url: str) -> list[str]:
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if parsed.netloc == "raw.githubusercontent.com" and len(parts) >= 4:
        return [url]
    if parsed.netloc != "github.com" or len(parts) < 2:
        return []
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if len(parts) >= 5 and parts[2] == "blob":
        branch = parts[3]
        rest = "/".join(parts[4:])
        return [f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{rest}"]
    return [
        f"https://raw.githubusercontent.com/{owner}/{repo}/main/SKILL.md",
        f"https://raw.githubusercontent.com/{owner}/{repo}/master/SKILL.md",
    ]


async def fetch_skill_from_github(url: str) -> str:
    """Fetch a SKILL.md from a public GitHub URL (blob page, repo root, or raw URL)."""
    candidates = _github_raw_candidates(url)
    if not candidates:
        raise ValueError("URL must be a github.com repo/blob URL or a raw.githubusercontent.com URL")
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        last_exc: Optional[Exception] = None
        for cand in candidates:
            try:
                resp = await client.get(cand, headers={"User-Agent": "BrilliantPalaAgent/1.0"})
                if resp.status_code == 200 and resp.text.strip():
                    return resp.text
            except Exception as exc:  # pragma: no cover - network dependent
                last_exc = exc
    raise ValueError(f"Could not fetch SKILL.md from GitHub URL (tried {len(candidates)} locations)") from last_exc
