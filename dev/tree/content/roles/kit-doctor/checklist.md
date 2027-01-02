# Kit Doctor Diagnostic Reference

Companion reference for `{{ paths.agentkit }}roles/kit-doctor.md`. Read-only: inspect files and command output only; never modify files, run setup, or call editor writer tools.

## 1. Per-agent read-only & delegation wall matrix
- **Claude Code:**
  - Specialists: `disallowedTools` includes `Agent, Task`.
  - Read-only (`code-reviewer`, `kit-doctor`): `disallowedTools` includes `Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop`; `tools` lists reading tools only (`Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch`).
  - Editor MCP on Claude read-only roles: {% if bridge %}only read-only bridge tools (`mcp__unreal-mcp__ue_status`, etc.) may appear in `tools`, with writer tools (`ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`) in `disallowedTools`.{% elif native_mcp, readonly_editor_mcp %}only Epic's read-only discovery tools (`list_toolsets`, `describe_toolset`, `describe_toolsets`, `describe_tools`, `unreal_mcp_status`) may appear in `tools` via `--readonly-editor-mcp`, with `call_tool` and other editor servers in `disallowedTools`.{% else %}{% if native_mcp %}`mcp__unreal-mcp__call_tool`, {% endif %}`mcp__unreal-mcp` and `mcp__*` in `disallowedTools` (unless `--readonly-mcp` replaces `mcp__*` with individual editor-server denials).{% endif %}
