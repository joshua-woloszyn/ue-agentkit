# {{ project.name }}: guide for AI coding agents

{{ engine.label }} {% if plugin_project %}plugin{% else %}game{% endif %} project, scaffolded by UE AgentKit {{ generator.version }}. Project knowledge lives in `{{ paths.agentkit }}custom/notes.md`: read it before any non-trivial task (per-area notes: `{{ paths.agentkit }}custom/notes/<role>.md`).{% if director_notes %} Notes for the Director: {{ director_notes }}.{% endif %} To change agents or settings, re-run `{{ paths.agentkit }}agentkit.cmd` (Windows) or `{{ paths.agentkit }}agentkit`.
{% if paths.project %}

**Scope:** this guide is for {{ project.name }} in `{{ paths.project }}`. In another Unreal project's folder that has its own `AGENTS.md`, follow that guide and ignore this one.
{% elif other_projects_below %}

**Scope:** this guide is for {{ project.name }}. In another Unreal project's folder below this one that has its own `AGENTS.md`, follow that guide and ignore this one.
{% endif %}

## Project facts
- Engine: {{ engine.version }} ({% if !source_engine %}installed/launcher build: cannot build Server or Client targets{% elif !installed_engine %}source build{% elif client_targets %}installed build with Server and Client targets{% else %}installed build with Server targets; Client targets need a source-built engine{% endif %})
- Project file: `{{ paths.project }}{{ project.uproject }}`
- Code: {% if bp_only %}Blueprint only{% elif lang=cpp %}C++ first{% else %}C++ and Blueprints{% endif %}{% if modules %}; modules: {{ modules }}{% endif %}
{% if targets %}
- Targets: {{ targets_label }}
{% endif %}
- Game: {{ game.mode_label }}{% if multiplayer %}; {{ net.topology }} server{% if net.backend, !net.backend=none %}; online backend: {{ net.backend }}{% endif %}{% if net.iris %}; Iris replication{% endif %}{% if net.push_model %}; push model{% endif %}{% endif %}
- Version control: {{ vcs }}{% if perforce %} (files are read-only until `p4 edit`){% endif %}{% if vcs_local %}; AgentKit's files (the AgentKit folder and the others listed in {{ kit_list }}) stay local: never add or {% if git %}commit them{% elif plastic %}check them in{% else %}submit them{% endif %}{% endif %}
- Live editor access: {% if native_mcp %}Epic's native Unreal MCP server `unreal-mcp` at {{ editor.url }} (needs the editor open with its server started; work through its toolsets){% if native_pending %}. Setup has NOT enabled its plugins yet: until the human does (ue-editor-link has the step), it does not answer{% endif %}{% if native_unsupported %}. This engine has no Unreal MCP (it comes with UE 5.8), so it never answers: the human must pick another editor link in setup{% endif %}{% elif bridge %}AgentKitBridge MCP server `unreal-mcp` at {{ editor.url }} (needs the editor open){% else %}none; use headless commandlets via `uak py --headless`{% endif %}

## Commands
{% if commands_short %}
Builds, tests and editor actions go through `{{ paths.uak }} <command>` (cmd, PowerShell: `{{ paths.uak_cmd }}`): `build`, `test`{% if !plugin_project %}, `check`{% endif %}, `logs`, `editor`, `py`{% if multiplayer %}, `server`, `clients`{% endif %}, `package`{% if plugin_project %} (BuildPlugin){% endif %}, `backup`, `doctor`; `uak --help` lists every command and its options, and the `uak-build` skill covers builds.
{% else %}
Builds, tests and editor actions go through the shared `uak` CLI: `{{ paths.uak }} <command>` (POSIX shells, Git Bash) or `{{ paths.uak_cmd }} <command>` (cmd, PowerShell).
- `uak build`: {% if plugin_project %}compile the plugin with BuildPlugin into a temporary folder (a compile check){% else %}compile the editor target ({% if editor_link %}Live Coding while the editor is open{% else %}close the editor first when it is open{% endif %}); long builds: `uak build --background`, then `uak jobs`{% endif %}
- {% if bp_only %}`uak test "Project.Functional Tests"`: Blueprint functional tests{% else %}`uak test [Filter]`: automation tests{% endif %}
{% if !plugin_project %}
- `uak check`: checks
{% endif %}
- `uak logs --errors`, `uak logs --crash`: logs and crashes
- `uak editor`: open the editor{% if editor_link %} (starts the MCP server){% endif %}
{% if bridge %}
- `uak py -c "..." --live` or `--headless`: Python in the editor
{% else %}
- `uak py FILE --headless`: Python with the editor closed
{% endif %}
{% if multiplayer %}
- `uak server`, then `uak clients 2 --net bad`: local server and clients
{% endif %}
- `uak package`: {% if plugin_project %}package the plugin with BuildPlugin (by default into `{{ project.name }}_Package` next to the plugin folder){% else %}package the game{% endif %}
- `uak backup FILE` (`--list`, `--restore`): snapshot files; Agent safety says when
- `uak doctor`: check the setup
{% endif %}

