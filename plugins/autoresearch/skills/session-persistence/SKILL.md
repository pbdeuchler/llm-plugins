---
name: session-persistence
description: Use when initializing, recording, inspecting, or recovering autoresearch session state in autoresearch.jsonl and autoresearch.frontier.json.
user-invocable: false
---

# Session Persistence

`autoresearch.jsonl` is the single canonical source of truth for an autoresearch session. It is append-only and survives reverts, crashes, non-linear Pareto frontier jumps, and context resets. `autoresearch.frontier.json` is a deterministic materialized view of the current segment's Pareto frontier, kept in sync by `autoresearch_eval.py`.

## JSONL Record Schema

### Config Header

Appended by `autoresearch_eval.py init` at session start (and whenever objectives or gates are re-initialized into a new segment):

```json
{"type":"config","name":"parser-opt","metricName":"total_us","metricUnit":"us","bestDirection":"lower","objectives":[{"name":"total_us","unit":"us","direction":"lower","epsilon":25.0},{"name":"peak_rss_mb","unit":"mb","direction":"lower","epsilon":2.0}],"gates":[{"metric":"loc","max":400.0}]}
```

- `objectives`: Ordered array of `{name, unit, direction, epsilon}` (`objectives[0]` is the lead objective).
- `gates` (optional): Array of `{metric, min?, max?}` hard bounds.
- `metricName`, `metricUnit`, `bestDirection`: Automatically mirrored from `objectives[0]` for backward compatibility with single-objective tooling; legacy config headers lacking `objectives` are parsed seamlessly as 1-objective sessions.

### Experiment Record

Appended by `autoresearch_eval.py record` after every iteration:

```json
{"run":5,"commit":"a1b2c3d","parent":"9f8e7d6","metric":14600.0,"metrics":{"total_us":14600.0,"peak_rss_mb":42.1,"compile_us":4100.0,"loc":312.0},"status":"keep","description":"Arena-allocate AST nodes","timestamp":1700000000000,"segment":0,"confidence":2.3,"confidences":{"total_us":2.3,"peak_rss_mb":3.1},"asi":{"summary":"Arena cut allocator traffic by 60% and saved 14 MB RSS"}}
```

| Field | Type | Description |
|-------|------|-------------|
| `run` | number | Monotonic 1-indexed run counter across the entire JSONL file |
| `commit` | string | 7-char git SHA on `keep`; `""` on `discard`, `crash`, or `checks_failed` |
| `parent` | string | 7-char git SHA of `HEAD` before the run (records exact Pareto branch lineage) |
| `metric` | number or null | Lead objective value (`null` if missing/non-finite on `crash`) |
| `metrics` | object | All finite `METRIC` values emitted (objectives + diagnostic monitors) |
| `status` | string | `"keep"`, `"discard"`, `"crash"`, or `"checks_failed"` |
| `description` | string | Concise one-line description of what was tried |
| `timestamp` | number | Epoch milliseconds |
| `segment` | number | 0-indexed segment counter (increments on each new config header) |
| `confidence` | number or null | Lead objective MAD confidence (`null` until 3+ valid runs) |
| `confidences` | object | Per-objective MAD confidence scores |
| `asi` | object or null | Agent-supplied intelligence: structured learnings that survive code reverts |

## Segments

Each `"type": "config"` header starts a new **segment**. Baseline values, MAD noise floors, and the Pareto frontier are scoped to the active segment so mid-session objective or gate changes never mix incompatible measurements.

## Deterministic Recovery (`status`)

To resume or inspect a session without reading the entire JSONL file into context, run:

```bash
uv run --no-project "<eval_script>" status --working-dir "<working_dir>" --tail 6
```

`status` replays `autoresearch.jsonl`, rebuilds `autoresearch.frontier.json`, and prints a compact summary containing:
- Active segment, mode (`single-objective` or `pareto`), run count, consecutive non-keeps, and current `HEAD`
- Baseline -> best values, `%` deltas, `MAD`, and `confidence` for every objective
- Configured hard `--gate` bounds
- Every non-dominated commit on the Pareto frontier (marking which commit is currently `HEAD`)
- The last `N` runs with status, metric, description, and ASI summary
