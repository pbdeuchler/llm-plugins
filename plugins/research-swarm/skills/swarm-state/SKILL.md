---
name: swarm-state
description: Use when recording or inspecting research-swarm session state - swarm_state.py commands, the proposal lifecycle, per-island Elo ranking, portfolio selection, and reading coverage, judge calibration, stagnation and saturation from status.
user-invocable: false
---

# Swarm State

`<swarm_dir>/swarm.jsonl` is the single source of truth for a session: an append-only event log. `swarm_state.py` validates each command against the replayed log before appending, and derives every view from it. Never hand-edit the log or compute ratings, coverage or calibration yourself.

Only the controller runs mutating commands. Agents read files and return blocks.

## Session Files

| File | Written by | Purpose |
|------|-----------|---------|
| `charter.md` | controller | The session's contract (see `research-swarm:swarm-charter`) |
| `swarm.jsonl` | state script | Canonical event log |
| `findings.md` | curator | Frozen findings, formally stated with evidence |
| `lessons.md` | curator | At most 40 lines of dead ends, recurring critiques and open questions |
| `rounds/00/literature-<n>.md` | scouts | Core literature review |
| `rounds/<NN>/proposals/`, `pool.json` | ideators, curator | Raw and consolidated proposals |
| `rounds/<NN>/matches/` | controller, judges | Suggested pairs and verdicts |
| `rounds/<NN>/results/`, `reviews/` | executors, adversaries | Reports, replications and attacks |
| `rounds/<NN>/closing-<id>.md` | scouts | Novelty or mechanism review of a frozen finding |

## Commands

All take `--dir "<swarm_dir>"` before the command name. A command that fails validation exits 1, prints `error: ...`, and writes nothing; a batch is all-or-nothing.

| Command | Effect |
|---------|--------|
| `init --file <config.json>` (or `--config '<json>'`) | Start the session |
| `round` | Open the next round |
| `extend --axis <axis> --value <value>` | Add a value to a coverage axis |
| `propose --file <pool.json>` | Add proposals. Each needs `id`, `island`, `cell`, `title`, `falsifier`; other fields are kept |
| `pairs --island <id> --count <n>` | Print suggested matchups as JSON |
| `match --file <verdicts.json>` (or `--result a:b:winner`) | Record judgments and update ratings |
| `select --island <id> --exploit <n> --explore <m>` | Print a suggested portfolio as JSON |
| `advance --id <id> [--id ...] --to <status> [--score <n>] [--evidence <s>] [--note <s>]` | Move proposals along the lifecycle |
| `reset --island <id> --lens "<lens>"` | Restart a stagnant island under a new lens |
| `status [--tail <n>]` | Print compact session state |

## Proposal Lifecycle

```
proposed -> selected -> supported -> survived -> frozen -> overturned
   |           |            |           |
   v           v            v           v
 retired    refuted       killed      killed
          inconclusive
```

- `supported` is the executor's claim. `survived` has also passed adversarial review. `frozen` has also been independently replicated; `advance --to frozen` requires `--evidence` pointing at the replication, which is stored beside the executor's own evidence.
- `retired` removes a proposal from the pool without executing it (a duplicate found late, a dead end).
- Any other move is rejected.

## Ranking

Every proposal starts at 1200 and moves by Elo on each pairwise verdict. Ratings are per island and are only comparable within one island and generation.

`pairs` schedules the least-compared proposals first and pairs each with its nearest unplayed neighbour: same cell first, then closest rating. Comparing neighbours is where a verdict carries the most information, and it settles which of several similar ideas should represent a cell.

The pool persists across rounds. A proposal that was not selected stays `proposed`, keeps its rating, and competes with next round's arrivals.

## Selection

`select` returns two lists:

- `exploit`: the island's top-rated candidates.
- `explore`: the best-rated candidate from each cell that no executed proposal has reached yet, on any island.

`select` only suggests. Record the choice with `advance --to selected`.

## Reading `status`

```
session: parser-speed | round 3 | proposals 41
status: frozen=2 inconclusive=3 killed=1 proposed=24 refuted=11
coverage: 9/16 cells explored
elites: algo/lexer=r1-A-2(frozen), layout/parser=r2-B-1(refuted), ...
unexplored: algo/io, cache/lexer, ...
judge calibration: rho=0.41 n=17
saturated: no
stagnant islands: C
islands:
  A gen0 | lens: faster algorithm | pool 9 | last progress round 2 | top: r3-A-1(1244), r2-A-4(1231), r3-A-3(1215)
frozen (2):
  r1-A-2 [algo/lexer] Table-driven lexer | evidence: run 4 commit a1b2c3d | replication: rounds/01/results/r1-A-2-replication.md
recent executed (6):
  r3-B-1 refuted [layout/parser] SoA token buffer | cache misses unchanged
```

- **coverage / unexplored**: a cell is explored once any proposal in it has been executed, whatever the outcome. Refuting the only idea in a cell does not exhaust the cell; it only means the cell has been entered.
- **elites**: the proposal that got furthest in each explored cell. These are the natural parents for `evolve` ideators.
- **judge calibration**: Spearman correlation between where a proposal ranked in its island when selected and how it turned out. Reported once `minCalibrationN` executed proposals exist and both sides vary. Near 0 means the tournament is not predicting outcomes. It is attenuated by selection, since mostly top-ranked proposals get executed; the `explore` picks are what make it measurable.
- **stagnant islands**: no finding frozen for `stagnationRounds` rounds since the island's last reset. Reset them.
- **saturated**: no newly explored cell and nothing frozen for `saturationRounds` rounds. This is the swarm's evidence that the search space, as the charter framed it, is exhausted. It is a stop condition.

## Islands

`reset` starts a new generation on an island: its old pool leaves the tournament, and proposals added afterwards compete only with each other. Executed proposals and frozen findings from earlier generations still count toward coverage and remain in `findings.md`.

Migration needs no command. An `evolve` proposal that names another island's finding in `parents` carries the idea across.