## How work is organized
**Director only: if you were invoked as a specialist subagent, ignore this section and do your assigned task.**

You, the main session, are the Director: plan the work, delegate focused tasks to specialists with a clear brief, integrate their results, and run the final verification ({% if bp_only %}`uak test "Project.Functional Tests"`{% else %}`uak build`, then `uak test`{% endif %}). Specialists never delegate further. Read the full protocol, `{{ paths.agentkit }}roles/director.md`, before your first multi-step task.
{% if delegation_strict %}
**Delegation is strict:** the Director never changes project files (`Content/`, `Config/`, `Source/`, `Plugins/`, the `.uproject`){% if editor_link %}, by file edit or through the editor link{% endif %}; every change goes to a specialist named in the plan (routing table in `director.md`).
{% else %}
**Delegation is flexible:** the Director may do small single-domain work itself (first read that area's `{{ paths.agentkit }}custom/notes/<role>.md`) and must say so in its report; multi-area work goes to specialists.
{% endif %}
{% if has_subagents %}Specialists are subagents named `uak-<role>`. {% endif %}If your tool cannot run subagents, adopt a specialist from its playbook, `{{ paths.agentkit }}roles/<role>.md`, then return to the Director role.
{% if roster_names %}
Specialists: {{ roster_names }}. What each one does: the Specialists table in `{{ paths.agentkit }}roles/director.md`.
{% else %}
{% for r in specialists %}
- `uak-{{ r.id }}`: {{ r.brief }}
{% endfor %}
{% endif %}

## Rules
{% if rules_relative %}
Paths in this section are relative to the project folder: put `{{ paths.project }}` in front of them when you work from the workspace root.

{% endif %}
{% if folder_files %}
**Folder rules:** before you edit files in a folder below, read its `AGENTS.md` (not every tool loads it for you):
{% for f in folder_files %}
- `{{ f.file }}`: {{ f.about }}{% if f.team %} for `{{ f.folder }}` (and its own `AGENTS.md`){% endif %}
{% endfor %}

{% endif %}
Essentials of each rule follow; full text: `{{ rules_ak }}rules/<rule>.md`. Conversation summarized? Re-read `{{ rules_ak }}tools/digest.md` first.

{% for r in inline_rules %}
### {{ r.title }}
{{ r.essentials }}

{% endfor %}
{% if linked_rules %}
### More rules: read the file before that kind of work
{% for r in linked_rules %}
- `{{ rules_ak }}rules/{{ r.id }}.md`: {{ r.trigger }}
{% endfor %}

{% endif %}
## Skills
{% if skills_index %}
{% if skills_short %}
Step-by-step procedures ({{ skills_count }} installed). List `.agents/skills/` (or your tool's skills folder) and read the matching `.agents/skills/<name>/SKILL.md` first (e.g. `uak-build`, `uak-test`, `uak-logs`, `uak-editor`, `uak-api-check`, `report`).
{% else %}
Step-by-step procedures. When a task matches one, read its `SKILL.md` first (`.agents/skills/<name>/SKILL.md`, or your tool's skills folder): {{ skills }}.
{% endif %}
{% else %}
Skills named `uak-*` (build, test, logs, packaging{% if multiplayer %}, multiplayer testing{% endif %}, ...) load automatically when relevant.
{% endif %}
