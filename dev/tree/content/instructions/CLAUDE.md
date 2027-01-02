{% if !claude_rule %}
@AGENTS.md
{% if root_guide_local %}
@{{ root_guide }}
{% endif %}

{% endif %}
## Claude Code specifics
- Specialists are subagents in `.claude/agents/` (`uak-*`). As the Director, delegate with the Agent/Task tool, using the brief format in `{{ paths.agentkit }}roles/director.md`.
- Skills (`uak-*`) live in `.claude/skills/` and load on demand when relevant.
- Folder rules for {% if cpp %}`Source/` and {% endif %}`Config/` live in `.claude/rules/` and load when you touch matching files.
{% if editor_link %}
{% if mcp_proxy %}
- Live editor: MCP server `{{ mcp_proxy }}` in `.mcp.json` (your own entry, kept by setup: no `unreal-mcp` entry is written next to it; the editor serves on {{ editor.url }}). Approve it the first time Claude Code asks.
{% else %}
- Live editor: MCP server `unreal-mcp` in `.mcp.json` ({{ editor.url }}). Approve it the first time Claude Code asks.
{% endif %}
{% endif %}
- Epic's Unreal skills for Claude Code (`unreal-mcp`, `create-toolset`, `unreal-skill`), when that plugin is installed: where they and this project's rules differ, this project's rules win (they know this project's engine, version control and setup). In short: {% if cpp %}a new or changed `UPROPERTY`, `UFUNCTION` or `UCLASS` needs `{{ paths.uak }} build` with the editor closed, not Live Coding; {% endif %}save all only via `{{ paths.uak }} save` (backs up existing files first, never raw Save All); no `.uproject` or `Saved/` ini edit to turn MCP on; search the Python stub with `{{ paths.uak }} pystub PATTERN`.{% if bridge %} Here `unreal-mcp` is AgentKitBridge with `ue_*` tools, not Epic's server.{% endif %}{% if editor_link %} More: `{{ paths.agentkit }}rules/ue-editor-link.md`, "Next to Epic's own skills".{% endif %}
{% if claude_hooks_missing %}
- AgentKit's deny list and hooks are NOT installed for Claude Code here: {{ claude_hooks_why }}. Nothing blocks edits to binary assets or VCS submits: follow agent-safety yourself.
{% else %}
- `{{ claude_settings }}` denies reads of build products and edits to binary assets. Keep it that way.
{% if claude_hooks_off %}
- AgentKit's hooks are switched OFF for Claude Code here ({{ claude_hooks_off }}): no hook checks your calls and nothing is logged. Tell the human at the start of your work, and follow agent-safety yourself.
{% elif hooks %}
- Hooks in `{{ claude_settings }}` run `{{ paths.uak }} hook` before and after Edit/Write/Bash/PowerShell/Monitor and before every MCP tool call: they deny edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files, ask before VCS submit/push/revert and before a change to the MCP servers (`.mcp.json`, Epic's MCP proxy, `claude mcp add`), and log touched files (`{{ paths.uak }} touched`). Read-only roles (code reviewer, Kit Doctor) are also denied edits, the tools of the editor's MCP server under any name ({% if bridge %}AgentKitBridge's read-only tools stay open{% elif readonly_editor_mcp %}only Epic's read-only discovery tools stay open via `--readonly-editor-mcp`; `call_tool` stays denied{% else %}`unreal-mcp`, `unreal-mcp-proxy` or another{% endif %}) and shell commands that change files. A denied call is final: do not route around it with another tool.
- The hooks and the deny list are only sure to load when Claude Code is started in the folder that holds this `.claude/` folder (`{{ claude_settings }}`){% if claude_settings_project %} (or in `{{ paths.project }}`, which has its own copy, `{{ claude_settings_project }}`){% endif %}; started in another folder you still get this text, but no hooks. When they run, your session start shows a line that begins `UE AgentKit` and says `hooks are active`. If you did not see that line at session start, the hooks are off: tell the human, and do not edit files, run commands that change files or version control, or call editor tools that change something, until they tell you to go on.
{% endif %}
{% endif %}
