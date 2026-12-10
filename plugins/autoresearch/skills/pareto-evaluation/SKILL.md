---
name: pareto-evaluation
description: Use when configuring objectives, setting epsilon thresholds or guardrail gates, evaluating multi-objective Pareto dominance, or selecting frontier parent commits in autoresearch.
user-invocable: false
---

# Pareto and Multi-Objective Evaluation

Most engineering targets involve competing concerns: latency vs memory, accuracy vs cost, throughput vs code complexity. Collapsing competing metrics into a weighted scalar (`0.7 * speed + 0.3 * memory`) forces arbitrary weights across incommensurable units. Instead, classify every signal into its proper tier and keep non-dominated solutions on an epsilon-Pareto frontier so the human chooses the final tradeoff from real candidates.

Single-objective optimization is the 1-objective special case of this model (`objectives` length 1, `epsilon = 0`).

## Three-Tier Signal Taxonomy

Assign each signal to one role during setup:

| Tier | Role | Behavior | Example |
|------|------|----------|---------|
| **Tier 1: Hard Gates** | Binary pass/fail | Any failure rejects immediately (`crash` or `checks_failed`). Zero partial credit. | Benchmark completes within timeout, finite metrics, `autoresearch.checks.sh` passes, `rss_mb <= 512`, `loc <= 400` |
| **Tier 2: Objectives** | Active optimization | Tracked on the Pareto frontier (`lower` or `higher`, with noise tolerance `epsilon >= 0`). | `latency_us` (lower, eps=25), `peak_mem_mb` (lower, eps=5) |
| **Tier 3: Rubric Judge** | Qualitative check (optional) | Blind subagent or rubric script for properties no CLI tool can measure. Prefer a pass/fail gate or 1 coarse objective (`epsilon >= 1.0`). | Prompt output quality, readability guardrail on complex refactors |
| **Diagnostic Monitors** | Informational only | Logged in `metrics` to localize regressions and bottlenecks; never affect `keep`/`discard`. | `compile_us`, `parse_us`, `cache.hits` |

### Dimensionality Discipline

**Keep active Tier 2 + Tier 3 objectives to 1-3 (4 maximum).**

In $k$ dimensions, random changes land in $2^k$ orthants: by 5-6 objectives, nearly every non-crashing change is "non-dominated" on some minor axis, collapsing selection pressure and bloating the frontier.

Ask for each secondary metric: *"Would I genuinely trade worse primary performance to improve this metric?"*
- **Yes** -> make it a Pareto `--objective` (and optionally add a `--gate` ceiling so extreme degenerate corners like "delete half the feature for -50 LOC and 10x worse latency" are rejected).
- **No, I just can't let it blow up** -> make it a Tier 1 `--gate` bound (`--gate rss_mb:max=512`), NOT a Pareto objective.
- **No, I only want visibility** -> leave it as an informational `METRIC` monitor.

## Drift-Free Additive Epsilon-Dominance

Let $\text{imp}_i(C, F)$ be signed improvement of candidate $C$ over frontier member $F$ on objective $i$ (`F_i - C_i` when `lower` is better; `C_i - F_i` when `higher` is better), with threshold $\epsilon_i \ge 0$.

1. **Seed:** If the frontier is empty, the first gate-passing run (baseline) is accepted (`keep`).
2. **Entry check (noise immunity):** An existing frontier point $F$ **epsilon-covers** $C$ iff:
   $$\forall i,\quad \text{imp}_i(C, F) \le \epsilon_i$$
   If *any* $F$ covers $C$, $C$ is **discarded**. Candidate $C$ must beat *every* existing frontier point by strictly more than $\epsilon_i$ on at least one axis to earn a place on the frontier. Regressions, ties, and within-$\epsilon$ jitter are all rejected.
3. **Transitive pruning (zero creeping drift):** When $C$ is accepted, it prunes an incumbent $F$ iff:
   $$\left(\forall i,\; \text{imp}_i(C, F) \ge 0\right) \;\land\; \left(\exists i,\; \text{imp}_i(C, F) > \epsilon_i\right)$$
   Requiring $\ge 0$ (rather than $-\epsilon_i$) when pruning is transitive, so the best frontier value on every objective is guaranteed never to degrade across iterations.

### Choosing `epsilon`

- **Single noiseless / well-averaged objective:** `epsilon = 0` (any strict improvement wins), or ~1-2x empirical benchmark jitter (`MAD`).
- **Multi-objective Pareto:** Always set a meaningful `epsilon > 0` on noisy continuous axes (e.g., ~2x baseline repeat `MAD`, `10-20` for `loc`, `1.0` on a 1-10 rubric scale) so tiny jitter on secondary axes cannot create spurious tradeoff points.

## Frontier Parent Selection (Multi-Objective Mode)

In single-objective mode, the frontier has size 1 and `HEAD` is always the unique best commit.

In multi-objective mode, the frontier holds $M \ge 1$ non-dominated commits. Before dispatching each experiment, choose `parent_commit` deliberately from `autoresearch.frontier.json`:

- **Lead push (default):** Branch from the frontier commit with the best primary (`objectives[0]`) value.
- **Weak-axis push:** Branch from a strong frontier commit and target the objective where it lags behind other frontier points.
- **Crossover / synthesis:** Inspect diffs between two frontier commits (`git show <other_commit>`) to combine orthogonal wins (e.g., algorithmic fast path from commit A + compact allocation from commit B) into a single solution that prunes both.

## Reference Evaluator

Never compute Pareto dominance or JSONL state updates manually in prose. Always delegate to `autoresearch_eval.py` (`init`, `bench`, `record`, `checkout`, `status`), which enforces all gates, dominance invariants, MAD scoring, and git ref anchoring deterministically.
