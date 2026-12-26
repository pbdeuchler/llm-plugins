# Changelog

## [research-swarm] 0.1.0

New plugin: an island-model agent swarm that works a search space round by round, standalone or in front of autoresearch.

**New:**

- Command `start` and skill `run-swarm` - the round loop: core literature review, lens-assigned ideation, consolidation, pairwise tournament, portfolio selection, execution, adversarial review, replication, and learning, repeated until the budget runs out or the search space saturates.
- Agents `scout`, `ideator`, `curator`, `judge`, `investigator`, and `adversary`.
- `swarm_state.py` - event-sourced stdlib state script: proposal lifecycle, per-island Elo, coverage grid with per-cell elites, judge calibration against executed outcomes, island stagnation, and saturation.
- Skill `swarm-charter` - executor contract and evidence standards by goal type, so the same loop serves measured optimization, data questions, literature questions, formal claims, diagnosis, and design studies.
- Skill `autoresearch-adapter` - executes proposals through `autoresearch:experiment-runner` (autoresearch >= 0.4.0), protects swarm state from autoresearch's git resets, re-measures kept commits, and recovers from wins that fail replication.

## [autoresearch] 0.4.1, [blank-slate-review] 0.1.4, [house-rules] 0.2.1, [house-style] 2.1.1, [one-shot] 0.5.2, [quick-plan] 0.1.4, [tooling] 0.3.2

Add Google Antigravity plugin compatibility and bring Claude Code and Codex manifests and structure up to current specifications.

**New:**

- `.antigravity-plugin/plugin.json` manifests for all 7 plugins (conforming to `https://antigravity.google/schemas/v1/plugin.json`).
- `.agents/plugins/marketplace.json` repo marketplace for Codex.
- `.agents/plugins.json` discovery manifest for Antigravity.
- `plugins/tooling/hooks.json` for Antigravity `PreToolUse` (`run_command`) hook support, with `prefer-uv.py` handling both Claude Code/Codex and Antigravity payloads.

**Changed:**

- Added `displayName` and `author.url` to `.claude-plugin/plugin.json` manifests and `.claude-plugin/marketplace.json`, normalized `repository` URLs, and removed the dead 404 `$schema` link from `.claude-plugin/marketplace.json`.
- Extended `plugins/house-rules/hooks/flag-pattern-comments.py` to handle Codex `apply_patch` `PostToolUse` payloads alongside Claude Code `Write`/`Edit`/`MultiEdit`.
- Synced `keywords` across Claude Code, Codex, and Antigravity manifests.
- Updated `CLAUDE.md` and `README.md` with multi-harness installation and version-sync conventions.

**Fixed:**

- Fixed broken GitHub `homepage` URLs (missing `/tree/master/`) in 6 `.claude-plugin/plugin.json` manifests.
- Fixed `plugins/one-shot/skills/execute-one-shot/SKILL.md` frontmatter `name` mismatch (`executing-one-shot` -> `execute-one-shot`) so it matches its directory name and command invocation.
- Trimmed `plugins/house-style/.codex-plugin/plugin.json` `interface.defaultPrompt` from 4 entries to 3 (Codex maximum).
- Removed plugin-root `CLAUDE.md` files in `house-rules` and `house-style` (which caused `claude plugin validate --strict` failures) and the empty `plugins/house-style/agents/.keep` directory.
- Removed leftover empty `PreToolUse` array from `plugins/house-rules/hooks/hooks.json` and set executable permissions (`0755`) on `plugins/tooling/hooks/prefer-uv.py`.

## [autoresearch] 0.4.0

Multi-objective epsilon-Pareto optimization, three-tier signal gating, and deterministic evaluation tooling.

**New:**

- Skill `pareto-evaluation` - three-tier signal taxonomy (hard gates and metric `min`/`max` bounds, 1-4 active objectives with additive `epsilon` noise margins, optional blind rubric judge, and diagnostic monitors), dimensionality discipline, drift-free epsilon-Pareto dominance, and strategic frontier parent selection.
- Deterministic stdlib CLI `autoresearch_eval.py` (`init`, `bench`, `record`, `checkout`, `status`) + test suite (`test_autoresearch_eval.py`) - handles process-group benchmark timeouts, log capture, gate validation, Pareto dominance, per-objective MAD confidence, `autoresearch.frontier.json` sync, and `refs/autoresearch/keep/<sha>` git ref anchoring so non-linear frontier commits survive `git gc`.

**Changed:**

