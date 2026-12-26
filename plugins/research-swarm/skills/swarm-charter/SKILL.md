---
name: swarm-charter
description: Use when framing a research-swarm session - choosing the executor, writing the evidence standard for the goal type, defining coverage axes and island lenses, setting budgets, and writing charter.md.
user-invocable: false
---

# Swarm Charter

`charter.md` is the contract every agent in a session works under. The loop itself is the same for every goal. What changes between an optimization run, a literature question and a design study is confined to three charter decisions: who executes a proposal, what counts as evidence, and how a result is replicated.

## The Executor Contract

An executor is any agent that:

1. takes exactly one pre-registered proposal,
2. runs the cheapest check that could refute it before spending the full budget,
3. writes a report from which the result can be re-checked, and
4. ends with a `result` block giving `outcome: supported|refuted|inconclusive`, an optional numeric `score`, and an `evidence` pointer.

| Executor | Use for |
|----------|---------|
| `research-swarm:investigator` | The default. Anything testable by running code, analysing data, deriving, prototyping, or reading primary sources. |
| `autoresearch:experiment-runner` | A measurable target with a benchmark harness. Follow `research-swarm:autoresearch-adapter`. |
| Any other agent or skill | Name it in the charter. If it does not emit the `result` block, state in the charter how its output maps onto the three outcomes. |

Set `parallelExecution: true` only when executors cannot interfere: read-only work, or each has its own copy of what it changes. Executors that share one working tree or one measurement harness run one at a time.

## Evidence Standards by Goal Type

Pick the row closest to the goal and adapt it. The replication recipe must change something (seed, slice, source, person) so that it can fail.

| Goal type | Evidence a result must carry | Replication recipe | Closing brief | Grade |
|-----------|------------------------------|--------------------|---------------|-------|
| Measured optimization | Harness metric and the commit that produced it | Interleaved re-measurement against the parent | `mechanism` | measured |
| Empirical question on data | Script, its output, the data slice and seed | Re-run on a held-out slice or new seed | `mechanism` or `novelty` | measured |
| Diagnosis or root cause | A reproduction, and a change that flips it | Reproduce from a clean state | `mechanism` | measured |
| Literature or knowledge question | Primary sources quoted with locators | A second independent source, found by a different search | `novelty` | sourced |
| Formal claim | The derivation, plus a counterexample search or checker run | Independent re-derivation or mechanised check | `novelty` | measured or argued |
| Design or decision space | A prototype or worked scenario scored against criteria fixed in the charter | A second evaluator scoring blind against the same criteria | `mechanism` | argued |

Grades tell the reader how far to trust a frozen finding: `measured` (anyone can re-run a command and see it), `sourced` (rests on cited primary sources), `argued` (rests on reasoning that survived attack). Report `argued` findings separately from the others.

When the goal has a noisy metric, write the noise floor into the evidence standard: the run-to-run spread, and the minimum effect that counts. The swarm executes many proposals per round, so the best of them is biased upward; replication exists to catch that.

## Coverage Axes

The axes define the grid the swarm tries to fill. They make "have we looked everywhere?" answerable.

- Use two axes with 3-5 values each (6-20 cells). More cells than the swarm can execute in its budget makes coverage meaningless.
- Axes describe what kind of idea it is, never how good it is. A reliable pair: **mechanism** (how the idea works) and **target** (where it acts).
- Derive values from the scouts' "suggested axes", then add one value no scout mentioned. A grid built only from the literature can only rediscover the literature.
- Values cannot contain `/`. Axes can grow during a session (`extend`) but not shrink.

## Islands and Lenses

Each island is an independent idea pool with its own tournament, pursuing one lens: a line of attack that could plausibly succeed alone. Islands exist so that consensus on one island cannot rank another island's ideas out of existence.

- Default to 3 islands. Cost scales with the count.
- Lenses should disagree about where the answer lies. "Faster algorithm", "better data layout", "do less work" are three lenses. "Optimize parser" and "optimize lexer" are one lens applied to two targets; that distinction belongs on an axis.
- Make one lens deliberately unconventional, taken from the scouts' adjacent-fields lists.

## Budgets

| Setting | Default | Meaning |
|---------|---------|---------|
| `maxRounds` | 5 | Stop after this many rounds |
| `maxDurationMinutes` | none | Stop after this long |
| `ideatorsPerIsland` | 3 | Ideators dispatched per island per round |
| `proposalsPerIdeator` | 3 | Proposals each ideator writes |
| `matchesPerIsland` | 12 | Pairwise judgments per island per round |
| `exploit` / `explore` | 2 / 1 | Per island per round: top-rated picks, and picks from unexplored cells |
| `challengeEvery` | 3 | Rounds between re-attacks on an old frozen finding |
| `migrateEvery` | 3 | Rounds between cross-island migrations |
| `parallelExecution` | false | Whether executors may run concurrently |

Agents per round is roughly `islands x (ideatorsPerIsland + 1 + exploit + explore)` plus about a third as many again for adversaries, replications, curators and closing scouts: about 29 at the defaults. Tell the user this number before Round 1.

Keep `explore` at 1 or more. Besides filling the grid, the explore picks are the only low-rated proposals that get executed, and without them judge calibration cannot be measured.

## `charter.md` Template

```markdown
# Research Swarm: <goal in one line>

## Goal

<What the session is trying to find out or improve, and what a useful answer looks like.>

## Executor

- **Agent**: <research-swarm:investigator | autoresearch:experiment-runner | other>
- **parallelExecution**: <true|false> -- <why>

## Evidence Standard

- **Evidence**: <what every result must carry>
- **Score**: <the measured value to report, its unit and direction; or none>
- **Noise floor**: <run-to-run spread and minimum effect that counts; or n/a>
- **Replication recipe**: <what to re-run and what to change>
- **Closing brief**: <novelty | mechanism>
- **Grade**: <measured | sourced | argued>

## Scope

<What executors may read, run and change.>

## Off Limits

<What must not be touched or weakened.>

## Coverage Axes

- **<axis 1>**: <value>, <value>, ...
- **<axis 2>**: <value>, <value>, ...

## Islands

- **<id>**: <lens>
- **<id>**: <lens>

## Budget

<Settings that differ from the defaults.>
```

## Config for `init`

The state script needs only the session name, islands and axes; the remaining keys are optional overrides of its defaults:

```json
{
  "name": "<session name>",
  "islands": [{"id": "A", "lens": "<lens>"}, {"id": "B", "lens": "<lens>"}],
  "axes": {"mechanism": ["<v1>", "<v2>"], "target": ["<v1>", "<v2>"]},
  "stagnationRounds": 3,
  "saturationRounds": 2,
  "minCalibrationN": 8,
  "eloK": 32
}
```
