---
id: vcs-perforce
title: Perforce (Helix Core)
description: "Read before working with files or changelist descriptions in this Perforce workspace: checkout, exclusive locks, changelists, submission description format and what never to revert or submit."
requires: [perforce]
placement: root
all_roles: true
applies_to: ["**"]
---
## Essentials
- Files are read-only until opened. Open them in the task changelist your brief names: `p4 edit -c <N> <file>` before modifying, `p4 add -c <N> <file>` for new files. Never clear the read-only flag by hand; the default changelist is the human's.
- `{{ paths.uak }} cl` shows the task changelist{% if hooks %}, where each file in the touched-files log is open,{% endif %} and the {% if hooks %}other {% endif %}files in the default changelist: editor-link and `{{ paths.uak }} py` saves{% if hooks %} (never in that log){% endif %}, and maybe the human's own work. `{{ paths.uak }} cl --reopen FILE` (depot paths too) moves only the files named; name only this task's.
- Binary assets (`.uasset`, `.umap`) are exclusive checkout (`+l`). If `p4 edit` says someone else has one opened exclusively, stop and report who (`p4 opened -a <file>`).
- Never revert, move or reopen files you did not open in this task; never `p4 revert` the human's work or other users' files.
- Never `p4 submit`, `p4 delete`, `p4 obliterate` or `p4 sync` without the human's confirmation (sync while the editor is open can swap assets under it).
- Rename or move source files with `p4 move`; rename assets in the editor (source control enabled there) so redirectors are created.
- First `p4 login -s` (`{{ paths.uak }} start` checks it), `p4 info` (right `P4CLIENT`, workspace root), `p4 opened` (what is open). Expired session or invalid ticket: stop and ask the human to run `p4 login` (agents cannot).
- Changelist descriptions follow the Submission description format below (brief summary, `What:` bullets, `How verified:` bullets, plain `- ` dashes) and never mention agents, AgentKit, roles or the user.

