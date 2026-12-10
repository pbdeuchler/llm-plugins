---
name: confidence-scoring
description: Use when interpreting MAD-based statistical confidence scores or calibrating epsilon thresholds against measurement noise after 3+ experiment runs.
user-invocable: false
---

# Confidence Scoring

Estimates whether an observed improvement exceeds run-to-run measurement noise using Median Absolute Deviation (MAD). `autoresearch_eval.py` computes this automatically for the primary objective (`confidence`) and for every Pareto objective (`confidences`).

## When Computed

- Requires **3+ valid runs** (`status` in `"keep"` or `"discard"` with finite metric values) in the current segment.
- Crashed and gate-failed runs (`"crash"`, `"checks_failed"`) are excluded so failed runs never skew the noise estimate.
- Negative, zero, and positive finite metric values are all supported (e.g., log-likelihood, error counts, latency).
- Fewer than 3 valid runs -> `confidence: null`.

## Algorithm (Per Objective)

Given all finite values of objective $i$ from `keep` and `discard` runs in the current segment:

1. **Sorted median**: Sort values; take the middle element (or mean of the two middle elements for even count).
2. **MAD**: Compute `|value - median|` for each value; take the sorted median of those absolute deviations.
3. **Baseline**: Value of objective $i$ from the first valid run in the current segment.
4. **Best kept**: Best value of objective $i$ across `keep` runs in the current segment (`min` for `lower`, `max` for `higher`).
5. **Improvement delta**: `baseline - best_kept` (`lower`) or `best_kept - baseline` (`higher`).
6. **Confidence**: `delta / MAD` (rounded to 2 decimals).

### Edge Cases

- `MAD == 0` (all observed values identical): `null`.
- No `keep` runs exist or `delta <= 0`: `null`.

## Interpreting the Score

| Score | Meaning | Controller Action |
|-------|---------|-------------------|
| >= 2.0x | Improvement clearly exceeds noise floor | Safe to build on |
| 1.0x - 2.0x | Marginal -- could include benchmark jitter | Confirm or pursue larger structural wins |
| < 1.0x | Within session noise floor | Treat apparent gain skeptically; increase benchmark reps or try higher-impact ideas |

## Relationship to `epsilon`

- **`epsilon`** (configured per objective) is the **gate threshold** for Pareto acceptance: a candidate must beat existing frontier points by `> epsilon` on at least one objective.
- **`MAD`** is the **empirical dispersion** observed across runs so far.
- During setup on a noisy benchmark, running 3-5 quick baseline repeats and setting `epsilon` to roughly `2 * MAD` prevents measurement jitter from creating false keeps or inflating a multi-objective frontier.

## Example

```
Valid runs (total_us, lower is better): [15200, 15400, 14800, 15100, 14600]
Sorted: [14600, 14800, 15100, 15200, 15400] -> Median: 15100
Absolute deviations: [500, 300, 0, 100, 300] -> Sorted: [0, 100, 300, 300, 500] -> MAD: 300
Baseline: 15200 | Best kept: 14600 | Delta: 600
Confidence: 600 / 300 = 2.0x
```
