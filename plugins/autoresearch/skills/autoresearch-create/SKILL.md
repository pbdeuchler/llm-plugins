---
name: autoresearch-create
description: Set up and run an autonomous single- or multi-objective experiment loop for any measurable target. Gathers objectives and guardrails, initializes deterministic evaluation, and runs the loop immediately. Use when asked to "run autoresearch", "optimize X in a loop", "set up autoresearch for X", or "start experiments".
---

# Autoresearch

Autonomous experiment loop: formulate hypotheses, run isolated experiments, enforce hard gates, keep improvements on a scalar best or Pareto frontier, discard regressions, and accumulate learnings.

**Architecture:**
- **Main thread = Strategy controller.** Chooses parent frontier commits and hypotheses, dispatches subagents, tracks patterns across runs. Never edits target code or runs benchmarks directly.
- **`experiment-runner` subagent = Isolated executor.** Implements one hypothesis, runs the benchmark harness, and records results.
- **`scripts/autoresearch_eval.py` = Deterministic evaluator.** Handles `METRIC` parsing, timeouts, Tier 1 gates, drift-free epsilon-Pareto dominance, MAD confidence scoring, JSONL persistence, and safe git commits/reverts.

Resolve `<eval_script>` once from this skill's base directory: `<skill_base_dir>/scripts/autoresearch_eval.py`. Always invoke it via `uv run --no-project "<eval_script>" ...` (falling back to `python3 "<eval_script>" ...` only if `uv` is not on `PATH`).

## Sub-Skills (Reference)

- **`autoresearch:pareto-evaluation`** -- Three-tier signal taxonomy, dimensionality discipline, drift-free epsilon-dominance, frontier parent selection.
- **`autoresearch:confidence-scoring`** -- Per-objective MAD noise estimation and `epsilon` calibration.
- **`autoresearch:experiment-git-ops`** -- Temp-dir-safe reverts, `Result:` commit trailers, `refs/autoresearch/keep/<sha>` anchoring, parent `checkout`.
- **`autoresearch:metric-extraction`** -- `METRIC name=value` contract, unit inference, stabilizing noisy benchmarks.
- **`autoresearch:session-persistence`** -- `autoresearch.jsonl` + `autoresearch.frontier.json` schemas, segments, `status` recovery.

## Phase 1: Setup (Main Thread)

Run once for a new session (if `autoresearch.md` already exists, skip to **Resuming a Session**):

1. **Gather parameters and classify signals (do not collapse competing goals into guessed weights):**
   - **Goal & workload**: What are we improving, what files are in scope, what is off-limits?
   - **Tier 2 Objectives (1-3, max 4)**:
     - *Single-objective (default)*: One clear scalar target (`latency_us`, `val_bpb`, `throughput_rps`).
     - *Multi-objective Pareto*: 2-3 genuinely competing objectives where you want the tradeoff frontier rather than a single arbitrary weight (e.g., `latency_us` vs `peak_rss_mb`, or `val_bpb` vs `loc`). Set an `epsilon >= 0` noise/significance margin on each axis when multi-objective so jitter cannot inflate the frontier.
   - **Tier 1 Hard Gates (`--gate` bounds + correctness)**:
     - Any constraint where violations are unacceptable ("tests pass", "`peak_rss_mb <= 512`", "`loc <= 450`", "`p99_ms <= 50`"). Make "don't let X blow up" a `--gate` ceiling/floor rather than an extra Pareto axis; even on Pareto axes, add ceilings to block absurd degenerate corners (e.g., deleting features to drop `loc` at 20x worse latency).
   - **Tier 3 Qualitative Judge (optional, rare)**:
     - Only when an important property cannot be measured deterministically (e.g., prompt output quality, or guarding code clarity during complex refactors). Prefer a binary pass/fail check or at most 1 coarse rubric score (`1-10`, `epsilon >= 1.0`) scored by a blind `general-purpose` subagent -- never hardcode external SDKs or model names.
