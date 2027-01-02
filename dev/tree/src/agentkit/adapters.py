"""Agent adapters: declarative specs (data) + one generic renderer.

A spec describes where an agent looks for instructions, subagents, skills, path rules and MCP config.
Built-in specs below use the same schema as user specs dropped into AgentKit/custom/adapters/*.json,
so supporting a new agent never requires changing this file. The schema is what validate_spec() checks and
what the BUILTIN specs below use; AgentKit/custom/README.md (content/instructions/custom_README.md) shows a minimal one.
"""

import copy
import glob
import json
import os
import re
from collections import OrderedDict

from agentkit import _content, frontmatter, roster as roster_mod, templating, util
from agentkit.outputs import BlockOut, FileOut, JsonListOut, JsonOut

SERVER_KEY = "unreal-mcp"
AGENT_PREFIX = "uak-"
# the name AgentKit's hooks have in Antigravity's .agents/hooks.json (uak.py ANTIGRAVITY_HOOK_NAME is the same)
ANTIGRAVITY_HOOK_NAME = "ue-agentkit"
GOOSE_PLUGIN = "ue-agentkit"            # 9.9: the folder of AgentKit's Goose plugin under .agents/plugins/
# Claude Code's PreToolUse matcher for every MCP tool of every server (an unanchored regular expression)
CLAUDE_MCP_MATCHER = "mcp__.*"

# --------------------------------------------------------------------------- built-in specs

_SKILLS_STD = {"dirs": [".agents/skills"]}

# Hierarchy enforcement: the director is the only agent that delegates.
#   "fields" of a specialist turn delegation off where the agent has a real field for it, and "readonly_fields"
#   (deep-merged over "fields" for read-only roles such as code-reviewer) remove write tools in the agent's own format.
#   Where an agent has no such field, the "Do not delegate" / read-only prompt text is the only guard.
#   "readonly_editor" (for a read-only reviewer with the editor link) is set where "readonly_fields" is an allowlist
#   without MCP tools: a {"field", "tool"} grant adds the editor link's read-only tools in the agent's own syntax, None
#   means none can be granted. A Blueprint-only reviewer's body then matches what it can really reach.
_CLAUDE_NO_DELEGATION = "Agent, Task"     # the subagent tool is "Agent" since Claude Code 2.1.63; "Task" is its alias
# Claude's read-only roles also lose the file writers, Monitor (it runs shell commands in the background), SendMessage
# (it can resume a named specialist and have it change files) and TaskStop (code.claude.com/docs/en/sub-agents)
_CLAUDE_READONLY_DENY = _CLAUDE_NO_DELEGATION + ", Write, Edit, NotebookEdit, Monitor, SendMessage, TaskStop"
# Claude's read-only roles also get a "tools" allowlist (6.0): with one, a subagent has only the listed tools and no
# MCP tool unless the list names it (code.claude.com/docs/en/sub-agents "Restrict which tools a subagent can use"), so
# an editor MCP server under any other name (Epic's proxy unreal-mcp-proxy, a further editor, a server a host passes
# in) gives the role nothing. These are the built-in tools a background subagent has (the same page, "Available
# tools") that only read: no EnterWorktree, ExitWorktree or Artifact. An entry a Claude Code version does not have is
# skipped (the role fails to start only when no entry matches a tool). "disallowedTools" is applied first, so the
# denylist above still holds.
_CLAUDE_READONLY_TOOLS = "Read, Grep, Glob, LSP, Bash, PowerShell, WebFetch, WebSearch, TodoWrite, Skill, ToolSearch"

# The editor link's read-only tools a read-only role may be granted, per link. Bridge: exactly the tools its tools.py
# marks readOnlyHint (never ue_run_python, ue_console, ue_live_coding_compile or ue_run_tests). Native 5.8: none. With
# Epic's default tool search (ModelContextProtocolSettings bEnableToolSearch = true) tools/list holds only
# list_toolsets, describe_toolset and call_tool, and call_tool dispatches every toolset tool, writers included.
READONLY_EDITOR_TOOLS = {
    "bridge": ["ue_status", "ue_find_assets", "ue_asset_info", "ue_level_actors", "ue_selected", "ue_log_tail",
               "ue_graph_list", "ue_graph_nodes", "ue_graph_export"],
    "native": [],
}
# Epic's native UE MCP statically read-only discovery/status tools (never call_tool). Opt-in only via
# --readonly-editor-mcp; synced with uak.py EDITOR_META_READ_TOOLS.
EDITOR_META_READ_TOOLS = [
    "list_toolsets", "describe_toolset", "describe_toolsets", "describe_tools", "unreal_mcp_status",
]
# Where "readonly_fields" is a denylist (Claude's disallowedTools), a read-only role keeps every MCP tool unless they
# are named: a "readonly_editor" grant with "deny": true names the editor link's other tools, per link. Bridge: every
# tool its tools.py does not mark readOnlyHint (test_hooks58.py checks this list against tools.py). Native 5.8: the
# whole server (the "server" form, an MCP server-level entry) plus call_tool by name, since Epic's call_tool runs every
# toolset tool, writers included, and with tool search off the toolset tools have names of their own.
# 6.0: such a grant may also name "allow_field" (the allowlist field the link's read-only tools are added to, when
# "readonly_fields" sets one: without them an allowlist leaves the role no editor tool at all) and "all" (the entry
# that withholds every MCP tool of every server, added where the link has no read-only tools: Epic's MCP, or no link).
EDITOR_WRITER_TOOLS = {
    "bridge": ["ue_run_python", "ue_console", "ue_live_coding_compile", "ue_run_tests", "ue_graph_import",
               "ue_graph_edit", "ue_graph_compile", "ue_graph_screenshot"],
    "native": ["call_tool"],
}

# 6.1 (--readonly-mcp): how an agent names every tool of one MCP server in a read-only role's tool list, from its own
# documentation: Claude Code `mcp__<server>__*` (code.claude.com/docs/en/sub-agents, "Give the subagent every tool from
# one server"; the server as its tool names spell it, docs/en/permissions "MCP"), GitHub Copilot `<server>/*`
# (docs.github.com/en/copilot/reference/custom-agents-configuration), Gemini CLI `mcp_<server>_*` (geminicli.com/docs/
# core/subagents). The same table as uak.py READONLY_MCP_FORMS (test_60.py compares them); an agent not in it gives
# its read-only roles no such server, and setup says so.
READONLY_MCP_FORMS = {"claude": "mcp__{server}__*", "copilot": "{server}/*", "gemini": "mcp_{server}_*"}


