# UE AgentKit repository (maintainer guide)

This repository holds the published releases (`releases/`) and the development files (`dev/`) for UE AgentKit.

- **Using the kit:** see [README.md](README.md). Only `releases/UE_AgentKit_Setup_<version>.exe` or `releases/ue_agentkit_setup.cmd` goes to a user/project.
- **Changing the kit:** read [dev/MAINTAINING.md](dev/MAINTAINING.md) first and follow its **Start here** checklist (also see [dev/AGENTS.md](dev/AGENTS.md)).
- **Talking to the owner:** use plain, short words; do not assume undocumented choices without asking.

## Standing development rules

### Version bump on every merge to `main`
Every time anything is merged to `main`, bump the kit version up by **`+0.01`** (or more whenever the owner requests it):
- Always write two decimal places (`10.4` → `10.41` → ... → `10.49` → `10.50` → `10.51`; `11.00` → `11.01`).
- Keep **major bumps** (`10.xx` → `11.00`) owner-approved only (`--owner-approved-major`); without approval, `10.99` steps to `10.991`. Larger minor bumps (more than `+0.01`) require owner request (`--owner-approved-bump`).
- Update every version location listed in [dev/MAINTAINING.md](dev/MAINTAINING.md) (`Where the version lives`) and rebuild `releases/` when shipping.

### Large file group checks and reviews (1–5 rating)
For all large file group checks or reviews, any suggested actions, bug reports, or other suggestions made by the agent MUST be grouped in a **1–5 rating** where **5** is the most intense suggestion/bug/highest priority and **1** is cosmetic/low priority:
- Group by rating, **5 first** down to **1** (omit empty ratings).
- One line each: `[4] short title - where - what is wrong or what to do, and what it gives the owner`.
- If nothing needs action, say so in one line ("all good, nothing to do").
- **Suggest, then wait:** the owner picks what is done (e.g., "Fix 3 and up").

### Bug severity scale (1–5)
Rate every bug 1–5 and list highest first (`[5] short title - where - what goes wrong for the person using the kit`):
- **5 Critical:** breaks what the kit is for or does harm (setup/`uak` cannot run, user files lost/overwritten, unrequested VCS changes, rules that cause project damage, security hole).
- **4 Serious:** a main feature fails or gives wrong results in a common case, with no easy workaround.
- **3 Nuisance:** the kit still works, but the bug gets in the way (extra manual step, wrong/confusing message, workaround needed).
- **2 Minor:** small inconvenience in a rare case, easy to work around.
- **1 Cosmetic:** wording, typos, formatting or layout only; behaviour is right.

Unsure between two ratings? Pick the higher one and say why. A release summary always has two lists: **Fixed** and **Still open** ("none known" when empty).
