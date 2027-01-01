# UE AgentKit repository (maintainer guide)

This repository holds the published releases (`releases/`) and the development files (`dev/`) for UE AgentKit.

- **Using the kit:** see [README.md](README.md). Only `releases/UE_AgentKit_Setup_<version>.exe` or `releases/ue_agentkit_setup.cmd` goes to a user/project.
- **Changing the kit:** follow the standing rules below, then read [dev/MAINTAINING.md](dev/MAINTAINING.md) for the code map, test suite, and packaging details (also see [dev/AGENT_FILE_STANDARDS.md](dev/AGENT_FILE_STANDARDS.md), [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md), and [dev/AGENTS.md](dev/AGENTS.md)).
- **Talking to the owner:** use plain, short words; do not assume undocumented choices without asking.
- **Why it is built this way:** see [docs/DESIGN.md](docs/DESIGN.md). Update it in the same change when a feature, a default or a big decision changes.

## Standing development rules

### Always plan first (default)
- **ALWAYS plan first** before editing files or code: share a short, clear plan and wait for the owner's approval unless the owner explicitly says to skip planning.
- **Suggest, then wait** on checks and reviews: the owner picks what gets done.

### Git workflow (Branch + Pull Request, squash merge)
- `main` is the live published branch. Never edit, commit, push, or merge directly to `main` unless the owner explicitly asks.
- **In this git checkout, edit `dev/` directly on a new branch** (e.g., `feat/<topic>`, `fix/<topic>`, `docs/<topic>`) and skip the old release-archive `_work` folder copy/extract steps in [dev/MAINTAINING.md](dev/MAINTAINING.md).
- Open a **Pull Request (PR)** against `main` for review. Never push, merge a PR, or publish without the owner's explicit request.
- Merge PRs to `main` with a **squash merge** so each release is **one clean commit** (`UE AgentKit <version>`). No git tags or GitHub Releases unless asked.
- Commit hygiene: use the owner's GitHub no-reply email (`214880322+joshua-woloszyn@users.noreply.github.com`), plain messages, and **no AI or `Co-Authored-By:` attribution lines**.
- **Names on GitHub:** name every branch, commit, PR, issue and comment after its task (e.g., `docs/design-document`), and leave out any reference to the AI agent or tool that did the work (e.g., `claude/...`, session links, "Generated with ..."). If a tool already named the branch, rename it before pushing. Naming the agents the kit supports is fine when the change is about them.

### Publishing & version bumps (`+0.01`)
- **Only publish when the owner explicitly asks.** Pushing `releases/latest.json` triggers the live in-app auto-updater for users within ~5 minutes.
- **Only bump the kit version on push / ship / publish** (not during local or WIP branch commits).
- Bump by **`+0.01`** (or more when the owner asks), always with two decimal places (`10.4` → `10.41` → ... → `10.49` → `10.50` → `10.51`; `11.00` → `11.01`).
- Keep **major bumps** (`10.xx` → `11.00`) owner-approved only (`--owner-approved-major`); without approval, `10.99` steps to `10.991`. Larger minor bumps require owner request (`--owner-approved-bump`).
- When shipping, update every version location listed in [dev/MAINTAINING.md](dev/MAINTAINING.md) (`Where the version lives`), package outside `.git`, rebuild `releases/` (`UE_AgentKit_Setup_<version>.exe`, `ue_agentkit_setup.cmd`, `latest.json`), remove the previous `.exe`, and never commit `.zip` archives. Never edit `dev/tools/released.txt` by hand.

### Testing, open bugs & UI screenshots
- **Targeted tests while working:** run focused checks (such as `validate_content.py`, `lint_agent_files.py`, `test57_handoff.py`, `UAK_ONLY_TESTS=...`, or `UAK_60_ONLY=...`) while iterating on a branch.
- **Agent file standards:** every role, rule, skill, reference, instruction, config, and hook file must follow [dev/AGENT_FILE_STANDARDS.md](dev/AGENT_FILE_STANDARDS.md) (checked automatically by `lint_agent_files.py`).
- **Full tests before merge / ship:** `bash dev/tools/run_tests.sh dev/tree` (10–20 min) may wait until before merging to `main` or shipping. Never ship with a failing test; report any test issue to the owner (rated 1–5).
- **Open bugs:** only update [dev/OPEN_BUGS.md](dev/OPEN_BUGS.md) (and its dual copy in `dev/tree/content/kit/OPEN_BUGS.md`) on merge/release, not during WIP work.
- **UI screenshot proof:** for any desktop app or overlay UI change, ALWAYS render and show screenshots (via `Xvfb` on Linux) before merging so the owner can review and request changes.

### Privacy & core technical invariants
- **Placeholders only:** never commit real personal names, PC names, local machine paths, or Perforce usernames; always use `devuser`, `DevPC`, `Dev_Main`.
- **Zero-dependency core:** `dev/tree/src/agentkit/`, `content/runtime/uak.py`, and `content/bridge_plugin/` use Python 3.8+ standard library only (plus `tkinter` for GUI/overlay).
- **Safety walls only tighten** in minor releases: read-only roles stay read-only, subagents never delegate, hook policy defaults never widen without explicit owner approval, and unknown commands default to "ask".
- **Protect user files & VCS:** local mode never touches version control; setup never overwrites `AgentKit/custom/` or user-edited files (writes `.agentkit-new` instead); older releases must update cleanly; generated root `AGENTS.md` stays under `ROOT_BUDGET` (11,700 chars; 12,000 cap).
- **Dual-copy & pinned checks:** keep `dev/MAINTAINING.md` identical to `dev/tree/content/kit/MAINTAINING.md`, and `dev/OPEN_BUGS.md` identical to `dev/tree/content/kit/OPEN_BUGS.md`. Changing pinned sections of `dev/AGENTS.md` or `MAINTAINING.md` requires updating `PINNED` in `dev/tools/test57_handoff.py` on purpose and naming the change in your report.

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
