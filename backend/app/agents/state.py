"""Task state, persistence, and the per-task control object used for pause/resume/cancel/approve.

State is persisted to disk after every step so a task survives a backend restart or an Android
app close and can be resumed. Long-running tasks therefore continue on the backend even when the
UI is gone.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from app.config import get_config
from app.schemas import AgentEvent, ChatMessage, Role


class TaskStatus(str, Enum):
    PLANNED = "planned"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELLED = "cancelled"
    DONE = "done"
    ERROR = "error"


@dataclass
class TaskState:
    task_id: str
    task: str
    status: str = TaskStatus.PLANNED.value
    model: str = ""
    specialist: Optional[str] = None
    plan: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)  # serialised ChatMessage
    iteration: int = 0
    max_iterations: int = 25
    final_answer: Optional[str] = None
    error: Optional[str] = None
    usage: dict[str, int] = field(default_factory=dict)
    allow_tools: Optional[list[str]] = None  # persisted so resume keeps the same tool surface
    require_approval: bool = True  # persisted approval-gate setting
    budget_tokens: Optional[int] = None
    skill_id: Optional[str] = None  # active skill for this task (persisted for resume)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    event_log: list[dict] = field(default_factory=list)  # recent events for replay on reconnect

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "TaskState":
        return TaskState(**{k: v for k, v in d.items() if k in TaskState.__dataclass_fields__})


def _state_dir() -> Path:
    d = get_config().DATA_DIR / "tasks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_state(state: TaskState) -> None:
    state.updated_at = time.time()
    path = _state_dir() / f"{state.task_id}.json"
    path.write_text(json.dumps(state.to_dict(), default=str), encoding="utf-8")


def load_state(task_id: str) -> Optional[TaskState]:
    path = _state_dir() / f"{task_id}.json"
    if not path.exists():
        return None
    try:
        return TaskState.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None


def list_tasks() -> list[TaskState]:
    out = []
    for p in _state_dir().glob("*.json"):
        st = load_state(p.stem)
        if st:
            out.append(st)
    out.sort(key=lambda s: s.updated_at, reverse=True)
    return out


class TaskController:
    """Runtime control surface for one task: cancellation, pause, and approval handshake."""

    def __init__(self) -> None:
        self.cancel_requested = False
        self.pause_requested = False
        self._approvals: dict[str, asyncio.Future[bool]] = {}

    def request_cancel(self) -> None:
        self.cancel_requested = True
        # unblock any pending approval
        for fut in self._approvals.values():
            if not fut.done():
                fut.set_result(False)
        self._approvals.clear()

    def request_pause(self) -> None:
        self.pause_requested = True

    async def wait_approval(self, approval_id: str) -> bool:
        fut: asyncio.Future[bool] = asyncio.get_event_loop().create_future()
        self._approvals[approval_id] = fut
        return await fut

    def resolve_approval(self, approval_id: str, approve: bool) -> bool:
        fut = self._approvals.pop(approval_id, None)
        if fut is None:
            return False
        if not fut.done():
            fut.set_result(approve)
        return True

    @property
    def cancelled(self) -> bool:
        return self.cancel_requested

    @property
    def paused(self) -> bool:
        return self.pause_requested
