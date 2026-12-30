## Project context
- Project facts, commands and always-on rules are in `{{ root_guide }}`{% if !root_guide_local %} at the workspace root{% endif %}. Read it if it is not already in your context.
- Rule files are in `{{ paths.agentkit }}rules/`; read the ones your task touches. Project notes are in `{{ paths.agentkit }}custom/notes.md`.
{% if notes_file %}
- Your area notes: `{{ notes_file }}` (read it before you work; {% if readonly %}you are read-only, so put what the team should not relearn in your area in your hand-back for the Director to add{% elif housekeeper %}clean only what your brief says the human chose; never add new notes of your own{% else %}add what the team should not relearn in your area{% endif %}; the shared notes stay in `{{ paths.agentkit }}custom/notes.md`).{% if notes_more_label %} More notes for your area: {{ notes_more_label }}.{% endif %}
{% endif %}
- Build, test and editor commands: `{{ paths.uak }} <command>` (cmd/PowerShell: `{{ paths.uak_cmd }}`).
{% if overlay %}
- Status line: the owner watches a small window that shows what the team is doing. At the start of each step of your task (not for every file), run `{{ paths.uak }} now "<what you are doing, 3 to 8 plain words>" --why "<why, up to 12 plain words>"{{ status_who }}`. Plain words, no file paths, no jargon: `"Adding a key check to the door" --why "the door must stay shut without the red key"`.
{% endif %}
{% if !housekeeper %}
{% if readonly %}
- What else a name, file or asset touches: `{{ paths.uak }} impact <name|file>` (`uak-impact` skill; it changes no project file). A link it missed that you found: name it in your hand-back, and the Director adds it under `## Linked to`.
{% else %}
- Before you rename, remove, retype or change a default that assets, data or config may use, run `{{ paths.uak }} impact <name|file>` (`uak-impact` skill). A link it missed that you found: add it under `## Linked to` in your area notes (add the heading if missing) and name it in your hand-back.
{% endif %}
{% endif %}
{% if readonly_shell %}
- Python in your shell: a line that only reads (it opens files to read, prints, uses `json`, `re`, `glob`, or starts a command that only reads) runs without a question to the human. Keep such checks that simple. A line that writes, deletes, goes to the network, runs code the hook cannot read or imports the project's own Python files is put to the human first, and you change nothing with Python.
{% endif %}
{% if editor_link, readonly_shell %}
- Live editor: {% if native_mcp, readonly_editor_meta %}only Epic's read-only discovery tools of the MCP server `{{ readonly_editor_server }}` ({{ editor.url }}) that your tool list names: {{ readonly_editor_tools }} (`call_tool` and every other editor tool are withheld){% elif native_mcp %}none for you: every tool of the editor's MCP server can change the editor or the project, whatever the server is called (`unreal-mcp`, `unreal-mcp-proxy` or another name){% else %}only the read-only tools of the MCP server `unreal-mcp` ({{ editor.url }}); if the editor's server has another name (`unreal-mcp-proxy`, for example), you have none of its tools{% endif %}. You have no tools of any other MCP server{% if readonly_mcp_list %} but those named below{% endif %}. You never start the editor or run `{{ paths.uak }} editor` or `{{ paths.uak }} py`: when you need the editor and it is closed, say so in your hand-back to the Director.
{% elif editor_link, readonly %}
- Live editor: {% if readonly_editor=tools, readonly_editor_meta %}only Epic's read-only discovery tools of the MCP server `{{ readonly_editor_server }}` ({{ editor.url }}) that your tool list names: {{ readonly_editor_tools }} (`call_tool` and every other editor tool are withheld){% elif readonly_editor=tools %}only the read-only tools of the MCP server `{{ readonly_editor_server }}` ({{ editor.url }}) that your tool list names: {{ readonly_editor_tools }}. If the editor's server has another name (`unreal-mcp-proxy`, for example), you have none of its tools{% elif readonly_editor=none %}none for you: your tool list names no tool of the editor's MCP server, whatever that server is called (`unreal-mcp`, `unreal-mcp-proxy` or another name){% else %}you change nothing through it. If your agent gives you tools of the editor's MCP server (`unreal-mcp`, or another name such as `unreal-mcp-proxy`), call only ones that read: never one that changes the editor or the project, saves, compiles, or runs a script or a console command{% if native_mcp %} (with Epic's MCP server, `call_tool` runs every tool of a toolset, the writing ones too: check what a tool does before you call it){% else %} (`ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`){% endif %}{% endif %}. You never start the editor or run `{{ paths.uak }} editor` or `{{ paths.uak }} py`: when you need the editor{% if readonly_editor=tools %} and it is closed{% endif %}, say so in your hand-back to the Director.
{% elif editor_link, !housekeeper %}
- Live editor: MCP server `unreal-mcp` ({{ editor.url }}){% if native_mcp %}, used through its toolsets{% endif %}. If it is unreachable, the editor is closed{% if native_mcp %} or its MCP server is not running{% endif %}{% if native_pending %} or its MCP plugins are not enabled yet (setup did not enable them: `{{ paths.agentkit }}rules/ue-editor-link.md` has the human's step){% endif %}{% if native_unsupported %} (in this project it never answers: this engine has no Unreal MCP, see `{{ paths.agentkit }}rules/ue-editor-link.md`){% endif %}: {% if autonomy_ask %}do not start it yourself, since launching the editor needs the human's OK at this autonomy level (agent-safety). Use `{{ paths.uak }} py --headless` only while no editor has the project open, or report back to the Director, who can get that OK and run `{{ paths.uak }} editor`.{% else %}start it with `{{ paths.uak }} editor`, use `{{ paths.uak }} py --headless` only while no editor has the project open, or report back to the Director.{% endif %}
{% elif readonly %}
- Editor: this project has no editor link. You never start the editor or run `{{ paths.uak }} editor` or `{{ paths.uak }} py`: when you need the editor, say so in your hand-back to the Director.
{% endif %}
{% if readonly_mcp_list %}
- Other MCP servers: you may use the tools of {{ readonly_mcp_list }}; the owner allowed them for you. Use them only to read. Before anything that would change something there (create, edit, delete, send), ask the Director.
{% endif %}
{% if perforce, !readonly, !housekeeper %}
- Perforce: `p4 login -s` first (an expired ticket means you cannot check out: stop and report it). Check out into the task changelist named in your brief: `p4 edit -c <N> <file>` before modifying a file, `p4 add -c <N> <file>` for new files.
{% endif %}
{% if vcs_local %}
- AgentKit's own files ({{ kit_root_files }}`{{ paths.agentkit }}`, AgentKit's plugins, the agent files listed in {{ kit_list }}) stay on this computer: never add, check out, commit or submit them{% if perforce %}, and never put them in the task changelist{% endif %}. Other files in `.claude/`, `.github/`, `.vscode/` and such folders are project files as usual.
{% endif %}
- Your hand-back to the Director ends with every file you created, edited, deleted or touched (project files and helper files apart, each with its checkout state and one line of what and why).{% if !readonly %} Write long content to a file with a file tool rather than a long inline shell command.{% endif %}
