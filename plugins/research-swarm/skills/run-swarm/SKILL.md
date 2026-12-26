---
name: run-swarm
description: Run a research swarm - an island-model diverge/converge loop that exhausts a search space around a research question, optimization target, or open-ended goal. Fans out literature review and lens-assigned ideation, ranks proposals by pairwise tournament, executes a portfolio, attacks the results adversarially, freezes what replicates, and repeats. Use when asked to "run a research swarm", "swarm this", "exhaust the search space for X", or to drive autoresearch with a wider hypothesis search.
---

# Research Swarm

Round after round: review what is known, generate deliberately spread-out proposals, rank them, execute a portfolio, attack the results, freeze what replicates, learn, repeat. The loop stops when its budget runs out or when the search space stops yielding anything new.

**Architecture:**

- **Main thread = controller.** Decides what each round does, dispatches agents, records state. Never generates proposals, judges them, executes them, or reviews results itself.
- **Agents = the swarm.** `scout` (literature), `ideator` (proposals), `curator` (archive), `judge` (ranking), `adversary` (attack), and an **executor** named by the charter: `investigator` by default, `autoresearch:experiment-runner` under the autoresearch adapter.
- **`scripts/swarm_state.py` = deterministic state.** Proposal lifecycle, per-island Elo, coverage, judge calibration, stagnation. The controller is its only writer.

Resolve `<state_script>` once from this skill's base directory: `<skill_base_dir>/scripts/swarm_state.py`. Invoke it as `uv run --no-project "<state_script>" --dir "<swarm_dir>" <command> ...` (falling back to `python3` only if `uv` is not on `PATH`). `<swarm_dir>` is `research-swarm/` in the working directory.

If a plugin agent type is unavailable in the current harness, dispatch `general-purpose` and include that agent file's workflow in the prompt.

## Sub-Skills (Reference)

- **`research-swarm:swarm-charter`** -- Framing a session: executor contract, evidence standards by goal type, coverage axes, island lenses, budgets, charter template. Read before Phase 0.
- **`research-swarm:swarm-state`** -- State script commands, proposal lifecycle, and how to read `status`. Read before Phase 0.
- **`research-swarm:autoresearch-adapter`** -- Running the swarm in front of an autoresearch session. Read only when the executor is autoresearch.

## Context Discipline

- Agents write their full output to files under `<swarm_dir>/rounds/<NN>/` and return a short fenced block. Pass paths between agents; never paste one agent's output into another's prompt, and never read the files yourself unless a block is missing or malformed.
- Dispatch every independent agent of a step in a single message so they run in parallel.
- Your memory across rounds is `status`, `lessons.md` and `findings.md`. Anything you want to survive compaction goes into one of them.

## Phase 0: Frame (once)

If `<swarm_dir>/charter.md` exists, go to **Resuming**.

1. **Gather** the goal, how a proposal gets tested (the executor), what counts as evidence, and the budget. Infer what you can from the request and the working directory; ask only for what you cannot infer. If `autoresearch.md` exists here, or the user asked to pair with autoresearch, load `research-swarm:autoresearch-adapter` and follow its setup now.
2. **Core literature review.** Dispatch 2-4 scouts in parallel, each on a distinct sub-question of the goal (state of the art, known dead ends, measurement pitfalls, adjacent fields):

   ```
   <invoke name="Agent">
   <parameter name="subagent_type">research-swarm:scout</parameter>
   <parameter name="description">Core review: {sub-question}</parameter>
   <parameter name="prompt">
   - **Brief**: core
   - **Goal**: {goal}
   - **Question**: {sub-question}
   - **Output path**: {swarm_dir}/rounds/00/literature-{n}.md
   </parameter>
   </invoke>
   ```

3. **Write `charter.md`** from the digests, following `research-swarm:swarm-charter`: evidence standard, coverage axes, islands with lenses, budgets.
4. **Initialize**: write the config JSON and run `init --file <config>`. Create empty `lessons.md` and `findings.md` so that every later agent's context paths resolve.
5. **Show the user** the goal, executor, axes grid, island lenses, and the estimated agents per round. Start Round 1 without waiting, unless the user asked to approve the charter first.

