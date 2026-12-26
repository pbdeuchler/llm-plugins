# llm-plugins

Plugins for Claude Code, Codex, and Google Antigravity covering design, implementation, and development workflows. Largely stolen from [ed3d-plugins](https://github.com/ed3dai/ed3d-plugins), [ToB](https://github.com/trailofbits/skills), [davebcn87](https://github.com/davebcn87/pi-autoresearch) and ever so slightly modified.

## Plugins

### autoresearch

Autonomous single- or multi-objective experiment loop for any measurable target. Supports scalar running-best optimization as well as multi-objective epsilon-Pareto frontiers with hard metric guardrails (`min`/`max` bounds). Each experiment runs in an isolated subagent to keep controller context clean, while a deterministic stdlib evaluator (`autoresearch_eval.py`) handles benchmark timeouts, gate checks, drift-free Pareto dominance, per-objective MAD confidence scoring, JSONL persistence, and safe git state transitions.

```
/autoresearch:start [duration-minutes]
```

### research-swarm

Island-model agent swarm for exhausting a search space around a research question, an optimization target, or an open-ended goal. Each round, scouts review the literature, ideators generate proposals under deliberately different lenses, a pairwise Elo tournament ranks them, a portfolio (top-rated plus unexplored cells) is executed, adversaries attack every supported result, and only what replicates is frozen. A deterministic stdlib state script (`swarm_state.py`) tracks the proposal lifecycle, coverage, judge calibration, island stagnation, and saturation. Executes proposals through `autoresearch` when paired with it, or through its own general-purpose investigator.

```
/research-swarm:start [goal]
```

### blank-slate-review

Multi-perspective engineering review of any codebase -- or a scoped subset -- from a single command. A scout maps the structure, then a panel of staff engineers reviews sampled files across seven dimensions (correctness, consistency, simplicity, design principles, idiomatic usage, security, test quality) and returns severity-classified findings with holistic remediation prose. For large codebases, files are partitioned by module and reviewed in parallel.

```
/blank-slate-review:start [scope]
```

### quick-plan

Tightly scoped implementation planning with a panel of specialist engineer subagents. Creates plans of 5 steps or fewer, each roughly one story point, ready to hand off to an implementer. Five specialist agents (systems performance, distributed systems, security, infra ops, product lead) evaluate approaches from their domain at specific process steps.

```
/quick-plan:start [basic prompt]
```

### one-shot

Executes an implementation plan end-to-end in a single session: creates a branch, implements each step with TDD, runs per-step code review (fixing all severity levels), performs a holistic final review via the `house-style:holistic-review` skill (with optional dueling-model review via Codex), and opens a PR. Rejects plans too large or vague to complete in 5 steps at a high quality bar. Requires the `house-style` plugin for the final review step.

```
/one-shot:start <absolute-plan-file-path> [seed-commitish]
```

### house-rules

Behavioral guardrails distilled from a corpus of ~566 prior Claude Code and Codex sessions. Each skill and hook maps to a specific recurring user-correction pattern -- co-author trailers, scope creep, unverified UI changes, ignoring referenced implementations, code in analysis turns, missing tests, etc. Hooks (Claude Code) enforce the deterministic ones; skills (cross-compatible) cover the judgment calls. Ships an `AGENTS.md` template and `default.rules` snippet so Codex gets the same defaults.

```
/plugin install house-rules@llm-plugins
```

### house-style

Opinionated development guides covering coding patterns, testing strategies, database access, and technical writing. Skills activate automatically when relevant -- defense in depth, property-based testing, PostgreSQL conventions, and more. Includes `holistic-review`: a multi-persona staff engineer panel that reviews a completed implementation against its plan (or reconstructed intent) across seven dimensions, with mandatory mutation testing to prove the tests catch real breakage.

```
/plugin install house-style@llm-plugins
```

### tooling

Reference skills and hooks for developer tools: `ast-grep` for structural code search and transformation, `qmd` for searching markdown knowledge bases, and `uv`/`uvx` for Python execution and package management. Loaded automatically when relevant tool usage is detected.

```
/plugin install tooling@llm-plugins
```

## Installation

### Claude Code

Add the marketplace and install plugins:

```bash
/plugin marketplace add https://github.com/pbdeuchler/llm-plugins.git
```

```bash
/plugin install autoresearch@llm-plugins
/plugin install blank-slate-review@llm-plugins
/plugin install house-rules@llm-plugins
/plugin install house-style@llm-plugins
/plugin install one-shot@llm-plugins
/plugin install quick-plan@llm-plugins
/plugin install research-swarm@llm-plugins
/plugin install tooling@llm-plugins
```

### Codex

Add the repo marketplace (`.agents/plugins/marketplace.json`) and install plugins:

```bash
codex plugin marketplace add pbdeuchler/llm-plugins
codex plugin add autoresearch@llm-plugins
codex plugin add blank-slate-review@llm-plugins
codex plugin add house-rules@llm-plugins
codex plugin add house-style@llm-plugins
codex plugin add one-shot@llm-plugins
codex plugin add quick-plan@llm-plugins
codex plugin add research-swarm@llm-plugins
codex plugin add tooling@llm-plugins
```

### Google Antigravity

Install any plugin directly from a local checkout:

```bash
agy plugin install ./plugins/autoresearch
agy plugin install ./plugins/blank-slate-review
agy plugin install ./plugins/house-rules
agy plugin install ./plugins/house-style
agy plugin install ./plugins/one-shot
agy plugin install ./plugins/quick-plan
agy plugin install ./plugins/research-swarm
agy plugin install ./plugins/tooling
```

Or inherit all plugins from a local checkout in your project's `.agents/plugins.json` (or `~/.gemini/config/plugins.json`):

```json
{
  "inherits": [
    { "path": "/path/to/llm-plugins/.agents/plugins.json" }
  ]
}
```
