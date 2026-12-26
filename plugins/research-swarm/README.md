# research-swarm

An agent swarm that works a search space round by round. Point it at a research question, an optimization target, or an open-ended goal; it reviews what is known, generates deliberately spread-out proposals, ranks them, executes a portfolio, attacks the results, and freezes only what replicates. It stops when its budget runs out or when the space stops yielding anything new.

It pairs with [autoresearch](../autoresearch/README.md), where it replaces the single controller's choice of next hypothesis with a wider search, and it runs standalone against any goal whose proposals an agent can test.

## Usage

```
/research-swarm:start [goal]
```

- `goal` -- (Optional when resuming) What to find out or improve, and how a proposal would be tested.

New sessions frame the goal, run a core literature review, write a charter, and start Round 1. Resumed sessions (when `research-swarm/charter.md` exists) finish any interrupted round and continue.

If `autoresearch.md` exists in the working directory, proposals execute through autoresearch.

## Examples

Install the plugin, plus autoresearch if you want to pair them:

```
/plugin install research-swarm@llm-plugins
/plugin install autoresearch@llm-plugins
```

The goal is free text. Say what to find out or improve and how a proposal gets tested; the swarm infers the rest and writes it into the charter, which it shows you before Round 1.

### Standalone

A question answered from data. The goal names the evidence and the replication, so the charter does not have to guess:

```
/research-swarm:start Find what predicts next-day churn in data/events.parquet. Test each hypothesis with a script on the 2025 rows and replicate on the 2026 holdout.
```

A diagnosis. A proposal here is a suspected cause, and it is supported when it yields a reproduction and a change that flips it:

```
/research-swarm:start Find the root cause of the intermittent failure in tests/integration/test_sync.py. It fails about 1 run in 20 on CI and never locally.
```

A literature question, where evidence is primary sources and nothing is executed:

```
/research-swarm:start Which approaches to incremental parsing would suit a language server for our grammar, and what does each cost? Evidence is primary sources only.
```

A design study, scored against criteria you fix up front:

```
/research-swarm:start Explore designs for the job queue's retry policy. Score each against: no duplicate delivery, bounded backlog under a 10 minute outage, and no new infrastructure.
```

### With autoresearch

Use the pairing when the target is measurable and the search space is wide, or when a plain autoresearch session has plateaued. The swarm chooses what to try; autoresearch implements, benchmarks, gates, and commits or reverts each attempt.

**Starting fresh.** In a repository with no autoresearch session, ask for the pairing in the goal:

```
/research-swarm:start Reduce parse time on the benchmark corpus using autoresearch. Tests must pass and no new dependencies.
```

The swarm first runs autoresearch's own setup (objectives and gates, an `autoresearch/<goal>-<date>` branch, the `autoresearch.sh` harness, a baseline run), then excludes `research-swarm/` from git locally, then starts its rounds. Each proposal it selects becomes one `experiment-runner` run.

**Widening an existing session.** In a directory that already has `autoresearch.md`, the pairing is automatic. The swarm picks up the current frontier and carries on from it:

```
/research-swarm:start Widen the search on this session. The last ten runs were all discards.
```

**Handing back.** At shutdown the swarm writes its best unexecuted proposals into `autoresearch.ideas.md`, so a plain autoresearch session can continue from them:

```
/autoresearch:start 60
```

Which to reach for:

| Situation | Use |
|-----------|-----|
| Measurable target, and each run suggests the next thing to try | `autoresearch` alone |
| Measurable target, but runs have stopped improving or the space of approaches is wide | `research-swarm` with `autoresearch` |
| No benchmark: a question, a diagnosis, a design space | `research-swarm` alone |

### Budgets and steering

