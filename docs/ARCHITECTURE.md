# UE AgentKit Architecture

This document explains how UE AgentKit is structured, how the single-file bundle and Windows desktop app work, and how the runtime safety hooks and editor plugins fit together.

## High-level layout

All kit source code lives under `dev/tree/`:

```text
dev/tree/
  src/agentkit/          Setup generator, 21 built-in agent adapters, wizard, desktop app, updater, companion, hook rules
  content/
    instructions/        Root guide templates (AGENTS.root.md, CLAUDE.md, AgentKit_README.md, footers)
    roles/               Director + 15 specialist role definitions (YAML frontmatter + Markdown)
    rules/               Modular UE & safety rules (ue-core, agent-safety, reporting, ue-cpp, ...)
    skills/              Slash-command & workflow skills (uak-build, uak-test, report, uak-impact, ...)
    runtime/             Per-project runtime copied into AgentKit/tools/ (uak_start.py, uak.py, overlay.py, art/)
    bridge_plugin/       AgentKitBridge: Python-only MCP server plugin for UE 4.26–5.7
    graph_plugin/        AgentKitGraph: opt-in C++ Blueprint graph manipulation plugin for UE 4.26–5.7
    kit/                 Maintainer metadata bundled inside ue_agentkit_setup.cmd (MAINTAINING.md, OPEN_BUGS.md)
```

## Single-file bundle (`ue_agentkit_setup.cmd`)

`dev/tools/bundle.py` packs `dev/tree/src/agentkit/` and `dev/tree/content/` into a polyglot batch + Python zipapp (`ue_agentkit_setup.cmd`):

1. `dev/tools/header.txt`: Windows `.cmd` prologue that locates Python (installed or bundled with Unreal Engine) and executes itself via `python3 -I -X utf8`.
2. `dev/tools/tail.txt`: Python bootstrap that reads the appended ZIP archive from its own file and runs `agentkit.cli.main()`.
3. Appended ZIP payload containing `src/agentkit/*.py` and `content/**`.

Running `python3 ue_agentkit_setup.cmd --extract DIR` unpacks the exact `src/` and `content/` source tree.

## Setup generator (`dev/tree/src/agentkit/`)

| Module | Responsibility |
|---|---|
| `__init__.py` | `VERSION`, `SCHEMA_VERSION`, `CHECKED_ENGINE` (5.8), `DOCS_ENGINE` (5.9). |
| `cli.py` | CLI flags, interactive flow, project planning, manifest-first writes, uninstall, and initial rule sealing (`seal_new_rules`). |
| `detect.py` | Read-only inspection of `.uproject`/`.uplugin`, UE installation, C++/BP language, networking, VCS (Perforce/git/Plastic), and running editor processes. |
| `profile.py` | Combines detected facts and user answers into template variables and defaults. |
| `roster.py` | Loads built-in + `AgentKit/custom/` roles, rules, and skills; applies `skills+:`/`rules-:` patches and conditional filtering. |
| `adapters.py` | Renders per-agent files from built-in specs plus user `AgentKit/custom/adapters/*.json` overrides (subagents, skills, hooks, MCP configs, folder rules). |
| `generate.py` | Builds the full planned file tree, enforces `ROOT_BUDGET` (11,700 chars so `AGENTS.md` stays <= 12,000), and checks hook readiness/switches. |
| `writer.py` | Safe transactional writer: saves `AgentKit/manifest.json` before writing, preserves user-edited files as `.agentkit-new`, merges shared JSON configs, and tracks hook lines. |
| `state.py` | Reads/writes `AgentKit/project.json`, `AgentKit/manifest.json`, and decimal version comparison (`version_tuple`). |
| `localmode.py` | Local-files mode (default under team VCS): keeps AgentKit files out of Perforce/git/Plastic, handles `.git/info/exclude`, `.agentkit.p4ignore`, and two-step shared<->local switches. |
| `editorlink.py` | Configures Epic native MCP (UE 5.8+), `AgentKitBridge` (UE 4.26–5.7), optional `AgentKitGraph`, and `--readonly-mcp` server allowlists. |
| `hookrules.py` | Manages per-project safety switches (`AgentKit/custom/hooks/*.json`), owner lists (`AgentKit/custom/hooks.json`), and the external accepted seal copy. |
| `doctor.py` | Generator-side health checks (`--doctor`): manifest drift, size budgets, editor MCP reachability, and config validity. |
| `gui.py` | Tkinter setup wizard window (`--gui` / `--pipe-ui`), bridging `cli.run` in a worker thread with widget-scoped scroll handling. |
| `app.py` | Desktop app (`--app` / `UE AgentKit.exe`): project browser, tabbed embedded overlays, setup/doctor/tidy runners, `RulesPage`, and update banner. |
| `projects.py` | Discovers Unreal projects from UE `EditorSettings.ini` and user folders, manages `app_home()`, single-instance lock, and IPC requests. |
| `updates.py` | Polls `releases/latest.json`, verifies installer SHA-256, and launches silent updates on Windows. |
| `companion.py` | Optional local-network / Tailscale HTTP server (`Hub`) serving read-only overlay state and QR pairing for mobile browsers. |

