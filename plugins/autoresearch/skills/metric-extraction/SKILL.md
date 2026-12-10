---
name: metric-extraction
description: Use when parsing METRIC output lines from autoresearch.sh, inferring units, or designing benchmark output for objectives, guardrail gates, and diagnostic monitors.
user-invocable: false
---

# Metric Extraction

`autoresearch.sh` communicates structured measurements by printing `METRIC <name>=<value>` lines to stdout. `autoresearch_eval.py` parses these lines automatically while keeping raw build and benchmark logs out of the agent's context window.

## Output Format

Each measurement is a single line matching:

```
METRIC <name>=<value>
```

- **Name**: `[A-Za-z0-9_.-]+` (legacy microsecond suffix is also accepted). Prefer clean ASCII names such as `total_us`, `peak_rss_mb`, `val_bpb`, `cache.hit_rate`, `loc`.
- **Value**: Any finite float or integer (`14600`, `0.9979`, `-1.42`, `0`). `NaN`, `Infinity`, and non-numeric tokens are ignored.
- Lines not starting with `METRIC ` are ignored by the parser (captured in `.autoresearch.run.log` for crash diagnostics).
- If a metric name appears multiple times in one run, the **last valid occurrence wins**.
- If `autoresearch.sh` exits non-zero, times out, or omits any declared objective metric, the run is classified as `crash`.

## Unit Inference

When a unit is not explicitly supplied at `init`, `autoresearch_eval.py` infers display units from metric suffixes:

| Suffix | Inferred Unit |
|--------|---------------|
| `_ns` | `ns` |
| `_us` | `us` |
| `_ms` | `ms` |
| `_s`, `_sec`, `_secs` | `s` |
| `_kb` | `kb` |
| `_mb` | `mb` |
| `_gb` | `gb` |
| `_pct`, `_percent` | `%` |
| `loc`, `_loc`, `lines_of_code` | `loc` |
| (other) | `""` (unitless) |

## Four Roles for Emitted Metrics

Every `METRIC` line serves one of four roles (configured in `init`):

1. **Optimization Objective (`--objective`)**: Drives `keep` vs `discard` (1 objective = scalar running best; 2-4 objectives = epsilon-Pareto frontier).
2. **Hard Guardrail Gate (`--gate`)**: Enforces `min=<val>` and/or `max=<val>` ceilings/floors. Violating any gate marks the run `checks_failed` even if objectives improved.
3. **Rubric / Judge Metric (optional)**: Coarse integer score (e.g., `1-10` with `epsilon >= 1.0`) emitted by an evaluation harness or blind judge subagent when optimizing qualitative outputs.
4. **Diagnostic Monitor**: Any other `METRIC` line. Recorded in `metrics` of every `autoresearch.jsonl` entry to localize phase bottlenecks (`compile_us`, `parse_us`, `alloc_count`) without affecting `keep`/`discard`.

## Designing `autoresearch.sh`

Build `autoresearch.sh` (`set -euo pipefail`) for high signal-to-noise:

- **Fail fast** on build or syntax errors before running long workloads.
- **Suppress noisy build chatter** (redirect verbose compiler output unless a step fails).
- **Stabilize fast benchmarks**: If a single run takes `< 5s`, run 3-7 repetitions inside `autoresearch.sh` and emit the median so OS scheduling jitter does not dominate.
- **Emit code size when simplicity matters**: One line such as `echo "METRIC loc=$(cat src/target.rs | wc -l | tr -d ' ')"` gives deterministic zero-noise protection against code bloat (either as `--gate loc:max=500` or `--objective loc:lower:loc:15`).
- **Evolve instrumentation**: You may add new diagnostic `METRIC` lines during a session when you need phase-level visibility to isolate a bottleneck.