def claude_server_spelling(name):
    """An MCP server's name as Claude Code writes it in its tool names (uak.py has the same function)."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(name or ""))


EMPTY_JSON_FORMATS = ("antigravity", "gemini")


def _posix_walk_up(env_var, agent, extra="", missing_json=""):
    """Build a POSIX sh hook command that starts from ${env_var} (converting Windows drive/UNC paths for Git Bash
    without disturbing POSIX paths containing literal backslashes), walks up to find {uak}, falls back to $PWD if
    not found, and exits cleanly with host-appropriate output when launched outside any AgentKit workspace."""
    if env_var:
        init = (
            'd="${{%s}}"; [ -n "$d" ] || d="$PWD"; '
            'case "$d" in [A-Za-z]:\\\\*|\\\\\\\\*) '
            'd="$(cygpath -u "$d" 2>/dev/null || printf \'%%s\' "$d" | tr \'\\\\\' \'/\')" ;; esac; '
            % env_var
        )
        fallback = (
            'if [ ! -f "$d/{uak}" ]; then d="$PWD"; '
            'while [ ! -f "$d/{uak}" ] && [ "$d" != "${{d%/*}}" ]; do d="${{d%/*}}"; done; fi; '
        )
    else:
        init = 'd="$PWD"; '
        fallback = ''
    if missing_json:
        # missing_json is pre-escaped for str.format (e.g. "{{}}" or '{{"continue": true}}')
        miss = "{{ printf '%s\\n'; exit 0; }}" % missing_json
    else:
        miss = "exit 0"
    return (
        init +
        'while [ ! -f "$d/{uak}" ] && [ "$d" != "${{d%/*}}" ]; do d="${{d%/*}}"; done; ' +
        fallback +
        '[ -f "$d/{uak}" ] || %s; ' % miss +
        'exec sh "$d/{uak}" hook {event} --agent %s%s' % (agent, extra)
    )


def _win_py_walk_up(env_var, missing_json=""):
    """Single-line Python -c launcher that resolves uak.py by checking sys.argv[1] first, then walking up from
    env_var and os.getcwd() (deduplicated). Uses zero double quotes, $, backticks or newlines so it also embeds
    safely inside PowerShell single quotes. Literal braces are doubled for str.format()."""
    miss = "(print('%s'),sys.exit(0))" % missing_json if missing_json else "sys.exit(0)"
    code = (
        "import os,sys,runpy;"
        "r=sys.argv[1];"
        "e0=os.environ.get('%s','');"
        "en=e0.replace('\\\\','/').rstrip('/');"
        "rn=r.replace('\\\\','/');"
        "q=rn[len(en):].lstrip('/') if en and (rn.lower().startswith(en.lower()+'/') or rn.lower()==en.lower()) "
        "else (rn.split('}/',1)[1] if rn.startswith('${') and '}/' in rn else rn.lstrip('/'));"
        "a=lambda d:[d]+(a(os.path.dirname(d)) if os.path.dirname(d)!=d else []);"
        "f=next((p for p in [r]+[os.path.join(d,q) for s in dict.fromkeys((e0,os.getcwd())) if s "
        "for d in a(os.path.abspath(s))] if os.path.isfile(p)),None);"
        "%s if not f else None;"
        "sys.argv=[f]+sys.argv[2:];runpy.run_path(f,run_name='__main__')"
    ) % (env_var, miss)
    return code.replace("{", "{{").replace("}", "}}")


def _ps_single_literal(text):
    return "'" + str(text).replace("'", "''") + "'"


def _antigravity_cmd_chain(levels=8):
    """Build an 8-level quote-free cmd.exe walk-up chain (. through 7 parent folders) with `else (echo {})`."""
    parts = []
    for depth in range(levels):
        prefix = "..\\" * depth
        p = prefix + "{uak_cmd}"
        head = "if exist" if depth == 0 else "else if exist"
        parts.append("%s %s (%s hook {event} --agent antigravity)" % (head, p, p))
    parts.append("else (echo {{}})")
    return " ".join(parts)


BUILTIN = [
    # ---------------------------------------------------------------- tier A (golden-tested)
    {
        "id": "claude", "name": "Claude Code", "tier": "A", "verified_against": "Claude Code 2.1 (2026-10)",
        "detect": {"commands": ["claude"], "paths": [".claude", "CLAUDE.md", ".mcp.json"], "home": [".claude"]},
        "nested_agents_md": False,
        "outputs": [
            {"kind": "block", "path": "CLAUDE.md", "id": "agentkit", "template": "instructions/CLAUDE.md", "position": "top"},
            # "project_copy": also written into the .uproject folder when agents are opened above it (see "hooks")
            {"kind": "deny", "path": ".claude/settings.json", "key": ["permissions", "deny"], "project_copy": True},
            # (6.x to 7.7 allowed mcp__visualize__show_widget and read_me here: the report was drawn in the chat with
            # them. 7.8: the report goes to the overlay window with `uak report`, so the kit asks for neither)
            # 7.99, with the overlay on: Claude Code's step list (TaskCreate, TaskUpdate), which the window's PLAN box
            # shows. code.claude.com/docs/en/tools-reference: the task tools "are available by default only on Opus
            # 4.7, Sonnet 4.6, Haiku 4.5, and earlier models"; on newer models CLAUDE_CODE_ENABLE_TODO_TOOLS=1
            # (2.1.233 or newer) turns them on. Without them the agent made no list and the box stayed empty. An owner
            # who does not want the list sets the variable to 0 in their own ~/.claude/settings.json or (local files)
            # changes it here; setup writes "1" again on its next run (the manifest owns the key).
            {"kind": "json", "path": ".claude/settings.json", "key": ["env", "CLAUDE_CODE_ENABLE_TODO_TOOLS"],
             "value": "1", "project_copy": True, "needs": "overlay", "last": True},
        ],
        # Tool hooks (code.claude.com/docs/en/hooks): every entry runs `uak hook <event> --agent claude`, which reads
        # the hook JSON on stdin and answers with hookSpecificOutput.permissionDecision (deny/ask) or nothing.
        # $CLAUDE_PROJECT_DIR is the folder Claude Code was started in (the workspace). A shell-form command runs
        # through `sh -c` on macOS and Linux and Git Bash on Windows, so the POSIX launcher works there; on Windows
        # without Git Bash it runs in PowerShell, where it cannot (uak doctor and setup say so). With local files, or
        # no version control, on Windows, hook_outputs writes the exec form instead ("command_exec": Python started
        # directly, no shell; Claude Code 2.1.139 or newer). The shell matchers name Bash, PowerShell and Monitor: the
        # PowerShell tool is Claude's main shell on Windows (on by default with Git Bash for claude.ai and Console
        # accounts, always without it), and Monitor runs shell commands in the background. Every MCP tool of every
        # server reaches PreToolUse too ("mcp__.*", code.claude.com/docs/en/hooks "Match MCP tools"), with or without
        # an editor link: the hook tells the editor's server by the project's MCP config, not by one name (Epic's
        # proxy renames it), denies a read-only role's calls to it and holds the Director to strict delegation there.
        # Where the settings load from (code.claude.com/docs/en/settings, 6.0): .claude/settings.json only from the
        # folder Claude Code is started in, never from a parent. So with the .uproject in a subfolder of the workspace
        # ("project_copy") the deny list and the hooks are also written into that folder's own settings file, with the
        # launcher path as that folder sees it: a session started next to the .uproject has the walls too.
        # .claude/settings.local.json (local files) is read from the git repository's root when Claude Code starts in
        # a subfolder (2.1.211 or newer, not on Windows), while $CLAUDE_PROJECT_DIR is still the start folder: the
        # hook lines therefore look for the launcher in the start folder, walk up to the workspace, fall back to $PWD,
        # and exit 0 cleanly if no launcher exists.
        # The variable is spelled "${CLAUDE_PROJECT_DIR}" inside double quotes, as the hooks page asks for a shell-form
        # line ("Reference scripts by path"): `sh` reads it like the bare spelling 5.8 wrote, and it is the one
        # spelling Claude Code rewrites for PowerShell.
        "hooks": {"path": ".claude/settings.json", "key": ["hooks"], "format": "claude", "project_copy": True,
                  "command": _posix_walk_up("CLAUDE_PROJECT_DIR", "claude"), "attribution": True,
                  "command_local": _posix_walk_up("CLAUDE_PROJECT_DIR", "claude"),
                  "command_exec": ["{python}", "-X", "utf8", "-c", _win_py_walk_up("CLAUDE_PROJECT_DIR"),
                                   "${{CLAUDE_PROJECT_DIR}}/{uak}.py", "hook", "{event}", "--agent", "claude"],
                  "events": [{"name": "PreToolUse", "event": "pre-tool",
                              "matcher": "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor", "timeout": 20},
                             {"name": "PreToolUse", "event": "pre-tool", "matcher": CLAUDE_MCP_MATCHER,
                              "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool",
                              "matcher": "Edit|Write|NotebookEdit|Bash|PowerShell|Monitor", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool", "matcher": CLAUDE_MCP_MATCHER,
                              "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool",
                              "matcher": "Agent|Task|SendMessage|AskUserQuestion|WebFetch|WebSearch", "timeout": 20},
                             {"name": "PostToolUseFailure", "event": "post-tool-failure", "timeout": 10},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             # SubagentStart/SubagentStop cannot block here; uak only logs them (specialist runs
                             # for the report) and answers nothing
                             {"name": "SubagentStart", "event": "subagent-start", "timeout": 10},
                             {"name": "SubagentStop", "event": "subagent-stop", "timeout": 10},
                             # Stop (end of every turn), Interrupt, StopFailure, SessionEnd and PreCompact only rewrite
                             # the handoff note for the next session (AgentKit/.local/handoff.md); uak answers nothing,
                             # so they never block a stop or a compaction
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             {"name": "Interrupt", "event": "interrupt", "timeout": 3},
                             {"name": "StopFailure", "event": "stop-failure", "timeout": 10},
                             {"name": "SessionEnd", "event": "session-end", "timeout": 10},
                             {"name": "PreCompact", "event": "pre-compact", "timeout": 10},
                             # 6.3 / 10.55 (M25), the overlay (only when it is on): background hooks ("async": Claude
                             # Code does not wait for them and reads no answer from them). Scoped to tools not already
                             # handled by sync pre-tool so we never spawn duplicate parallel hooks on edits/shell/MCP.
                             {"name": "PreToolUse", "event": "activity", "async": True, "timeout": 10,
                              "matcher": "Read|Grep|Glob|WebFetch|WebSearch|Skill|TodoWrite|TaskCreate|TaskUpdate|EnterPlanMode|ExitPlanMode|AskUserQuestion",
                              "needs": "overlay"},
                             # 10.46 / 10.55 (M11): synchronous PreToolUse gate for delegation, worktrees, triggers,
                             # and background task stops; placed after activity so existing settings upgrade in-place
                             {"name": "PreToolUse", "event": "pre-tool",
                              "matcher": "Agent|Task|SendMessage|EnterWorktree|CronCreate|RemoteTrigger|ScheduleWakeup|TaskStop",
                              "timeout": 20},
                             {"name": "UserPromptSubmit", "event": "activity", "async": True, "timeout": 10,
                              "needs": "overlay"},
                             {"name": "PermissionRequest", "event": "activity", "async": True, "timeout": 10,
                              "needs": "overlay"},
                             # 7.91: the question as Claude Code shows it, also where PermissionRequest does not run
                             # (a sandboxed command's network request) and for a question of an MCP server; Claude
                             # Code sends it once the question has waited about six seconds (docs: hooks,
                             # Notification). The window keeps one question, whichever line comes first.
                             {"name": "Notification", "event": "activity", "async": True, "timeout": 10,
                              "matcher": "permission_prompt|elicitation_dialog|elicitation_url_dialog",
                              "needs": "overlay"},
                             # 6.5, the overlay's checklist: the number Claude Code gives a new step of its own
                             # list is only in the tool's answer. 7.99: and the plan the human approved (its answer
                             # carries the plan: docs, hooks, ExitPlanMode "tool_response.plan")
                             {"name": "PostToolUse", "event": "activity", "matcher": "TaskCreate|ExitPlanMode",
                              "async": True, "timeout": 10, "needs": "overlay"}]},
        # Subagents may nest unless the Agent tool is denied (code.claude.com/docs/en/sub-agents).
        # A read-only role also loses the editor link's writer tools (MCP tool names, code.claude.com/docs/en/
        # sub-agents "Restrict which tools a subagent can use"); it keeps its shell, which the hooks keep read-only.
        "agents": {"dir": ".claude/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}",
                              "disallowedTools": _CLAUDE_NO_DELEGATION},
                   "readonly_fields": {"disallowedTools": _CLAUDE_READONLY_DENY, "tools": _CLAUDE_READONLY_TOOLS},
                   "readonly_editor": {"field": "disallowedTools", "deny": True, "tool": "mcp__{server}__{tool}",
                                       "server": "mcp__{server}", "allow_field": "tools", "all": "mcp__*"}},
        "rules": {"dir": ".claude/rules", "ext": ".md", "fields": {"paths": "{applies_to}"}},
        "skills": {"dirs": [".claude/skills"]},
        "mcp": [{"path": ".mcp.json", "key": ["mcpServers"], "entry": {"type": "http", "url": "{url}"}}],
    },
    {
        "id": "codex", "name": "OpenAI Codex", "tier": "A",
        "verified_against": "Codex CLI 0.179+ / GPT-6.3 Astra (2026-12)",
        "detect": {"commands": ["codex"], "paths": [".codex"], "home": [".codex"]},
        "nested_agents_md": True,
        # Custom agents inherit the parent's sandbox_mode, approval_policy and mcp_servers (those keys in the agent
        # TOML are ignored). Read-only roles set features.request_permissions_tool = false so they cannot ask to
        # widen permissions mid-turn, while the role prompt and hooks guard edits. Nesting is off by default
        # (agents.max_depth = 1: only the root session spawns), with no per-agent field.
        "agents": {"dir": ".codex/agents", "ext": ".toml", "format": "toml", "body_field": "developer_instructions",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "readonly_fields": {"features": {"request_permissions_tool": False}}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".codex/config.toml", "format": "toml", "table": "mcp_servers", "entry": {"url": "{url}"}}],
        # 9.9 / 10.50, hooks (openai/codex, Codex CLI 0.179+ / GPT-6.3 Astra). Each config folder may hold a
        # hooks.json: {"hooks": {<Event>: [{"matcher", "hooks": [{"type": "command", "command", "commandWindows",
        # "timeout" in seconds}]}]}}, Claude Code's file form and event names. Codex runs a project's hook only once
        # the human has trusted it (it keeps a hash per hook; a new or changed line is "untrusted" and does not run),
        # and .codex/ itself only loads in a trusted project.
        # On POSIX the line runs through the user's shell (`$SHELL -lc`) in the session's folder; on Windows Codex
        # runs commandWindows through PowerShell (pwsh / Windows PowerShell). Both walk up from the working folder
        # to the launcher so hooks work from subfolders too. commandWindows uses zero embedded double quotes, the
        # call operator (&) so PowerShell runs uak.cmd instead of printing its path, and direct invocation so raw
        # UTF-8 stdin is inherited without PowerShell $input encoding changes.
        # PreToolUse has no matcher: every tool comes ("Bash", "exec_command", "code_mode_exec", "apply_patch",
        # mcp__server__tool ...), so the overlay sees reads and searches too. Only a deny counts in the answer
        # ("ask" is unsupported: `uak hook` denies with how to get the human's yes).
        "hooks": {"path": ".codex/hooks.json", "key": ["hooks"], "format": "claude", "inner_quote": True,
                  "attribution": True,
                  "command": "sh -c 'd=\"$PWD\"; while [ ! -f \"$d/{uak}\" ] && [ \"$d\" != \"${{d%/*}}\" ]; "
                             "do d=\"${{d%/*}}\"; done; [ -f \"$d/{uak}\" ] || exit 0; "
                             "exec sh \"$d/{uak}\" hook {event} --agent codex'",
                  "command_windows": "$d=(Get-Location).ProviderPath; while($d -and !(Test-Path -LiteralPath (Join-Path $d {uak_cmd_ps}))){{$p=Split-Path -Parent $d; if($p -eq $d){{$d=''}}else{{$d=$p}}}}; if($d){{& (Join-Path $d {uak_cmd_ps}) hook {event} --agent codex; exit $LASTEXITCODE}}",
                  "events": [{"name": "PreToolUse", "event": "pre-tool", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool", "matcher": "Bash|exec_command|code_mode_exec|apply_patch|mcp__.*",
                              "timeout": 20},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             {"name": "SubagentStart", "event": "subagent-start", "timeout": 10},
                             {"name": "SubagentStop", "event": "subagent-stop", "timeout": 10},
                             # Stop, SessionEnd, PreCompact and Interrupt rewrite the handoff note; uak answers nothing
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             # Codex cuts SessionEnd and Interrupt off after 3 seconds (1s default, 3s max)
                             {"name": "SessionEnd", "event": "session-end", "timeout": 3},
                             {"name": "PreCompact", "event": "pre-compact", "timeout": 10},
                             # the overlay (only when it is on): the human's request and native approval prompts
                             {"name": "UserPromptSubmit", "event": "prompt", "timeout": 10, "needs": "overlay"},
                             {"name": "Interrupt", "event": "interrupt", "timeout": 3},
                             {"name": "PermissionRequest", "event": "activity", "async": True, "timeout": 10,
                              "needs": "overlay"}]},
        # (what the human must do for the hooks is in generate.hooks_notes: it is said only when they are written)
        "notes": ["Codex only loads .codex/config.toml, .codex/agents/ and .codex/hooks.json for trusted projects. "
                  "Open the folder with `codex` once and trust it (`uak doctor` checks this)."],
    },
    {
        "id": "copilot", "name": "GitHub Copilot (VS Code, Visual Studio, CLI)", "tier": "A",
        "verified_against": "VS Code 1.143 / Copilot CLI (2026-10)",
        "detect": {"commands": ["copilot"], "paths": [".github/copilot-instructions.md", ".github/agents",
                                                       ".github/instructions"], "home": [".copilot"]},
        "nested_agents_md": True,
        "outputs": [
            {"kind": "block", "path": ".github/copilot-instructions.md", "id": "agentkit",
             "template": "instructions/pointer.md", "position": "top"},
        ],
        # Path rules as well as nested AGENTS.md: Copilot CLI, the cloud agent and the VS Code Copilot harness load
        # nested AGENTS.md, but Visual Studio and the VS Code Local harness do not; all of them read
        # .github/instructions/*.instructions.md whose applyTo (one comma-separated glob string) matches the file.
        "rules": {"dir": ".github/instructions", "ext": ".instructions.md", "fields": {"applyTo": "{applies_to_csv}"},
                  "with_nested": True},
        # Copilot CLI and the cloud agent load only .github/agents (and ~/.copilot/agents), so specialists are always
        # written here. "agents: []" blocks subagents in VS Code; the CLI/cloud agent document no such field, so the
        # prompt guards there. The reviewer's "tools" keeps only the read/search aliases.
        # include-custom-instructions: Copilot CLI runs a custom agent used as a subagent WITHOUT AGENTS.md,
        # copilot-instructions.md and CLAUDE.md unless this is true (docs.github.com/en/copilot/how-tos/copilot-cli/
        # customize-copilot/create-custom-agents-for-cli). VS Code lists it as a Copilot-schema field it does not
        # forward (its subagents inherit the instructions anyway); at worst its editor flags it in the Local harness,
        # as it flags "agents" in the Copilot one, and the file still loads.
        # Picker: user-invocable (default true) also hides an agent from Copilot CLI's /agent, and the CLI does not
        # read .claude/agents, so specialists stay pickable. Cost: with Claude enabled, VS Code (which also lists
        # .claude/agents) shows each specialist twice; no field hides an agent in VS Code only. The director is
        # never a subagent: disable-model-invocation keeps the CLI, the cloud agent and VS Code from delegating to it.
        # MCP tools are named "server/tool" in "tools" (docs.github.com/en/copilot/reference/custom-agents-configuration).
        "agents": {"dir": ".github/agents", "ext": ".agent.md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "agents": "{no_agents}",
                              "include-custom-instructions": True},
                   "readonly_fields": {"tools": ["read", "search"]},
                   "readonly_editor": {"field": "tools", "tool": "{server}/{tool}"},
                   "director": {"fields": {"name": "uak-director", "description": "{description}",
                                           "agents": "{specialist_names}", "disable-model-invocation": True}}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".vscode/mcp.json", "key": ["servers"], "entry": {"type": "http", "url": "{url}"}},
                {"path": ".mcp.json", "key": ["mcpServers"], "entry": {"type": "http", "url": "{url}"}}],
        "notes": ["Copilot cloud agent reads MCP servers from the repository settings page, not from files."],
        # Hooks (docs.github.com Copilot hooks reference): .github/hooks/*.json {"version": 1, "hooks": {preToolUse:
        # [{type: command, bash, powershell, cwd, timeoutSec}]}}; payload {sessionId, cwd, toolName, toolArgs (JSON
        # string)}; output {"permissionDecision", "permissionDecisionReason"}. cwd "." is the repository root. On
        # Windows the CLI runs pwsh, which must pipe its own stdin to the launcher ($input).
        "hooks": {"path": ".github/hooks/uak-agentkit.json", "key": ["hooks"], "format": "copilot",
                  "command": "d=\"$PWD\"; while [ ! -f \"$d/{uak}\" ] && [ \"$d\" != \"${{d%/*}}\" ]; "
                             "do d=\"${{d%/*}}\"; done; [ -f \"$d/{uak}\" ] || exit 0; "
                             "exec sh \"$d/{uak}\" hook {event} --agent copilot", "attribution": True,
                  "command_powershell": "$d=(Get-Location).ProviderPath; while($d -and !(Test-Path -LiteralPath (Join-Path $d {uak_cmd_ps}))){{$p=Split-Path -Parent $d; if($p -eq $d){{$d=''}}else{{$d=$p}}}}; if($d){{[Console]::InputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $input | & (Join-Path $d {uak_cmd_ps}) hook {event} --agent copilot; exit $LASTEXITCODE}}",
                  "events": [{"name": "preToolUse", "event": "pre-tool", "timeout": 20,
                              "matcher": "bash|powershell|create|edit|str_replace_editor|apply_patch"},
                             {"name": "postToolUse", "event": "post-tool", "timeout": 20,
                              "matcher": "bash|powershell|create|edit|str_replace_editor|apply_patch"},
                             {"name": "sessionStart", "event": "session-start", "timeout": 30},
                             {"name": "subagentStart", "event": "subagent-start", "timeout": 10},
                             {"name": "subagentStop", "event": "subagent-stop", "timeout": 10},
                             # agentStop (end of every turn), sessionEnd and preCompact only rewrite the handoff
                             # note (AgentKit/.local/handoff.md); uak prints no decision, so agentStop never forces
                             # another turn
                             {"name": "agentStop", "event": "stop", "timeout": 10},
                             {"name": "sessionEnd", "event": "session-end", "timeout": 10},
                             {"name": "preCompact", "event": "pre-compact", "timeout": 10},
                             # 7.7, the overlay (only when it is on): the human's request ({sessionId, prompt}; the
                             # output of this event is dropped), so the window groups the history as in Claude Code
                             {"name": "userPromptSubmitted", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    {
        "id": "cursor", "name": "Cursor", "tier": "A", "verified_against": "Cursor 2.5 (2026-10)",
        "detect": {"commands": ["cursor", "cursor-agent"], "paths": [".cursor", ".cursorrules"], "home": [".cursor"]},
        "nested_agents_md": True,
        "outputs": [{"kind": "ignore", "path": ".cursorignore"}],
        # Always written: Cursor cannot read Codex TOML and ignores Claude's disallowedTools, and .cursor/agents
        # takes precedence over .claude/agents and .codex/agents for same-named agents (cursor.com/docs/context/
        # subagents). No field disables nesting (Cursor caps it at one level below a subagent), so the prompt is the
        # only no-delegation guard.
        "agents": {"dir": ".cursor/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "model": "inherit"},
                   "readonly_fields": {"readonly": True}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".cursor/mcp.json", "key": ["mcpServers"], "entry": {"url": "{url}"}}],
        # Hooks: .cursor/hooks.json {"version": 1, "hooks": {<event>: [{command, timeout, failClosed}]}}. preToolUse
        # covers edits and shell commands (beforeShellExecution would double up on shell); afterFileEdit and
        # afterShellExecution feed the touched-files log. Cursor's "ask" is not reliably enforced, so uak answers
        # deny with instructions instead (HUMAN_OK_MARKER). $CURSOR_PROJECT_DIR is set for hook processes.
        "hooks": {"path": ".cursor/hooks.json", "key": ["hooks"], "format": "cursor",
                  "command": _posix_walk_up("CURSOR_PROJECT_DIR", "cursor", extra=" --cursor-event {name}"),
                  "command_prompt": _posix_walk_up("CURSOR_PROJECT_DIR", "cursor", extra=" --cursor-event {name}",
                                                   missing_json='{{"continue": true}}'),
                  "events": [{"name": "preToolUse", "event": "pre-tool", "timeout": 20},
                             {"name": "afterFileEdit", "event": "post-tool", "timeout": 20},
                             {"name": "afterShellExecution", "event": "post-tool", "timeout": 20},
                             {"name": "sessionStart", "event": "session-start", "timeout": 30},
                             # subagentStart may answer a permission; uak prints nothing (allow) and only logs
                             {"name": "subagentStart", "event": "subagent-start", "timeout": 10},
                             {"name": "subagentStop", "event": "subagent-stop", "timeout": 10},
                             # stop (end of every turn) and sessionEnd only rewrite the handoff note
                             # (AgentKit/.local/handoff.md); uak prints nothing, so stop never sends a follow-up
                             {"name": "stop", "event": "stop", "timeout": 10},
                             {"name": "sessionEnd", "event": "session-end", "timeout": 10},
                             # 7.7, the overlay (only when it is on): the human's request (beforeSubmitPrompt
                             # {prompt}; uak answers {"continue": true}, never a block). (7.7 also had
                             # afterAgentResponse for the report as text; 7.8: the report goes with `uak report`)
                             {"name": "beforeSubmitPrompt", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    {
        "id": "gemini", "name": "Gemini CLI", "tier": "A",
        "verified_against": "Gemini CLI 0.68 docs and source (2026-11)",
        # Since 2026-06-18 Gemini CLI is for Gemini Code Assist Standard / Enterprise, Code Assist for GitHub and paid
        # API / Vertex keys only; free, Google AI Pro and Ultra users moved to Antigravity (gemini-cli README).
        # Detection: only the `gemini` command, or this project's own .gemini/settings.json. ~/.gemini is no sign:
        # every Antigravity product keeps its files there (~/.gemini/antigravity-cli, ~/.gemini/config), Gemini CLI's
        # own files in it (settings.json, oauth_creds.json) stay after a move to Antigravity, and both read GEMINI.md.
        "detect": {"commands": ["gemini"], "paths": [".gemini/settings.json"]},
        "list_note": "since June 2026 only for Gemini Code Assist (enterprise) and paid API keys; free, Google AI "
                     "Pro and Ultra users use Antigravity",
        "nested_agents_md": True,
        "outputs": [
            # "project_copy": Gemini CLI reads .gemini/settings.json only from the folder it is started in (gemini-cli
            # docs/hooks: "Project settings: .gemini/settings.json in the current directory"), so the context file
            # names and the hooks also go into the .uproject folder when agents are opened above it
            {"kind": "jsonlist", "path": ".gemini/settings.json", "key": ["context", "fileName"],
             "items": ["AGENTS.md", "GEMINI.md"], "project_copy": True},
            {"kind": "ignore", "path": ".geminiignore"},
            {"kind": "ignore", "path": ".aiexclude"},
        ],
        # Subagents cannot call subagents (enforced by Gemini CLI). Omitted "tools" = inherit all. An MCP tool's name is
        # always mcp_{serverName}_{toolName} (geminicli.com/docs/tools/mcp-server).
        # timeout_mins / max_turns default to 10 / 30 (geminicli.com/docs/core/subagents): a wall-clock limit on the
        # whole run, which a UE build plus `uak test` (its own default timeout is 60 minutes) easily exceeds.
        "agents": {"dir": ".gemini/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "timeout_mins": 120,
                              "max_turns": 100},
                   "readonly_fields": {"tools": ["read_file", "read_many_files", "list_directory", "glob",
                                                "grep_search"]},
                   "readonly_editor": {"field": "tools", "tool": "mcp_{server}_{tool}"}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".gemini/settings.json", "key": ["mcpServers"], "entry": {"httpUrl": "{url}"}}],
        # Hooks (gemini-cli docs/hooks): BeforeTool / AfterTool with a regex matcher on the tool name; timeout is in
        # milliseconds; output {"decision": "deny", "reason"}; no ask decision (uak denies with instructions).
        # Gemini CLI shows a warning the first time it sees a project hook line and then runs it (with its "trusted
        # folders" setting on, only in a trusted folder). $GEMINI_PROJECT_DIR is set for hooks.
        # Which shell (packages/core/src/utils/shell-utils.ts, hookRunner.ts): `bash -c` on macOS and Linux; on
        # Windows PowerShell (-NoProfile -NonInteractive -Command), where the `sh` line cannot run (most likely the
        # call then goes through unchecked: the exit code of that failure was not confirmed). A settings file has
        # no per-system field, so: with local files or without version control on Windows (the file is this
        # computer's own), hook_outputs writes "command_powershell" instead:
        # Python started directly with the call operator, the launcher's folder from the real environment variable
        # inside double quotes (Gemini's own tests start `node "<script>"` this way, and the hook JSON arrives on
        # stdin); a shared file keeps the `sh` line, and setup and `uak doctor` say that Gemini CLI on Windows then
        # has no hooks.
        # The folder: Gemini CLI sets GEMINI_PROJECT_DIR in the hook's environment (docs/hooks/index.md) and also
        # replaces the exact text $GEMINI_PROJECT_DIR in the line with the shell-quoted start folder (hookRunner.ts
        # expandCommand). 5.8 wrote `sh $GEMINI_PROJECT_DIR/{uak}`: the replaced text was quoted, the rest was not, so
        # a project folder with a space below the start folder cut the line in two and every write and shell call
        # was denied. The line now reads the real variable inside double quotes (the ${...} spelling, which the text
        # replace does not touch), so the whole launcher path is one word whatever it holds.
        "hooks": {"path": ".gemini/settings.json", "key": ["hooks"], "format": "gemini", "project_copy": True,
                  "command": _posix_walk_up("GEMINI_PROJECT_DIR", "gemini", missing_json="{{}}"),
                  "command_powershell": "& {python_ps} -X utf8 -c " +
                                        _ps_single_literal(_win_py_walk_up("GEMINI_PROJECT_DIR", missing_json="{}")) +
                                        " \"$env:GEMINI_PROJECT_DIR/{uak_ps}.py\" hook {event} --agent gemini",
                  "events": [{"name": "BeforeTool", "event": "pre-tool", "matcher": "write_file|replace|run_shell_command",
                              "timeout": 20},
                             {"name": "AfterTool", "event": "post-tool", "matcher": "write_file|replace|run_shell_command",
                              "timeout": 20},
                             # SessionEnd only rewrites the handoff note (AgentKit/.local/handoff.md); it is advisory
                             # in Gemini CLI and uak answers nothing, so it never blocks the exit
                             {"name": "SessionEnd", "event": "session-end", "timeout": 10},
                             # SessionStart (docs/hooks/reference.md: additionalContext goes into the session; it
                             # never blocks the start): the line "UE AgentKit ... hooks are active" is the agent's own
                             # proof that the hooks run in this folder and this shell. Last in this list (new in 6.0):
                             # setup adds a new event at the end of the hooks object of a project it updates, so a
                             # new project gets the same key order
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             # 7.7, the overlay (only when it is on): BeforeAgent hands over the human's request
                             # (`prompt`), AfterAgent the end of the turn; uak answers {} (no decision: never a blocked
                             # turn or a retry). Last, as above
                             {"name": "BeforeAgent", "event": "prompt", "timeout": 10, "needs": "overlay"},
                             {"name": "AfterAgent", "event": "stop", "timeout": 10, "needs": "overlay"}]},
    },
    {
        "id": "antigravity", "name": "Google Antigravity (App, IDE, agy)", "tier": "A",
        # read from Google's documentation (antigravity.google/docs) and the agy changelog; not run in a real
        # Antigravity App, IDE or agy
        "verified_against": "Antigravity docs and App 2.38+ / agy 1.5.22+ (2026-12; not run)",
        # Home folders (antigravity.google/docs/hooks, customization-discovery, getting-started): agy keeps its files
        # in ~/.gemini/antigravity-cli, the App in ~/.gemini/antigravity, the IDE in ~/.gemini/antigravity-ide, all
        # three share ~/.gemini/config, the IDE extensions keep their own agy in ~/.gemini/bin, and the installer
        # puts agy in ~/.local/bin (AppData/Local/agy/bin on Windows), which is often not on PATH.
        "detect": {"commands": ["agy", "antigravity"],
                   "paths": [".agents/rules", ".agents/mcp_config.json", ".agents/hooks.json", ".agents/rules.json",
                             ".agents/agents.json", ".agent"],
                   "home": [".gemini/antigravity-cli", ".gemini/antigravity", ".gemini/antigravity-ide",
                            ".gemini/config", ".gemini/bin/agy.version.json", ".local/bin/agy",
                            "AppData/Local/agy/bin"]},
        # Antigravity loads AGENTS.md from the folder it is started in and its parents up to the repository root,
        # never from a subfolder (antigravity.google/docs/rules: "Antigravity doesn't load rules from subfolders
        # below the workspace folder, even when the agent reads or edits files there"). So no nested AGENTS.md is
        # promised for it: the folder rules go to .agents/rules/ as that page defines them. A rule file must start
        # with frontmatter that has a valid `trigger` (a file without it is dropped silently); `trigger: glob` loads
        # the rule when the agent works on a file that matches `globs`, one quoted string of comma-separated
        # patterns; only the folder's own .md files are read (no subfolders); a file is cut at 24,000 bytes
        # (doctor.SIZE_LIMITS).
        "nested_agents_md": False,
        "rules": {"dir": ".agents/rules", "ext": ".md",
                  "fields": {"trigger": "glob", "globs": "{applies_to_spaced}", "description": "{description}"}},
        # 10.46: active Antigravity tool names (antigravity.google/docs/hooks, subagents): read_file, write_file,
        # edit_file, run_command, manage_task (retired legacy names view_file/write_to_file/replace_file_content can
        # hang custom subagents; uak.py hooks still recognize both sets). subagent: true and mainAgent: false keep
        # specialists out of the primary chat selector; inheritMcp: true explicitly shares workspace MCP servers with
        # writing specialists, while read-only roles and housekeeper set inheritMcp: false. Delegation tools
        # (invoke_subagent, define_subagent, manage_subagents, schedule) are left out on purpose; hooks also enforce
        # no-delegation and read-only shell limits on read-only roles (read_file + run_command with inheritMcp: false).
        "agents": {"dir": ".agents/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "model": "inherit",
                              "subagent": True, "mainAgent": False, "inheritMcp": True,
                              "tools": ["read_file", "write_file", "edit_file", "run_command", "manage_task"]},
                   "housekeeper_fields": {"inheritMcp": False},
                   "readonly_fields": {"tools": ["read_file", "run_command"], "inheritMcp": False},
                   "readonly_editor": None},
        # printed by setup on every run (so: no word "warning" in it)
        "notes": ["its specialists (.agents/agents, with a `tools` list) and folder rules (.agents/rules) follow "
                  "Google's documentation and were not tried in a real Antigravity. Check once: ask a specialist, "
                  "for example uak-gameplay-engineer, to change one file. If it hangs or cannot edit, the kit's "
                  "README.md says what to do (\"If an Antigravity specialist hangs\"). Google documents custom "
                  "agents for the App and agy; in the IDE the main agent may have to follow the role files itself."],
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".agents/mcp_config.json", "key": ["mcpServers"], "entry": {"serverUrl": "{url}"}}],
        # Hooks (antigravity.google/docs/hooks; the App, the IDE and agy all read <workspace>/.agents/hooks.json).
        # The file maps hook NAMES to their events, so AgentKit's entries sit under one name of their own ("key") and
        # other hooks in the file stay as they are. PreToolUse / PostToolUse take groups {"matcher", "hooks": [..]}
        # ("" matches every tool: both active and legacy file tools, subagents, MCP); SessionStart and Stop take the
        # handlers directly. Antigravity App 2.38+ / CLI 1.5.22+ send rootConversationId alongside conversationId and
        # PostToolUse.result, so uak attributes subagent calls and counts specialist runs.
        "hooks": {"path": ".agents/hooks.json", "key": [ANTIGRAVITY_HOOK_NAME], "format": "antigravity",
                  "project_copy": "non_git", "attribution": True, "counts_runs": True,
                  "command": _posix_walk_up("", "antigravity", missing_json="{{}}"),
                  "command_cmd": _antigravity_cmd_chain(8),
                  "events": [{"name": "PreToolUse", "event": "pre-tool", "matcher": "", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool", "matcher": "", "timeout": 20},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             # Stop (end of every turn) rewrites the handoff note and updates overlay idle state; uak answers {}
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             # PreInvocation (overlay-only): logs new user chat & opens overlay if closed at invocationNum 0
                             {"name": "PreInvocation", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    # ---------------------------------------------------------------- tier B (data-driven, best effort)
    {
        "id": "devin", "name": "Devin Desktop / Windsurf / Devin CLI", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["devin", "windsurf"], "paths": [".devin", ".windsurf", ".windsurfrules"],
                   "home": [".codeium", ".config/devin"]},
        "nested_agents_md": True,
        # Subagents cannot spawn subagents unless "max-nesting" is set. Devin also reads .agents/agents, but always
        # gets its own copies: Antigravity's reviewer "tools" there (an alias of allowed-tools for Devin) names tools
        # Devin does not have. MCP tools are named mcp__<server>__<tool> (docs.devin.ai/cli/extensibility/mcp/overview).
        "agents": {"dir": ".devin/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "readonly_fields": {"allowed-tools": ["read", "grep", "glob"]},
                   "readonly_editor": {"field": "allowed-tools", "tool": "mcp__{server}__{tool}"}},
        "skills": _SKILLS_STD,
        # "url" is the only field Devin CLI / Devin Local document (docs.devin.ai/cli/extensibility/mcp/configuration);
        # legacy Cascade accepts "url" or "serverUrl".
        "mcp": [{"path": ".devin/mcp_config.json", "key": ["mcpServers"], "entry": {"url": "{url}"}}],
        "notes": ["Windsurf/Devin Desktop Cascade reads MCP servers from your user config only; add the "
                  "`unreal-mcp` entry there (see the snippet below)."],
        "global_mcp": {"path": "~/.config/devin/mcp_config.json", "path_windows": "%APPDATA%\\devin\\mcp_config.json",
                       "key": ["mcpServers"], "entry": {"url": "{url}"}},
    },
    {
        "id": "opencode", "name": "OpenCode", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["opencode"], "paths": [".opencode", "opencode.json", "opencode.jsonc"]},
        "nested_agents_md": False,
        "agents": {"dir": ".opencode/agents", "ext": ".md", "format": "md",
                   "fields": {"description": "{description}", "mode": "subagent", "permission": {"task": "deny"}},
                   "readonly_fields": {"permission": {"edit": "deny", "bash": "deny"}},
                   "director": {"fields": {"description": "{description}", "mode": "primary"}}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": "opencode.json", "key": ["mcp"], "entry": {"type": "remote", "url": "{url}", "enabled": True}}],
        "outputs": [{"kind": "jsonlist", "path": "opencode.json", "key": ["instructions"], "items": "{nested_agents_files}"}],
    },
    {
        "id": "kilo", "name": "Kilo Code", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["kilo", "kilocode"], "paths": [".kilo", ".kilocode", "kilo.jsonc"]},
        "nested_agents_md": True,
        "agents": {"dir": ".kilo/agents", "ext": ".md", "format": "md",
                   "fields": {"description": "{description}", "mode": "subagent", "permission": {"task": "deny"}},
                   "readonly_fields": {"permission": {"edit": "deny", "bash": "deny"}},
                   "director": {"fields": {"description": "{description}", "mode": "primary"}}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".kilo/kilo.jsonc", "key": ["mcp"], "entry": {"type": "remote", "url": "{url}", "enabled": True}}],
    },
    {
        "id": "kiro", "name": "Kiro (IDE / CLI)", "tier": "B", "verified_against": "Kiro 1.0 / CLI V3 (2026-10)",
        "detect": {"commands": ["kiro", "kiro-cli"], "paths": [".kiro"], "home": [".kiro"]},
        "nested_agents_md": True,
        # Tools not listed in a Kiro agent are unavailable, so specialists get everything ("*" = built-ins + MCP)
        # except "subagent" (delegation); the reviewer gets only the "read" category (plus "@server/tool" MCP tools,
        # kiro.dev/docs/custom-agents/configuration-reference).
        "agents": {"dir": ".kiro/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "tools": ["*"],
                              "excludedTools": ["subagent"], "includeMcpJson": True},
                   "readonly_fields": {"tools": ["read"]},
                   "readonly_editor": {"field": "tools", "tool": "@{server}/{tool}"}},
        "skills": {"dirs": [".kiro/skills"]},
        "mcp": [{"path": ".kiro/settings/mcp.json", "key": ["mcpServers"], "entry": {"url": "{url}"}}],
    },
    {
        "id": "junie", "name": "JetBrains Junie", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["junie"], "paths": [".junie"], "home": [".junie"]},
        "nested_agents_md": False,
        # No documented no-delegation field: the prompt guards it. A non-empty "tools" bans every other tool group, and
        # MCP access is per server ("mcpServers"), not per tool, so the reviewer gets no editor tools.
        "agents": {"dir": ".junie/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "readonly_fields": {"tools": ["Read", "Glob", "Grep"]},
                   "readonly_editor": None},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".junie/mcp/mcp.json", "key": ["mcpServers"], "entry": {"url": "{url}"}}],
    },
    {
        "id": "factory", "name": "Factory Droid", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["droid"], "paths": [".factory"], "home": [".factory"]},
        "nested_agents_md": True,
        # Droids run as subagents never get the Task tool (no nesting). Whether "read-only" includes MCP tools is not
        # documented, and an unknown tool id fails validation, so the reviewer gets no editor tools.
        "agents": {"dir": ".factory/droids", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}", "model": "inherit"},
                   "readonly_fields": {"tools": "read-only"},
                   "readonly_editor": None},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".factory/mcp.json", "key": ["mcpServers"], "entry": {"type": "http", "url": "{url}"}}],
        # 9.9, hooks (Factory-AI/factory docs/reference/hooks-reference.mdx, read 2026-12): .factory/hooks.json,
        # Claude Code's file form, payload and answer (allow / deny / ask); "timeout" in seconds;
        # $FACTORY_PROJECT_DIR is the folder Droid was started in. "The bash command to execute": which shell runs
        # it on Windows is not documented.
        # A launcher that is not there ends the line with 0 (no hooks), never with sh's own 2, which Droid reads as
        # "block" for every call. "project_copy": Droid started next to the .uproject reads that folder's file.
        "hooks": {"path": ".factory/hooks.json", "key": ["hooks"], "format": "claude", "project_copy": True,
                  "command": _posix_walk_up("FACTORY_PROJECT_DIR", "factory"),
                  "events": [{"name": "PreToolUse", "event": "pre-tool", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool",
                              "matcher": "Execute|Create|Edit|MultiEdit|ApplyPatch", "timeout": 20},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             {"name": "SessionEnd", "event": "session-end", "timeout": 10},
                             {"name": "PreCompact", "event": "pre-compact", "timeout": 10},
                             {"name": "UserPromptSubmit", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    {
        "id": "augment", "name": "Augment Code (Auggie)", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["auggie"], "paths": [".augment"], "home": [".augment"]},
        "nested_agents_md": True,
        # No documented no-delegation field: the prompt guards it.
        "agents": {"dir": ".augment/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "readonly_fields": {"disabled_tools": "edit, write, bash"}},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".augment/settings.json", "key": ["mcpServers"], "entry": {"type": "http", "url": "{url}"}}],
    },
    {
        "id": "cline", "name": "Cline", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["cline"], "paths": [".clinerules", ".cline"], "home": [".cline"]},
        "nested_agents_md": False,
        "skills": {"dirs": [".cline/skills"]},
        # The CLI's file (docs.cline.bot/mcp/adding-and-configuring-servers); the IDE extensions open their own.
        "global_mcp": {"path": "~/.cline/data/settings/cline_mcp_settings.json",
                       "path_windows": "%USERPROFILE%\\.cline\\data\\settings\\cline_mcp_settings.json",
                       "hint": "Cline CLI; in the VS Code extension open the MCP Servers icon > Configure > "
                               "Configure MCP Servers and add it there",
                       "key": ["mcpServers"], "entry": {"type": "streamableHttp", "url": "{url}"}},
    },
    {
        "id": "amp", "name": "Amp", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["amp"], "paths": [".amp"], "home": [".config/amp"]},
        "nested_agents_md": True,
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".amp/settings.json", "key": ["amp.mcpServers"], "entry": {"url": "{url}"}}],
        "notes": ["Amp asks you to approve workspace MCP servers: run `amp mcp approve unreal-mcp`."],
    },
    {
        "id": "zed", "name": "Zed", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["zed"], "paths": [".zed", ".rules"], "home": [".config/zed"]},
        "nested_agents_md": False,
        "skills": _SKILLS_STD,
        "global_mcp": {"path": "~/.config/zed/settings.json", "path_windows": "%APPDATA%\\Zed\\settings.json",
                       "key": ["context_servers"], "entry": {"url": "{url}"}},
        "notes": ["Zed uses the FIRST instruction file it finds (.rules, .cursorrules, ..., AGENTS.md). If you keep a "
                  ".rules file, make it point to AGENTS.md."],
    },
    {
        "id": "goose", "name": "Goose", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["goose"], "paths": [".goosehints", ".goose"], "home": [".config/goose"]},
        "nested_agents_md": True,
        # Goose documents only name/description/model: read-only and no-delegation rely on the prompt.
        "agents": {"dir": ".agents/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "also_reads": [".agents/agents", ".claude/agents"]},
        "skills": _SKILLS_STD,
        "global_mcp": {"path": "~/.config/goose/config.yaml",
                       "path_windows": "%APPDATA%\\Block\\goose\\config\\config.yaml",
                       "format": "yaml",
                       "hint": "if it already has an `extensions:` key, add only the `unreal-mcp:` lines under it",
                       "key": ["extensions"], "entry": {"type": "streamable_http", "uri": "{url}", "enabled": True}},
        # 9.9, hooks (block/goose documentation/docs/guides/context-engineering/hooks.md, read 2026-12): a project
        # plugin, .agents/plugins/<name>/ with plugin.json and hooks/hooks.json ({"hooks": {<Event>: [{"matcher" (a
        # regular expression; none = every call), "hooks": [{"type": "command", "command", "timeout" in seconds}]}]}}).
        # Goose runs the command with `sh -c` and sets PLUGIN_ROOT to the plugin's folder, three folders below the
        # workspace. Only PreToolUse (and Stop) can block: {"decision": "block", "reason"} on stdout; a failed hook
        # lets the call through. A SessionStart hook cannot say anything to the agent, so in Goose no line tells the
        # agent that the hooks run.
        "hooks": {"path": ".agents/plugins/" + GOOSE_PLUGIN + "/hooks/hooks.json", "key": ["hooks"],
                  "format": "goose", "project_copy": True, "no_session_line": True,
                  "command": "f=\"${{PLUGIN_ROOT}}/../../../{uak}\"; [ -f \"$f\" ] || exit 0; "
                             "exec sh \"$f\" hook {event} --agent goose",
                  "events": [{"name": "PreToolUse", "event": "pre-tool", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool", "matcher": "^(shell|write|edit)$",
                              "timeout": 20},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             {"name": "SessionEnd", "event": "session-end", "timeout": 10},
                             {"name": "UserPromptSubmit", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    {
        # 9.9: new. Qwen Code (QwenLM/qwen-code docs/users, read 2026-12: configuration/settings.md, features/hooks.md,
        # sub-agents.md, skills.md, mcp.md). A fork of Gemini CLI: .qwen/settings.json holds the context file names
        # (default QWEN.md), the MCP servers ("httpUrl") and the hooks; subagents are .qwen/agents/*.md (name,
        # description, tools); skills are read from .agents/skills too.
        "id": "qwen", "name": "Qwen Code", "tier": "B", "verified_against": "Qwen Code docs (2026-12)",
        "detect": {"commands": ["qwen"], "paths": [".qwen"], "home": [".qwen"]},
        "nested_agents_md": True,
        "outputs": [
            {"kind": "jsonlist", "path": ".qwen/settings.json", "key": ["context", "fileName"],
             "items": ["AGENTS.md", "QWEN.md"], "project_copy": True},
        ],
        "agents": {"dir": ".qwen/agents", "ext": ".md", "format": "md",
                   "fields": {"name": "uak-{id}", "description": "{description}"},
                   "readonly_fields": {"tools": ["read_file", "grep_search", "glob"]},
                   "readonly_editor": None},
        "skills": _SKILLS_STD,
        "mcp": [{"path": ".qwen/settings.json", "key": ["mcpServers"], "entry": {"httpUrl": "{url}"}}],
        # Hooks: Claude Code's file form, payload and answer (allow / deny / ask), "timeout" in seconds.
        # QWEN_PROJECT_DIR is in every command hook's environment (read inside double quotes); with "args" the hook
        # is started without a shell and ${QWEN_PROJECT_DIR} is replaced as text ("command_exec": Windows, where the
        # file is this computer's own; a shared file keeps the `sh` line, and which shell Qwen Code runs it in on
        # Windows is not documented). Qwen Code runs a project's hooks only after the human approved them (it asks
        # at its first start in the folder).
        "hooks": {"path": ".qwen/settings.json", "key": ["hooks"], "format": "claude", "project_copy": True,
                  "attribution": True,
                  "command": _posix_walk_up("QWEN_PROJECT_DIR", "qwen"),
                  # Qwen Code's own field: this line is for bash, also where its default shell is another (Windows)
                  "handler_extra": {"shell": "bash"},
                  # (the exec form too ends with 0 when the launcher is not there: Python's own exit code for a
                  # file it cannot open is 2, which Qwen Code reads as "block")
                  "command_exec": ["{python}", "-X", "utf8", "-c", _win_py_walk_up("QWEN_PROJECT_DIR"),
                                   "${{QWEN_PROJECT_DIR}}/{uak}.py", "hook", "{event}", "--agent", "qwen"],
                  "events": [{"name": "PreToolUse", "event": "pre-tool", "timeout": 20},
                             {"name": "PostToolUse", "event": "post-tool",
                              "matcher": "write_file|edit|replace|notebook_edit|run_shell_command", "timeout": 20},
                             {"name": "SessionStart", "event": "session-start", "timeout": 30},
                             {"name": "SubagentStart", "event": "subagent-start", "timeout": 10},
                             {"name": "SubagentStop", "event": "subagent-stop", "timeout": 10},
                             {"name": "Stop", "event": "stop", "timeout": 10},
                             {"name": "SessionEnd", "event": "session-end", "timeout": 10},
                             {"name": "PreCompact", "event": "pre-compact", "timeout": 10},
                             {"name": "UserPromptSubmit", "event": "prompt", "timeout": 10, "needs": "overlay"}]},
    },
    {
        "id": "continue", "name": "Continue", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["cn"], "paths": [".continue"], "home": [".continue"]},
        "nested_agents_md": False,
        "outputs": [{"kind": "file", "path": ".continue/rules/uak-agents.md", "template": "instructions/continue_rule.md"}],
        "mcp": [{"path": ".continue/mcpServers/unreal-mcp.yaml", "format": "continue_yaml"}],
    },
    {
        "id": "aider", "name": "Aider", "tier": "B", "verified_against": "2026-10",
        "detect": {"commands": ["aider"], "paths": [".aider.conf.yml"]},
        "nested_agents_md": False,
        # Aider loads nothing by itself: conventions files come from "read" (aider.chat/docs/usage/conventions.html),
        # and of several config files the last one wins (aider.chat/docs/config/aider_conf.html). The guard keeps a
        # user's own top-level "read" (usually CONVENTIONS.md): a second key would silently replace it.
        "outputs": [{"kind": "block", "path": ".aider.conf.yml", "id": "agentkit", "style": "hash",
                     "inline": "read:\n  - AGENTS.md\n{% if root_guide_local %}  - {{ root_guide }}\n{% endif %}",
                     "guard": {"yaml_key": "read"}}],
        "notes": ["Aider has no MCP support; it reads AGENTS.md through the `read` list of .aider.conf.yml."],
    },
    {
        "id": "jetbrains-ai", "name": "JetBrains AI Assistant (chat)", "tier": "B", "verified_against": "2026-10",
        "detect": {"paths": [".aiassistant"]},
        "nested_agents_md": False,
        "outputs": [{"kind": "file", "path": ".aiassistant/rules/uak-agents.md", "template": "instructions/pointer.md"}],
        "notes": ["In JetBrains AI Assistant set the rule .aiassistant/rules/uak-agents.md to 'Always', and add the "
                  "unreal-mcp server in Settings > Tools > AI Assistant > MCP."],
    },
]


# --------------------------------------------------------------------------- registry

class Adapter(object):
    def __init__(self, spec, source="builtin"):
        self.spec = spec
        self.source = source

    def __getattr__(self, name):
        try:
            return self.spec[name]
        except KeyError:
            raise AttributeError(name)

    def get(self, key, default=None):
        return self.spec.get(key, default)

    def installed(self, workspace):
        det = self.spec.get("detect", {})
        for cmd in det.get("commands", []):
            if util.which(cmd):
                return True
        for rel in det.get("paths", []):
            if os.path.exists(os.path.join(workspace, *rel.split("/"))):
                return True
        for rel in det.get("home", []):
            if os.path.exists(os.path.join(util.home(), *rel.split("/"))):
                return True
        return False

    def on_computer(self):
        """installed(), without the project's own files: the agent's command is on PATH, or one of its home folders
        exists. A file in the project may come from a teammate (or from setup itself)."""
        det = self.spec.get("detect", {})
        return any(util.which(cmd) for cmd in det.get("commands", [])) or \
            any(os.path.exists(os.path.join(util.home(), *rel.split("/"))) for rel in det.get("home", []))

    def capabilities(self):
        caps = []
        if self.spec.get("agents"):
            caps.append("subagents")
        if self.spec.get("skills"):
            caps.append("skills")
        if self.spec.get("mcp"):
            caps.append("mcp")
        elif self.spec.get("global_mcp"):
            caps.append("mcp(global)")
        if self.spec.get("hooks"):
            caps.append("hooks")
        rules = self.spec.get("rules")
        if rules:
            caps.append("path-rules")
        if self.spec.get("nested_agents_md") and (not rules or _rules_with_nested(rules)):
            caps.append("nested AGENTS.md")
        return caps


def _rules_with_nested(rules):
    """True when a "rules" spec opts in to being written for an agent that also reads nested AGENTS.md. A malformed
    (non-object) "rules" value counts as no opt-in, so such an agent skips it as it always did."""
    return isinstance(rules, dict) and bool(rules.get("with_nested"))


AGENTS_KEYS = {"dir", "ext", "format", "fields", "housekeeper_fields", "readonly_fields", "readonly_editor",
               "director", "body_field", "also_reads", "also_reads_fields"}

SCHEMA_KEYS = {"id", "name", "tier", "verified_against", "detect", "nested_agents_md", "outputs", "agents", "rules",
               "skills", "mcp", "global_mcp", "notes", "extends", "hooks", "list_note"}
# "command_powershell": Copilot's pwsh line (every system), Gemini's line for Windows where the settings file is this
# computer's own; "command_cmd": Antigravity's cmd.exe line for the same case (see own_windows_file)
# 9.9: "command_windows": the line a host with a per-system field runs on Windows (Codex's commandWindows, through
# cmd.exe); "inner_quote": the `sh` line is one single-quoted word of an outer shell (Codex starts the user's own
# shell, which need not be a POSIX one), so a single quote in the launcher's path is closed and reopened
HOOKS_KEYS = {"path", "key", "format", "command", "command_prompt", "command_powershell", "command_exec",
              "command_local", "command_cmd", "command_windows", "inner_quote", "events", "attribution",
              "counts_runs", "project_copy", "handler_extra", "no_session_line"}
# "claude" is also the file form of Codex (.codex/hooks.json), Qwen Code (.qwen/settings.json) and Factory Droid
# (.factory/hooks.json): {event: [{"matcher", "hooks": [{"type": "command", "command", "timeout" in seconds}]}]}
HOOK_FORMATS = ("claude", "cursor", "gemini", "copilot", "antigravity", "goose")


def validate_spec(spec):
    problems = []
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", str(spec.get("id", ""))):
        problems.append("adapter id must be lowercase letters, digits and dashes")
    unknown = set(spec) - SCHEMA_KEYS
    if unknown:
        problems.append("unknown keys: " + ", ".join(sorted(unknown)))
    for out in spec.get("outputs", []) or []:
        if out.get("kind") not in ("block", "file", "json", "jsonlist", "ignore", "deny"):
            problems.append("bad output kind %r" % out.get("kind"))
        guard = out.get("guard")
        if guard is not None and not isinstance(guard, str) and                 not (isinstance(guard, dict) and set(guard) == {"yaml_key"} and isinstance(guard["yaml_key"], str)):
            problems.append('output "guard" must be text or {"yaml_key": "<key>"}')
    hooks = spec.get("hooks")
    if hooks:   # null or {} = no hooks
        if not isinstance(hooks, dict) or not hooks.get("path") or not isinstance(hooks.get("key"), list) \
                or hooks.get("format") not in HOOK_FORMATS or not isinstance(hooks.get("command"), str) \
                or not isinstance(hooks.get("events"), list):
            problems.append('"hooks" needs "path", "key" (list), "format" (%s), "command" and "events" (list)'
                            % "|".join(HOOK_FORMATS))
        else:
            unknown = set(hooks) - HOOKS_KEYS
            if unknown:
                problems.append("unknown hooks keys: " + ", ".join(sorted(unknown)))
            for ev in hooks["events"]:
                if not isinstance(ev, dict) or not ev.get("name") or not ev.get("event"):
                    problems.append('each hooks "events" item needs "name" (the host event) and "event" (uak event)')
    agents = spec.get("agents")
    if agents:   # null or {} = no subagents
        if not isinstance(agents, dict) or not agents.get("dir"):
            problems.append('"agents" needs at least a "dir"')
        else:
            unknown = set(agents) - AGENTS_KEYS
            if unknown:
                problems.append("unknown agents keys: " + ", ".join(sorted(unknown)))
            hk = agents.get("housekeeper_fields")
            if hk is not None and not isinstance(hk, dict):
                problems.append('"housekeeper_fields" must be an object or null')
            grant = agents.get("readonly_editor")
            if grant is not None and not (isinstance(grant, dict) and isinstance(grant.get("field"), str) and
                                          isinstance(grant.get("tool"), str) and "{tool}" in grant["tool"]):
                problems.append('"readonly_editor" must be null or {"field": ..., "tool": "...{tool}..."}')
            elif isinstance(grant, dict) and grant.get("deny") and not all(
                    isinstance(grant.get(k, ""), str) for k in ("server", "allow_field", "all")):
                problems.append('"readonly_editor" "server", "allow_field" and "all" must be text, such as '
                                '"mcp__{server}", "tools" and "mcp__*"')
    return problems


def deep_merge(base, patch):
    """Return base patched by patch: dicts merge recursively, anything else (lists included) replaces."""
    merged = OrderedDict((k, copy.deepcopy(v)) for k, v in base.items())
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def load_registry(custom_dir=None, console=None):
    """Built-in adapters overlaid by AgentKit/custom/adapters/*.json (same id = override, "extends" = deep copy+patch).

    Spec files may contain // and /* */ comments and trailing commas.
    """
    adapters = OrderedDict((s["id"], Adapter(copy.deepcopy(s))) for s in BUILTIN)
    if custom_dir:
        for path in sorted(glob.glob(os.path.join(glob.escape(custom_dir), "adapters", "*.json"))):
            try:
                spec = util.loads_jsonc(util.read_text(path) or "")
            except ValueError as exc:
                if console:
                    console.warn("ignoring %s: %s" % (path, exc))
                continue
            if not isinstance(spec, dict):
                if console:
                    console.warn("ignoring %s: not a JSON object" % path)
                continue
            base = spec.get("extends")
            if base and base in adapters:
                spec = deep_merge(adapters[base].spec, spec)
            problems = validate_spec(spec)
            if problems:
                if console:
                    console.warn("ignoring %s: %s" % (os.path.basename(path), "; ".join(problems)))
                continue
            spec.setdefault("tier", "custom")
            adapters[spec["id"]] = Adapter(spec, source=path)
    return adapters


def replaced_builtins(registry):
    """7.1: the custom adapter files (AgentKit/custom/adapters/<id>.json) that stand in for one of the kit's own
    agents (same id) and change what holds that agent back: [(id, name, file, [what changed])], with `what` among
    "its hook lines" (the "hooks" spec), "the tool lists of the read-only roles" ("agents": readonly_fields,
    readonly_editor, fields) and "its settings and deny list" ("outputs", "mcp"). A custom file that changes none
    of these (another name, a detection path) is not listed."""
    builtin = dict((s["id"], s) for s in BUILTIN)
    out = []
    for aid, adapter in registry.items():
        if adapter.source == "builtin" or aid not in builtin:
            continue
        base, mine = builtin[aid], adapter.spec
        changed = []
        if json.dumps(base.get("hooks"), sort_keys=True) != json.dumps(mine.get("hooks"), sort_keys=True):
            changed.append("its hook lines")
        agents_a, agents_b = base.get("agents") or {}, mine.get("agents") or {}
        if any(json.dumps(agents_a.get(k), sort_keys=True) != json.dumps(agents_b.get(k), sort_keys=True)
               for k in ("readonly_fields", "readonly_editor", "housekeeper_fields", "fields", "director")):
            changed.append("the tool lists of the read-only roles")
        if any(json.dumps(base.get(k), sort_keys=True) != json.dumps(mine.get(k), sort_keys=True)
               for k in ("outputs", "mcp", "global_mcp")):
            changed.append("its settings and deny list")
        if changed:
            out.append((aid, adapter.name, adapter.source, changed))
    return out


# --------------------------------------------------------------------------- rendering helpers

def _fmt(value, ctx):
    """Format a spec field value. "{var}" alone keeps the raw type (list/bool); otherwise str.format."""
    if isinstance(value, str):
        m = re.match(r"^\{(\w+)\}$", value)
        if m:
            return ctx.get(m.group(1), "")
        try:
            return value.format(**ctx)
        except (KeyError, IndexError):
            return value
    if isinstance(value, list):
        return [_fmt(v, ctx) for v in value]
    if isinstance(value, dict):
        return OrderedDict((k, _fmt(v, ctx)) for k, v in value.items())
    return value


def _toml_str(value):
    return json.dumps(str(value), ensure_ascii=False)


def _toml_multiline(text):
    if "'''" not in text:
        return "'''\n" + text.rstrip("\n") + "\n'''"
    return '"""\n' + text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"').rstrip("\n") + '\n"""'