State budget limits in the goal. Anything unstated takes the defaults listed under [Cost](#cost):

```
/research-swarm:start Reduce parse time on the benchmark corpus using autoresearch. Use 2 islands, stop after 3 rounds, and let me approve the charter before Round 1.
```

Resume a session by running the command again in the same directory. A goal given on resume steers the next round; it does not start a new session:

```
/research-swarm:start
/research-swarm:start Spend the next round on the cache cells and give the data-layout island a new lens.
```

### What you get back

After each round the controller prints a summary in this form:

```
Round 3: 14 proposed, 9 executed | 3 supported -> 2 survived -> 1 frozen | coverage 11/16 | calibration rho=0.41 (n=24)
  frozen r3-B-2 "Arena-allocate AST nodes" [layout/parser]
```

Frozen findings accumulate in `research-swarm/findings.md`, each with its claim, the conditions it was tested under, its evidence, and the attacks it survived. To inspect a session yourself, run the state script from the installed plugin:

```bash
uv run --no-project "<plugin dir>/skills/run-swarm/scripts/swarm_state.py" --dir research-swarm status
```

## How a Round Works

| Step | Who | What happens |
|------|-----|--------------|
| Diverge | `ideator` x N per island | Each ideator gets a different operator (island lens, far-field analogy, inverted assumption, unexplored cell, evolve a prior finding), searches prior art for its angle, and writes pre-registered proposals: hypothesis, prediction, falsifier, method. |
| Converge | `curator`, `judge` | The curator merges duplicates and files each proposal in a coverage cell. Judges decide pairwise matchups; Elo ratings accumulate across rounds. The controller selects the top-rated proposals plus the best proposal from each unexplored cell. |
| Execute | executor | Each selected proposal is tested, cheapest decisive check first. Outcome: supported, refuted, or inconclusive. |
| Attack | `adversary`, executor | Every supported result is attacked (reproduction, noise, alternative explanations, ablation, leakage, scope). Survivors are independently replicated. Only replicated results are frozen. |
| Learn | `curator`, `scout` | Frozen findings are stated formally with evidence. Dead ends and recurring critiques are distilled into a 40-line lessons file that every later ideator and judge reads. A scout reviews each new finding for novelty or mechanism. |
| Adapt | controller | Judge calibration tunes how much effort goes into ranking. Stagnant islands restart under a new lens. Findings migrate between islands. |

## Design Choices

- **Islands.** Several independent idea pools, each with its own lens and tournament, so that consensus in one cannot rank another's ideas out of existence. Borrowed from FunSearch and AlphaEvolve; stagnant islands are reset on lack of progress, not on score, because a swarm runs tens of evaluations per round where those systems run millions.
- **A coverage grid.** Two charter-defined axes make "have we looked everywhere?" a number. Unexplored cells get reserved execution slots.
- **Pairwise ranking.** Comparing two proposals is more reliable than scoring one. The tournament is modelled on the AI co-scientist's.
- **Calibrated judges.** The swarm measures whether its judges' rankings predict executed outcomes, and cuts the ranking budget when they do not.
- **Pre-registration.** A proposal's prediction and falsifier are fixed before execution, so a result cannot be reinterpreted into a success.
- **Three gates before a result counts.** Supported by the executor, survived an adversary, reproduced by a third agent.

## Generic by Charter

The loop is the same for every goal. The session charter confines what varies to three decisions: who executes a proposal, what counts as evidence, and how a result is replicated. Evidence standards are provided for measured optimization, empirical questions on data, diagnosis, literature questions, formal claims, and design studies. Any agent that takes one proposal and returns `supported`, `refuted` or `inconclusive` with re-checkable evidence can be the executor.

## With autoresearch

The swarm decides what to try; `autoresearch:experiment-runner` and `autoresearch_eval.py` still implement, measure, gate, and commit or revert each attempt. Requires autoresearch 0.4.0 or later.

- Experiments run one at a time. Runners share one working tree, one log, and one machine's benchmark noise. The swarm's parallelism is in review, ideation, judging and attack.
- Swarm state is excluded from git locally (`.git/info/exclude`), because autoresearch's `git clean -fd` on a discarded experiment would otherwise delete it.
- Kept commits are re-measured against their parent before they are frozen. A kept commit that fails replication triggers a new autoresearch segment with a wider noise margin, so a phantom win cannot block real ones.

## Session Files

All under `research-swarm/` in the working directory:

| File | Purpose |
|------|---------|
| `charter.md` | Goal, executor, evidence standard, coverage axes, island lenses, budget |
| `swarm.jsonl` | Append-only event log; canonical session state |
| `findings.md` | Frozen findings, formally stated with evidence and grade |
| `lessons.md` | Dead ends, recurring critiques, open questions (at most 40 lines) |
| `rounds/00/` | Core literature review |
| `rounds/<NN>/` | That round's proposals, pool, matchups, results, reviews and closing reviews |

The swarm does not commit these files.

## Cost

A round at the default budget (3 islands, 3 ideators each, 3 executions each) dispatches about 29 agents. Budgets are set in the charter; the default stop is 5 rounds.

## Components

### Command: `start`

Entry point. Detects new vs resume and invokes the `run-swarm` skill.

### Skill: `run-swarm`

The controller: framing, the round loop, adaptation, shutdown, and resume.

### Agents

- **`scout`** -- Literature and prior-art review: the core review that frames a session, and the closing novelty or mechanism review of each frozen finding.
- **`ideator`** -- Generates pre-registered proposals under one assigned lens and operator.
- **`curator`** -- Consolidates proposals into a deduplicated pool; formalizes findings and distils lessons.
- **`judge`** -- Decides pairwise matchups for the tournament.
- **`investigator`** -- The default executor, and the replicator.
- **`adversary`** -- Tries to break a supported result.

### Sub-Skills (internal)

- **`swarm-charter`** -- Executor contract, evidence standards by goal type, axes, lenses, budgets, charter template.
- **`swarm-state`** -- State script commands, proposal lifecycle, and how to read `status`.
- **`autoresearch-adapter`** -- Setup, result mapping, re-measurement and recovery when executing through autoresearch.

### Script: `swarm_state.py`

Standard-library Python, event-sourced: each command validates a batch of events against the replayed log and appends it; every view is a pure function of the log. Tests: `uv run --no-project python -m unittest test_swarm_state` from `skills/run-swarm/scripts/`.
