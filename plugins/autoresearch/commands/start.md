---
description: Start or resume an autonomous single- or multi-objective experiment loop with optional time limit
argument-hint: [duration-minutes]
---

# Autoresearch

**Duration:** `$1` minutes (optional - no limit if omitted)

## Setup

1. If `$1` is provided, write or update `autoresearch.config.json` in the current directory:

   ```json
   {
     "maxDurationMinutes": $1
   }
   ```

   If the file already exists, merge `maxDurationMinutes` into it (preserve existing fields such as `workingDir`, `maxIterations`, and `benchmarkTimeoutSeconds`).

2. If `autoresearch.md` already exists in the current directory (or `workingDir` if configured), this is a **resume**. Announce: "Resuming existing autoresearch session." (including the `$1`-minute time limit if set) and skip to step 3.

   If no `autoresearch.md` exists, this is a **new session**. Announce: "Starting new autoresearch session." and continue to step 3.

3. Invoke the skill:

   ```
   Skill: autoresearch:autoresearch-create
   ```

   The skill handles everything from here: gathering objectives and guardrails (for new sessions), reconstructing state and frontier (for resumes), and running the loop.
