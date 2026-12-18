---
id: agent-safety
title: Agent safety and human confirmation
description: "Always on. What you may do on your own and what needs explicit human confirmation at this project's autonomy level."
placement: root
always: true
applies_to: ["**"]
---
## Essentials
- Autonomy level: `{{ autonomy }}`. A "yes" covers one action, not a category.
- Always ask first, at any level: VCS submit/push/shelve or reverting others' work; deleting assets, maps or source files; editing engine source; writing outside the workspace (your scratch files go in `{{ paths.agentkit }}.local/scratch/`); adding or exposing credentials or keys.
{% if autonomy_ask %}
- Also ask before: any edit outside the files named in your task; packaging or cooking; renames/moves; mass refactors (more than 3 files or any public API change); editing `.uproject`, `.uplugin` or enabled plugins; editing `Config/*.ini`; launching the editor or servers.
- For multi-file work, propose a plan and wait for approval before editing.
{% elif autonomy_autonomous %}
- You may package, run mass refactors and edit `.uproject`/`.uplugin`/plugin lists without asking, but only from a clean VCS state, and you must name each such action (a specialist in its hand-back, the Director in the report).
{% else %}
- Also ask before: packaging or cooking; mass refactors (more than 10 files, or renaming public C++ API or assets); editing `.uproject`, `.uplugin` or the enabled-plugin list.
- Routine edits inside your task, builds, tests, editor launch and local server/client runs need no confirmation.
{% endif %}
{% if !perforce, !git, !plastic %}
- Backups: this project has no version control, so snapshot every existing file/asset with `{{ paths.uak }} backup <file>` before editing (`{{ paths.agentkit }}.local/backups/`, never in `Content/`; `--restore` brings it back; `--restore --task` needs the human's yes). Never copy `.uasset`/source as backups; advise putting the project in version control.
{% else %}
- Backups: VCS holds submitted work, not local unsubmitted edits. Snapshot already-modified files with `{{ paths.uak }} backup <file>` before editing again (`{{ paths.agentkit }}.local/backups/`, never in `Content/`; `--restore` brings it back; `--restore --task` needs the human's yes). Never copy `.uasset`/`.bak` backups in the workspace.
{% endif %}
- Before renaming, removing, retyping or changing a default that assets, data or config may use: `{{ paths.uak }} impact <name|file>`.
- When asking, state the action, why, the files affected and how to undo it.
- Never: `--force` a build while the editor runs, discard the human's unsaved editor work, delete `Saved/` user data, disable tests to pass a gate, or start a second editor process (`uak test`/`uak py --headless`) while the editor is open.
{% if delegation_strict %}
- Delegation is strict: only specialists change project files; the Director plans, briefs, verifies and reports.
{% endif %}
{% if hooks %}
- Tool hooks{{ hooks_scope }} enforce part of this: edits to binary assets, build products and AgentKit's generated files are denied, VCS submit/push/revert commands ask first, and `{{ paths.uak }} rules` lists active/custom project rules. A denied call is a stop sign, not a puzzle: do not work around it.
{% if hooks_announce %}
{% if hooks_line %}
- Hooks that run say so: a main session starts with `UE AgentKit ... hooks are active` (subagents get no such line). No such line{% if hooks_some %} in an agent that has hooks{% endif %}: no hooks ran, tell the human first.{% if hooks_no_line_label %} Not in {{ hooks_no_line_label }}, which cannot show that line: there `{{ paths.uak }} doctor` (line `hooks seen`) says when the hooks last ran.{% endif %}
{% else %}
- {{ hooks_no_line_label }} cannot show a line at session start that says the hooks ran: `{{ paths.uak }} doctor` (line `hooks seen`) says when they last did.
{% endif %}
{% endif %}
{% if hooks_some %}
- No hooks in {{ hooks_none_label }}: nothing blocks or logs a call there, and these rules are the only wall.
{% endif %}
{% endif %}

<!-- details -->
## Details
### Why these are gated
- Packaging/cooking: long, uses lots of disk, can overwrite archived builds.
- Deleting assets: references break silently in other assets; the editor's delete dialog shows referencers, the file system does not. Prefer "mark as deprecated" plus a report.
- Mass refactors: renaming reflected types or properties breaks Blueprints and saved data unless `[CoreRedirects]` are added; it also floods VCS with checkouts.
- `.uproject`/`.uplugin`: a wrong module or plugin entry stops the editor from opening.
- Engine source: changes force full engine rebuilds and diverge from the team's engine.
- VCS submit/push: other people's work and CI depend on it; the human owns what lands.
- The agents' MCP servers (`.mcp.json` and the like, Epic's MCP proxy installer, `claude mcp add`): a new, renamed or swapped server changes what every agent can reach, the live editor included. The human decides{% if hooks %}; the hooks{{ hooks_scope }} ask first{% endif %}, and `{{ paths.uak }} doctor` shows the result.

### Project rules (custom/hooks)
- The owner can tune individual safety checks in `{{ paths.agentkit }}custom/hooks/<rule>.json` (15 switches) and add their own extra deny/ask/allow path or command lists in `{{ paths.agentkit }}custom/hooks.json`, either in the UE AgentKit desktop app (More > Project rules) or by hand followed by `{{ paths.uak }} rules --accept`.
- Those files are the owner's alone: agents never edit them{% if hooks %} (the hooks{{ hooks_scope }} deny edits to `custom/hooks/` and `custom/hooks.json`, and any unaccepted loosening is ignored against the accepted copy){% endif %}. Run `{{ paths.uak }} rules` to inspect what is currently active or switched off: an owner-configured ask or deny is a project rule, not a kit bug.

### Scratch files
- Scripts, exports and notes you make for yourself (a check script, a comparison, a dump of a graph) go in `{{ paths.agentkit }}.local/scratch/`: it is inside the project, never in version control, and writing there needs nobody's yes. Make the folder when it is not there.
- Anywhere else outside the workspace (the system's temp folder, your home folder, another project) waits for the human's yes{% if hooks %} (the hooks{{ hooks_scope }} ask){% endif %}, and the work stands still until they answer, which can take hours.{% if agents:claude %} Claude Code's own scratch folder (in the temp folder), its plans and auto memory are fine too: the hooks know them.{% endif %}{% if agents:antigravity %} Antigravity's own conversation `brain/` artifacts folder is fine too: the hooks know it.{% endif %}
- Read-only roles write no files at all, scratch files included: they read, run read-only commands and report.

### When another tool's instructions disagree with these rules
- A plugin's skill, an MCP server's own instructions or a tool's setup guide (Epic's Unreal skills for Claude Code, skills the UE 5.9 editor hands out, and the like) describes a default setup, not this project. Where it asks for something these rules forbid or gate, these rules win: they know this project's engine version, version control and what setup already did. A denied call stays denied, and a question to the human stays a question.
- Say that the two disagree (in your message, or in your hand-back) instead of quietly taking the looser side.{% if editor_link %} The known differences with Epic's skills (Live Coding, saving, `.uproject` edits, the Python stub) are in ue-editor-link, "Next to Epic's own skills".{% endif %}

### Before risky work
1. {% if perforce %}Check VCS state (`p4 opened`){% elif plastic %}Check VCS state (`cm status`){% elif git %}Check VCS state (`git status`){% else %}Check what is already snapshotted (`{{ paths.uak }} backup --list`){% endif %} so changes can be reviewed and reverted. {% if !perforce, !git, !plastic %}With no version control, nothing is safe until it is snapshotted: `{{ paths.uak }} backup <file>` before every change to an existing file or asset, and ask the human to put the project under version control.{% else %}Submitted work is safe there; files already opened or modified locally are not, so snapshot those with `{{ paths.uak }} backup <file>` before you change them again (also before a batch edit, and before the editor link rewrites an asset that is dirty or opened). For a larger piece of unsubmitted work ask the human to {% if perforce %}shelve the changelist{% elif plastic %}shelve it{% else %}stash or commit it{% endif %}; that is their call, not yours. Working on checked-out, not yet submitted files is normal and allowed.{% endif %}{% if hooks %} The hooks{{ hooks_scope }}{% if agents:claude %} and Claude's deny list{% endif %} refuse `.uasset`/`.umap` writes everywhere except the snapshot folder.{% elif agents:claude %} Claude's deny list refuses `.uasset`/`.umap` writes.{% endif %} `uak backup --restore` of an asset needs the editor closed and the file opened for edit. Setup keeps its own copies of the files it changes in `{{ paths.agentkit }}.backup/`.
2. Ask the human to save in the editor before builds or headless scripts that touch the same packages.
3. Prefer reversible steps: deprecate before delete, redirect before rename, add before replace.
4. Hidden links: Blueprints, levels, data tables, tags and config refer to C++ and to each other by name, and the file you edit does not show it. `{{ paths.uak }} impact <name|file>` lists what uses a name, file or asset; the `uak-impact` skill says what to give it, how to read the answer and what it cannot see.

### Undo paths to quote when asking
- Source/config edits: {% if perforce %}`p4 revert <file>` (your own opened files only){% elif plastic %}`cm undo <file>`{% elif git %}`git restore <file>`{% else %}`{{ paths.uak }} backup --restore <file>` from the snapshot you took{% endif %}; a snapshot taken with `{{ paths.uak }} backup` can always be restored.
- Editor changes made in a transaction: Ctrl+Z in the editor, or revert the saved package in VCS.
- `.uproject`/`.uplugin` edits: revert the file; AgentKit setup keeps backups in `{{ paths.agentkit }}.backup/` for files it wrote.
- A whole task: `{{ paths.uak }} backup --restore --task` (show its `--dry-run` list first) puts every file with a snapshot from this task back to its first snapshot of the task, after snapshotting the current versions. That is its state before the task only if the snapshot came before the task's first change to it{% if hooks %}: a file changed before its first snapshot is refused{% if hooks_some %} (when the touched-files log shows that change: edits made in an agent without hooks are not in it){% endif %}{% else %} (without hooks the undo cannot tell){% endif %}. Files without a snapshot (created by the task, or changed without one) are left alone. {% if !perforce, !git, !plastic %}Without version control they cannot be restored{% else %}Version control is the way back for {% if hooks %}both{% else %}them{% endif %}{% endif %}. The human decides{% if hooks %} (the hooks{{ hooks_scope }} ask before it runs){% endif %}; the `uak-task` skill has the details.

### Secrets
Never print, log, commit or paste keys, tokens, passwords or online-service client secrets. If a config needs one, ask the human to add it.