- `autoresearch-create` and `experiment-runner` delegate evaluation, JSONL updates, and git state transitions to `autoresearch_eval.py`, keeping benchmark logs out of subagent context and supporting non-linear branching across Pareto frontier commits while remaining backwards-compatible with 1-objective sessions.
- `confidence-scoring` supports negative and zero finite metric values (excluding crashed/gate-failed runs rather than `<= 0` values) and computes MAD confidence per objective.

**Fixed:**

- Fixed `experiment-runner` comparing against initial baseline rather than running best / current frontier, which previously allowed regressions above baseline to be committed as `keep`.
- Replaced `git stash push` revert flow with temp-dir backup + `git reset --hard` + `git clean -fd`, fixing silent log loss when optional session files (`autoresearch.checks.sh`, `autoresearch.ideas.md`) were absent and preventing accidental `git stash pop` of unrelated user stashes.

## [autoresearch] 0.3.3, [blank-slate-review] 0.1.3, [one-shot] 0.5.1, [quick-plan] 0.1.3

Remove model-specific pins and wording.

**Changed:**

- Agents no longer set `model:` in frontmatter; they inherit the session model.
- blank-slate-review scout dispatches to `general-purpose` instead of a model-named agent type.

## [house-style] 2.1.0

Extract the one-shot holistic reviewer into a standalone skill.

**New:**

- Skill `holistic-review` - the multi-persona staff engineer panel review, lifted from the `one-shot:holistic-reviewer` agent. Works without an implementation plan (reconstructs intent from PR/commits, with lowered adherence confidence), auto-detects the base branch (origin/HEAD, else `main`/`master`), and hardens the break-the-tests step into a mandatory mutation protocol: green baseline first, predicted-vs-actual failure tracking, immediate revert of every mutation, and a Mutation Results table in the output contract.

## [one-shot] 0.5.0

Delegate the holistic review methodology to house-style.

**Changed:**

- Skill `holistic-review` now routes to the `house-style:holistic-review` skill (via codex:rescue or a general-purpose subagent). The `house-style` plugin (>= 2.1.0) is now required for the final review step.

**Removed:**

- Agent `holistic-reviewer` - moved to house-style as the `holistic-review` skill.

## [tooling] 0.3.1

Add a Codex (`.codex-plugin`) manifest so the plugin installs on Codex as well as Claude Code.

## [one-shot] 0.4.15

Add a Codex (`.codex-plugin`) manifest so the plugin installs on Codex as well as Claude Code.

## [autoresearch] 0.3.2

Add a Codex (`.codex-plugin`) manifest so the plugin installs on Codex as well as Claude Code.

## [quick-plan] 0.1.2

Add a Codex (`.codex-plugin`) manifest so the plugin installs on Codex as well as Claude Code.

## [blank-slate-review] 0.1.2

Add a Codex (`.codex-plugin`) manifest so the plugin installs on Codex as well as Claude Code.

## [house-style] 1.1.0

Two paired GitHub-issue skills, plus a Codex manifest so the plugin installs on Codex as well as Claude Code.

**New:**

- Skill `authoring-issues` - mandates exploring the relevant code before writing, reasoning any proposed solution, and structuring the issue (summary, what/why, references, nuances, open questions, acceptance criteria). Adds professionalism and no-sensitive-info discipline for public repos.
- Skill `issue-hygiene` - mechanical pass over title accuracy, labels/assignees/milestone, and valid markdown via the `gh` CLI; does not judge content quality.
- `.codex-plugin/plugin.json` exposing `./skills/` to Codex (previously Claude Code only).

## [house-rules] 0.2.0

**Removed:**

- Hook (Claude Code) `correction-and-reference-signal` and its `UserPromptSubmit` registration.

## [tooling] 0.3.0

Enforce uv/uvx over direct python/pip/pipx/venv calls when uv is installed.

**New:**

- Skill `howto-uv` - command mappings from `python`/`pip`/`pipx`/`venv` to `uv run`/`uv pip`/`uvx`/`uv venv`, with rationale and exceptions
- Hook (Claude Code) `prefer-uv` - PreToolUse on Bash; denies direct python/pip/pipx/venv invocations and returns the uv equivalent, but only when `uv` is on PATH. Allows `python --version` probes, `uv run`/`uvx` calls, and incidental "python" mentions in arguments or strings

## [house-rules] 0.1.0

Initial release of the house-rules plugin. Distills recurring user-correction patterns mined from ~566 prior Claude Code and Codex sessions into reusable skills and Claude Code hooks.

**New:**