## Project runtime (`AgentKit/tools/`)

Setup installs a fast-start wrapper and runtime into each project:

- `uak` / `uak.cmd`: shell launchers that resolve Python and run `uak.py`.
- `uak.py` (`uak_start.py` in source): caches compiled bytecode of `uak_main.py` in `AgentKit/.local/uak-code-<key>.bin` for ~70 ms hook latency; falls back cleanly on mismatch or `UAK_NO_CODE_CACHE=1`.
- `uak_main.py` (`uak.py` in source): single-file CLI implementing engine operations (`build`, `test`, `check`, `editor`, `py`, `console`, `package`, `logs`, `impact`, `backup`, `start`, `cl`, `handoff`, `doctor`, `status`, `rules`, `tidy`, `problems`), the stdio-to-HTTP `mcp-proxy`, and the `uak hook` policy engine.
- `overlay.py` + `art/`: Tkinter live activity window displaying active roles, plan steps, file change diffs, reports, replay scrubbing, and Windows taskbar status.

## Hook policy & accepted-seal security model

Nine agents wire pre-tool, post-tool, session-start, subagent, and stop hooks into `uak hook`:
Claude Code, Codex, GitHub Copilot, Cursor, Gemini CLI, Google Antigravity, Qwen Code, Factory Droid, and Goose.

1. **Payload normalization:** `HookCall` maps each host's JSON payload into unified tool actions (file edit/write, patch, shell command, MCP tool call, subagent lifecycle).
2. **Stock rules (15 switches):** Guard binary assets (`.uasset`/`.umap`), build outputs, `Saved/`, engine files, AgentKit generated files and setup launchers (`AgentKit/agentkit*`, `ue_agentkit_setup*.cmd`), hook configs (project + user home `~/.claude`, `~/.gemini`, `~/.cursor`, `~/.copilot`, `~/.codex`, `~/.qwen`, `~/.factory`, `~/.config/goose`), strict delegation, read-only role walls, VCS publishing/destructive commands, bulk deletes, and unreadable patches.
3. **Owner rules (`AgentKit/custom/hooks.json`):** Per-project `never_touch`, `ask_first`, `never_run`, and `ask_before_run` lists evaluated across file tools, shell commands (including `git`/`p4`/archive/wildcard traversal), and editor MCP calls (`/Game/...` <-> `Content/...`).
4. **Tamper resistance (accepted seal):** Setup and the desktop app store an accepted copy of the project's rule state outside the project under `app_home()/rules/<project>-<hash>.json`. At runtime, `effective_rules()` merges the project files and the seal using the **stricter** of the two: unaccepted edits inside the project can tighten rules, never loosen them. Accepting hand edits requires either the desktop app's **Project rules** page or `uak rules --accept` in a real human TTY (refused to agents and non-TTY shells).

## Unreal Editor plugins

- **`AgentKitBridge` (`dev/tree/content/bridge_plugin/`):** Runs a local HTTP Streamable MCP server inside UE 4.26–5.7's Python environment (`init_unreal.py` -> `mcp_server.py` + `tools.py`). Supports optional `UAK_BRIDGE_TOKEN` Bearer auth, exposes `ue_run_python`, `ue_console`, asset/actor inspection, `ue_run_tests`, log tailing, and delegates graph tools to `AgentKitGraph` when present.
- **`AgentKitGraph` (`dev/tree/content/graph_plugin/`):** Editor-only C++ `UBlueprintFunctionLibrary` (`AgentKitGraphLibrary`) providing deterministic graph inspection, node positioning (validated atomically), safe deletion (`CanUserDeleteNode`), cycle-safe layout (`ArrangeGraph`), comment boxes, graph text export/import, and screenshot capture.

## Windows installer (`dev/tools/installer/`)

`dev/tools/build_installer.sh` cross-builds the Windows installer on Linux:
1. Extracts an embeddable CPython 3.13 + Tk runtime from official Python `.msi` packages (verified by SHA-256).
2. Compiles `launcher.c` (`UE AgentKit.exe`) with MinGW-w64 to launch `runtime\pythonw.exe` without flashing a console window.
3. Compiles `installer.nsi` with NSIS into `UE_AgentKit_Setup_<version>.exe` (per-user install, guarded directory cleanup, silent upgrade support).
