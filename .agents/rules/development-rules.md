---
trigger: always_on
description: Standing UE AgentKit development rules: always plan first, Branch+PR squash-merge workflow, publish only when asked, +0.01 version bump on push/ship/publish, targeted vs full tests, UI screenshots, privacy/invariants, and 1-5 review grouping.
---
# UE AgentKit Standing Development Rules

Follow [AGENTS.md](../../AGENTS.md) and [dev/MAINTAINING.md](../../dev/MAINTAINING.md) for all development work in this repository.

## Always Plan First (Default)
- **ALWAYS plan first** before editing files or code: propose a short, clear plan and wait for the owner's approval unless the owner explicitly requests skipping the plan.

## Git Workflow, Publishing & Version Bumps (`+0.01`)
- **Branch + Pull Request (PR):** edit `dev/` directly on a new feature branch (skip old `_work` folder extraction in git checkouts) and open a PR against `main`. Merge with a **squash merge** (one clean commit `UE AgentKit <version>`). Never push, merge, or publish without the owner asking.
- **Only publish when the owner asks:** never rebuild/push `releases/` early (pushing `releases/latest.json` triggers the live in-app auto-updater).
- **Only bump the version (`+0.01`) on push / ship / publish:** always write two decimal places (`10.4` → `10.41` → ... → `10.49` → `10.50` → `10.51`; `11.00` → `11.01`). Major bumps (`X.00`, `--owner-approved-major`; otherwise `X.99` → `X.991`) and larger minor bumps (`--owner-approved-bump`) need explicit owner approval.
- **Commit hygiene & privacy:** use the owner's GitHub no-reply email (`214880322+joshua-woloszyn@users.noreply.github.com`), no AI/`Co-Authored-By:` lines, no `.zip` commits, and placeholder names only (`devuser`, `DevPC`, `Dev_Main`).
- **Names on GitHub:** name every branch, commit, PR, issue and comment after its task, with no reference to the AI agent or tool that did the work (no `claude/...`, session links or "Generated with ..."). Rename a tool-made branch before pushing.

## Testing, Open Bugs & UI Screenshots
- **Tests:** run targeted tests while iterating; full `bash dev/tools/run_tests.sh dev/tree` may wait until before merging to `main` / shipping (report any failures to the owner; never ship with a failing test).
- **Open bugs:** update [dev/OPEN_BUGS.md](../../dev/OPEN_BUGS.md) (and `dev/tree/content/kit/OPEN_BUGS.md`) only on merge/release.
- **UI screenshot proof:** always render and show screenshots for any desktop app or overlay UI change so the owner can review and request tweaks.
- **Invariants:** zero-dependency core (Python stdlib + `tkinter`), safety walls only tighten in minor releases, root `AGENTS.md` under 11,700 chars, and keep dual-copy docs (`MAINTAINING.md`, `OPEN_BUGS.md`) in sync.

## Mandatory 1–5 Grouping for Checks and Reviews
For all large file group checks or reviews, any suggested actions, bug reports, or other suggestions made by the agent MUST be grouped in a **1–5 rating** where **5** is the most intense suggestion/bug/highest priority and **1** is cosmetic/low priority:
- List **5 first**, then 4, 3, 2, 1 (leave out empty ratings).
- One line each: `[4] short title - where - what is wrong or what to do, and what it gives the owner`.
- If unsure between two ratings, pick the higher one and say why.
- When nothing needs doing, say so in one line ("all good, nothing to do").
- Suggest, then wait for the owner to choose what to act on.