2. **Create branch**: `git checkout -b autoresearch/<goal>-<YYYY-MM-DD>`
3. **Read in-scope source files** to understand bottlenecks, invariants, and architecture before writing session files.
4. **Write `autoresearch.md`** (template below).
5. **Create `autoresearch.sh`** (and optional `autoresearch.checks.sh` if tests/lints/typechecks are gated) via a `general-purpose` subagent so setup chatter stays out of controller context. Make scripts `chmod +x` with `set -euo pipefail`. For fast noisy benchmarks (`< 5s`), run 3-7 reps inside `autoresearch.sh` and output the median.
6. **Commit initial setup files** (`autoresearch.md`, `autoresearch.sh`, `autoresearch.checks.sh` if present).
7. **Initialize JSONL config header**:
   ```bash
   uv run --no-project "<eval_script>" init \
     --working-dir "<working_dir>" \
     --name "<session_name>" \
     --objective "<name>:<lower|higher>:<unit>:<epsilon>" \
     [--objective "<name2>:<lower|higher>:<unit2>:<epsilon2>"] \
     [--gate "<metric>:max=<val>"]
   ```
8. **Record start timestamp**: `date +%s` (for `maxDurationMinutes` checks).
9. **Run Baseline (Run #1)** by dispatching `experiment-runner` with hypothesis `"Baseline measurement -- do not modify source files; run bench and record baseline."`

### `autoresearch.md` Template

```markdown
# Autoresearch: <goal>

## Objective

<Specific description of workload and optimization goal.>

## Signal Design

- **Objectives**:
  - `<name>` (`<unit>`, `<lower|higher>` is better, `epsilon=<eps>`) -- <lead target>
  - `<name2>` (`<unit2>`, `<lower|higher>` is better, `epsilon=<eps2>`) -- <competing tradeoff, if Pareto>
- **Hard Gates**:
  - `autoresearch.checks.sh`: <tests / invariants, if applicable>
  - Metric bounds: `<metric> <= <max>`, ...
- **Diagnostic Monitors**: `<phase1_us>`, `<phase2_us>`, ...

## How to Run

`./autoresearch.sh` -- emits `METRIC <name>=<number>` lines (invoked via `autoresearch_eval.py bench`).

## Files in Scope

<Every file the runner may modify, with brief notes.>

## Off Limits

<Files, harnesses, and configs that must NOT be modified.>

## Constraints

<Hard engineering rules: tests pass, no new deps, API compatibility, etc.>

## What's Been Tried

<Updated every 5 runs -- proven wins, dead ends, frontier shape, architectural insights.>
```

### `autoresearch.config.json` (Optional)

```json
{
  "workingDir": "/path/to/project",
  "maxIterations": 50,
  "maxDurationMinutes": 120,
  "benchmarkTimeoutSeconds": 300
}
```

## Phase 2: Loop (Main Thread as Controller)

**CONTINUE LOOPING AUTONOMOUSLY UNTIL USER INTERRUPT OR CONFIGURED TIME/ITERATION LIMIT.** Never pause to ask "should I continue?".

### Step 1: Check Stop Conditions

- If `maxIterations` is configured and reached -> go to **Phase 3: Graceful Shutdown**.
- Check `date +%s` against session start timestamp; if `maxDurationMinutes` is exceeded -> go to **Phase 3: Graceful Shutdown**.

### Step 2: Inspect Compact State

Run `status` (do NOT read all of `autoresearch.jsonl` into context):

```bash
uv run --no-project "<eval_script>" status --working-dir "<working_dir>" --tail 6
```

Also glance at `autoresearch.ideas.md` if present.

### Step 3: Select Parent Commit and Next Hypothesis

1. **Choose `parent_commit` from the active frontier:**
   - *Single-objective*: `parent_commit` is always the sole frontier commit (current `HEAD`).
   - *Multi-objective Pareto*: Choose deliberately:
     - **Lead push**: Start from the frontier commit best on `objectives[0]`.
     - **Weak-axis / knee push**: If a frontier commit excels on speed but lags on memory or `loc`, branch from it to tighten the lagging axis.
     - **Synthesis (crossover)**: If commit `A` found an algorithmic win and commit `B` found an orthogonal memory/clarity win, branch from `A` and tell the runner to inspect `git show <B>` to combine both into a dominating solution.
2. **Formulate a concrete, falsifiable hypothesis:**
   - **After `keep`**: Compound the win or attack the next phase bottleneck revealed by diagnostic metrics.
   - **After `discard`**: Switch mechanism -- do not micro-tweak a rejected idea repeatedly.
   - **After `checks_failed` (gate violation)**: Keep the core speedup idea only if you see a clean way to satisfy the violated correctness check or metric bound; otherwise pivot.
   - **After 3+ consecutive non-keeps**: Step back. Read key hot-path files or profiling diagnostics, reason from first principles about algorithmic/data-layout costs, or switch to another under-explored frontier commit.
   - **Confidence `< 1.0x`**: Observed delta is inside `MAD` jitter -- either strengthen benchmark averaging or pursue higher-impact structural changes.

### Step 4: Dispatch Subagent

Dispatch `autoresearch:experiment-runner` (if unavailable in the current harness, dispatch `general-purpose` and include the `experiment-runner` workflow):

```
<invoke name="Agent">
<parameter name="subagent_type">autoresearch:experiment-runner</parameter>
<parameter name="description">Run #{N}: {short hypothesis}</parameter>
<parameter name="prompt">
## Experiment Context

- **Run number**: {N}
- **Working directory**: {working_dir}
- **Evaluator script**: {eval_script}
- **Parent commit**: {parent_commit}
- **Benchmark timeout (s)**: {timeout_seconds}
- **Objectives & gates**: {one-line summary from status}

## Hypothesis

{Specific change to implement and why. For Run #1 baseline, instruct: make NO source edits, just run bench and record.}

## Files in Scope

{From autoresearch.md}

## Off Limits

{From autoresearch.md}

## Constraints

{From autoresearch.md}

## Frontier & Recent History

{Compact frontier + last 5 runs from `autoresearch_eval.py status`}
</parameter>
</invoke>
```

### Step 5: Parse Result & Report

Parse the runner's final `result` block (`status`, `metric`, `objectives`, `confidence`, `frontier_size`, `commit`, `parent`, `reason`, `description`, `asi`, `secondary`) and print a one-line update:

```
Run #5: keep | total_us=14600 (-3.9%) peak_rss_mb=42.1 | frontier: 2 | conf: 2.3x | "Arena-allocate AST nodes"
```

Capture deferred ideas in `autoresearch.ideas.md`.

### Step 6: Periodic Maintenance (Every 5 Runs)

Every 5 iterations, update `autoresearch.md` ("What's Been Tried": key wins, dead ends from ASI, current frontier tradeoffs) so context compaction or future resumes retain institutional memory.

## Phase 3: Graceful Shutdown (Main Thread)

1. Wait for any in-flight subagent to complete.
2. Run `autoresearch_eval.py status` to inspect the final frontier.
3. In multi-objective mode with `> 1` frontier commits, check out the recommended default commit (best lead objective or best balanced knee point) via `autoresearch_eval.py checkout --commit <sha>` so `HEAD` lands on the strongest candidate while all other frontier commits remain anchored in `refs/autoresearch/keep/<sha>` and listed in `autoresearch.frontier.json`.
4. Update `autoresearch.md` with final summary, frontier table, and promising unexplored ideas, then commit all `autoresearch.*` session files.
5. Print final report: total runs, elapsed time, stop reason, and either the winning commit (1-objective) or the full Pareto frontier table with commit hashes and objective vectors so the user can pick their preferred tradeoff.

## Resuming a Session

When `autoresearch.md` already exists:

1. Read `autoresearch.md`, `autoresearch.ideas.md` (if present), and `autoresearch.config.json` (if present).
2. Run `uv run --no-project "<eval_script>" status --working-dir "<working_dir>" --tail 10` to reconstruct segment state, active frontier, MAD noise floors, and next run number.
3. Record a fresh `date +%s` start timestamp for any configured `maxDurationMinutes` budget.
4. Resume directly at **Phase 2**.
