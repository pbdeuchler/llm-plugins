---
description: Start or resume a research swarm that reviews literature, proposes, ranks, executes, attacks and freezes results round after round
argument-hint: [goal]
---

# Research Swarm

**Goal:** `$ARGUMENTS` (optional when resuming)

## Setup

1. If `research-swarm/charter.md` exists in the current directory, this is a **resume**. Announce: "Resuming existing research swarm." If a goal was also given, treat it as steering for the next round, not as a new session.

   Otherwise this is a **new session**. Announce: "Starting new research swarm." If no goal was given, ask for one in a sentence or two: what to find out or improve, and how a proposal would be tested.

2. If `autoresearch.md` exists in the current directory, or the goal asks to pair with autoresearch, say that proposals will execute through autoresearch.

3. Invoke the skill:

   ```
   Skill: research-swarm:run-swarm
   ```

   The skill handles everything from here: framing and the charter (new sessions), reconstructing state (resumes), and running rounds until a stop condition.
