---
id: agent-safety
title: Agent safety and human confirmation
description: "Always on. What you may do on your own and what needs explicit human confirmation at this project's autonomy level."
placement: root
always: true
applies_to: ["**"]
---
## Essentials
- Autonomy: `{{ autonomy }}`. A "yes" covers one action, not a category.
- Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps or source; engine source edits; writing outside workspace (your scratch files go in `{{ paths.agentkit }}.local/scratch/`); credentials or keys.
{% if autonomy_ask %}
- Also ask before: edits outside task files; packaging/cooking; renames/moves; mass refactors (>3 files or public API); `.uproject`/`.uplugin`/plugins/`Config/*.ini` edits; launching editor/servers. Plan first for multi-file work.
{% elif autonomy_autonomous %}
- Packaging, refactors and `.uproject`/`.uplugin`/plugin edits need no ask only from clean VCS state; name each in hand-back/report.
{% else %}
- Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); `.uproject`/`.uplugin`/plugin edits. Routine task edits, builds, tests, editor/server runs need no ask.
{% endif %}
{% if !perforce, !git, !plastic %}
- Backups (no VCS): snapshot existing files before editing (`{{ paths.uak }} backup <file>`, in `{{ paths.agentkit }}.local/backups/`; `--restore --task` asks first). No `.bak` copies; advise VCS.
{% else %}
- Backups: snapshot modified local files before re-editing (`{{ paths.uak }} backup <file>`, in `{{ paths.agentkit }}.local/backups/`; `--restore --task` asks first). No `.bak` copies in workspace.
{% endif %}
- Run `{{ paths.uak }} impact <name|file>` before renaming, removing, retyping or changing asset/config defaults. When asking: state action, why, files, undo.
- Never: `--force` builds with editor open, discard unsaved work, delete `Saved/` data, disable tests, or run headless editor beside open editor.
{% if delegation_strict %}
- Strict delegation: only specialists edit project files; Director plans, briefs, verifies and reports.
{% endif %}
{% if hooks %}
- Tool hooks{{ hooks_scope }} enforce part of this: edits to binary assets, build products and generated files are denied, VCS submit/push/revert ask first (`{{ paths.uak }} rules` lists active rules). Never work around a denial.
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
1. {% if perforce %}Check VCS state (`p4 opened`){% elif plastic %}Check VCS state (`cm status`){% elif git %}Check VCS state (`git status`){% else %}Check what is already snapshotted (`{{ paths.uak }} backup --list`){% endif %} so changes can be reviewed and reverted.
   - {% if !perforce, !git, !plastic %}With no version control, nothing is safe until snapshotted: `{{ paths.uak }} backup <file>` before every change to an existing file or asset, and ask the human to put the project under version control.{% else %}Submitted work is safe in VCS, but files already opened or modified locally are not: snapshot those with `{{ paths.uak }} backup <file>` before changing them again (also before a batch edit, or before the editor link rewrites a dirty/opened asset). For larger unsubmitted work ask the human to {% if perforce %}shelve the changelist{% elif plastic %}shelve it{% else %}stash or commit it{% endif %}. Working on checked-out, unsubmitted files is normal and allowed.{% endif %}
   - {% if hooks %}The hooks{{ hooks_scope }}{% if agents:claude %} and Claude's deny list{% endif %} refuse `.uasset`/`.umap` writes everywhere except the snapshot folder. {% elif agents:claude %}Claude's deny list refuses `.uasset`/`.umap` writes. {% endif %}`uak backup --restore` of an asset needs the editor closed and the file opened for edit. Setup keeps its own copies of changed files in `{{ paths.agentkit }}.backup/`.
2. Ask the human to save in the editor before builds or headless scripts that touch the same packages.
3. Prefer reversible steps: deprecate before delete, redirect before rename, add before replace.
4. Hidden links: Blueprints, levels, data tables, tags and config refer to C++ and to each other by name, and the file you edit does not show it. `{{ paths.uak }} impact <name|file>` lists what uses a name, file or asset; the `uak-impact` skill says what to give it, how to read the answer and what it cannot see.

### Undo paths to quote when asking
- Source/config edits: {% if perforce %}`p4 revert <file>` (your own opened files only){% elif plastic %}`cm undo <file>`{% elif git %}`git restore <file>`{% else %}`{{ paths.uak }} backup --restore <file>` from the snapshot you took{% endif %}; a snapshot taken with `{{ paths.uak }} backup` can always be restored.
- Editor changes made in a transaction: Ctrl+Z in the editor, or revert the saved package in VCS.
- `.uproject`/`.uplugin` edits: revert the file; AgentKit setup keeps backups in `{{ paths.agentkit }}.backup/` for files it wrote.
- A whole task: `{{ paths.uak }} backup --restore --task` (show `--dry-run` first) restores every file snapshotted in this task to its first task snapshot, after snapshotting current versions.
  - Restores pre-task state only if snapshotted before the task's first change{% if hooks %}: a file changed before its first snapshot is refused{% if hooks_some %} (when the touched-files log shows that change; unhooked agents are not in it){% endif %}{% else %} (without hooks undo cannot tell){% endif %}. Files without a snapshot are left alone{% if !perforce, !git, !plastic %} (without VCS they cannot be restored){% else %} (use VCS for {% if hooks %}both{% else %}them{% endif %}){% endif %}.
  - The human decides{% if hooks %} (the hooks{{ hooks_scope }} ask before it runs){% endif %}; see `uak-task` skill for details.

### Secrets
Never print, log, commit or paste keys, tokens, passwords or online-service client secrets. If a config needs one, ask the human to add it.
