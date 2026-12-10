# house-rules

Behavioral guardrails distilled from a corpus of past corrections.

`house-rules` is the sister plugin to `house-style`. Where `house-style`
covers how code should be written, `house-rules` covers how the agent
should behave: when to verify UI changes, when to follow a referenced
implementation, and when tests are required before calling work done.

The skills and hooks here are not invented from priors - each one maps to
a specific, recurring user-correction pattern mined from prior sessions.

## What it ships

### Hooks (Claude Code + Codex)

| Hook | Event | What it does |
|---|---|---|
| `flag-pattern-comments` | PostToolUse / Write\|Edit (and Codex `apply_patch`) | Warns when an edit adds leading `// pattern:`, `// note:`, `// added:` annotation comments. |

### Skills (Claude Code + Codex + Antigravity)

| Skill | Triggers on |
|---|---|
| `lift-the-reference` | User gives URL/path + use/copy/adapt verb. |
| `verify-ui-changes` | Editing rendered UI / chart / dashboard / plot output. |
| `tests-or-not-done` | Modifying non-trivial code. |

## Installation

### Claude Code

```bash
/plugin install house-rules@llm-plugins
```

Hooks activate automatically. Skills become discoverable.

### Codex

```bash
codex plugin marketplace add pbdeuchler/llm-plugins
codex plugin add house-rules@llm-plugins
```

Skills become discoverable; bundled hooks require trust approval via `/hooks`.

### Google Antigravity

```bash
agy plugin install ./plugins/house-rules
```

## Versioning

Versions follow semver. Adding new skills or hooks is a minor bump;
breaking changes to existing skill/hook contracts are a major bump.

## Contributing

When you notice yourself giving the same feedback twice, add the
corresponding skill or hook here rather than restating it:

- Every new skill must point to a concrete pattern in prior sessions or
  a concrete future risk. Do not add a skill "just in case".
- Keep skills ASCII-clean (`->`, `"`, `'` - no smart quotes or Unicode
  arrows), written in third person ("Use when..."), under 500 words
  ideally, and cross-compatible across Claude Code, Codex, and Antigravity.
- Write down the verbatim user quote(s) that motivated the rule, decide
  whether it belongs as a hook (deterministic, no judgment), a skill
  (judgment required), or both, and cite frequency in the skill's
  "Why this skill exists" section.
- Bump the version in `.claude-plugin/plugin.json`,
  `.codex-plugin/plugin.json`, `.antigravity-plugin/plugin.json`,
  `.claude-plugin/marketplace.json`, and `CHANGELOG.md`.
