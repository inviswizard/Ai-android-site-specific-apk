"""Benchmark task suite. Each task has a category, a prompt, and a *deterministic* evaluator.
We deliberately avoid LLM self-evaluation as the primary metric: evaluations check real artifacts
(code that runs, citations that exist, fields that were extracted). An optional LLM judge is only a
secondary signal recorded alongside.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class BenchmarkTask:
    id: str
    category: str
    prompt: str
    # evaluator: given (prompt, agent_output:str, tool_outputs:list[str]) -> (passed:bool, detail:str)
    evaluator: Callable[[str, str, list[str]], tuple[bool, str]]
    reference_answer: Optional[str] = None
    max_iterations: int = 10


def _has_code_block(text: str) -> bool:
    return "```" in text or re.search(r"\bdef \w+\(", text) is not None


def _extract_code(text: str) -> str:
    m = re.search(r"```(?:python)?\n(.*?)```", text, re.DOTALL)
    if m:
        return m.group(1)
    # fallback: first def
    m = re.search(r"(def \w+\(.*?\n.*)", text, re.DOTALL)
    return m.group(1) if m else text


def _python_runs(code: str) -> tuple[bool, str]:
    import subprocess, tempfile, os

    d = tempfile.mkdtemp()
    f = os.path.join(d, "sol.py")
    open(f, "w").write(code)
    try:
        p = subprocess.run(["python3", f], capture_output=True, text=True, timeout=30)
        return (p.returncode == 0, (p.stdout + p.stderr)[:500])
    except subprocess.TimeoutExpired:
        return (False, "timeout")
    finally:
        import shutil

        shutil.rmtree(d, ignore_errors=True)


def _eval_code(prompt: str, output: str, _tools: list[str]) -> tuple[bool, str]:
    if not _has_code_block(output):
        return (False, "no code produced")
    ok, detail = _python_runs(_extract_code(output))
    return (ok, "code executed" if ok else f"runtime error: {detail}")


def _eval_citations(prompt: str, output: str, tools: list[str]) -> tuple[bool, str]:
    urls = re.findall(r"https?://[^\s)\]]+", output)
    # require at least one URL AND at least one web_fetch/web_search tool was actually used
    used_search = any("web_search" in t or "web_fetch" in t for t in tools)
    if not urls:
        return (False, "no citation URL in answer")
    if not used_search:
        return (False, "answer cites URLs but no web tool was used")
    return (True, f"{len(urls)} citations, search used")


def _eval_extract(prompt: str, output: str, _tools: list[str]) -> tuple[bool, str]:
    # prompt should specify a target field; check it appears
    target = re.search(r"extract the ['\"]?(\w+)['\"]?", prompt, re.IGNORECASE)
    if target and target.group(1).lower() not in output.lower():
        return (False, f"missing field {target.group(1)}")
    if len(output.strip()) < 20:
        return (False, "empty extraction")
    return (True, "extraction present")


def _eval_code_output(expected: str):
    """Evaluator factory: produced code must run and print a value containing `expected`."""

    def _eval(prompt: str, output: str, _tools: list[str]) -> tuple[bool, str]:
        if not _has_code_block(output):
            return (False, "no code produced")
        ok, detail = _python_runs(_extract_code(output))
        if not ok:
            return (False, f"runtime error: {detail}")
        if expected not in detail:
            return (False, f"expected output containing {expected!r}, got: {detail!r}")
        return (True, f"ran and printed {expected}")

    return _eval


# A small, license-clear, self-contained suite (no external dataset required).
TASKS: list[BenchmarkTask] = [
    BenchmarkTask(
        id="code-fib",
        category="code_generation",
        prompt="Write a Python function fib(n) that returns the nth Fibonacci number (0-indexed). Include a call fib(10) and print the result.",
        evaluator=_eval_code,
    ),
    BenchmarkTask(
        id="research-capitals",
        category="deep_research",
        prompt="Research and state the capital of Australia and cite at least one web source URL. Use web search and fetch.",
        evaluator=_eval_citations,
    ),
    BenchmarkTask(
        id="extract-heading",
        category="website_extraction",
        prompt="Fetch https://example.com and extract the page title (the <title> or first <h1> text).",
        evaluator=_eval_extract,
    ),
    BenchmarkTask(
        id="debug-sort",
        category="debugging",
        prompt=(
            "The following Python is wrong. Fix it and output the corrected code.\n"
            "def sort_desc(x):\n    return x.sort()  # bug: list.sort() returns None\n"
            "print(sort_desc([3,1,2]))"
        ),
        evaluator=_eval_code,
    ),
    BenchmarkTask(
        id="code-count-words",
        category="code_generation",
        prompt='Write Python code defining count_words(text) that returns the number of whitespace-separated words. Include a call print(count_words("one two two")) so the output is the count.',
        evaluator=_eval_code_output("3"),
    ),
    BenchmarkTask(
        id="code-json-sum",
        category="code_generation",
        prompt="Write Python code that parses the JSON text '[1, 2, 3]' with the json module, sums the numbers, and prints the total.",
        evaluator=_eval_code_output("6"),
    ),
]


def get_task(task_id: str) -> Optional[BenchmarkTask]:
    for t in TASKS:
        if t.id == task_id:
            return t
    return None


def all_tasks() -> list[BenchmarkTask]:
    return list(TASKS)
