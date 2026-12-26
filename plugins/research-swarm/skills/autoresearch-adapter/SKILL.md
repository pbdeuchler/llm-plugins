---
name: autoresearch-adapter
description: Use when a research swarm executes its proposals through autoresearch - session setup, protecting swarm state from autoresearch's git resets, mapping experiment-runner results onto swarm outcomes, re-measuring kept commits, and recovering from a win that fails replication.
user-invocable: false
---

# Autoresearch Adapter

Autoresearch is a serial hill-climber: one controller picks the next hypothesis from what it has just seen. Under this adapter the swarm replaces that choice. The swarm decides what to try; `autoresearch:experiment-runner` and `autoresearch_eval.py` still implement, measure, gate, and commit or revert each attempt.

Requires the `autoresearch` plugin at 0.4.0 or later.

## Setup

1. **Autoresearch session.** If `autoresearch.md` is absent, invoke `autoresearch:autoresearch-create` and complete its **Phase 1 only**: gather objectives and gates, branch, write the harness, `init`, run the baseline. Do not enter its Phase 2 loop. If `autoresearch.md` exists, run its `status` to pick up the frontier.

2. **Protect swarm state before the first runner.** Autoresearch stages with `git add -A` on a keep and runs `git reset --hard` plus `git clean -fd` on a discard. An untracked `research-swarm/` directory would be committed into experiment commits by the first and deleted by the second. Exclude it locally:

   ```bash
   mkdir -p research-swarm
   echo "research-swarm/" >> "$(git rev-parse --git-path info/exclude)"
   git check-ignore -q research-swarm/swarm.jsonl && echo "swarm state protected"
   ```

   Do not proceed until the check prints. The exclude lives in the repository's local git metadata, so it changes no tracked file.

3. **Charter values.**

   - **Executor**: `autoresearch:experiment-runner`, `parallelExecution: false`. Runners share one working tree, one `autoresearch.jsonl`, and one machine's worth of benchmark noise.
   - **Evidence**: autoresearch run number and commit. **Score**: the lead objective.
   - **Noise floor**: the objective's `epsilon` and MAD from autoresearch `status`.
   - **Replication recipe**: interleaved re-measurement (below). **Closing brief**: `mechanism`.
   - **Scope / Off Limits**: copy from `autoresearch.md`.
   - Honor `maxDurationMinutes` and `maxIterations` from `autoresearch.config.json` as swarm stop conditions too.

Islands isolate idea pools and rankings, not code. With one objective the frontier holds a single commit, so every island builds on the same parent and a win on one island immediately benefits the rest. In Pareto mode an island may adopt one frontier commit as its usual parent.

## Executing a Proposal

Dispatch the runner with the dispatch block from `autoresearch:autoresearch-create` Step 4. Fill **Hypothesis** from the proposal's `hypothesis` and `method`, and include its `prediction` and `falsifier`. Choose the parent commit by that skill's Step 3 rules.

Map the runner's `result` block onto a swarm outcome:

| Runner `status` | Swarm outcome | Notes |
|-----------------|---------------|-------|
| `keep` | `supported` | `--score <metric> --evidence "run <N> commit <sha>"` |
| `discard` | `refuted` | `--note` from `asi` |
| `checks_failed` | `refuted` if the gate violation is intrinsic to the idea, else `inconclusive` | |
| `crash` | `inconclusive` | |

A `keep` whose `confidence` is below 1.0 is still `supported`, but tell the adversary: noise is the first attack to try.

## Attacking a Kept Commit

The adversary works read-only on `git show <sha>` and must not modify the tree or call `record`. Point it at the failure modes specific to benchmark optimization:

- The diff special-cases the benchmark workload, caches its answer, or skips work the real workload needs.
- The diff touches the harness, the checks, or anything off limits.
- The improvement is within the noise floor.
- A diagnostic metric moved the wrong way and the objective hid it.

## Replicating a Survivor

Dispatch an `investigator` under brief `replicate` with this recipe. It uses `bench` only, never `record`, so nothing is logged or committed:

```bash
# alternate parent and kept commit, three measurements each
uv run --no-project "<eval_script>" checkout --working-dir "<working_dir>" --commit "<parent_sha>"
uv run --no-project "<eval_script>" bench    --working-dir "<working_dir>" --timeout "<timeout>"
uv run --no-project "<eval_script>" checkout --working-dir "<working_dir>" --commit "<kept_sha>"
uv run --no-project "<eval_script>" bench    --working-dir "<working_dir>" --timeout "<timeout>"
```

Read the objective from each `metrics:` line. The result replicates when the kept commit's median beats the parent's by more than `epsilon` and the two sets of measurements do not overlap. The investigator must finish with `checkout` back to the commit that was `HEAD` when it started.

Run replications one at a time, with no runner active.

## When a Kept Commit Fails Review or Replication

`advance --to killed` removes the result from the swarm, but the commit is still on autoresearch's frontier, where it raises the bar every later experiment has to clear. A phantom win will cause real improvements to be discarded.

1. `checkout` the last frontier commit that did replicate (or the baseline).
2. Start a new autoresearch segment with a wider margin: re-run `init` with the same objectives and `epsilon` at least twice the spread seen during replication. A new `init` starts a fresh segment with its own baseline and frontier.
3. Dispatch a baseline run.
4. Have the curator record in `lessons.md` that the noise floor was mis-set, and update the charter's noise floor.

If the kill was for gaming the benchmark rather than noise, fix the harness or checks in that new segment so the same trick fails a gate.

## Shutdown

1. Write the three best unexecuted proposals per island into `autoresearch.ideas.md`, so a later plain autoresearch session can pick them up.
2. Follow `autoresearch:autoresearch-create` Phase 3 for autoresearch's own shutdown.
3. Report frozen findings with their commits alongside the autoresearch frontier.
