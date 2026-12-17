---
trigger: always_on
description: Standing UE AgentKit development rules: 1-5 severity grouping for multi-file checks/reviews and maintainer workflow pointer.
---
# UE AgentKit Standing Development Rules

Follow [AGENTS.md](../../AGENTS.md) and [dev/MAINTAINING.md](../../dev/MAINTAINING.md) for all development work in this repository.

## Mandatory 1–5 Grouping for Checks and Reviews
For all large file group checks or reviews, any suggested actions, bug reports, or other suggestions made by the agent MUST be grouped in a **1–5 rating** where **5** is the most intense suggestion/bug/highest priority and **1** is cosmetic/low priority:
- List **5 first**, then 4, 3, 2, 1 (leave out empty ratings).
- One line each: `[4] short title - where - what is wrong or what to do, and what it gives the owner`.
- If unsure between two ratings, pick the higher one and say why.
- When nothing needs doing, say so in one line ("all good, nothing to do").
- Suggest, then wait for the owner to choose what to act on.
