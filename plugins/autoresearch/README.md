# autoresearch

Autonomous single- or multi-objective experiment loop for any measurable target. Point it at one scalar metric or 2-3 competing objectives (plus hard guardrail bounds), and it iteratively tests hypotheses in isolated subagents, enforces correctness and metric gates, maintains a scalar best or drift-free epsilon-Pareto frontier, discards dominated/regressing runs, and logs institutional learnings (ASI) to `autoresearch.jsonl`.

## Usage

```
/autoresearch:start [duration-minutes]
```

- `duration-minutes` -- (Optional) Stop after this many minutes. Omit for no limit.

New sessions gather the optimization goal, classify signals into objectives (1D scalar or 2-4D Pareto frontier with `epsilon` noise margins) vs hard `--gate` bounds vs diagnostic monitors, create a branch, write `autoresearch.sh`, and begin looping.

Resumed sessions (when `autoresearch.md` already exists) reconstruct state and the active frontier deterministically from `autoresearch.jsonl` and continue.

## How It Works

The main thread acts as a lightweight strategy controller while delegating execution and math so context stays clean and evaluation stays exact:

1. **Setup** -- Classify signals, create branch, write `autoresearch.md` and `autoresearch.sh`, initialize config header via `autoresearch_eval.py init`, and run baseline.
2. **Loop** -- Inspect compact status (`autoresearch_eval.py status`), choose a frontier parent commit and hypothesis, dispatch `experiment-runner`, parse the deterministic `result` block (`keep`/`discard`/`crash`/`checks_failed`), and adapt strategy.
3. **Shutdown** -- Check out the recommended frontier commit, commit session files, and report the winning commit or full non-dominated Pareto frontier table.

All metric parsing, process-group timeouts, Tier 1 guardrail checks, additive epsilon-Pareto dominance, per-objective MAD confidence scoring, JSONL logging, temp-dir-safe reverts, and `refs/autoresearch/keep/<sha>` git ref anchoring run deterministically in `autoresearch_eval.py` (pure Python 3 stdlib).

## Session Files

| File | Purpose |
|------|---------|
| `autoresearch.md` | Session context: objective, signal tiers, files in scope, constraints, accumulated insights |
| `autoresearch.sh` | Benchmark script outputting `METRIC name=value` lines |
| `autoresearch.checks.sh` | (Optional) Correctness validation run after successful benchmarks |
| `autoresearch.jsonl` | Canonical append-only log of config segments and every experiment (survives reverts) |
| `autoresearch.frontier.json` | Materialized view of current non-dominated Pareto frontier commits and objective vectors |
| `autoresearch.ideas.md` | Backlog of hypotheses to explore |
| `autoresearch.config.json` | (Optional) Runtime config: `maxIterations`, `maxDurationMinutes`, `benchmarkTimeoutSeconds`, `workingDir` |

## Components

### Command: `start`

Entry point. Configures optional duration budget, detects new vs resume, and invokes `autoresearch-create`.

### Skill: `autoresearch-create`

Orchestrates setup, signal tiering, frontier parent selection, subagent dispatch, strategy adaptation, and shutdown. Bundles `scripts/autoresearch_eval.py` (and `test_autoresearch_eval.py`).

### Agent: `experiment-runner`

Isolated single-iteration executor. Aligns working tree to the chosen frontier parent commit, implements the hypothesis, runs `autoresearch_eval.py bench` and `record`, and returns the structured `result` block.

### Sub-Skills (internal)

- **`pareto-evaluation`** -- Three-tier signal taxonomy, dimensionality discipline (1-3 objectives), drift-free additive epsilon-dominance, and frontier parent selection.
- **`confidence-scoring`** -- Per-objective MAD noise estimation and `epsilon` calibration.
- **`experiment-git-ops`** -- Temp-dir-safe git reverts, structured `Result:` trailers, and `refs/autoresearch/keep/<sha>` commit anchoring.
- **`metric-extraction`** -- `METRIC name=value` contract, unit inference, and benchmark stabilization.
- **`session-persistence`** -- Backwards-compatible `autoresearch.jsonl` + `autoresearch.frontier.json` schemas, segments, and `status` recovery.
