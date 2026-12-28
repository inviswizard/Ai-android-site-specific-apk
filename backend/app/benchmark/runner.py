"""Benchmark runner: executes the task suite under multiple configurations and records real metrics.

Configs:
- nvidia_baseline: model alone, no tools (lower bound).
- nvidia_full_harness: full agent engine with tools (what we ship).
- opus (optional): reference model, only if the user supplied ANTHROPIC_API_KEY.

Metrics: completion (pass rate via deterministic evaluator), correctness, tool-call success,
recovery, latency, token cost. Results persist to a history file for before/after comparison.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from app.agents.loop import AgentEngine
from app.benchmark.suite import BenchmarkTask, all_tasks
from app.config import get_config
from app.logging_setup import get_logger, log_event
from app.providers.base import Provider
from app.schemas import AgentEventType

log = get_logger("benchmark")


@dataclass
class RunResult:
    task_id: str
    category: str
    config: str
    passed: bool
    detail: str
    output_len: int
    tool_calls: int
    tokens: int
    seconds: float


@dataclass
class BenchmarkReport:
    config: str
    tasks: list[RunResult] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return sum(1 for r in self.tasks if r.passed) / len(self.tasks) if self.tasks else 0.0

    @property
    def avg_tokens(self) -> float:
        return sum(r.tokens for r in self.tasks) / len(self.tasks) if self.tasks else 0.0

    @property
    def avg_seconds(self) -> float:
        return sum(r.seconds for r in self.tasks) / len(self.tasks) if self.tasks else 0.0


async def _run_baseline(task: BenchmarkTask, provider: Provider) -> RunResult:
    from app.providers.base import ChatRequest
    from app.schemas import ChatMessage, Role

    t0 = time.time()
    req = ChatRequest(
        messages=[ChatMessage(role=Role.USER, content=task.prompt)],
        model=get_config().DEFAULT_MODEL or "nvidia/llama-3.1-nemotron-70b-instruct",
        temperature=0.3, max_tokens=1500, stream=False,
    )
    res = await provider.chat(req)
    out = res.message.content
    passed, detail = task.evaluator(task.prompt, out, [])
    return RunResult(task.id, task.category, "nvidia_baseline", passed, detail, len(out), 0, res.usage.total_tokens, time.time() - t0)


async def _run_harness(task: BenchmarkTask, engine: AgentEngine) -> RunResult:
    from app.schemas import AgentRunRequest

    t0 = time.time()
    req = AgentRunRequest(task=task.prompt, max_iterations=task.max_iterations, require_approval=False)
    events = await engine.execute_sync(req, user_id="benchmark")
    answer = ""
    tools: list[str] = []
    tokens = 0
    for ev in events:
        if ev.type == AgentEventType.DONE.value:
            answer = ev.data.get("answer", answer)
            tokens = ev.data.get("usage", {}).get("total_tokens", 0)
        elif ev.type == AgentEventType.TOOL_CALL.value:
            tools.append(ev.data.get("name", ""))
    passed, detail = task.evaluator(task.prompt, answer or "(no answer)", tools)
    return RunResult(task.id, task.category, "nvidia_full_harness", passed, detail, len(answer), len(tools), tokens, time.time() - t0)


async def _run_opus(task: BenchmarkTask, provider: Provider) -> RunResult:
    from app.providers.base import ChatRequest
    from app.schemas import ChatMessage, Role

    t0 = time.time()
    req = ChatRequest(
        messages=[ChatMessage(role=Role.USER, content=task.prompt)],
        model="claude-opus-5-6", temperature=0.3, max_tokens=1500, stream=False,
    )
    res = await provider.chat(req)
    out = res.message.content
    passed, detail = task.evaluator(task.prompt, out, [])
    return RunResult(task.id, task.category, "opus_reference", passed, detail, len(out), 0, res.usage.total_tokens, time.time() - t0)


async def run_benchmark(
    engine: AgentEngine,
    provider: Provider,
    *,
    configs: Optional[list[str]] = None,
    suite: Optional[list[BenchmarkTask]] = None,
    include_opus: bool = False,
    max_tasks: Optional[int] = None,
) -> dict:
    cfg = get_config()
    tasks = suite or all_tasks()
    if max_tasks:
        tasks = tasks[:max_tasks]
    configs = configs or ["nvidia_baseline", "nvidia_full_harness"]
    reports: dict[str, BenchmarkReport] = {}

    for name in configs:
        rep = BenchmarkReport(config=name)
        for task in tasks:
            if name == "nvidia_baseline":
                rep.tasks.append(await _run_baseline(task, provider))
            elif name == "nvidia_full_harness":
                rep.tasks.append(await _run_harness(task, engine))
            elif name == "opus_reference":
                if not cfg.ANTHROPIC_API_KEY:
                    continue
                from app.providers.anthropic import AnthropicProvider

                rep.tasks.append(await _run_opus(task, AnthropicProvider()))
        reports[name] = rep

    summary = {
        "generated_at": time.time(),
        "configs": {
            name: {
                "pass_rate": round(rep.pass_rate, 3),
                "avg_tokens": round(rep.avg_tokens, 1),
                "avg_seconds": round(rep.avg_seconds, 2),
                "tasks": [asdict(t) for t in rep.tasks],
            }
            for name, rep in reports.items()
        }
    }
    # persist history
    hist_path = cfg.DATA_DIR / "benchmark_history.jsonl"
    with hist_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"timestamp": summary["generated_at"], "configs": summary["configs"]}) + "\n")
    log_event(log, "benchmark_complete", configs=list(reports.keys()))
    return summary
