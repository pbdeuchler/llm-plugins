# llm-plugins

Plugins for Claude Code, Codex, and Google Antigravity covering design, implementation, and development workflows.

## Conventions

### Task Invocations Use XML Syntax

When documenting Task tool invocations in skills or agent prompts, use XML-style blocks:

```
<invoke name="Task">
<parameter name="subagent_type">general-purpose</parameter>
<parameter name="description">Brief description of what the subagent does</parameter>
<parameter name="prompt">
The prompt content goes here.

Can be multiple lines.
</parameter>
</invoke>
```

This format keeps the model on-rails better than fenced code blocks with plain text descriptions.

**Do not** write Task invocations as prose like "Use the Task tool with subagent_type X and prompt Y". Use the XML block format.

### Deterministic State Lives in Stdlib Scripts

When a skill needs arithmetic or state that must survive context compaction (`autoresearch_eval.py`, `swarm_state.py`), ship a standard-library Python script under `plugins/<name>/skills/<skill>/scripts/` with a `unittest` file beside it. Skills invoke it with `uv run --no-project "<script>"`. Run its tests with `uv run --no-project python -m unittest <test_module>` from the scripts directory.

`autoresearch_eval.py` runs `git add -A` on a kept experiment and `git reset --hard` plus `git clean -fd` on a discarded one. Any plugin that keeps untracked state inside an autoresearch working tree must exclude it via `.git/info/exclude` first (see `research-swarm:autoresearch-adapter`).

### Version Updates Require Manifest, Marketplace, and Changelog Sync

When updating a plugin's version, keep all three harness manifests, the marketplaces, and the changelog in sync:

1. Update `version` in all three plugin manifests:
   - `plugins/<name>/.claude-plugin/plugin.json`
   - `plugins/<name>/.codex-plugin/plugin.json`
   - `plugins/<name>/.antigravity-plugin/plugin.json`
2. Update the corresponding `version` in `.claude-plugin/marketplace.json` at the repo root (and add/remove entries in `.agents/plugins/marketplace.json` when adding or removing a plugin; `.agents/plugins.json` auto-discovers `plugins/*` for Antigravity)
3. Add a changelog entry to `CHANGELOG.md` at the repo root

Changelog entries go at the top (after the `# Changelog` heading) and follow the format:

```markdown
## [plugin-name] [version]

Brief description of the release.

**New:**

- New features or additions

**Changed:**

- Modifications to existing behavior

**Fixed:**

- Bug fixes
```

Only include sections that apply. Keep entries concise.
