---
id: vcs-git
title: Git and Git LFS
description: "Read before staging, committing, branching, writing commit/PR descriptions or resolving conflicts: LFS for binary assets, file locking, ignore rules, commit/PR format and destructive commands to avoid."
requires: [git]
placement: root
all_roles: true
applies_to: ["**"]
---
## Essentials
- Binary assets (`.uasset`, `.umap`, source art, audio) belong in Git LFS via `.gitattributes` (e.g. `*.uasset filter=lfs diff=lfs merge=lfs -text`). Check with `git lfs ls-files` before committing new binaries.
- If `.gitattributes` marks binaries `lockable`, they are read-only until `git lfs lock <path>`; lock before editing, and never `git lfs unlock --force` someone else's lock.
- Never commit `Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`, `.vs/`, generated `*.sln`; fix `.gitignore` instead of force-adding.
- Commit or push only when the human asks (agent-safety). Never `git push --force`, `git reset --hard`, `git clean -fdx` (deletes untracked assets and local config) or `git checkout -- .` over work you did not make.
- Binary assets cannot be merged: on conflict, do not pick a side yourself; report the file and both commits to the human.
- Stage explicitly (`git add <paths>`), not `git add -A`, so stray editor files stay out.
- Keep line endings as configured (`.gitattributes`/`core.autocrlf`); do not renormalize the repo.
- Commit and PR descriptions follow the format below (summary, `What:` bullets, `How verified:` bullets, plain `- ` dashes) and never mention agents, AgentKit, roles, the user or AI attribution footers.

<!-- details -->
## Details
### At task start
- Check remote access once: `git fetch --dry-run` (or `git ls-remote origin`). An authentication error means a credential or token has expired; stop and ask the human to sign in again (agents cannot).

### Before committing
1. `git status` and `git diff --staged`: only files from your task.
2. New binaries are LFS pointers (`git lfs status`); a multi-MB blob in a normal commit bloats history forever.
3. Build and tests passed (`{{ paths.uak }} build`, `{{ paths.uak }} test`).
4. Write the commit message in the Commit description format below: save it to `{{ paths.agentkit }}.local/commit.txt` with your file tool, then commit (only when the human asks) with `git commit -F {{ paths.agentkit }}.local/commit.txt`.

### Commit description
Use this format whenever you write a git commit message (when committing with the human's confirmation, or preparing a message for them to use). Never run `git commit` or `git push` without explicit confirmation (`agent-safety`).

Structure (plain text, `- ` dashes, indented under each heading):
1. **Subject line:** one brief imperative line (up to about 72 characters, no trailing period), followed by a blank line.
2. **`What:`** followed by one brief indented `- ` bullet per step or area changed (name the concrete config, C++, data, UI or asset changes). For a trivial single-file fix where `What:` would only repeat the subject, omit `What:` and keep only the subject and `How verified:`.
3. **`How verified:`** followed by indented `- ` bullets listing only the checks actually run and their real results (builds, automated tests with pass counts, Blueprint compiles, play checks, code review outcomes).

Voice and exclusions:
- Write as plain, team-facing change notes. Never mention the agent, AI, model, AgentKit, `uak`, hooks, subagents, briefs, specialist role names (`gameplay-engineer`, `code-reviewer`, etc.) or `Director`.
- Never mention the user, owner, human, "as requested", or first/second-person pronouns (`I`, `we`, `you`), and never add `Co-Authored-By:` or AI attribution footers.
- Use plain ASCII `- ` dashes and write multi-line messages via `{{ paths.agentkit }}.local/commit.txt` (`git commit -F {{ paths.agentkit }}.local/commit.txt`).

Example:
```text
Add player key rebinding with Enhanced Input user settings

What:
  - Config: Enhanced Input user settings on, IMC_Gameplay and IMC_UI registered (DefaultInput.ini); EnhancedInput added as a private module dependency (MyGame.Build.cs).
  - C++: UMyKeybindLibrary (list rows, rebind with swap, reset one, reset all, apply and save, short key names for hints) and 20 automation tests MyGame.Keybinds.*.
  - Data: 26 input actions player-mappable; DT_Keybinds (31 rebindable rows, 9 reserved keys).
  - UI: Input tab rows in WBP_UserSettings and WBP_SettingsControls; HUD interaction hints update on rebind.
How verified:
  - Full editor build, no warnings. Headless automation MyGame.*: 38 of 38 pass (20 keybind tests).
  - 37 linked Blueprints compile with 0 errors, 0 warnings.
  - Play checks: both menus rebind and reset; HUD hints update; two players stay separate; rebinds persist.
  - Code review, two passes: no blockers; accepted findings fixed.
```

### Pull request description
Use this format whenever you write or update a pull request description (same voice and exclusions as Commit description above: plain team-facing notes, never mention AI, agents, AgentKit, roles, the user or attribution footers). Omit `## Notes for reviewers` when there are no manual steps, follow-ups or risks.

Example:
```markdown
## Summary
Player key rebinding (keyboard and mouse) with Enhanced Input user settings.

## What
- Config: Enhanced Input user settings on, IMC_Gameplay and IMC_UI registered (`DefaultInput.ini`); `EnhancedInput` added as a private module dependency (`MyGame.Build.cs`).
- C++: `UMyKeybindLibrary` and 20 automation tests (`MyGame.Keybinds.*`).
- Data: 26 input actions player-mappable; `DT_Keybinds` (31 rebindable rows, 9 reserved keys).
- UI: Input tab rows (`WBP_UserSettings`, `WBP_SettingsControls`) and live HUD hint updates.

## How verified
- Full editor build, 0 warnings. Headless automation `MyGame.*`: 38 of 38 pass (20 keybind tests).
- 37 linked Blueprints compile with 0 errors, 0 warnings.
- Play checks: both menus rebind and reset; HUD hints update; two players stay separate; rebinds persist.

## Notes for reviewers
- Re-save `WBP_UserSettings` if opened in a fresh editor; no other manual steps.
```

### Typical .gitattributes lines
```
*.uasset filter=lfs diff=lfs merge=lfs -text lockable
*.umap   filter=lfs diff=lfs merge=lfs -text lockable
*.fbx    filter=lfs diff=lfs merge=lfs -text
*.wav    filter=lfs diff=lfs merge=lfs -text
```
Changing `.gitattributes` affects the whole team: propose, do not apply, unless asked.

### Typical ignores
`Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`, `Plugins/*/Binaries/`, `Plugins/*/Intermediate/`, `.vs/`, `.idea/`, `*.sln`, `compile_commands.json` (if generated locally).
{% if vcs_local %}

AgentKit's files are local to this computer (the setup's choice): `.git/info/exclude` lists them. Never `git add -f` or commit them.
{% endif %}

### World Partition
{% if ue5 %}
World Partition maps save each actor as its own file under `__ExternalActors__`; one map edit can touch many LFS files. Commit them together with the map.
{% else %}
Not applicable on UE4 (no one-file-per-actor maps).
{% endif %}

### Branches and history
- Work on the current branch unless told otherwise; never rewrite published history (`rebase` of pushed commits, `commit --amend` after push).
- Large asset changes on long-lived branches cause unmergeable conflicts: keep binary edits on one branch at a time.