## Phase 1: Round Loop

**CONTINUE AUTONOMOUSLY UNTIL A STOP CONDITION OR USER INTERRUPT.** Never pause to ask "should I continue?".

### Step 1: Check Stop Conditions, Open the Round

Run `status`. Go to **Phase 2** if `maxRounds` or `maxDurationMinutes` from the charter is reached, or if status reports `saturated: yes`. Otherwise run `round`.

### Step 2: Diverge

Dispatch `ideatorsPerIsland` ideators for every island, all in one message. No two ideators on an island get the same operator and parameter:

- **Round 1**: `lens`, plus `far-field` (a field from the scouts' adjacent-fields lists) and `invert`.
- **Later rounds**: always one `evolve` over that island's frozen findings and near-misses; one `empty-cell` per island while status lists unexplored cells; fill the rest with `far-field` and `invert`.

```
<invoke name="Agent">
<parameter name="subagent_type">research-swarm:ideator</parameter>
<parameter name="description">Ideate {island}: {operator}</parameter>
<parameter name="prompt">
- **Goal**: {goal}
- **Island and lens**: {island} -- {lens}
- **Operator**: {operator} -- {parameter: field, assumption, cell, or parent ids}
- **Count**: {proposalsPerIdeator}
- **Axes**: {axes}
- **Context paths**: {swarm_dir}/charter.md, {swarm_dir}/lessons.md, {swarm_dir}/findings.md, {swarm_dir}/rounds/00/
- **Output path**: {swarm_dir}/rounds/{NN}/proposals/{island}-{n}.json
</parameter>
</invoke>
```

### Step 3: Converge

1. **Consolidate.** Dispatch one curator:

   ```
   <invoke name="Agent">
   <parameter name="subagent_type">research-swarm:curator</parameter>
   <parameter name="description">Consolidate round {NN} proposals</parameter>
   <parameter name="prompt">
   - **Brief**: consolidate
   - **Round**: {NN}
   - **Session directory**: {swarm_dir}
   - **Paths**: inputs {swarm_dir}/rounds/{NN}/proposals/*.json; output {swarm_dir}/rounds/{NN}/pool.json
   - **Status**: {status output}
   </parameter>
   </invoke>
   ```

   For each axis value under `new_cells`, run `extend --axis <axis> --value <value>`. Then `propose --file <pool.json>`.

2. **Rank.** For each island, save `pairs --island <id> --count <matchesPerIsland>` to `rounds/<NN>/matches/<id>-pairs.json`, then dispatch one judge per island in parallel:

   ```
   <invoke name="Agent">
   <parameter name="subagent_type">research-swarm:judge</parameter>
   <parameter name="description">Judge {island} matchups</parameter>
   <parameter name="prompt">
   - **Goal**: {goal}
   - **Pool path**: {swarm_dir}/rounds/*/pool.json
   - **Pairs path**: {swarm_dir}/rounds/{NN}/matches/{island}-pairs.json
   - **Lessons path**: {swarm_dir}/lessons.md
   - **Output path**: {swarm_dir}/rounds/{NN}/matches/{island}.json
   </parameter>
   </invoke>
   ```

   Record each with `match --file <output>`.

3. **Select.** For each island run `select --island <id> --exploit <n> --explore <m>`. Take the suggestion unless you have a concrete reason to deviate (a dependency between proposals, a cost the budget cannot bear); say the reason in the round summary. Record with `advance --id ... --to selected`.

### Step 4: Execute

Dispatch the charter's executor once per selected proposal: in parallel when the charter sets `parallelExecution: true`, otherwise one at a time. Default executor:

```
<invoke name="Agent">
<parameter name="subagent_type">research-swarm:investigator</parameter>
<parameter name="description">Execute {id}: {title}</parameter>
<parameter name="prompt">
- **Brief**: execute
- **Proposal**: {id, hypothesis, prediction, falsifier, method, assumptions -- copied from the pool}
- **Charter path**: {swarm_dir}/charter.md
- **Report path**: {swarm_dir}/rounds/{NN}/results/{id}.md
- **Working directory**: {working_dir} ({exclusive | shared: write only to the report path and scratch files})
</parameter>
</invoke>
```

After each `result` block: `advance --id <id> --to <outcome> [--score <n>] --evidence "<evidence>" --note "<learned>"`.

### Step 5: Attack

1. **Adversarial review.** One adversary per `supported` proposal, in parallel. If a second model family is reachable from this harness (for example a `codex:rescue` skill), route adversaries through it: a reviewer from the model that produced the result shares its blind spots.

   ```
   <invoke name="Agent">
   <parameter name="subagent_type">research-swarm:adversary</parameter>
   <parameter name="description">Attack {id}: {title}</parameter>
   <parameter name="prompt">
   - **Proposal**: {id, hypothesis, prediction, falsifier, assumptions}
   - **Result path**: {swarm_dir}/rounds/{NN}/results/{id}.md
   - **Charter path**: {swarm_dir}/charter.md
   - **Review path**: {swarm_dir}/rounds/{NN}/reviews/{id}.md
   - **Working directory**: {working_dir} ({may run commands | read only})
   </parameter>
   </invoke>
   ```

   Record with `advance --id <id> --to survived|killed --note "<reason>"`.

2. **Replicate.** For each `survived` proposal, dispatch a fresh executor under brief `replicate`, giving it the original result path and the report path `rounds/<NN>/results/<id>-replication.md`. It follows the charter's replication recipe. Supported: `advance --id <id> --to frozen --evidence "<replication path>"`. Otherwise: `advance --id <id> --to killed --note "failed replication"`.

3. **Re-challenge.** Every `challengeEvery` rounds, send one adversary at the oldest frozen finding that later proposals name as a parent. If it falls: `advance --id <id> --to overturned`.

### Step 6: Learn

1. Dispatch one curator with **Brief** `learn` (inputs: `rounds/<NN>/results/`, `rounds/<NN>/reviews/`, status; outputs: `findings.md`, `lessons.md`).
2. For each newly frozen finding, dispatch a scout under the charter's closing brief (`novelty` or `mechanism`), output `rounds/<NN>/closing-<id>.md`. Pass each digest's `opens_up` lines to next round's `evolve` ideators as parameters.
3. Print a round summary:

   ```
   Round 3: 14 proposed, 9 executed | 3 supported -> 2 survived -> 1 frozen | coverage 11/16 | calibration rho=0.41 (n=24)
     frozen r3-B-2 "Arena-allocate AST nodes" [layout/parser]
   ```

### Step 7: Adapt

Read `status` and adjust before the next round:

- **Judge calibration** (reported once enough proposals have been executed): below 0.2, the tournament is not predicting outcomes, so halve `matchesPerIsland` and move one `exploit` slot to `explore`. Above 0.5, the ranking is earning its cost; keep it.
- **Stagnant islands**: run `reset --island <id> --lens "<new lens>"`. Aim the new lens at unexplored cells or at an open question in `lessons.md`, and have the next curator record the retired lens as a dead end.
- **Migration**: every `migrateEvery` rounds, give each island's `evolve` ideator the other islands' frozen findings as parents.

Go to Step 1.

## Phase 2: Shutdown

1. Wait for in-flight agents; record their results.
2. Run `status`.
3. Print the final report: stop reason, rounds and elapsed time, every frozen finding with its claim, grade and evidence, coverage with the unexplored cells listed, judge calibration, and the three best unexecuted proposals per island.

Do not commit the session's files unless the user asked.

## Resuming

1. Read `charter.md` and `lessons.md`; run `status`.
2. Finish an interrupted round before opening a new one: `selected` proposals go to Step 4, `supported` and `survived` ones to Step 5.
3. Continue at Step 1.

## Rules

- **Only `frozen` results are findings.** Never report a `supported` or `survived` result to the user as established.
- **Pre-registration is binding.** A proposal's prediction and falsifier are fixed when it enters the pool. An executor that finds something else has found a new proposal, not confirmed the old one.
- **Never lower the bar to end a round with a result.** A round that freezes nothing is a normal round.
- **User messages mid-round**: let running agents finish, then fold the feedback into the next step.
