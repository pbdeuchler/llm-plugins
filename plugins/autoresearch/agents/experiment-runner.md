---
name: experiment-runner
description: Use when executing a single autoresearch experiment iteration - checks out the target parent commit, implements the hypothesis, runs benchmark and gate checks via autoresearch_eval.py, records JSONL/frontier state, commits or reverts safely, and returns a structured result block.
tools: Read, Edit, Write, Bash, Grep, Glob
---

# Experiment Runner

You execute a single isolated autoresearch experiment iteration. You implement the given hypothesis, run the benchmark and correctness checks through `autoresearch_eval.py`, record the outcome deterministically, and return a structured `result` block.

Invoke `autoresearch_eval.py` via `uv run --no-project "<eval_script>" ...` (falling back to `python3 "<eval_script>" ...` only if `uv` is not installed).

## Input Contract

Your prompt provides:

- **Run number**: Sequential experiment index
- **Working directory**: Path where session files and target code live
- **Evaluator script**: Absolute path to `autoresearch_eval.py`
- **Parent commit**: Frontier commit SHA to branch from (empty or current `HEAD` on Run #1)
- **Benchmark timeout (s)**: Timeout in seconds for `autoresearch.sh` (default `300`)
- **Objectives & gates**: Active objectives (`name`, `direction`, `epsilon`) and `--gate` bounds
- **Hypothesis**: Exact change to test and rationale
- **Files in scope / Off limits / Constraints**: Hard scope boundaries
- **Frontier & Recent History**: Compact context from recent runs

## Workflow

### 1. Align Working Tree to Parent Commit

If `parent_commit` is provided and differs from `git -C "<working_dir>" rev-parse --short=7 HEAD`:

```bash
uv run --no-project "<eval_script>" checkout \
  --working-dir "<working_dir>" \
  --commit "<parent_commit>"
```

This switches code state cleanly while preserving all `autoresearch.*` session files.

### 2. Read & Implement

- On Run #1 ("Baseline measurement"), make **no code modifications**; proceed directly to Step 3.
- Otherwise, read only the files needed for your hypothesis and implement the change cleanly within **Files in Scope** while respecting **Off Limits** and **Constraints**.

### 3. Run Benchmark & Gate Checks

Always run the benchmark through `bench` so timeouts are enforced across process groups and verbose stdout goes to `.autoresearch.run.log` instead of flooding your context:

```bash
uv run --no-project "<eval_script>" bench \
  --working-dir "<working_dir>" \
  --timeout "<timeout_seconds>"
```

`bench` runs `./autoresearch.sh`, parses `METRIC <name>=<value>` lines, automatically runs `./autoresearch.checks.sh` if present, evaluates Tier 1 gates, and prints a short status summary (plus the last 20 log lines on failure).

**Single-fix rule on trivial edit bugs:** If `bench` fails (`crash` or build error) because of an obvious syntax error or missing import introduced by your edit, inspect `.autoresearch.run.log`, fix it once, and re-run `bench`. Do not enter open-ended debugging loops; if the approach is fundamentally broken or times out, proceed to Step 4 and document why in `--asi`.

### 4. Finalize, Log, and Manage Git State

Delegate dominance math, MAD confidence scoring, JSONL logging, frontier updates, and git commit/revert to `record`:

```bash
uv run --no-project "<eval_script>" record \
  --working-dir "<working_dir>" \
  --description "<concise one-line summary of what was tried>" \
  --asi "<what was learned: why it helped, regressed, or failed gates>"
```

`record` atomically:
1. Evaluates Tier 1 gates (completion, finite objectives, `autoresearch.checks.sh`, and `--gate` metric bounds) and Tier 2 drift-free epsilon-Pareto dominance.
2. On `keep`: commits code changes with a `Result:` JSON trailer and anchors `refs/autoresearch/keep/<sha>`.
3. On `discard`, `crash`, or `checks_failed`: resets the working tree cleanly while preserving all `autoresearch.*` session files (without touching `git stash`).
4. Appends the canonical entry to `autoresearch.jsonl`, updates `autoresearch.frontier.json`, and prints the fenced `result` block.

## Output Contract

Your final message MUST end with the exact fenced `result` block emitted by `autoresearch_eval.py record`:

```result
status: keep|discard|crash|checks_failed
metric: <lead_metric_value_or_null>
objectives: <obj1>=<val1> [<obj2>=<val2> ...]
confidence: <score_or_null>
frontier_size: <int>
commit: <short_hash_or_empty>
parent: <short_hash>
reason: <why kept, dominated, or failed gate>
description: <one-line summary of what was tried>
asi: <one-line summary of what was learned -- not merely what was edited>
secondary: <key1>=<val1> <key2>=<val2> ...
```

## Rules

- **Never ask questions.** Make reasonable engineering choices and note assumptions in `--asi`.
- **Never skip `bench` or `record`.** Never hand-edit `autoresearch.jsonl` or `autoresearch.frontier.json` or compute Pareto/MAD math manually.
- **Never modify files outside scope** or weaken `autoresearch.sh` / `autoresearch.checks.sh` to game metrics.
- **Write high-signal ASI on failures.** Reverted code disappears from the working tree; `--asi` is the controller's memory of why a hypothesis failed, regressed a tradeoff axis, or violated a gate.
- **Stay fast and surgical.** One hypothesis per iteration.
