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
- Always ask first: VCS submit/push/shelve or reverting others' work; deleting assets, maps, or source; editing engine source; writing outside the workspace (your scratch files go in `{{ paths.agentkit }}.local/scratch/`); adding or exposing credentials/keys.
{% if autonomy_ask %}
- Also ask before: edits outside task files; packaging/cooking; renames/moves; mass refactors (>3 files or public API); editing `.uproject`/`.uplugin`/plugins/`Config/*.ini`; launching/closing editor/servers; destructive Unreal popup choices (Don't Save/Discard/Delete). Propose a plan first for multi-file work.
{% elif autonomy_autonomous %}
- Packaging, mass refactors, `.uproject`/`.uplugin`/plugin edits (from a clean VCS state), and Unreal crash cleanup/popup decisions (including destructive buttons) need no ask; name each in hand-back/report.
{% else %}
- Also ask before: packaging/cooking; mass refactors (>10 files or public API/asset renames); editing `.uproject`/`.uplugin`/plugins; destructive Unreal popup choices (Don't Save/Discard/Delete). Routine task edits, builds, tests, `{{ paths.uak }} save`, and `{{ paths.uak }} editor` (including `close|restart|cleanup|popups` and safe `popup`) need no ask.
{% endif %}
{% if !perforce, !git, !plastic %}
- Backups (no VCS): snapshot existing files before editing (`{{ paths.uak }} backup <file>`, stored in `{{ paths.agentkit }}.local/backups/`; `--restore --task` asks first). No `.bak` copies; advise adding VCS.
{% else %}
- Backups: snapshot locally modified files before re-editing (`{{ paths.uak }} backup <file>`, stored in `{{ paths.agentkit }}.local/backups/`; `--restore --task` asks first). No `.bak` copies in workspace.
{% endif %}
- Run `{{ paths.uak }} impact <name|file>` before renaming, removing, retyping, or changing asset/config defaults. When asking: state action, why, affected files, and undo.
- Never: `--force` builds with editor open, discard unsaved work, delete `Saved/` data, disable failing tests, or run a headless editor beside an open editor.
{% if delegation_strict %}
- Strict delegation: only specialists change project files; Director plans, briefs, verifies, and reports.
{% endif %}
{% if hook_enforce_line %}
- {{ hook_enforce_line }}
{% endif %}
{% if hook_session_sign %}
- {{ hook_session_sign }}
{% endif %}
{% if hook_unhooked_line %}
- {{ hook_unhooked_line }}
{% endif %}

<!-- details -->
## Details
### Why these are gated
- Packaging/cooking: slow, disk-heavy, can overwrite archived builds.
- Deleting assets: references break silently outside the editor's delete dialog; prefer deprecate + report.
- Mass refactors: renaming reflected types/properties breaks Blueprints and saved data without `[CoreRedirects]` and floods VCS.
- `.uproject`/`.uplugin`: a bad module or plugin entry prevents the editor from opening.
- Engine source: forces full engine rebuilds and diverges from the team's engine.
- VCS submit/push: team work and CI depend on it; the human owns what lands.
- Agent MCP configs (`.mcp.json`, Epic proxy installer, `claude mcp add`): changing servers alters what every agent can reach. The human decides{% if hooks %} (hooks{{ hooks_scope }} ask first){% endif %}; `{{ paths.uak }} doctor` shows the live config.

### Project rules (custom/hooks)
- The owner configures safety switches in `{{ paths.agentkit }}custom/hooks/<rule>.json` (15 switches) and custom deny/ask/allow lists in `{{ paths.agentkit }}custom/hooks.json` (via the desktop app or `{{ paths.uak }} rules --accept`).
- Agents never edit those files{% if hooks %} (hooks{{ hooks_scope }} deny edits and ignore unaccepted loosening){% endif %}. Run `{{ paths.uak }} rules` to check active rules: an owner-configured ask or deny is a project rule, not a kit bug.

### Scratch files
- Put temporary scripts, dumps, and scratch notes in `{{ paths.agentkit }}.local/scratch/`: inside the project, ignored by VCS, no confirmation needed.
- Writing elsewhere outside the workspace waits for human confirmation{% if hooks %} (hooks{{ hooks_scope }} ask){% endif %}.{% if agents:claude %} Claude Code's own scratch folder (in the temp folder), plans, and auto memory are allowed automatically.{% endif %}{% if agents:antigravity %} Antigravity's conversation `brain/` artifacts folder is allowed automatically.{% endif %}
- Read-only roles write no files at all, scratch files included.

### When another tool's instructions disagree with these rules
- Plugin skills, MCP server instructions, or external setup guides (such as Epic's Unreal skills or UE 5.9 editor skills) assume defaults, not this project. Where they conflict with these rules, **these rules win**. A denied call stays denied and a confirmation stays required.
- Note any conflict explicitly in your reply or hand-back instead of taking the looser side.{% if editor_link %} Known differences with Epic's skills live in `{{ paths.agentkit }}rules/ue-editor-link.md` ("Next to Epic's own skills").{% endif %}

### Before risky work
1. Check workspace state with {{ vcs_check_cmd }}{% if !perforce, !git, !plastic %} (`{{ paths.uak }} backup --list`){% endif %}.
   - {% if !perforce, !git, !plastic %}Without VCS, snapshot every existing file (`{{ paths.uak }} backup <file>`) before editing and advise putting the project in VCS.{% else %}Snapshot locally modified/opened files (`{{ paths.uak }} backup <file>`) before re-editing or batch edits. For larger unsubmitted work ask the human to {% if perforce %}shelve the changelist{% elif plastic %}shelve it{% else %}stash or commit it{% endif %}.{% endif %}
   - {% if hooks %}Hooks{{ hooks_scope }}{% if agents:claude %} and Claude's deny list{% endif %} refuse direct `.uasset`/`.umap` writes outside backups. {% elif agents:claude %}Claude's deny list refuses direct `.uasset`/`.umap` writes. {% endif %}`uak backup --restore` of a binary asset needs the editor closed and the file writable.
2. Ask the human to save in the editor before builds or headless scripts that touch the same packages.
3. Prefer reversible steps: deprecate before delete, redirect before rename, add before replace.
4. Run `{{ paths.uak }} impact <name|file>` (`uak-impact` skill) before changing names or defaults that Blueprints, levels, tables, tags, or config may reference.

### Undo paths to quote when asking
- Source/config edits: {% if perforce %}`p4 revert <file>` (only files you opened){% elif plastic %}`cm undo <file>`{% elif git %}`git restore <file>`{% else %}`{{ paths.uak }} backup --restore <file>`{% endif %}; any `uak backup` snapshot can be restored.
- Editor transactions: Ctrl+Z in the editor, or revert the saved package in VCS.
- `.uproject`/`.uplugin`: revert in VCS (setup also saves backups in `{{ paths.agentkit }}.backup/`).
- Whole task: `{{ paths.uak }} backup --restore --task` (`--dry-run` first; human yes required{% if hooks %}; hooks{{ hooks_scope }} ask too{% endif %}). See `uak-task` skill for snapshot-order rules.

### Secrets
Never print, log, commit, or paste keys, tokens, passwords, or online-service secrets. Ask the human to add them.