- Plugin scaffold (`plugins/house-rules/`) with cross-compatible `.claude-plugin/` and `.codex-plugin/` manifests
- Hooks (Claude Code): `strip-claude-coauthor` (deny commits crediting Claude/Anthropic/Codex as co-author), `gate-git-write-ops` (ask before commit/push unless the latest user message contains a commit/push verb), `flag-pattern-comments` (warn when edits add leading `// pattern:` / `// note:` annotations), `correction-and-reference-signal` (inject reminder when user shares a URL near "use/see/read" or shouts/repeats a correction)
- Skills (Claude Code + Codex): `no-claude-coauthor`, `lift-the-reference`, `minimal-edit-scope`, `verify-ui-changes`, `tests-or-not-done`, `respect-analysis-mode`, `respect-output-mode`, `root-cause-not-symptom`, `domain-checkpoint`, `checkpoint-plan-frequently`
- `templates/AGENTS.md` - drop-in for `~/.codex/AGENTS.md` so Codex sessions get the same defaults Claude Code gets from `~/.claude/CLAUDE.md`
- `templates/codex-rules.md` + `codex-rules.snippet` - recommended `prefix_rule(...)` additions for `~/.codex/rules/default.rules`, closing the structural gap (currently the file allows essentially only `cargo test`)

## [one-shot] 0.4.8

Holistic reviewer overhaul and context management improvements.

**New:**

- `holistic-review` skill that routes to `codex:rescue` for dueling-model review when available, falling back to a direct subagent
- Multi-persona holistic reviewer: panel of staff engineers (systems, distributed systems, security, infra ops, product) that discuss findings from different perspectives
- Tests-first review methodology: reviewer reads tests before implementation code to assess coverage and falsify assumptions
- Mandatory context compaction after each step's code review — prunes context no longer needed for remaining work

**Changed:**

- Implementation steps are now ordered for optimal context management (foundational pieces first, independent work early)
- Holistic reviewer now reviews across seven dimensions (added test coverage) instead of six
- Removed redundant final review from `execute-one-shot` skill — holistic review is now handled by the `holistic-review` skill invoked from the command
- PR description quality is now explicitly enforced with troubleshooting guidance for common errors

## [autoresearch] 0.3.1

**Fixed:**

- Formatting cleanup in `autoresearch-create` skill (whitespace, JSON readability)

## [blank-slate-review] 0.1.1

**Fixed:**

- Minor post-release fixes

## [quick-plan] 0.1.1

**Fixed:**

- Minor post-release fixes

## [one-shot] 0.4.0

Use codex for holistic reviewer

**New:**

- Uses the `/codex:rescue` command along with the `holistic-reviewer` agent to get a true clean room review via dueling models

## [blank-slate-review] 0.1.0

Initial release of the blank-slate-review plugin.

**New:**

- `/blank-slate-review:start` command -- validates optional scope and launches the review pipeline
- `execute-review` skill -- orchestrates scout, file sampling, fan-out decision, and reviewer dispatch
- `codebase-reviewer` agent -- multi-persona panel with seven analysis dimensions, four severity levels, and holistic remediation synthesis

## [quick-plan] 0.1.0

Initial release of the quick-plan plugin.

**New:**

- `/quick-plan:start` command -- creates a branch, picks a plan file location, and launches the planning skill
- `devise-a-plan` skill -- structured 9-step planning process with specialist subagent dispatch
- `systems-performance` agent -- evaluates approaches for hot path efficiency, allocation pressure, and resource usage
- `distributed-systems` agent -- investigates codebase structure and evaluates cross-boundary interactions
- `security-engineer` agent -- evaluates threat surface changes, trust boundaries, and escalation paths
- `infra-operations` agent -- evaluates deployment impact, rollback safety, and observability gaps
- `product-lead` agent -- evaluates strategic fit, scope, and future flexibility

## [autoresearch] 0.2.0

**New:**

- `/autoresearch` command - start or resume experiment sessions with optional duration limit (`/autoresearch 60` for a 60-minute session)
- `maxDurationMinutes` config field - wall clock time limit for sessions, useful as a plan quota budget proxy
- Graceful shutdown procedure - clean state commit and summary when time/iteration limits are reached
- `plugin.json` for proper plugin registration

**Changed:**

- Loop rules now check stop conditions (time, iterations) before each experiment
- "What's Been Tried" section in autoresearch.md gets updated on shutdown

## [tooling] 0.2.0

**New:**

- `howto-qmd` skill - local semantic search for markdown knowledge bases with keyword, vector, and hybrid search modes

## [tooling] 0.1.0

Initial release of the tooling plugin.

**New:**

- `howto-ast-grep` skill - structural code search and rewriting with ast-grep CLI patterns, metavariable syntax, and language-specific examples

## [house-style] 2.0.0

**Changed:**

- Completely rewrite `coding-effectively`
- Remove `howto-function-core-imperative-shell`