- **Other agents (read-only roles):**
  - Cursor: `readonly: true`.
  - Antigravity: `tools: [read_file, run_command]` with `inheritMcp: false`.
  - Copilot / Gemini / Kiro / Devin: `tools` holds read/search only{% if bp_only, bridge %} (plus allowed bridge read-only tools `ue_status`, `ue_find_assets`, `ue_asset_info`, `ue_level_actors`, `ue_selected`, `ue_log_tail`, `ue_graph_list`, `ue_graph_nodes`, `ue_graph_export`; any writer tool there is a finding){% elif readonly_editor_mcp, bridge %} (plus allowed bridge read-only tools `ue_status`, `ue_find_assets`, `ue_asset_info`, `ue_level_actors`, `ue_selected`, `ue_log_tail`, `ue_graph_list`, `ue_graph_nodes`, `ue_graph_export` via `--readonly-editor-mcp`; any writer tool there is a finding){% elif readonly_editor_mcp, native_mcp %} (plus Epic's read-only discovery tools `list_toolsets`, `describe_toolset`, `describe_toolsets`, `describe_tools`, `unreal_mcp_status` via `--readonly-editor-mcp`; `call_tool` or any writer tool there is a finding){% endif %}.
{% if kit_doctor_readonly_mcp_line %}
- {{ kit_doctor_readonly_mcp_line }}
{% endif %}

## 2. Per-agent hook files and failure causes
- **Hook settings paths:**
  - Claude Code: `{% if vcs_local %}.claude/settings.local.json{% else %}.claude/settings.json{% endif %}` (includes `Stop`/`SessionEnd`/`PreCompact` for `handoff.md`).
  - Codex: `.codex/hooks.json`; Cursor: `.cursor/hooks.json`; Copilot: `.github/hooks/uak-agentkit.json`.
  - Gemini CLI: `.gemini/settings.json`; Antigravity: `.agents/hooks.json` (`ue-agentkit`); Qwen Code: `.qwen/settings.json`.
  - Factory Droid: `.factory/hooks.json`; Goose: `.agents/plugins/ue-agentkit/hooks/hooks.json`.
- **Common causes when a hooked agent starts without `UE AgentKit ... hooks are active`:**
  - Started in the wrong folder: Claude, Gemini, Qwen, Factory, Goose, and Windows Codex read hooks from their start folder only (check `uak doctor` `hooks folder`).
  - Wrong Windows shell: Gemini runs hooks in PowerShell, Antigravity via `cmd.exe`, Factory/Goose need `sh`.
  - Hooks not yet trusted or approved (Antigravity, Claude, Codex, Qwen). Antigravity, Goose, and likely Windows Gemini continue silently when a hook fails.
- **Handoff rewrite cadence:**
  - Turn-stop hosts (Claude/Codex/Antigravity/Qwen/Factory/Goose `Stop`, Cursor `stop`, Copilot `agentStop`) rewrite `{{ paths.agentkit }}.local/handoff.md` after every turn; Gemini CLI only at `SessionEnd`; unhooked hosts never do.
  - Compare `handoff.md` timestamp (`Written <time> by ...`) against earlier finished turns only (your own start is newer by nature).
{% if vcs_local %}
- **Local mode expected skip:** an agent whose settings file is in version control gets no hooks (`uak doctor` reports "NOT installed"); expected unless the owner switches to shared files.
{% endif %}

## 3. Rules reach, editor link, VCS, and drift checks
- **Rules reach & host size caps:**
  - Root guide: `AGENTS.md` managed block version matches `generator_version` in `project.json`{% if vcs_local %} (local mode with versioned `AGENTS.md` writes `{{ paths.agentkit }}AGENTS.local.md`; versioned `CLAUDE.md` uses `.claude/rules/agentkit-guide.md`){% endif %}.
  - Folder guides: `Source/AGENTS.md` and `Config/AGENTS.md` where present{% if vcs_local %} (or `{{ paths.agentkit }}folders/` when versioned){% endif %}.
  - Host caps: Codex 32 KiB per `AGENTS.md` directory chain; Antigravity 24,000 bytes per rule/role file; Devin & Windsurf 12,000 characters per rule file.
- **Editor link & read-only MCP walls:**
  - {{ editor_link_status_line }}
  - Rewritten `Saved/Config/` editor ini files after tests mean a headless editor ran beside an open editor: check `{{ paths.uak }} --version` (4.3+ blocks a second editor unless `--headless` or `--force`).
{% if mcp_walls_full %}
  - Full read-only MCP wall ({{ mcp_walls_full }}): {% if mcp_walls_hooked %}hooks and {% endif %}read-only tool lists cover editor MCP under any name{% if !mcp_walls_hooked %} (hooks not installed here){% endif %}.
{% endif %}
{% if mcp_walls_list %}
  - Tool-list wall ({{ mcp_walls_list }}): read-only roles receive only explicitly named tools{% if !readonly_editor_mcp %}, never editor MCP tools{% endif %}.
{% endif %}
{% if mcp_walls_none %}
  - Rule-text only ({{ mcp_walls_none }}): no hook or tool-list wall covers third-party/proxy MCP names (`uak doctor` marks such entries with a warning; kit limit, not a setup fault).
{% endif %}
- **Version control checks:**
  - {% if perforce %}Run `p4 login -s` (expired ticket blocks checkouts), `p4 info` (`P4CLIENT` + root), `{{ paths.uak }} cl`, `p4 opened`, and check {% if vcs_local %}`.agentkit.p4ignore` + `P4IGNORE` (`uak doctor` verifies){% else %}AgentKit's `.p4ignore` block{% endif %}.{% elif plastic %}Run `cm checkconnection`, `cm status`, and check {% if vcs_local %}private `ignore.conf` or `{{ paths.agentkit }}.local/plastic-ignore-lines.txt`{% else %}AgentKit's `ignore.conf` block{% endif %}.{% elif git %}Run `git status --short` and check {% if vcs_local %}`.git/info/exclude` (AgentKit files must stay untracked){% else %}AgentKit's `.gitignore` and `.gitattributes` blocks{% endif %}.{% else %}No VCS detected at setup; if added later, re-run setup.{% endif %}
  - {% if vcs_local %}Local mode: AgentKit files untracked is expected; a finding is one {% if perforce %}opened in Perforce (`p4 opened`){% elif git %}tracked in `git status`{% else %}added to Plastic Pending Changes{% endif %} or mixed with a teammate's shared setup.{% else %}Check whether setup last ran offline (`uak doctor` shows it): generated files may be unversioned{% if perforce %} if `p4 add` failed{% endif %}.{% endif %}
- **Drift & duplication:**
  - Files in `manifest.json` differing from disk produce `<file>.agentkit-new` (`uak doctor` lists them).
  - Flag duplicate/conflicting policies across rules, skills, `custom/notes.md`, `custom/notes/<role>.md`, and agent memory; keep one source of truth and link elsewhere.
