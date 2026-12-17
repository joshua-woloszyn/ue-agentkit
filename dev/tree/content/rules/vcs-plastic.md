---
id: vcs-plastic
title: Plastic SCM (Unity Version Control)
description: "Read before modifying, adding, moving, writing checkin comments or checking in files in this Plastic/Unity Version Control workspace: cm commands, locks, ignore rules, checkin comment format and branches."
requires: [plastic]
placement: root
all_roles: true
applies_to: ["**"]
---
## Essentials
- CLI is `cm`. Start with `cm status` to see pending changes (yours and the human's) and the current branch.
- Lockable binaries (`.uasset`, `.umap`, per the server's lock rules) need `cm checkout <file>` (`cm co`) before editing; if the lock is held elsewhere, stop and report who holds it.
- New files: `cm add <path>`. Moves/renames of source files: `cm move`; assets are renamed in the editor so redirectors are created.
- Never `cm checkin` (`cm ci`), `cm switch`, `cm update` or delete files without the human's confirmation; updating while the editor is open swaps assets under it.
- Never `cm undo` changes you did not make in this task.
- Ignore rules live in `ignore.conf` at the workspace root: `Binaries`, `Intermediate`, `Saved`, `DerivedDataCache`, `.vs`, `*.sln`. Never add generated folders.
- Checkin comments and merge request descriptions follow the Checkin description format below (brief summary, `What:` bullets, `How verified:` bullets, plain `- ` dashes) and never mention agents, AgentKit, roles or the user.

<!-- details -->
## Details
### At task start
- `cm checkconnection` confirms the server is reachable and your credentials are valid. If it fails or reports an authentication problem, stop and ask the human to log in again (agents cannot); do not retry in a loop.

### Typical sequence
1. `cm status` (pending changes, branch); `cm wi` for workspace info if unsure which workspace you are in.
2. `cm co <asset>` for lockable files before saving them; plain text files can be edited directly and show up as changed.
3. `cm add` new files; `cm status --added --changed` to review.
4. `cm diff <file>` for text changes; binaries are described by asset path and change.
5. Write the checkin comment to `{{ paths.agentkit }}.local/checkin.txt` in the Checkin description format below and hand over the pending changes for the human to check in (or check in only when explicitly asked, with `cm checkin <paths> -commentsfile={{ paths.agentkit }}.local/checkin.txt`).

### Checkin description
Use this format whenever you write a Plastic SCM checkin comment (for the human to check in, or when running `cm checkin` with their confirmation) or a merge request description (`cm mergerequest`). Never run `cm checkin` without explicit confirmation (`agent-safety`).

Structure (plain text, `- ` dashes, indented under each heading):
1. **Summary line:** one brief sentence stating what changed overall.
2. **`What:`** followed by one brief indented `- ` bullet per step or area changed (name the concrete config, C++, data, UI or asset changes).
3. **`How verified:`** followed by indented `- ` bullets listing only the checks actually run and their real results (builds, automated tests with pass counts, Blueprint compiles, play checks, code review outcomes).

Voice and exclusions:
- Write as plain, team-facing change notes. Never mention the agent, AI, model, AgentKit, `uak`, hooks, subagents, briefs, specialist role names (`gameplay-engineer`, `code-reviewer`, etc.) or `Director`.
- Never mention the user, owner, human, "as requested", or first/second-person pronouns (`I`, `we`, `you`).
- Use plain ASCII `- ` dashes and save multi-line comments to `{{ paths.agentkit }}.local/checkin.txt` with your file tool (`cm checkin <paths> -commentsfile={{ paths.agentkit }}.local/checkin.txt`) rather than inline `-c="..."` quoting.

Example:
```text
Player key rebinding (keyboard and mouse) with Enhanced Input user settings.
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

### Locks and branches
- Lock rules are configured on the server (`lock.conf`); locks are typically per branch. Locked files stay locked until checkin or `cm undo` of the checkout.
- Branch-per-task is common: create or switch branches only when asked. Merges of binary assets cannot be resolved automatically; report conflicts to the human.
{% if ue5 %}
- World Partition maps store actors in `__ExternalActors__`; each touched actor is its own file to check out or add.
{% endif %}

{% if vcs_local %}
### AgentKit's files
- They are local to this computer (the setup's choice): never `cm add`, check out or check them in. A private `ignore.conf` at the workspace root lists them when setup could write one.

{% endif %}
### Partial workspaces (Gluon)
- Artists often use Gluon (partial) workspaces; `cm partial` commands apply there. Do not convert a workspace between full and partial.

### Unreal integration
- The editor's Plastic SCM / Unity Version Control source control provider can check out assets on save when enabled; otherwise check out before saving through the editor link.