<!-- details -->
## Details
### Typical sequence
1. `p4 info`, `p4 opened` (know what the human already has open).
2. The Director's `{{ paths.uak }} start "<task name>"` creates the task changelist, with the task name as its description; `{{ paths.uak }} cl` shows its number `<N>`, and every brief names it. If the login had expired, once the human has logged in: `{{ paths.uak }} cl "<task name>"`.
3. `p4 edit -c <N> Source/MyGame/Private/Inventory.cpp` before editing; `p4 add -c <N> <new files>` after creating.
4. After scripted editor saves (editor link or `{{ paths.uak }} py`, new or existing assets): what the editor checked out or added for them is in the default changelist{% if hooks %}, never in the touched-files log{% endif %}. `{{ paths.uak }} cl` lists every file there{% if hooks %} (the task's files from that log first, with the exact fix){% endif %}; some may be the human's. Move only the files this task changed: `{{ paths.uak }} cl --reopen <file>...` (`p4 reopen -c <N> <file>`; depot paths work too).
5. After work: `p4 opened -c <N>`, `p4 diff -du` to review; `p4 reconcile -n <paths>` previews files changed outside Perforce.
6. Set the description for the hand-over in the Submission description format below: `p4 change -o <N> > {{ paths.agentkit }}.local/change.txt`, replace the entire `Description:` text in that file with your file tool, then `p4 change -i < {{ paths.agentkit }}.local/change.txt` (PowerShell: `Get-Content {{ paths.agentkit }}.local/change.txt | p4 change -i`).
7. Hand the changelist number to the human; they submit.

### Submission description
Use this format whenever you write or update a Perforce changelist description (before handing a pending changelist to the human, or if submitting with their confirmation). Never run `p4 submit` without explicit confirmation (`agent-safety`).

Structure (plain text, `- ` dashes, indented under each heading):
1. **Summary line:** one brief sentence stating what changed overall.
2. **`What:`** followed by one brief indented `- ` bullet per step or area changed (name the concrete config, C++, data, UI or asset changes).
3. **`How verified:`** followed by indented `- ` bullets listing only the checks actually run and their real results (builds, automated tests with pass counts, Blueprint compiles, play checks, code review outcomes).

Voice and exclusions:
- Write as plain, team-facing change notes. Never mention the agent, AI, model, AgentKit, `uak`, hooks, subagents, briefs, specialist role names (`gameplay-engineer`, `code-reviewer`, etc.) or `Director`.
- Never mention the user, owner, human, "as requested", or first/second-person pronouns (`I`, `we`, `you`).
- Replace the whole `Description:` block in `{{ paths.agentkit }}.local/change.txt` (leave no placeholder note behind). In the `p4 change` spec, every line under `Description:` must start with a tab (indent bullets with spaces after that tab, e.g. `<tab>  - ...`), and use plain ASCII `- ` dashes so non-Unicode Perforce servers never garble them.

Example:
```text
Player key rebinding (keyboard and mouse) with Enhanced Input user settings.
What:
  - Config: Enhanced Input user settings on, IMC_Gameplay and IMC_UI registered (DefaultInput.ini); EnhancedInput added as a private module dependency (MyGame.Build.cs).
  - C++: UMyKeybindLibrary (list rows, rebind with swap, reset one, reset all, apply and save, short key names for hints) and 20 automation tests MyGame.Keybinds.*.
  - Data: 26 input actions player-mappable; DT_Keybinds (31 rebindable rows, 9 reserved keys).
  - Pause menu: Input tab key list (WBP_UserSettings, new WBP_KeybindRow), reset per row, Reset all keybinds.
  - Start menu: Settings > Controls key rows (WBP_SettingsControls), keyboard and mouse capture, Reset this tab also resets keys.
  - HUD hints: interaction prompts show the bound key and update on a rebind; text at default keys unchanged.
How verified:
  - Full editor build, no warnings. Headless automation MyGame.*: 38 of 38 pass (20 keybind tests).
  - 37 linked Blueprints compile with 0 errors, 0 warnings.
  - Play checks: both menus rebind and reset; HUD hints update; two players stay separate; rebinds persist.
  - Code review, two passes: no blockers; accepted findings fixed.
```

### Login and tickets
- A Perforce login is a ticket that expires (by default after 12 hours), also in the middle of a task. `{{ paths.uak }} start` checks it when a task begins. Re-check with `p4 login -s` before a batch of checkouts or adds; on `Your session has expired` or `Perforce password (P4PASSWD) invalid or unset`, stop and ask the human to run `p4 login`. Do not retry in a loop. `{{ paths.uak }} doctor` reports the login state too.

### Typemap and locks
- Binaries should be `binary+l` (exclusive) in the server typemap; text files `text`. Do not change the typemap or file types (`p4 edit -t`) without being asked.
- Assets edited through the editor link: when the editor's source control integration is enabled it checks them out, into the default changelist, so move them with `{{ paths.uak }} cl --reopen <file>`; otherwise `p4 edit -c <N>` them before saving.
- Scripted saves of new assets (editor link or headless Python) with the editor's Perforce provider on: the save routine's own checkout step opens the new file for add in the default changelist, even with "auto-add new files" off. After any scripted save, new or existing asset, run `{{ paths.uak }} cl` (it lists the default changelist's files; `p4 opened -c default` shows them too), and move the files this task saved with `{{ paths.uak }} cl --reopen <file>`; list them in your hand-back (the Director: in the report). Never reopen files this task did not open (the editor's checkouts for your saves are yours); the human's own open files stay in the default changelist.
{% if ue5 %}
- World Partition maps store actors in `__ExternalActors__`; each touched actor is a separate file to check out, add or delete.
{% endif %}

### Ignore and generated files
- `P4IGNORE` (often `.p4ignore`) must exclude `Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`, `.vs/`, `*.sln`. Never `p4 add` generated folders.
{% if vcs_local %}
- AgentKit's files are local to this computer (the setup's choice): never `p4 add`, `p4 edit`, reconcile or submit them, and never put them in the task changelist. `.agentkit.p4ignore` at the workspace root lists them; once P4IGNORE names it, `p4 reconcile` skips them.
{% else %}
- AgentKit's personal files are simply not added; shared AgentKit files are added to a changelist like any other file.
{% endif %}

### Line endings and permissions
- The workspace `LineEnd` option controls CRLF/LF; do not rewrite line endings.
- A failed write on a read-only file means "not opened": `p4 edit -c <N>` it (the task changelist), do not `attrib -r`/`chmod`.{% if vcs_local %} AgentKit's own files are the exception: they are not in Perforce, and a read-only one is left over from the shared setup. Never `p4 edit` it: ask the human to run setup again, which makes AgentKit's files writable.{% endif %}

### Shelving
- `p4 shelve -c <CL>` shares work without submitting; shelve or unshelve only when asked.