def _empty(value):
    return value is None or (isinstance(value, (str, list, dict)) and len(value) == 0)


def _yaml_scalar(value, in_flow=False):
    """frontmatter.quote, plus double quotes where real YAML parsers (PyYAML, js-yaml) reject a plain scalar: a
    leading `@` or backquote (reserved indicators, e.g. Kiro's `@server/tool` names), a leading "- " or a lone "-",
    and, inside a flow list or mapping, a comma (it would split the item)."""
    text = frontmatter.quote(value)
    if isinstance(value, str) and text == value and value and (
            value[0] in "@`" or value == "-" or value.startswith("- ") or (in_flow and "," in value)):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def _yaml_flow(value, in_flow=False):
    """A frontmatter value as YAML flow style: mappings {k: v} (e.g. OpenCode "permission"), lists [a, b]."""
    if isinstance(value, dict):
        return "{%s}" % ", ".join("%s: %s" % (_yaml_scalar(k, True), _yaml_flow(v, True)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return "[%s]" % ", ".join(_yaml_flow(v, True) for v in value)
    return _yaml_scalar(value, in_flow)


def _yaml_block(mapping, indent=0):
    """A mapping as block-style YAML (nested mappings indented by two spaces), e.g. Goose's config.yaml snippet."""
    lines = []
    for k, v in mapping.items():
        if isinstance(v, dict) and v:
            lines.append("%s%s:" % (" " * indent, _yaml_scalar(k)))
            lines.append(_yaml_block(v, indent + 2))
        else:
            lines.append("%s%s: %s" % (" " * indent, _yaml_scalar(k), _yaml_flow(v)))
    return "\n".join(lines)


def _md_file(meta, body):
    clean = OrderedDict((k, v) for k, v in meta.items() if not _empty(v) or k == "agents")
    lines = ["---"] + ["%s: %s" % (k, _yaml_flow(v)) for k, v in clean.items()] + ["---"]
    return "\n".join(lines) + "\n\n" + body.rstrip("\n") + "\n"


def _toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[%s]" % ", ".join(_toml_value(x) for x in value)
    if isinstance(value, dict):
        def _tkey(k):
            ks = str(k)
            return ks if re.fullmatch(r"[A-Za-z0-9_-]+", ks) else _toml_str(ks)
        return "{ %s }" % ", ".join("%s = %s" % (_tkey(k), _toml_value(v)) for k, v in value.items())
    return _toml_str(value)


def _toml_file(meta, body_field, body):
    lines = []
    for k, v in meta.items():
        if _empty(v):
            continue
        lines.append("%s = %s" % (k, _toml_value(v)))
    lines.append("%s = %s" % (body_field, _toml_multiline(body)))
    return "\n".join(lines) + "\n"


def mcp_entry(entry_spec, facts):
    return _fmt(entry_spec, {"url": facts["editor"]["url"], "port": facts["editor"]["port"]})


def continue_yaml(facts):
    return ("name: Unreal MCP\nversion: 0.0.1\nschema: v1\nmcpServers:\n"
            "  - name: %s\n    type: streamable-http\n    url: %s\n" % (SERVER_KEY, facts["editor"]["url"]))


def ignore_patterns(facts, answers):
    return templating.render(_content.read("instructions/ignore.txt"), [{"exclude_platforms": bool(
        answers.get("exclude_platform_folders"))}, facts], source=_content.where("instructions/ignore.txt"))


def claude_deny(answers):
    items = ["Read(**/Binaries/**)", "Read(**/Intermediate/**)", "Read(**/DerivedDataCache/**)",
             "Edit(**/*.uasset)", "Edit(**/*.umap)",
             # the hook and permission configuration is the human's: deny rules reach subagents too (Edit covers Write
             # in Claude Code; leading / anchors to this settings file's folder so subfolder files stay unaffected)
             "Edit(/.claude/settings.json)"]
    if answers.get("exclude_platform_folders"):
        items.append("Read(**/Platforms/**)")
    return items


# --------------------------------------------------------------------------- per-adapter outputs

class RenderContext(object):
    """What adapters need from the generator."""

    def __init__(self, facts, answers, roster, enabled, footer, nested_files, footer_extra=None):
        self.facts = facts
        self.answers = answers
        self.roster = roster
        self.enabled = enabled            # OrderedDict id -> Adapter (enabled ones)
        self.footer = footer              # rendered text appended to every specialist agent body
        self.nested_files = nested_files  # list of nested AGENTS.md paths (workspace-relative)
        self.notes = []                   # post-setup notes for the user
        self.snippets = []                # (title, text) to print for global-only configs
        self.footer_extra = footer_extra  # the template context `footer` was rendered with (besides facts)
        # {MCP client file: server name} where the file already reaches the editor under another name (Epic's proxy):
        # no unreal-mcp entry is written there (editorlink.kept_connections)
        self.mcp_kept = {}


def _role_ctx(role, roster):
    specialists = [AGENT_PREFIX + r.id for r in roster.specialists]
    return {
        "id": role.id, "name": role.meta.get("name", role.id), "description": role.meta.get("description", ""),
        "skills": list(role.meta.get("skills") or []), "readonly": bool(role.meta.get("readonly")),
        "no_agents": [], "specialist_names": specialists,
    }


def specialist_writers(enabled):
    """Ids of enabled adapters that write their specialists, resolving "also_reads" (an adapter is skipped only
    when a folder it reads is really written by another one, so chains like Devin -> Goose -> Claude hold)."""
    undecided = [a for a in enabled.values() if a.get("agents")]
    writers = []
    while undecided:
        progress = False
        for a in list(undecided):
            if not a.agents.get("also_reads") or a.agents.get("also_reads_fields") is not None:
                writers.append(a)
                undecided.remove(a)
                progress = True
        for a in list(undecided):
            if any(d in set(w.agents["dir"] for w in writers if w.id != a.id) for d in a.agents["also_reads"]):
                undecided.remove(a)
                progress = True
        if not progress:
            # nobody covers the rest yet: promote one whose folder another undecided adapter reads, else the first
            provider = [a for a in undecided
                        if any(a.agents["dir"] in b.agents["also_reads"] for b in undecided if b is not a)]
            pick = (provider or undecided)[0]
            writers.append(pick)
            undecided.remove(pick)
    return [a.id for a in writers]


def agent_dirs_emitted(enabled, exclude=None):
    """Agent directories that enabled adapters really write specialists to (for also_reads de-duplication)."""
    return set(enabled[i].agents["dir"] for i in specialist_writers(enabled) if i != exclude)


def editor_mcp_server(adapter, facts):
    """The MCP server name this adapter actually uses for the editor (kept proxy name such as 'unreal-mcp-proxy'
    when setup kept it, else SERVER_KEY 'unreal-mcp')."""
    aid = adapter.id if hasattr(adapter, "id") else (adapter.get("id") if isinstance(adapter, dict) else "")
    return (facts.get("editor_mcp_servers") or {}).get(aid) or SERVER_KEY


def _readonly_editor_tools(facts):
    """Statically read-only editor MCP tools allowed for read-only roles:
    - bridge: the 9 readOnlyHint tools (minus ue_graph_* without AgentKitGraph);
    - native: EDITOR_META_READ_TOOLS only when opt-in --readonly-editor-mcp is enabled (never call_tool)."""
    if not facts.get("editor_link"):
        return []
    link = (facts.get("editor") or {}).get("link") or "none"
    if link == "bridge":
        return [t for t in READONLY_EDITOR_TOOLS["bridge"]
                if facts.get("graph_plugin") or not t.startswith("ue_graph_")]
    if link == "native" and facts.get("readonly_editor_mcp"):
        return list(EDITOR_META_READ_TOOLS)
    return []


def readonly_editor_access(adapter, facts):
    """How this agent's read-only role (code-reviewer) reaches the editor link:
    - "" when the spec has no "readonly_editor" key, or no editor link, or (when --readonly-editor-mcp is off) the
      project is not Blueprint-only;
    - "readonly" when the spec grants AgentKitBridge's read-only tools;
    - "meta" when --readonly-editor-mcp grants Epic's read-only discovery tools (native MCP; never call_tool);
    - "none" when the role has a tool wall and no editor tools are granted (BP-only default or grant=None)."""
    agents = adapter.get("agents") or {}
    if "readonly_editor" not in agents or not facts.get("editor_link"):
        return ""
    opt_in = bool(facts.get("readonly_editor_mcp"))
    if not facts.get("bp_only") and not opt_in:
        return ""
    grant = agents.get("readonly_editor")
    tools = _readonly_editor_tools(facts)
    if isinstance(grant, dict) and grant.get("field") and tools:
        return "meta" if (facts.get("editor") or {}).get("link") == "native" else "readonly"
    return "none" if (facts.get("bp_only") and readonly_mcp_wall(adapter) in ("list", "full")) else ""


def _readonly_has_shell(agents):
    """True when a read-only role keeps a shell tool (Claude deny-grant, or Antigravity's `run_command`)."""
    if _is_deny_grant(agents.get("readonly_editor")):
        return True
    tools = (agents.get("readonly_fields") or {}).get("tools")
    if isinstance(tools, (list, tuple)):
        return any(str(t).lower() in ("bash", "powershell", "shell", "run_command") for t in tools)
    return False


def readonly_live_editor(agents, access, facts, server=SERVER_KEY):
    """Footer facts for the live-editor line of a read-only role (code reviewer, Kit Doctor) in an agent other than
    Claude Code, from what this agent's file really leaves the role (the line must never contradict the file's own
    frontmatter, and never send a read-only role to `uak editor` or `uak py`):
    - readonly_editor "tools": the role's tool list names the editor link's statically read-only tools (`access` is
      "readonly" on bridge or "meta" on native with --readonly-editor-mcp; Copilot, Gemini CLI, Devin, Kiro);
    - "none": the role's tool list is a list of tool names with no tool of the editor's MCP server in it, and that
      list is known to keep other tools from the role (readonly_mcp_wall says "list" or "full");
    - "": nothing in the file decides it (a read-only flag, a denylist, a preset such as Factory's "read-only", no
      field at all, or a tool list of which nobody knows whether it also holds back MCP tools: Junie): the role may
      see the editor's tools, and the text tells it to change nothing through them.
    The same function that words the owner's warning decides (readonly_mcp_wall): the role's own file never says
    "you have no editor tools" where setup, `uak doctor` and the Kit Doctor say the role may reach the editor."""
    grant = agents.get("readonly_editor")
    field = grant["field"] if isinstance(grant, dict) and grant.get("field") else "tools"
    # a list of tool names is an allowlist the text can speak about; a preset (Factory's "read-only") or a flag is not
    if "readonly_editor" not in agents or not isinstance((agents.get("readonly_fields") or {}).get(field),
                                                         (list, tuple)):
        return {"readonly_editor": ""}
    if readonly_mcp_wall({"agents": agents}) not in ("list", "full"):
        return {"readonly_editor": ""}
    if access in ("readonly", "meta"):
        tools = _readonly_editor_tools(facts)
        srv = server if facts.get("readonly_editor_mcp") else SERVER_KEY
        return {"readonly_editor": "tools", "readonly_editor_tools": ", ".join("`%s`" % t for t in tools),
                "readonly_editor_meta": access == "meta", "readonly_editor_server": srv}
    return {"readonly_editor": "none", "readonly_editor_meta": False, "readonly_editor_server": SERVER_KEY}


def _is_deny_grant(grant):
    return isinstance(grant, dict) and bool(grant.get("deny")) and bool(grant.get("field"))


def readonly_mcp_wall(adapter):
    """What keeps this agent's read-only roles (code reviewer, Kit Doctor) from an MCP server AgentKit did not write,
    such as Epic's proxy `unreal-mcp-proxy`:
    - "full": a tool allowlist that names no MCP tool of another server, an entry that withholds every MCP tool, and
      hook lines that see every MCP call (Claude Code);
    - "list": the role's tool list names each tool it may use, so another server gives it nothing (Copilot, Gemini
      CLI, Devin, Kiro), or the role is cut off from the workspace's MCP servers (Antigravity: inheritMcp false);
    - "": a read-only flag, a denylist, a preset whose reach is not documented, or no subagents at all: nothing
      technical holds the role there, only the rule text.
    Setup's notes say this per agent (editorlink.proxy_cover); uak.py has the same table for `uak doctor`
    (READONLY_MCP_WALLS; test_60.py compares them)."""
    agents = adapter.get("agents") or {}
    grant = agents.get("readonly_editor")
    fields = agents.get("readonly_fields") or {}
    if _is_deny_grant(grant) and grant.get("all") and grant.get("allow_field") in fields:
        return "full"
    if isinstance(grant, dict) and grant.get("field") and not grant.get("deny") and \
            isinstance(fields.get(grant["field"]), (list, tuple)):
        return "list"
    if fields.get("inheritMcp") is False and isinstance(fields.get("tools"), (list, tuple)):
        return "list"
    return ""


def _add_tools(meta, field, names):
    """Append tool names to a tool-list field of an agent file, keeping its form (comma text or list)."""
    current = meta.get(field)
    tools = [t.strip() for t in current.split(",") if t.strip()] if isinstance(current, str) else list(current or [])
    for name in names:
        if name not in tools:
            tools.append(name)
    meta[field] = ", ".join(tools) if isinstance(current, str) else tools


def _deny_editor_tools(meta, grant, facts, server=SERVER_KEY):
    """Add the editor link's writer tools (EDITOR_WRITER_TOOLS) to the read-only role's denylist field, in the agent's
    own syntax: each tool by name, and for a link without read-only tools (Epic's MCP when --readonly-editor-mcp is
    off, or no link at all) the whole server and, where the grant has an "all" entry, every MCP tool of every server.
    Where the role has an allowlist ("allow_field"), the link's statically read-only tools are added to it by name."""
    link = facts["editor"]["link"] if facts.get("editor_link") else "none"
    opt_in = bool(facts.get("readonly_editor_mcp"))
    srv = claude_server_spelling(server) if (opt_in and link != "none") else SERVER_KEY
    names = [grant["tool"].format(server=srv, tool=t) for t in EDITOR_WRITER_TOOLS.get(link, [])]
    readers = _readonly_editor_tools(facts)
    if not readers:
        if grant.get("server"):
            names.append(grant["server"].format(server=SERVER_KEY))
        if grant.get("all"):
            names.append(grant["all"])
    elif opt_in:
        # --readonly-editor-mcp replaces `mcp__*` with explicit statically read-only tools on `srv`; keep every other
        # editor MCP server explicitly denied in disallowedTools as well.
        for extra in (facts.get("claude_editor_deny_others") or []):
            if extra not in names:
                names.append(extra)
    _add_tools(meta, grant["field"], names)
    if readers and grant.get("allow_field") and grant["allow_field"] in meta:
        _add_tools(meta, grant["allow_field"], [grant["tool"].format(server=srv, tool=t) for t in readers])


def _grant_editor_tools(meta, grant, facts, server=SERVER_KEY):
    """Add the editor link's statically read-only tools to the read-only role's allowlist field, in the agent's own
    syntax."""
    field = grant["field"]
    current = meta.get(field)
    if isinstance(current, str):
        tools = [t.strip() for t in current.split(",") if t.strip()]
    else:
        tools = list(current or [])
    srv = server if facts.get("readonly_editor_mcp") else SERVER_KEY
    for tool in _readonly_editor_tools(facts):
        name = grant.get("tool", "{server}/{tool}").format(server=srv, tool=tool)
        if name not in tools:
            tools.append(name)
    meta[field] = ", ".join(tools) if isinstance(current, str) else tools


def readonly_mcp_names(adapter, facts):
    """The MCP servers the owner allowed for the read-only roles (--readonly-mcp) that this agent's read-only role files
    really give them (generate.build puts editorlink.readonly_mcp_plan in facts["readonly_mcp"])."""
    plan = facts.get("readonly_mcp") or {}
    return list((plan.get("grant") or {}).get(adapter.id) or [])


def _grant_readonly_mcp(meta, adapter, facts, names):
    """Add the allowed MCP servers to a read-only role's tool list in the agent's own form (READONLY_MCP_FORMS). On
    Claude Code `mcp__*` leaves disallowedTools (it is applied before `tools`, so it would withhold them too) and the
    editor's other names take its place there (editorlink.readonly_mcp_plan: claude_deny); the `tools` list still names
    no other server, so an editor server under a name nobody knows gives the role nothing."""
    agents = adapter.get("agents") or {}
    grant = agents.get("readonly_editor") or {}
    deny = _is_deny_grant(grant)
    field = (grant.get("allow_field") if deny else grant.get("field")) or "tools"
    form = READONLY_MCP_FORMS[adapter.id]
    _add_tools(meta, field, [form.format(server=claude_server_spelling(n) if adapter.id == "claude" else n)
                             for n in names])
    if deny:
        current = meta.get(grant["field"])
        if isinstance(current, str) and grant.get("all"):
            meta[grant["field"]] = ", ".join(x.strip() for x in current.split(",")
                                             if x.strip() and x.strip() != grant["all"])
        extra_deny = list((facts.get("readonly_mcp") or {}).get("claude_deny") or [])
        if facts.get("readonly_editor_mcp") and _readonly_editor_tools(facts):
            active = claude_server_spelling(editor_mcp_server(adapter, facts))
            skip = set(["mcp__%s" % active, "mcp__%s__*" % active])
            extra_deny = [d for d in extra_deny if d not in skip]
        _add_tools(meta, grant["field"], extra_deny)


def _readonly_body(role, ctx, access, footer_ctx=None, shell=False):
    """The read-only role's body rendered for this agent's editor access, with the footer rendered for this role
    (`footer_ctx`: its area notes file and what its live-editor line says, see adapter_outputs). `shell`: the role
    keeps a shell (Claude), which the body then names (`reviewer_shell`)."""
    body = templating.render(role.template, [{"reviewer_editor": access, "reviewer_shell": shell},
                                             ctx.facts], source=roster_mod.where(role),
                             line_offset=role.line_offset).strip() + "\n"
    section = roster_mod.role_rules_section(role, ctx.roster.rules, ctx.facts)
    if section:
        body = body.rstrip("\n") + "\n\n" + section
    scopes = [footer_ctx or {}, ctx.footer_extra or {}, ctx.facts]
    footer = templating.render(_content.read("instructions/agent_footer.md"), scopes,
                               source=_content.where("instructions/agent_footer.md"))
    return body.rstrip("\n") + "\n\n" + footer


def adapter_outputs(adapter, ctx):
    outs = []
    owner = adapter.id
    facts = ctx.facts

    # Declarative extra outputs (instruction files, settings, ignore files)
    late = []
    for spec in adapter.get("outputs", []) or []:
        kind = spec["kind"]
        if spec.get("needs") and not facts.get(spec["needs"]):
            continue                        # 7.99: an output only for a setting that is on (the overlay)
        if spec.get("last"):
            # 7.99: a key a project of an older kit gets at the end of its file: a new project gets it at the end
            # too (after the hooks), so both files are the same after an update
            late.append(spec)
            continue
        if kind in ("block", "file"):
            text = spec.get("inline")
            source = "the adapter %s (its \"inline\" text for %s)" % (adapter.id, spec.get("path"))
            if text is None:
                text = _content.read(spec["template"])
                source = _content.where(spec["template"])
            text = templating.render(text, facts, source=source)
            if kind == "block":
                outs.append(BlockOut(spec["path"], spec.get("id", "agentkit"), text, owner,
                                     style=spec.get("style", "md"), position=spec.get("position", "bottom"),
                                     guard=spec.get("guard")))
            else:
                outs.append(FileOut(spec["path"], text, owner))
        elif kind == "json":
            outs.append(JsonOut(spec["path"], spec["key"], _fmt(spec.get("value"), {}), owner))
            if project_copy_path(spec, facts):
                outs.append(JsonOut(project_copy_path(spec, facts), spec["key"], _fmt(spec.get("value"), {}), owner))
        elif kind == "jsonlist":
            items = spec.get("items", [])
            if items == "{nested_agents_files}":
                # local mode with the team's AGENTS.md in version control: AgentKit's guide is its own local file
                items = ["AGENTS.md"] + ([facts["root_guide"]] if facts.get("root_guide_local") else []) + \
                    list(ctx.nested_files)
            outs.append(JsonListOut(spec["path"], spec["key"], items, owner))
            if project_copy_path(spec, facts):
                outs.append(JsonListOut(project_copy_path(spec, facts), spec["key"], items, owner))
        elif kind == "ignore":
            outs.append(BlockOut(spec["path"], "ignore", ignore_patterns(facts, ctx.answers), owner, style="hash"))
        elif kind == "deny":
            outs.append(JsonListOut(spec["path"], spec["key"], claude_deny(ctx.answers), owner))
            if project_copy_path(spec, facts):
                outs.append(JsonListOut(project_copy_path(spec, facts), spec["key"], claude_deny(ctx.answers), owner))

    # Subagents
    agents = adapter.get("agents")
    if agents:
        emitted_elsewhere = agent_dirs_emitted(ctx.enabled, exclude=adapter.id)
        shared = [d for d in agents.get("also_reads", []) if d in emitted_elsewhere]
        # also_reads: skip our specialists when another enabled agent writes a folder we read, unless
        # also_reads_fields is set: then keep them (the agent has readers that need them) and merge those fields.
        shadow_fields = agents.get("also_reads_fields") if shared else None
        covered = bool(shared) and shadow_fields is None
        if covered:
            ctx.notes.append("%s also reads agents from %s, so only its director (if any) is generated."
                             % (adapter.name, ", ".join(shared)))
        roles = []
        if not covered:
            roles.extend(ctx.roster.specialists)
        if agents.get("director") and ctx.roster.director is not None:
            roles.append(ctx.roster.director)
        # the footer is rendered per specialist: generate.build puts each role's area notes file (notes_file,
        # notes_more, notes_more_label) in footer_extra["area_notes"]; `readonly` lets the footer tell a read-only
        # role to report additions instead of writing them
        area_notes = (ctx.footer_extra or {}).get("area_notes") or {}
        footer_template = _content.read("instructions/agent_footer.md")
        for role in roles:
            is_director = role.meta.get("tier") == "director"
            rctx = _role_ctx(role, ctx.roster)
            footer_ctx = dict(area_notes.get(role.id) or {})
            footer_ctx["readonly"] = rctx["readonly"]
            footer_ctx["housekeeper"] = role.id == "housekeeper"
            # 6.3: a specialist names itself in its status line for the overlay (`uak now ... --who uak-<id>`)
            footer_ctx["status_who"] = "" if is_director else " --who uak-%s" % role.id
            # a read-only role that keeps a shell the hook keeps read-only (Claude): never `uak editor` or `uak py`
            footer_ctx["readonly_shell"] = bool(rctx["readonly"] and not is_director and
                                                _is_deny_grant(agents.get("readonly_editor")))
            fields = agents["director"]["fields"] if is_director else agents.get("fields", {})
            meta = _fmt(OrderedDict(fields), rctx)
            access = ""
            if not is_director:
                hk_fields = agents.get("housekeeper_fields")
                if role.id == "housekeeper" and isinstance(hk_fields, dict):
                    meta = deep_merge(meta, _fmt(OrderedDict(hk_fields), rctx))
                if role.meta.get("readonly"):
                    meta = deep_merge(meta, _fmt(OrderedDict(agents.get("readonly_fields", {})), rctx))
                    access = readonly_editor_access(adapter, facts)
                    ed_srv = editor_mcp_server(adapter, facts)
                    if _is_deny_grant(agents.get("readonly_editor")):
                        _deny_editor_tools(meta, agents["readonly_editor"], facts, server=ed_srv)
                    elif access in ("readonly", "meta"):
                        _grant_editor_tools(meta, agents["readonly_editor"], facts, server=ed_srv)
                    mcp_names = readonly_mcp_names(adapter, facts)
                    if mcp_names:
                        _grant_readonly_mcp(meta, adapter, facts, mcp_names)
                        footer_ctx["readonly_mcp_list"] = ", ".join("`%s`" % n for n in mcp_names[:-1]) + \
                            (" and " if len(mcp_names) > 1 else "") + "`%s`" % mcp_names[-1]
                if shadow_fields:
                    meta = deep_merge(meta, _fmt(OrderedDict(shadow_fields), rctx))
            if rctx["readonly"] and not is_director:
                ed_srv = editor_mcp_server(adapter, facts)
                if footer_ctx["readonly_shell"]:
                    footer_ctx["readonly_editor_server"] = ed_srv if facts.get("readonly_editor_mcp") else SERVER_KEY
                    footer_ctx["readonly_editor_meta"] = bool(facts.get("readonly_editor_mcp") and
                                                              facts.get("native_mcp") and facts.get("editor_link"))
                    if footer_ctx["readonly_editor_meta"]:
                        footer_ctx["readonly_editor_tools"] = ", ".join("`%s`" % t for t in EDITOR_META_READ_TOOLS)
                else:
                    footer_ctx.update(readonly_live_editor(agents, access, facts, server=ed_srv))
            if is_director:
                # the Director's notes files, rendered once by generate.build for its playbook and these agent files
                section = (ctx.footer_extra or {}).get("director_notes_section") or ""
                body = role.body.rstrip("\n") + "\n\n" + section + "\n" if section else role.body
            elif access:
                body = _readonly_body(role, ctx, access, footer_ctx,
                                      shell=_readonly_has_shell(agents))
            else:
                footer = templating.render(footer_template, [footer_ctx, ctx.footer_extra or {}, ctx.facts],
                                           source=_content.where("instructions/agent_footer.md"))
                body = role.body.rstrip("\n") + "\n\n" + footer
            name = AGENT_PREFIX + role.id
            path = "%s/%s%s" % (agents["dir"], name, agents.get("ext", ".md"))
            if agents.get("format") == "toml":
                content = _toml_file(meta, agents.get("body_field", "instructions"), body)
            else:
                content = _md_file(meta, body)
            outs.append(FileOut(path, content, owner))

    # Native path-scoped rules (only for agents that do not read nested AGENTS.md, or that opt in with "with_nested"
    # because some of their hosts do not)
    rules = adapter.get("rules")
    if rules and (not adapter.get("nested_agents_md") or _rules_with_nested(rules)):
        for rule in ctx.roster.rules.values():
            globs = rule.meta.get("applies_to") or []
            if isinstance(globs, str):
                globs = [globs]
            elif not isinstance(globs, (list, tuple)):
                globs = []                # roster.load_all already warned about it
            placement = rule.meta.get("placement", "root")
            if not globs or placement in ("root", "none"):
                continue
            prefixed = [facts["paths"]["project"] + g for g in globs]
            meta = _fmt(OrderedDict(rules.get("fields", {})), {"applies_to": prefixed,
                                                                "applies_to_csv": ",".join(prefixed),
                                                                # Antigravity's `globs`, as its rules page writes it
                                                                "applies_to_spaced": ", ".join(prefixed),
                                                                "description": rule.meta.get("description", "")})
            body = "# %s\n\n%s" % (rule.meta.get("title", rule.id), roster_mod.rule_full(rule))
            path = "%s/%s%s%s" % (rules["dir"], AGENT_PREFIX, rule.id, rules.get("ext", ".md"))
            outs.append(FileOut(path, _md_file(meta, body), owner))

    # MCP
    if facts["editor_link"]:
        for m in adapter.get("mcp", []) or []:
            fmt = m.get("format", "json")
            if m.get("path") in ctx.mcp_kept:
                continue                  # one Unreal connection per file: the user's proxy entry is it
            if fmt == "json":
                outs.append(JsonOut(m["path"], list(m["key"]) + [SERVER_KEY], mcp_entry(m["entry"], facts), owner))
            elif fmt == "toml":
                table = "%s.%s" % (m.get("table", "mcp_servers"), SERVER_KEY)
                lines = ["[%s]" % table]
                for k, v in mcp_entry(m["entry"], facts).items():
                    lines.append("%s = %s" % (k, json.dumps(v)))
                outs.append(BlockOut(m["path"], "mcp", "\n".join(lines) + "\n", owner, style="hash",
                                     guard="[%s]" % table))
            elif fmt == "continue_yaml":
                outs.append(FileOut(m["path"], continue_yaml(facts), owner))
        g = adapter.get("global_mcp")
        if g:
            entry = OrderedDict([(SERVER_KEY, mcp_entry(g["entry"], facts))])
            tree = OrderedDict([(g["key"][-1], entry)])
            snippet = _yaml_block(tree) if g.get("format") == "yaml" else json.dumps(tree, indent=2)
            path = g.get("path_windows") if util.IS_WINDOWS and g.get("path_windows") else g["path"]
            title = "%s: add to %s" % (adapter.name, path)
            if g.get("hint"):
                title += " (%s)" % g["hint"]
            ctx.snippets.append((title, snippet))
    # Hooks (agent-safety enforcement + touched-files log), only where the user wants them and the host has them
    hooks = adapter.get("hooks")
    # hooks_write: the owner wants hooks (generate.build); facts["hooks"] is the text fact, which is also false when
    # local mode leaves every hook file alone
    if hooks and facts.get("hooks_write", facts.get("hooks")):
        outs.extend(hook_outputs(adapter, hooks, facts))
        if project_copy_path(hooks, facts):
            outs.extend(hook_outputs(adapter, hooks, facts, project_copy=True))
    for spec in late:                       # only "json" outputs are marked "last"
        outs.append(JsonOut(spec["path"], spec["key"], _fmt(spec.get("value"), {}), owner))
        if project_copy_path(spec, facts):
            outs.append(JsonOut(project_copy_path(spec, facts), spec["key"], _fmt(spec.get("value"), {}), owner))
    for note in adapter.get("notes", []) or []:
        ctx.notes.append("%s: %s" % (adapter.name, note))
    return outs


def project_copy_path(spec, facts):
    """Where a second copy of a settings output goes, or "": the same file inside the .uproject folder, for an output
    or hooks spec marked "project_copy" when agents are opened in a folder above the project. Such a host reads its
    settings only from the folder it is started in, so a session started next to the .uproject gets the walls too.
    "non_git" writes the copy only outside git repositories (Antigravity walks upward inside git repos)."""
    prefix = (facts.get("paths") or {}).get("project") or ""
    mode = spec.get("project_copy")
    if not prefix or not mode or not spec.get("path"):
        return ""
    if mode == "non_git" and facts.get("vcs") == "git":
        return ""
    return prefix + spec["path"]


def hook_outputs(adapter, hooks, facts, project_copy=False):
    """The host's hook configuration for AgentKit's policy engine. Claude, Cursor and Gemini: list entries appended
    to the host's own settings (the user's hooks stay, ours are removed on uninstall). Copilot: a file of our own
    in .github/hooks/. The command runs AgentKit's POSIX uak launcher (Git Bash on Windows), or uak.cmd through
    PowerShell where the host runs pwsh. project_copy: the same entries for the settings file inside the .uproject
    folder (project_copy_path), with the launcher's path as that folder sees it."""
    outs = []
    uak = facts["paths"]["uak"]
    uak_cmd = facts["paths"]["uak_cmd"]
    if project_copy:
        prefix = facts["paths"]["project"]
        hooks = dict(hooks, path=prefix + hooks["path"])
        uak, uak_cmd = uak[len(prefix):], uak_cmd[len(prefix):]
    fmt = hooks["format"]
    # this computer's own settings file on Windows (local files, or no version control): the line may be one that
    # only Windows can run, with the Python setup itself runs with
    own_python = own_windows_python(facts)

    def command(ev, template=None, shell="sh"):
        # {uak} sits inside double quotes in every `sh` template (a custom adapter's too): what the shell would still
        # read there ($, a backquote, a double quote, a backslash in a folder name) is escaped, so the launcher path
        # is taken as written. A PowerShell line gets its own escapes; a cmd.exe line takes the path as it is.
        in_sh = _sh_double(uak) if shell == "sh" else uak
        if shell == "sh" and hooks.get("inner_quote"):
            in_sh = in_sh.replace("'", "'\\''")       # 9.9: the line is one single-quoted word of an outer shell
        return (template or hooks["command"]).format(
            uak=in_sh,
            uak_cmd=_ps_double(uak_cmd) if shell == "powershell" else uak_cmd,
            uak_cmd_ps=_ps_single(uak_cmd),
            event=ev["event"], name=ev["name"],
            python_ps=_ps_single(own_python), uak_ps=_ps_double(uak))

    if fmt == "claude":
        python = claude_hook_python(facts) if hooks.get("command_exec") else ""
        by_event = OrderedDict()
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue
            item = OrderedDict()
            if ev.get("matcher"):
                # "{editor_writers}": the 5.8 name of the editor-link entry, kept for custom adapter specs that extend
                # Claude's hooks with it
                item["matcher"] = CLAUDE_MCP_MATCHER if ev["matcher"] == "{editor_writers}" else ev["matcher"]
            if python:
                # exec form: Python started directly, no shell (Windows with or without Git Bash)
                args = [str(a).format(python=python, uak=uak, event=ev["event"], name=ev["name"])
                        for a in hooks["command_exec"]]
                handler = OrderedDict([("type", "command"), ("command", args[0]), ("args", args[1:])])
            else:
                # local files: the line that finds the launcher from any folder of the repository ("command_local")
                local = hooks.get("command_local") if facts.get("vcs_local") else None
                handler = OrderedDict([("type", "command"), ("command", command(ev, local))])
                if hooks.get("command_windows"):        # 9.9: Codex's line for Windows (cmd.exe)
                    handler["commandWindows"] = command(ev, hooks["command_windows"], "cmd")
                handler.update(hooks.get("handler_extra") or {})
            handler["timeout"] = int(ev.get("timeout", 20))
            if ev.get("async"):
                handler["async"] = True
            item["hooks"] = [handler]
            by_event.setdefault(ev["name"], []).append(item)
        for name, items in by_event.items():
            outs.append(JsonListOut(hooks["path"], list(hooks["key"]) + [name], items, adapter.id))
    elif fmt == "cursor":
        outs.append(JsonOut(hooks["path"], ["version"], 1, adapter.id))
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue            # 7.7: an overlay-only line, the overlay is off
            tmpl = hooks.get("command_prompt") if ev.get("event") == "prompt" and hooks.get("command_prompt") else None
            item = OrderedDict([("command", command(ev, tmpl)), ("timeout", int(ev.get("timeout", 20))),
                                ("failClosed", False)])
            if ev.get("matcher"):
                item["matcher"] = ev["matcher"]
            outs.append(JsonListOut(hooks["path"], list(hooks["key"]) + [ev["name"]], [item], adapter.id))
    elif fmt == "gemini":
        # Windows, this computer's own file: the PowerShell line (Gemini CLI runs hooks in PowerShell there)
        template = hooks.get("command_powershell") if own_python else None
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue            # 7.7: an overlay-only line, the overlay is off
            item = OrderedDict()
            if ev.get("matcher"):
                item["matcher"] = ev["matcher"]
            item["hooks"] = [OrderedDict([("name", "uak-agentkit-" + ev["event"]), ("type", "command"),
                                          ("command", command(ev, template, "powershell" if template else "sh")),
                                          ("timeout", int(ev.get("timeout", 20)) * 1000),
                                          ("description", "UE AgentKit agent-safety hook (%s)" % ev["event"])])]
            outs.append(JsonListOut(hooks["path"], list(hooks["key"]) + [ev["name"]], [item], adapter.id))
    elif fmt == "antigravity":
        # Windows, this computer's own file: the cmd.exe line (Antigravity runs hooks through cmd.exe there)
        template = _cmd_line(hooks.get("command_cmd"), uak_cmd) if own_windows_file(facts) else None
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue            # 7.7: an overlay-only line, the overlay is off
            handler = OrderedDict([("type", "command"), ("command", command(ev, template, "cmd" if template else "sh")),
                                   ("timeout", int(ev.get("timeout", 20)))])           # seconds
            # tool events are grouped under a matcher ("" = every tool); the other events list handlers directly
            item = OrderedDict([("matcher", ev["matcher"]), ("hooks", [handler])]) if "matcher" in ev else handler
            outs.append(JsonListOut(hooks["path"], list(hooks["key"]) + [ev["name"]], [item], adapter.id))
    elif fmt == "goose":
        # 9.9: a plugin of AgentKit's own (two whole files): plugin.json names it, hooks/hooks.json holds the rules
        events = OrderedDict()
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue
            item = OrderedDict()
            if ev.get("matcher"):
                item["matcher"] = ev["matcher"]
            item["hooks"] = [OrderedDict([("type", "command"), ("command", command(ev)),
                                          ("timeout", int(ev.get("timeout", 20)))])]
            events.setdefault(ev["name"], []).append(item)
        folder = hooks["path"].rsplit("/hooks/", 1)[0]
        manifest = OrderedDict([("name", GOOSE_PLUGIN), ("version", "1.0.0"),
                                ("description", "UE AgentKit agent-safety hooks (they run AgentKit/tools/uak hook)")])
        outs.append(FileOut(folder + "/plugin.json", json.dumps(manifest, indent=2) + "\n", adapter.id))
        outs.append(FileOut(hooks["path"], json.dumps(OrderedDict([("hooks", events)]), indent=2) + "\n",
                            adapter.id))
    elif fmt == "copilot":
        events = OrderedDict()
        for ev in hooks["events"]:
            if ev.get("needs") and not facts.get(ev["needs"]):
                continue            # 7.7: an overlay-only line, the overlay is off
            item = OrderedDict([("type", "command"), ("bash", command(ev))])
            if hooks.get("command_powershell"):
                item["powershell"] = command(ev, hooks["command_powershell"], "powershell")
            item["cwd"] = "."
            item["timeoutSec"] = int(ev.get("timeout", 20))
            if ev.get("matcher"):
                item["matcher"] = ev["matcher"]
            events.setdefault(ev["name"], []).append(item)
        doc = OrderedDict([("version", 1), ("hooks", events)])
        outs.append(FileOut(hooks["path"], json.dumps(doc, indent=2) + "\n", adapter.id))
    return outs


def own_windows_file(facts):
    """True on Windows where a host's settings file is this computer's own: with local files, or without version
    control. Only then may a hook line be one that just Windows can run (a shared file serves every teammate's
    computer, and a settings file has no per-system field)."""
    return bool((facts.get("vcs_local") or facts.get("vcs_files") == "none") and util.IS_WINDOWS)


def own_windows_python(facts):
    """The Python a Windows-only hook line starts directly, or "" where the line must stay the shared `sh` form (see
    own_windows_file). facts["hook_python"] is the Python setup itself runs with (the engine's when it has one, as
    AgentKit/.local/python.txt records)."""
    return str(facts.get("hook_python") or "") if own_windows_file(facts) else ""


def claude_hook_python(facts):
    """The Python that Claude Code's hook lines start directly (exec form), or "" for the shell form. Only on Windows,
    and only where the settings file is this computer's own: with local files (.claude/settings.local.json) or without
    version control. The shell form needs Git Bash there, which Windows may not have."""
    return own_windows_python(facts)


def _sh_double(text):
    """Text for the inside of a double-quoted `sh` string: backslash, $, the backquote and the double quote are
    escaped (the four characters the shell still reads there), so a folder name is taken as written."""
    return re.sub(r'([\\$`"])', r"\\\1", str(text or ""))


def _ps_single(text):
    """Text as a PowerShell single-quoted string (nothing is expanded inside; quotes are doubled)."""
    s = str(text or "")
    for q in ("'", "\u2018", "\u2019", "\u201a", "\u201b"):
        if q in s:
            s = s.replace(q, q + q)
    return "'%s'" % s


def _ps_double(text):
    """Text for the inside of a PowerShell double-quoted string: backtick, $ and the double quote are escaped."""
    return re.sub(r'([`$"])', r"`\1", str(text or ""))


def _cmd_line(template, uak_cmd):
    """Antigravity's cmd.exe hook line. Without a double quote where the launcher's path allows it (agy before 1.5.8
    skipped a Windows hook command that had one); a path with a space or another character cmd.exe splits on gets its
    quotes, and then needs agy 1.5.8 or newer."""
    if template and re.search(r"[^A-Za-z0-9_.\\/:~-]", uak_cmd):
        template = re.sub(r'(?:(?:\.\.\\)*)\{uak_cmd\}', lambda m: '"%s"' % m.group(0), template)
    return template


def gemini_not_here(registry, agent_ids):
    """True when the project's agent list has Gemini CLI and not Antigravity, this computer has no `gemini` command,
    and Antigravity is installed on it. AgentKit 5.8 took an Antigravity computer for Gemini CLI (~/.gemini is
    Antigravity's home too), and a saved agent list wins over detection: such a project keeps Gemini CLI's files
    only, and Antigravity reads none of them. Setup and `uak doctor` then say so (GEMINI_NOT_HERE) and never switch
    by themselves: a teammate may use Gemini CLI. uak.py has the same check (gemini_not_here; a test compares the
    home folders)."""
    gemini, agy = registry.get("gemini"), registry.get("antigravity")
    if gemini is None or agy is None or "gemini" not in agent_ids or "antigravity" in agent_ids:
        return False
    if any(util.which(cmd) for cmd in (gemini.spec.get("detect") or {}).get("commands", [])):
        return False
    return agy.on_computer()


# %s: the command that re-runs setup (twice)
GEMINI_NOT_HERE = ("Gemini CLI is in this project's agent list, but this computer has no `gemini` command, and "
                   "Antigravity is installed here. Antigravity does not use Gemini CLI's files: it has no "
                   "specialists, no hooks and no editor link from AgentKit until you add it. To add it, run: "
                   "%s --add-agent antigravity   (if nobody on your team uses Gemini CLI, take that out too: "
                   "%s --add-agent antigravity --remove-agent gemini). Setup does not switch by itself.")


def skill_dirs(enabled):
    dirs = []
    for a in enabled.values():
        for d in (a.get("skills") or {}).get("dirs", []):
            if d not in dirs:
                dirs.append(d)
    return dirs
