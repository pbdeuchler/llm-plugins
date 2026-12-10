---
name: experiment-git-ops
description: Use when committing kept experiments, reverting discarded or failed runs, anchoring non-linear Pareto frontier commits, or switching parent commits in autoresearch.
user-invocable: false
---

# Experiment Git Operations

Manages git working tree and commit history across single-objective and multi-objective Pareto loops. `autoresearch_eval.py` (`record` and `checkout`) performs these operations atomically.

## Protected Session Files

These files persist across every revert and frontier parent switch:

- `autoresearch.jsonl`
- `autoresearch.frontier.json`
- `autoresearch.md`
- `autoresearch.ideas.md`
- `autoresearch.sh`
- `autoresearch.checks.sh`
- `autoresearch.config.json`

Scratch files (`.autoresearch.run.log`, `.autoresearch.bench.json`) are deleted before every commit or revert so benchmark logs never pollute git history.

## On `keep` -- Commit and Anchor Ref

When a candidate passes all gates and is accepted onto the frontier:

1. Remove scratch files (`.autoresearch.run.log`, `.autoresearch.bench.json`).
2. Stage code changes (`git add -A`) while keeping `autoresearch.jsonl` and `autoresearch.frontier.json` unstaged so experiment commits contain clean diffs.
3. If staged changes exist (`git diff --cached --quiet` exits 1), commit with a structured `Result:` JSON trailer:

```
<description>

Result: {"status":"keep","<obj1>":<val1>,"<obj2>":<val2>,<secondary_metrics>}
```

4. If no staged changes exist (e.g., Run #1 baseline on a clean tree), record current `HEAD` without creating an empty commit.
5. **Anchor a lightweight git ref** `refs/autoresearch/keep/<short_sha>`:

```bash
git update-ref "refs/autoresearch/keep/$SHORT_SHA" "$(git rev-parse HEAD)"
```

Why this matters: in multi-objective Pareto mode, branching a later experiment from an earlier frontier commit moves `HEAD` laterally (`C1 <- C2` vs `C1 <- C3`). Anchoring `refs/autoresearch/keep/<sha>` keeps every kept commit reachable in Git's object graph (surviving `git gc`) without cluttering `git branch` or `git tag`.

## On `discard`, `crash`, or `checks_failed` -- Temp-Dir-Safe Revert

Never use `git stash push -- <file_list>` to protect session files: `git stash push` aborts if any listed optional file (such as `autoresearch.checks.sh` or `autoresearch.ideas.md`) does not exist on disk, and a subsequent `git stash pop` can pop an unrelated stash owned by the user.

Instead, `autoresearch_eval.py` reverts safely via a temporary directory:

1. Copy all existing protected session files (preserving executable mode bits via `cp -p` / `shutil.copy2`) to a fresh `mktemp -d` directory.
2. Reset index and working tree cleanly: `git reset --hard HEAD && git clean -fd`.
3. Copy the saved session files back into the working directory.

## Switching Frontier Parent Commits (`checkout`)

When starting an iteration from a specific Pareto frontier commit `<parent_sha>` that differs from `HEAD`:

```bash
uv run --no-project "<eval_script>" checkout --working-dir "<working_dir>" --commit "<parent_sha>"
```

This anchors all frontier commits, resets the branch working tree to `<parent_sha>`, and restores all protected `autoresearch.*` session files intact.

## Branch Lifecycle

- **New session**: `git checkout -b autoresearch/<goal>-<YYYY-MM-DD>`
- **Resume**: Stay on the active autoresearch branch.
- **Graceful shutdown**: In Pareto mode, check out the recommended frontier commit so `HEAD` points to the best default candidate, then commit all `autoresearch.*` session files.
