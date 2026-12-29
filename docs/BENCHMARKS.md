# Benchmarks — protocol and report

The point of this suite is measured honesty: orchestration does **not** magically make small
models equal to frontier models. We run the same tasks under several configurations and score
with **deterministic evaluators** (code must actually run; citations must come from pages the
agent actually fetched) — never LLM self-grading as the primary metric.

## Configurations

| Config | What runs |
|---|---|
| `nvidia_baseline` | One chat completion, no tools (lower bound). |
| `nvidia_full_harness` | The shipped agent engine: planning, specialists, routing, tools, memory. |
| `opus_reference` *(optional)* | Claude Opus via your own `ANTHROPIC_API_KEY` (backend env only). Skipped silently without a key. |

## Task suite (`backend/app/benchmark/suite.py`)

Self-contained, license-clear tasks (no external dataset download):

1. `code-fib` — code generation; evaluator executes the produced Python.
2. `research-capitals` — deep research; evaluator requires ≥1 citation URL **and** proof a web tool ran.
3. `extract-heading` — website extraction of the page title from `example.com`.
4. `debug-sort` — debugging; evaluator executes the fixed code.
5. `code-count-words` — code generation; evaluator runs the code and checks the printed count.
6. `code-json-sum` — code generation with the stdlib `json` module; evaluator checks the printed total.

Each run records: pass/fail + detail, output length, tool-call count, tokens, wall-clock seconds.
Reports persist to `backend/data/benchmark_history.jsonl` for before/after comparison.
Extending the suite: add a `BenchmarkTask` with a deterministic evaluator; verify any external
dataset's licence/terms before use (e.g. SWE-bench) — none are bundled here.

## Run it

```bash
cd backend   # .env has NVIDIA_API_KEY (+ optionally ANTHROPIC_API_KEY)
curl -X POST http://localhost:8000/benchmark \
  -H 'content-type: application/json' \
  -d '{"configs":["nvidia_baseline","nvidia_full_harness"],"include_opus":false,"max_tasks":null}'
```

### Report (fill from your run — numbers are only meaningful with real keys)

| Config | Pass rate | Avg tokens | Avg seconds | Notes |
|---|---|---|---|---|
| `nvidia_baseline` | _pending your run_ | | | Single completion, no tools |
| `nvidia_full_harness` | _pending your run_ | | | Shipped engine |
| `opus_reference` | _pending (needs your Anthropic key)_ | | | Reference only |

## What the harness demonstrably adds (verified offline in CI)

The pytest suite (42 tests, no keys/network) verifies the machinery the metrics rely on:
tool execution through the loop, approval gating, iteration/token budgets, resumable persisted
state, citation-only-from-fetched-pages in research, domain-confined crawling with challenge
stop, and the deterministic evaluators themselves (good code passes, broken code fails, uncited
"research" fails). Live model quality is measured only by running the table above with real keys —
no numbers in this repository are fabricated.
