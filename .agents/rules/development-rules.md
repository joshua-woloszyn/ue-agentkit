---
trigger: always_on
description: Standing UE AgentKit development rules: +0.01 version bump on every merge to main, 1-5 severity grouping for multi-file checks/reviews, and maintainer workflow pointer.
---
# UE AgentKit Standing Development Rules

Follow [AGENTS.md](../../AGENTS.md) and [dev/MAINTAINING.md](../../dev/MAINTAINING.md) for all development work in this repository.

## Mandatory Version Bump on Every Merge to `main`
Every time anything is merged to `main`, bump the kit version up by **`+0.01`** (or more whenever the owner requests it):
- Always write two decimal places (`10.4` → `10.41` → ... → `10.49` → `10.50` → `10.51`; `11.00` → `11.01`).
- Keep **major bumps** (`10.xx` → `11.00`) owner-approved only (`--owner-approved-major`); without approval, `10.99` steps to `10.991`. Larger minor bumps (more than `+0.01`) require owner request (`--owner-approved-bump`).
- Update every place under **Where the version lives** in [dev/MAINTAINING.md](../../dev/MAINTAINING.md) and rebuild `releases/` when shipping.

## Mandatory 1–5 Grouping for Checks and Reviews
For all large file group checks or reviews, any suggested actions, bug reports, or other suggestions made by the agent MUST be grouped in a **1–5 rating** where **5** is the most intense suggestion/bug/highest priority and **1** is cosmetic/low priority:
- List **5 first**, then 4, 3, 2, 1 (leave out empty ratings).
- One line each: `[4] short title - where - what is wrong or what to do, and what it gives the owner`.
- If unsure between two ratings, pick the higher one and say why.
- When nothing needs doing, say so in one line ("all good, nothing to do").
- Suggest, then wait for the owner to choose what to act on.
