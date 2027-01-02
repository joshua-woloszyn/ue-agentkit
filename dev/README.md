# UE AgentKit 10.55

One file, `ue_agentkit_setup.cmd`, that you drop next to your `.uproject` and run. It sets up a hierarchical team of AI coding agents for that Unreal project: a **Director** (your main chat) that plans and delegates to **specialists** (gameplay, Blueprints, networking, UI, QA, code review, build tools, a read-only **Kit Doctor** for the setup itself, and a **Housekeeper** that tidies notes and memory when you ask), with shared rules, skills, a command line (`uak`) for build/test/editor, live editor access over MCP, tool hooks that check each action against the safety rules (in nine agents, see the next paragraph), and a reporting format that lists every touched file.

It works for Claude Code, Codex, Copilot, Cursor, Google Antigravity (the App, the IDE and the `agy` command), Gemini CLI and about fourteen other agents. What an agent cannot do natively (subagents, skills) is covered by the shared `AGENTS.md` and role playbooks. Tool hooks exist for nine of them: Claude Code, Codex, Copilot, Cursor, Gemini CLI, Antigravity, Qwen Code, Factory Droid and Goose (the last four since 9.9, see "New in 9.9"). Every other agent has no hooks: nothing blocks a wrong call there, and the rule text is the only wall. Setup and `uak doctor` name those agents. Hooks can also be off without a word, for example when an agent is started in another folder or its shell cannot run the hook line. To be sure, look at the start of a session: with working hooks it begins with the line "UE AgentKit ... hooks are active". See "Hooks" under "The hierarchy and its walls".

**The number 10.55 is the kit's own version, not an Unreal Engine version.** Kit 10.55 does not mean Unreal Engine 10. The kit works with the same engines as before: Unreal Engine 4.26 to 5.8, where it was checked, and the Unreal 5.9 preview as far as the section "Unreal 5.9 preview and the Unreal Assistant panel" below says. That section also says what "checked" means.

**Google users:** since 18 June 2026, Gemini CLI is only for Gemini Code Assist (enterprise) and paid API keys. Free, Google AI Pro and Ultra users were moved to Antigravity: choose "Google Antigravity" in setup, not "Gemini CLI".

## Install (first time)
On Windows the easiest way is the app: double-click `UE_AgentKit_Setup_10.55.exe`, then pick your project in it (see "New in 9.0" and the sections after it). Without the app:
1. Copy `ue_agentkit_setup.cmd` into the project folder, next to `YourGame.uproject`.
2. Run it: Windows, double-click (a setup window opens with the questions); macOS/Linux, `python3 ue_agentkit_setup.cmd` (add `--gui` for the window). It finds a Python by itself (Unreal ships one).
3. Answer the questions: which agents, what kind of game, where AgentKit's files live (with Perforce, git or Plastic), whether agents may talk to the editor. "Customize more" has autonomy, delegation (strict, the default, or flexible), spawning extra agents (`ask` by default), hooks, the overlay window, workspace and ports.
4. Open your agent in the folder setup prints, and start with: "Read AGENTS.md, then build the project and summarize any errors." (If setup says it put its guide in `AgentKit/AGENTS.local.md`, name that file instead.)

With Perforce, git or Plastic, AgentKit's files stay on your computer by default: nothing is added, checked out or submitted, and each person runs setup once. Sharing them through version control is an option (setup asks; `--vcs-files shared`): once you submit or commit them, teammates get them when they sync, but in large groups keeping them local on each machine avoids AgentKit checkout clashes. Decide as a team, before anyone shares the files (with git, a teammate's shared commit replaces your local AgentKit files on your next pull without a warning). With local files, `AgentKit/custom/` (team notes, custom roles, rules and skills) and your notes in `AGENTS.md` stay on your computer too. See "Version control and offline setup" below.

Non-interactive: `ue_agentkit_setup.cmd --yes --agents claude,cursor --editor-link bridge --allow-editor-config --delegation strict`.

One more option, kept for later runs: `--readonly-mcp NAME[,NAME]` lets the code reviewer and the Kit Doctor use other MCP servers of yours to read (a docs or ticket server; never the editor's), and `--no-readonly-mcp` takes that back. See "New in 6.1".

## New in 10.55
**Worktree safety walls, hardened Python/shell/subagent hooks, terminal file logging, on-demand specialist skills, unified Unreal graph layout rules, quick-open Unreal button in the overlay, and preserved backup snapshots on uninstall.**

- **Worktree & hook hardening:** git worktrees now inherit and enforce your main project's safety rules and `never_touch`/`ask_first` lists while isolating worktree backups; Python auto-approval is turned off (`neutral` pass); POSIX/PowerShell quoting, literal mentions, Housekeeper deletes, subagent persistence, and multi-agent hook parity are tightened; and terminal file creates, moves, and deletes are logged in `uak touched`.
- **Leaner specialist context & unified graph layout rules:** Claude specialists now load skills on demand (with concise descriptions and `uak-map` folded into `uak-impact`), `uak report` falls back to chat when no overlay can open, and `ue-graph-layout.md` replaces `ue-blueprint-format.md` with deterministic layout rules for Blueprints, UMG, AnimBP, Materials, Control Rig, MetaSounds, PCG, and Niagara Scratch Pads.
- **Quick-open Unreal Editor button in the overlay:** a circular Unreal Engine icon button sits right next to History in the project overlay top bar to launch Unreal Editor (with the editor link ready) or bring an already-open Unreal window to the front on Windows (`uak editor --focus`).
- **Keep `uak backup` snapshots on uninstall & UI polish:** uninstall keeps `AgentKit/.local/backups/` (restorable with `uak backup --restore`), fixes overlay Compare stability, standalone saved views, GDI handle cleanup, and upgrades the Phone Companion to incremental DOM updates with multi-option plan tabs.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Projects with the opt-in `AgentKitGraph` plugin should close the editor and run `uak build` then `uak graph-selftest` once after updating; projects using `AgentKitBridge` should restart the editor once.

## New in 10.54
**Phantom `"Director"` badge fix, agent-facing Unreal crash cleanup & popup handling (`uak editor cleanup|popups|popup`), live "Always (no approval)" for extra subagents, and custom rules/skills contradiction review in cleanup.**

- **Phantom `"Director"` specialist fix:** calling `uak now --who Director` (or reading legacy `"uak-director"` activity logs) no longer fabricates a duplicate `"Director"` specialist badge in the Overlay `TEAM` panel.
- **Agent-facing Unreal crash cleanup & popup actions (`uak editor`):** `uak editor cleanup` closes/terminates only **this project's** `CrashReportClient`/`WerFault` windows and confirmed crashed or hung Unreal processes (preserving `Saved/Crashes/` for `uak logs --crash` and never force-killing a healthy editor); `uak editor popups [--screenshot]` inspects Win32 and Slate dialogs; `uak editor popup` decides or dismisses them (`--click`, `--key`, `--click-at`, `--close`), allowing destructive choices (*Don't Save*, *Discard*, *Delete*) without asking in `autonomous` mode and asking first by default in `balanced` / `ask` modes.
- **Live "Always (no approval)" for extra subagents:** switching **Spawning extra agents** in **Project rules** takes effect on the next session without re-running setup, and the **Always (no approval)** option lets the Director spawn extra in-workspace subagents without asking (isolated branch/worktree clones still ask first).
- **Custom rules & custom skills review in cleanup:** `uak tidy` and `/uak-cleanup` list active custom rules, custom skills, built-in overrides, and switched-off hook checks, and offer a read-only contradiction review by the Housekeeper so you can decide whether to amend or remove any.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.53
**Update banner button fit fix, separate views & comparison for multi-option plans, safe `uak editor close` / `restart`, and auto-backed-up `uak save`.**

- **Update banner button fit fix:** the desktop app now sizes and wraps the update banner's action buttons dynamically so **Update now** and companion button text never clips inside the button.
- **Multi-option plans in the overlay:** when you ask for multiple plan options (`Option A` / `Option B` or `Plan 1` / `Plan 2`), the overlay's **PLAN** box shows clickable option pills plus a **Compare** button, and the Planned Report popup provides individual option tabs and a side-by-side **Compare all** view (`uak report --plan --option`).
- **Safe `uak editor close` & `uak editor restart`:** agents can close and reopen Unreal without asking when nothing is unsaved. With live editor Python (`AgentKitBridge` or UE 5.9), `uak` verifies Play In Editor is stopped and no assets or maps are dirty before closing cleanly and reopening the same map; on Windows without live Python (UE 5.8 native MCP or no link), it sends a polite window close (`WM_CLOSE`, never force-kills) so Unreal's own Save dialog protects unsaved work.
- **Auto-backed-up `uak save` & `--save`:** `uak save` snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` (restorable with `uak backup --restore`, even without Perforce) before saving all dirty packages in the editor without asking, refusing during Play In Editor and aborting if a backup fails. `uak editor close --save` and `uak editor restart --save` run the same backed-up save before closing.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.52
**Modular `uak.py` source build, runtime/backup hardening, `.agentkit-new` noise reduction, complete `uak --json`, alternate-folder hooks, Project Rules UI & overlay CPU/cascade polish, underscore MCP spoofing fix, and opt-in `--readonly-editor-mcp`.**

- **Opt-in read-only editor MCP (`--readonly-editor-mcp`) & security fix:** closes underscore MCP server-name spoofing on Gemini CLI and Antigravity (`mcp_ue_get_update_all`), and adds an opt-in `--readonly-editor-mcp` flag (off by default; `--no-readonly-editor-mcp` turns it off) granting read-only roles (`code-reviewer`, `kit-doctor`) statically read-only editor tools only (Epic's discovery tools on native—never `call_tool`—and `AgentKitBridge`'s read-only tools on bridge) across Claude Code, Copilot, Gemini CLI, Devin, and Kiro, including kept proxy names (`unreal-mcp-proxy`).
- **Project Rules page & overlay polish:** the Project Rules page now isolates keyboard focus, updates toggles and entries in place without losing unsaved drafts, shows amber warnings for hand-edited `hooks.json` issues, blocks writes into moved project folders, and matches case-variant switch files safely. Waiting overlays settle after 30 seconds into a crisp static 2px amber frame (cutting idle/waiting CPU), idle `_fade_poll()` stops when fade is off, and multiple standalone project overlays cascade cleanly up-left instead of stacking on top of each other.
- **Setup, hooks, runtime & backups:** stops rewriting unchanged `.agentkit-new` files and cleans stale ones up, completes `--json` output across `uak` commands, switches alternate-folder / UE 5.9 hook launchers to walk-up resolvers, hardens `.local/` mtime retention, stale job tracking, and binary locks, makes `uak backup` manifests portable (`dest_rel`) with safe POSIX `+x` restore, and splits `uak.py` into 12 deterministic source slices under `dev/tools/runtime_src/`.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.51
**25 new UE5 operational skills (with automatic feature detection), formal Agent File Standards with an automated linter and runtime size checks, single-source dynamic prompt lines, and leaner core prompts backed by companion reference files.**

- **25 new UE5 operational skills & feature detection:** adds focused, feature-gated skills (with companion `references/` sheets) for API verification (`uak-api-check`), C++ GC/lifecycle audits (`uak-cpp-audit`), visual PIE verification (`uak-visual-check`), Data Validation & hard-reference audits (`uak-data-validation`), C++/Blueprint interop (`uak-bp-interop`), Data Assets & Asset Manager (`uak-data-assets`), Enhanced Input (`uak-enhanced-input`), GAS (`uak-gas`), UMG/CommonUI/MVVM (`uak-ui`), StateTree/AI (`uak-ai`), Animation/Motion Matching (`uak-animation`), SaveGame versioning (`uak-savegame`), engine upgrades (`uak-engine-upgrade`), World Partition & PCG (`uak-world`, `uak-pcg`), async/UE::Tasks (`uak-async`), Materials & Niagara (`uak-materials`, `uak-niagara`), Chaos Physics (`uak-physics`), MetaSounds/Audio (`uak-audio`), Editor tools & custom MCP (`uak-editor-tools`), Game Features (`uak-game-features`), Localization (`uak-localization`), Gameplay Cameras (`uak-cameras`), and Sequencer/MRG (`uak-sequencer`), plus live-editor crash guards in `uak-editor` and Visual Logger / Gameplay Debugger notes in `uak-logs`. Setup now also auto-detects `animation`, `game_features`, `localization`, and `sequencer` while keeping root `AGENTS.md` under its 11,700-byte budget.
- **Agent File Standards & automated checks:** adds `AGENT_FILE_STANDARDS.md`, an automated linter checking source templates and all 21 rendered agents, and runtime file-size/budget checks in `uak doctor`, `uak tidy`, and `setup --doctor`.
- **Leaner core prompts & single-source dynamic lines:** moves heavy diagnostic and toolset lookup checklists into `AgentKit/roles/kit-doctor/checklist.md` and `uak-editor/references/toolsets-and-python.md`, cuts rendered sizes of `director.md`, `kit-doctor.md`, `ue-editor-link.md`, and `agent-safety.md` by 41–74%, and generates shared hook, VCS, and editor-link sentences from one helper (`generate.prompt_facts()`).

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.50
**3-way overlay auto-open setting (Open normally, Open minimized, Never open by itself), plus full OpenAI Codex CLI 0.179+ / GPT-6.3 Astra compatibility, safety hardening, and 2-hour Persistent Mode.**

- **3-way overlay auto-open setting:** in the desktop app's `...` menu, **Open a project's overlay by itself** now offers **Open normally**, **Open minimized**, and **Never open by itself**. Auto-launches never force-minimize an already-open window or hijack a visible Home screen or another tab, Win32 frameless taskbar minimize/restore initializes the taskbar button first and restores any deferred maximize, and manual opens always restore and switch to Full view.
- **OpenAI Codex CLI 0.179+ / GPT-6.3 Astra compatibility & safety walls:** Windows Codex hooks now use a quote-free PowerShell subfolder walk-up (`.ProviderPath`, `&`, single-quoted `uak.cmd` with curly-quote escaping, and `exit $LASTEXITCODE`) instead of breaking from subfolders. Multi-agent v2 calls (`spawn_agent`, `resume_agent`, `close_agent`, `send_input`, `wait_agent`, and `collaboration*` aliases) now follow nesting, role, spoof, and **Spawning extra agents** gates with host-isolated case-insensitive pending label matching. `code_mode_exec`, empty `exec_command`, and Codex PowerShell `.NET` writes fail closed.
- **Better Codex hook events, config checks & Persistent Mode:** `PostToolUse` now matches `Bash|exec_command|code_mode_exec|apply_patch|mcp__.*`, `Interrupt` records a stop and fast handoff within Codex's 3-second limit, async overlay-only `PermissionRequest` deduplicates waits and ignores late waits after a stop or approval, read-only Codex roles set `features = { request_permissions_tool = false }`, `.codex/config.toml` and symlinked `CODEX_HOME` stay guarded, `codex_hooks_off` and `check_codex_trust` parse TOML properly (`tomllib` plus hardened fallback, latching `allow_managed_hooks_only = true`, `//?/UNC/`, root `/`, and untrusted-child precedence), and Codex sessions get 2-hour Persistent Mode without letting sessions silent past 20 minutes steal focus from live waiting tabs.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.49
**Windows + Perforce + UE 5.8 bug-fix release: resumed subagent roles in hooks, Git Bash Perforce config handling, headless Python script paths, `AgentKitGraph` comment boxes, and `uak backup` lock handling.**

- **Resumed specialists keep their role in hooks:** when a finished specialist subagent is resumed with a follow-up message, the pre-tool hook now restores its specialist role from `subagents.json` instead of dropping it to an unnamed subagent (while keeping read-only, Explore, uninstalled, and unknown subagents blocked).
- **Perforce commands work from Git Bash on Windows:** every `p4` call now sets `PWD` to the real project folder so `p4` finds the project's `.p4config` even when launched from Git Bash, and changelist creation errors now name the workspace and config file that were tried.
- **Headless Python script paths on Windows:** `uak py` and `uak graph-selftest` now pass forward-slashed `-script=` paths to Unreal's `ExecutePythonScript` commandlet so folders like `\tmp` or files like `\run` are never misread as `\t` or `\r` escape sequences.
- **`AgentKitGraph` comment text & colour fixed:** `CreateComment` now applies bounds, comment text, and colour after finalizing the node, validates finite `0..1` colour inputs, and `uak graph-selftest` checks the created comment's text and colour. `uak start` also warns when `AgentKitGraph` C++ files are newer than its compiled DLL.
- **Cleaner `uak backup` file-lock handling:** brief `PermissionError` file locks are retried, restores write atomically while preserving file permissions, and persistent locks stop with a clear message instead of a Python traceback.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Projects with the opt-in `AgentKitGraph` plugin should close the editor and run `uak build` then `uak graph-selftest` once after updating; other projects need no rebuild.

## New in 10.48
**Better Blueprint inspection and auditing in Google Antigravity.**

- **Blueprint Engineer now covers inspecting & auditing:** the Blueprint Engineer's description, playbook, and the Director's instructions now clearly cover read-only Blueprint inspecting and auditing (stopping after Step 3 without editing, compiling, or saving) so Antigravity uses `uak-blueprint-engineer` instead of creating an ad-hoc inspector subagent.
- **Explicit editor link inheritance (with Housekeeper locked out):** Antigravity writing specialists now explicitly set `inheritMcp: true` to share the workspace Unreal Editor link, while `uak-housekeeper` and read-only roles keep `inheritMcp: false`.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.47
**Google Antigravity hardening (real hook subagent attribution, command/move/trigger/skill walls, global config & non-git subfolder hooks, overlay plan/report/wait polish, Phone Companion labels, and hook speed), auto-opening the overlay on new chat messages when closed, plus consolidated maintainer rules.**

- **Overlay auto-opens on new chat messages:** sending a new chat in any of the nine hooked agents (including Google Antigravity via an overlay-only `PreInvocation` hook) now opens the overlay if it is not open yet—for example after closing it, stepping away, or restarting your computer—while staying quiet when already open, when **Open a project's overlay by itself** is off, or for bare commands like `/clear`.
- **Real-world Antigravity subagent & security fixes:** subagent attribution now works even when Antigravity's `PostToolUse` omits `result` (parses escaped JSON, `conversation_id`, and plain text from `transcript.jsonl` without mistaking the parent ID, plus deterministic `PreToolUse` prompt-matched fallback when a child runs before parent `PostToolUse`); `send_command_input` (`Input`) and native `move_file` (`Source`/`Destination`) are now enforced; global `~/.gemini/config/mcp_config.json` editor aliases are caught in both hooks and `uak doctor`; `update_trigger`/`delete_trigger` follow **Spawning extra agents** and `save_skill`/`update_skill`/`delete_skill` protect kit skills (`uak-*`, `report`) and ask on custom skills.
- **Non-git subfolder hooks & global switch detection:** Perforce, Plastic, and plain-folder subfolder workspaces now also get `<project>/.agents/hooks.json` (verified by `uak doctor`) without duplicating inside git repos, and setup now catches `"enabled": false` in global `~/.gemini/config/hooks.json` with accurate host names.
- **Overlay, Phone Companion & hook speed:** Antigravity `implementation_plan.md` and `notify_user` now populate the overlay's Plan checklist and deduplicated Planned report while keeping internal `brain/` artifacts out of Files; parallel subagent work no longer stops the Director's finished questions from clearing the waiting banner; Phone Companion action rows now show custom parallel/ephemeral subagent labels; bounded hook caches keep worst-case multi-wildcard checks fast (`H-7`).
- **Maintainer workflow:** standing rules, plan-first default, Branch + PR squash-merge workflow, publish-only `+0.01` versioning, and UI screenshot proof rules are consolidated in `AGENTS.md`.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.46
**Full Google Antigravity support (strict delegation, subagent attribution, active tool names), ad-hoc & parallel subagents in the overlay, independent "Spawning extra agents" control, git worktree rule remapping, and upward `▲` why-arrows with hover tooltips.**

- **Upward `▲` why-arrows with hover tooltips:** in the Actions box, repeated "why" rows now show `▲` pointing up to the top visible row of each shared-why run (the top visible row always keeps the full words, even when scrolled), and hovering any `▲` row shows its full `why: ...` tooltip.
- **Full Antigravity integration:** when a session starts with "UE AgentKit ... hooks are active", Antigravity `conversationId` vs `rootConversationId` and a file-locked local subagent registry now attribute edits, reads, runs, and strict delegation to each specialist instead of showing everything as Director; `.agents/agents/uak-*.md` uses active Antigravity tool names (`read_file`, `write_file`, `edit_file`, `run_command`, `manage_task`; read-only `read_file`, `run_command` with `inheritMcp: false`, plus `subagent: true` / `mainAgent: false`); `lastUserInput` detects user prompts without adding a blocking `PreInvocation` hook; `update_steps`, `update_focus`, `search_web`, `read_url_content`, and `brain/.../implementation_plan.md` feed the overlay cleanly; child `SessionStart`/`Stop` and `fullyIdle: false` no longer end the main task or clobber `handoff.md`.
- **Ad-hoc & parallel subagents in the overlay:** dynamically created helpers (such as parallel adversarial reviewers via `define_subagent` / `invoke_subagent` / `research`) and 2+ parallel instances of the same specialist now appear in a compact double-ringed row below Director in TEAM (without polluting the static roster or leaking raw UUIDs), carry readable labels across Actions, Files, headline, bar, and Phone Companion, and follow the same safety walls (read-only walls on `research` / `enable_write_tools=false`, no nested spawning or peer messaging, and `define_subagent(name="uak-*")` always refused).
- **Spawning extra agents (`--spawn-agents` & Project rules page):** a new setting separate from delegation (**Not allowed**, **At user's request** [default], **Always**) controls whether the Director may create or spawn extra ad-hoc agents, swarms, or scheduled triggers outside the installed `uak-*` specialists. Spawning in a separate branch or worktree always asks first, and linked git worktree paths automatically remap back to the main repo's rules, seal, and `.local/` state.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.45
**Reliable multi-agent tabs across window close/reopen, running-first priority, task-named tabs, and Antigravity question detection.**

- **Reopen directly to your running sessions:** closing and reopening the UE AgentKit window (or clicking **Open overlay** from Home) now remembers each tab's session, opens tabs for all live running and waiting sessions, and focuses the actively running session right away instead of getting stuck on an older waiting or stopped session.
- **Automatic finished-tab reuse & smart `+`:** when a tab's session finishes or stops and a new agent starts later, the finished tab automatically switches to the new running session (while keeping separate tabs whenever 2+ sessions are live at once). Clicking **+** opens the other live or recent session instead of cloning Tab 1.
- **Clearer multi-tab UI:** multiple tabs for the same project now show short task names (`MyGame · Fix doors`, or `MyGame #2` if unnamed), each tab's dot strictly reflects its own session, and waiting banners/amber borders stay hidden on a running tab when the waiting session already has its own open tab (clicking an unshown waiting banner opens or switches straight to that session's tab).
- **Antigravity questions & session-aware hooks:** Antigravity's `ask_question` and blocking `notify_user` now register as waiting for your answer, `session-start` passes the exact session ID to the app, and standalone overlays also include the **Agent session** menu.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.44
**Single smooth top loading bar in the overlay.**

- Fixed a bug introduced in 10.43 where the animated loading bar flashed at the top and drew a second glitchy bar between docked sections. There is now one smooth loading bar at the top under the headline.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.43
**Dockable overlay layouts with moveable borders and presets, themed Plan/File Inspect popups, multiple tabs per project, Home filter and project reordering, and Antigravity file diff fix.**

- **Dockable overlay sections, moveable borders, and saved layouts:** drag the **Actions**, **Team**, or **Files** header onto the left, right, top, bottom, or center of another section to rearrange or swap; sections fill the area they sit in (including when another section is folded or hidden); drag the borders between sections to resize; right-click > **Layout** to **Save layout as...** with a custom name, switch or delete presets, or **Reset to default** (shared across all projects).
- **Themed Plan and File Inspect windows:** both popups now match the main overlay with dark frameless borders, dark draggable title bars, resize grips, and dark scrollbars instead of white native OS frames and scrollbars.
- **Multiple tabs for the same project:** run multiple agents on one project at the same time in separate tabs. A second concurrent active agent session opens a new pinned tab automatically, or open extra tabs by hand via **+** on the tab strip, right-clicking a tab, right-clicking inside the overlay, or Home **More...** > **Open another overlay tab**. Right-click > **Agent session** pins any tab to a specific session or **Auto (follow latest)**.
- **Home screen filter and drag-to-reorder:** click **Hide not set up** to hide projects without AgentKit, and drag project cards into your own order. Both choices are remembered next time the app opens.
- **Antigravity file diffs fixed:** inspecting edited files (such as `AgentKit/.local/scratch/planned_report.txt`) in Antigravity now shows the actual added and removed lines instead of "No kept changes for this file in this task".

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.42
**Standardized formats for git commits/PRs, Plastic SCM checkins, and approval plans.**

- **Git commits and pull requests (`AgentKit/rules/vcs-git.md`):** commit messages use an imperative subject line, blank line, `What:` bullets, and `How verified:` bullets (saved via `AgentKit/.local/commit.txt`), and pull requests use `## Summary`, `## What`, `## How verified`, and optional `## Notes for reviewers`. Plain team-facing notes with no AI, agent, AgentKit, role, user, or `Co-Authored-By:` attribution lines.
- **Plastic SCM / Unity Version Control checkins (`AgentKit/rules/vcs-plastic.md`):** checkin comments and merge requests use the same summary, `What:`, and `How verified:` layout with plain `- ` dashes (saved via `AgentKit/.local/checkin.txt` for `-commentsfile=`) and the same team-facing voice rule.
- **Approval plans (`AgentKit/roles/director.md`, `AgentKit/rules/reporting.md`):** plans presented in chat or plan mode use exact overlay-compatible headings (`# Plan:`, `## Goal`, `## Steps`, `## Affected (not changed)`, `## Verification`, optional `## Risks and decisions`, and `## Revision notes` for revisions), with each step naming its specialist and concrete project or `/Game/...` paths.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Neither plugin's code changed: no rebuild is needed after this update.

## New in 10.41
**Security & setup fixes, Perforce submission format, and `+0.01` release numbering.**

- **Perforce submission descriptions:** agents now format Perforce changelist descriptions as plain, team-facing notes (a brief summary line, indented `What:` bullets, indented `How verified:` bullets, ASCII `- ` dashes, with no mention of AI, agents, AgentKit, roles, or the user), and `uak cl` creates changelists without AgentKit boilerplate.
- **Tighter safety checks & setup sealing:** setup launchers (`AgentKit/agentkit`, `agentkit.cmd`, `ue_agentkit_setup.cmd`), Goose plugin configs, `~/.qwen`/`~/.factory`/`~/.config/goose`, `apply_patch` moves, and `ue_graph_compile(save=true)` are now checked by `uak.py`. Fresh CLI setups on any OS now create the app folder and seal default project rules automatically.
- **Safer Windows installer & `--agents` validation:** the installer only clears `runtime` and `app` when they are AgentKit-owned, and an unknown `--agents` ID now exits with an error instead of dropping agents.
- **Accuracy & plugin fixes:** `uak backup --restore` shows the right status label, the session-start line reflects switched-off project rules, agent texts accurately cover `AgentKitGraph` and Live Coding without an editor link, `/report` writes to `AgentKit/.local/`, and `AgentKitBridge` and `AgentKitGraph` fix parsing and pre-mutation validation bugs.
- **Maintainer rules & tests:** every merge to `main` now bumps the version by `+0.01` with two decimal places (`10.41`, `10.50`, `11.01`), tests stay outside `.git`, and old maintainer history moved to `dev/HISTORY.md`.

How to get it: click **Update now** in the app (or install `UE_AgentKit_Setup_10.55.exe`), then click **Update AgentKit to 10.55** on each project. Projects with the opt-in `AgentKitGraph` plugin should close the editor and run `uak build` then `uak graph-selftest` once after updating.

## New in 10.4
**The kit's home on GitHub has a new address.**

- **New address:** https://github.com/joshua-woloszyn/ue-agentkit (the old one had a dash at the end: `ue-agentkit-`).
- **Why:** the repository was made anew so that old setup files, which contained the owner's PC name, are gone from it.
- **What changed in the app:** only the address it asks for updates. Nothing else is different from 10.3.

What you have to do, once:
1. Download `UE_AgentKit_Setup_10.55.exe` from https://github.com/joshua-woloszyn/ue-agentkit/tree/main/releases (click the file, then the download button).
2. Run it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
3. In the app, click **Update AgentKit to 10.55** on each project.

Why by hand: an app of 10.3 or older still asks the old address. It finds nothing there and stays silent, so it cannot offer this update. From 10.4 on, **Update now** works again.

## Upgrade from 4.2 or later
Paste the new `ue_agentkit_setup.cmd` over the old one in the project folder and run it (or `AgentKit/agentkit.cmd` after replacing `AgentKit/setup/ue_agentkit_setup.cmd`). Choose **Regenerate**. Your answers, `AgentKit/custom/` and the manifest carry over; settings new since your version take their defaults (delegation `strict` on fresh setups since 6.4 while projects upgraded from older versions keep `flexible` unless changed, hooks on, bridge activation through the `.uproject`). The 5.0 bump changes no file layout or setting; it adds the readability rules. 5.2 adds `AgentKit/custom/notes/<role>.md` files (created once, yours from then on) and two hook events per host for specialist runs. Coming from 5.1 or earlier with the AgentKitGraph plugin, close the editor after the upgrade, run `uak build` (a full build: the plugin's C++ changed in 5.2 and Live Coding cannot add functions), run `uak graph-selftest` while the editor is still closed, then open it again; `uak doctor` warns until you do. The plugin's C++ changed again in 6.9: coming from 6.8 or earlier with the plugin, rebuild it the same way (close the editor, `uak build`, `uak graph-selftest`, open the editor). From 6.9 or later no rebuild is needed. Since 7.1 `uak doctor` warns when the compiled plugin is older than its source. 5.4 adds the `uak-impact` skill and changes no setting; on a big project, filling the `uak impact` cache may take several runs, each answer saying `incomplete:`, until it holds every package. Review the "Notes" setup prints; if AgentKit's files are shared, commit or submit the changes as before. 5.6 asks nothing on an upgrade: a project set up earlier keeps sharing AgentKit's files (setup prints one line about local files; choose them under "Change project settings" or with `--vcs-files local`, and see "Version control and offline setup" for the two runs the switch takes). If you had copied the touched-files kit into `AgentKit/custom/`, delete those copies: the rule and skill are built in now (a custom copy with the same id would override the built-in).

## What you get
| Where | What |
|---|---|
| `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`, ... | the root guide every agent reads: project facts, commands, how work is organized, the essentials of every rule (with local files and a team `AGENTS.md` in version control, the guide is `AgentKit/AGENTS.local.md`, and AgentKit's rules for a folder whose own `AGENTS.md` is the team's are in `AgentKit/folders/`) |
| `AgentKit/roles/` | playbooks: Director, specialists, Kit Doctor, Housekeeper |
| `AgentKit/rules/` | full rule texts (core, safety, reporting, networking, Blueprints, editor link, testing, version control, ...) |
| `.claude/agents/`, `.codex/agents/`, `.cursor/agents/`, ... | the specialists as subagents, in each agent's own format, with delegation and write tools turned off where the agent has such switches |
| `.claude/skills/`, `.agents/skills/`, ... | skills: build, test, logs, editor, packaging, the report, ... |
| `.claude/settings.json` (with local files `.claude/settings.local.json`), `.codex/hooks.json`, `.cursor/hooks.json`, `.gemini/settings.json`, `.github/hooks/`, `.agents/hooks.json` (Antigravity), `.qwen/settings.json`, `.factory/hooks.json`, `.agents/plugins/ue-agentkit/hooks/hooks.json` (Goose) | tool hooks (see below) and Claude's deny list for binary assets and build products |
| `AgentKit/tools/uak` (`uak.cmd` on Windows) | the shared command line: `info`, `status`, `rules`, `build`, `gen-project-files`, `clangdb`, `test`, `check`, `editor`, `save`, `py`, `console`, `logs`, `jobs`, `package`, `server`, `clients`, `doctor`, `touched`, `backup`, `graph-selftest`, `start`, `cl`, `handoff`, `impact`, `now`, `overlay`, `tidy`, `report` (the task's report, for the overlay window), `problems` (kit problems for the kit maintainer), `pystub`, `hook`, `mcp-proxy` |
| `Plugins/AgentKitBridge/` (UE 4.26 to 5.7) or Epic's native MCP plugins (UE 5.8+) | live editor access for agents |
| `Plugins/AgentKitGraph/` (opt-in, C++) | Blueprint graph read and write for agents through editor Python and `ue_graph_*` |
| `AgentKit/custom/` | yours: notes every agent reads (`notes.md`), per-area notes (`notes/<role>.md`), extra or overriding roles, rules, skills, adapters, template overrides. Never overwritten. With local files it stays on your computer: teammates do not get it |
| `AgentKit/project.json`, `manifest.json` | your answers and every generated file (local to your computer like the rest, or committed with the rest when AgentKit's files are shared) |

## The hierarchy and its walls
- The Director is the only agent that delegates. Specialists are told not to, and where the host has a switch (Claude `disallowedTools: Agent, Task`, Gemini's one-level rule, Codex's depth setting) it is set.
- Read-only roles (code reviewer, Kit Doctor) have no write tools where the host can remove them, and their text says so everywhere else. In every agent their file says: never start the editor, never run `uak editor` or `uak py`. On Claude Code they get a list of reading tools only, so no MCP server gives them a tool, whatever it is called (AgentKitBridge's read-only tools stay open where the bridge is the editor link, and so do the servers you name with `--readonly-mcp`, never the editor's); they lose the Monitor, SendMessage and TaskStop tools; and the hooks deny their calls to the editor's MCP server and keep their shell read-only (a seatbelt, not a lock: the check reads the command text; Claude Code 2.1.69 or newer).
- **Delegation** A new setup starts `strict` (since 6.4); a project set up earlier keeps what it has, and `--delegation strict` or `--delegation flexible` changes it. `flexible`: the Director may do small single-domain work itself and must say so. `strict`: the Director never changes project files; the plan names a specialist per step; the routing table is in `roles/director.md`; with hooks on, a main-session edit of a project file is denied, and on Claude Code a main-session change through the editor link too (reading, compiling, tests, logs and screenshots stay open).
- **Spawning extra agents** (`spawn_agents`, since 10.46) Separate from delegation. Choose **At user's request** (`ask`, default), **Not allowed** (`never`), or **Always** (`always`) in setup (`--spawn-agents`) or on the app's Project rules page. Controls whether the Director may define or spawn custom ad-hoc agents (such as parallel adversarial reviewers), swarms, or scheduled triggers outside the kit's installed specialists. Defining a custom agent with a `uak-*` name is always denied, and spawning an agent in a separate branch or shared worktree always asks first.
- **Autonomy** `ask` / `balanced` / `autonomous` says what needs the human's yes (`rules/agent-safety.md`).
- **Hooks** run `uak hook` before and after tool calls in nine agents: Claude Code, Cursor, Gemini CLI, Copilot, Google Antigravity and, since 9.9, Codex, Qwen Code, Factory Droid and Goose ("New in 9.9" says what differs there). The details that follow were written for the first five: Claude Code, Cursor, Gemini CLI, Copilot and Google Antigravity (for Claude Code's shell tools: Bash, PowerShell and Monitor). Every other agent has no hooks: nothing blocks a wrong call there, its edits are not in the log, and the rule text is the only wall; `AGENTS.md`, setup's notes and `uak doctor` say which of your agents that is. Claude Code, Copilot and Google Antigravity tell the hook which agent made the call (Antigravity through `conversationId` vs `rootConversationId` and its local subagent registry), so there the log names who edited what and strict delegation is checked at the tool level; Cursor and Gemini CLI do not, so there the log says what changed and strict delegation relies on the rule text. They deny edits to `.uasset`/`.umap`, `Binaries/`, `Intermediate/`, `DerivedDataCache/`, `Saved/`, engine files and AgentKit's generated files; ask before `p4 submit|shelve|revert|sync|delete`, `git push|reset --hard|clean`, `cm checkin|undo`, recursive deletes, bulk deletes (`find -delete`, `xargs rm`, a pipe into `Remove-Item`) and clearing the read-only bit; and log every edit and VCS command to `AgentKit/.local/touched.jsonl`. A hook can only narrow what an agent may do (it never approves a call; Antigravity wants a decision in every answer, so there it answers "allow", which hands the call on to Antigravity's own permission checks), a hook bug cannot lock an agent out (when the hook itself fails on a call, Claude Code, Copilot and Antigravity ask you about that one call, and Cursor and Gemini CLI let it through; one exception: Claude Code 2.1.299 or newer on Windows without Git Bash blocks every edit, shell command and editor call when the hook line cannot start, and setup and `uak doctor` warn about that), and a denied call is final for the agent: the rules tell it not to route around a denial. Hosts without a real "ask" (Cursor, Gemini) get a deny that tells the agent to get your yes in chat and then re-run with `UAK_HUMAN_OK=1 ` in front, which the log records. With the overlay on, Cursor, Copilot and Gemini CLI also get hook lines that only tell the window your request (and, in Cursor and Gemini CLI, the agent's final text); they never block anything. Gemini CLI shows a warning the first time it sees the hook lines, then runs them; Antigravity loads them only in a folder you trust. A hook line that cannot run does not block in Antigravity, and most likely not in Gemini CLI on Windows: the agent then works without hooks and says nothing. That is why every agent with hooks gets the line "UE AgentKit ... hooks are active" at session start: the rules tell an agent that should have hooks and did not get it to tell you, and `uak doctor` (line `hooks seen`) shows when each agent's hooks last ran on your computer. On Windows, Gemini CLI runs hooks in PowerShell and Antigravity through cmd.exe: with local files or no version control setup writes lines for those shells (not tried on a real Windows PC yet); with shared files the `sh` lines stay and do not run there, so Windows teammates who use Gemini CLI or Antigravity have no hooks (setup and `uak doctor` warn). Antigravity's hooks follow Google's documentation and were not tried in a real Antigravity; there every tool call goes through the hook, which adds a short wait to each call (about a quarter of a second on the test computer). With local files, Claude Code's hooks are in `.claude/settings.local.json`, and an agent whose settings file is in version control gets none (setup and `uak doctor` say "NOT installed" for it).
- **Antigravity** (the App, the IDE and `agy`): each specialist gets a short list of tools (`read_file`, `write_file`, `edit_file`, `run_command`, `manage_task`; read-only roles get `read_file` and `run_command` with `inheritMcp: false`; nothing that starts another agent), and the folder rules for `Source/` and `Config/` go to `.agents/rules/`, where Antigravity loads them when the agent works on matching files. Both follow Google's documentation and were not tried in a real Antigravity. Google documents specialists (custom agents) for the App and `agy`; in the IDE the main agent may have to follow the role files itself. **If an Antigravity specialist hangs** or cannot edit a file: save the lines below as `AgentKit/custom/adapters/antigravity.json`, run setup again yourself and answer yes when it asks about that file (or add `--accept-overrides` to the command; since 7.1 setup uses such a file only after a person accepted it), and tell whoever maintains the kit. They give the specialists only the four core tool names.

```json
{"id": "antigravity", "extends": "antigravity",
 "agents": {"fields": {"tools": ["read_file", "edit_file", "write_file", "run_command"]}}}
```

- **Backups**: version control protects submitted work; for a checked-out file already changed locally, `uak backup FILE` snapshots it into `AgentKit/.local/backups/` (machine-local, never under `Content/`), `--restore` brings it back, and the hooks allow copies there for every file type while still refusing asset copies anywhere else. A project with no version control gets wording of its own: snapshots are the only safety net, taken before every change.
- **Reporting**: a finished editing task gets its report (who did each step, every file, mistakes with a level 1 to 5), attached to the task in the overlay window with the `report` skill (`uak report`); it never goes into the chat. With a plan, the planned report is attached the same way. `uak report --facts` shows what it is built from: the hooks' log of every edit (`uak touched`) and the version-control state.

## Version control and offline setup
- **One choice for the whole team.** Agree on one mode before anyone shares AgentKit's files.
  - Perforce: a computer that keeps AgentKit's files local cannot sync them once a teammate shares them. If setup finds AgentKit's files in the depot while your computer keeps them local, it changes nothing and says so.
  - Plastic: setup cannot ask Plastic, so it cannot stop the modes from being mixed. If an update brings a teammate's shared files, the next setup run says so and uses them.
  - git: a teammate's shared commit replaces your local AgentKit files on your next pull, without a warning, `AgentKit/custom/` included. The next setup run says so, and each local run keeps a copy of `AgentKit/custom/` in `AgentKit/.local/last-local/`. Keep your own copy of `AgentKit/custom/` too.
- **Local files** (the default for a new setup with Perforce, git or Plastic; `--vcs-files local`): setup never adds, checks out, deletes, reverts or submits anything and changes no file that is in version control. It asks the version control which files are in it (`git ls-files`, `p4 fstat`) and never guesses from a file's read-only bit; when it cannot ask (Plastic, Perforce offline or not logged in, git not installed), it leaves alone every existing file it did not create. AgentKitBridge and AgentKitGraph turn on through their own `.uplugin`, UE 5.8's Unreal MCP through a small local plugin, `Plugins/AgentKitMCP/`, and the MCP port goes to `Config/UserEditorPerProjectUserSettings.ini`. If your team's own `AGENTS.md` is in version control, AgentKit's guide goes to `AgentKit/AGENTS.local.md`: Claude Code gets it through `CLAUDE.md`, or through `.claude/rules/agentkit-guide.md` when your `CLAUDE.md` is in version control too; agents whose session-start hook is installed (Claude Code, Cursor, Copilot) are told to read it first; setup names the other agents you must tell. The same goes for a team `AGENTS.md` in `Source/`, `Config/` or a module folder: AgentKit's rules for that folder go to `AgentKit/folders/` (for example `AgentKit/folders/Source.AGENTS.md`), and the guide and OpenCode's instructions name that file. Claude Code's hooks go to `.claude/settings.local.json`; an agent whose settings file is in version control gets no hooks, and if that is Claude Code's `.claude/settings.local.json`, its `CLAUDE.md` says so instead of naming hooks. `AgentKit/custom/` and your notes in `AGENTS.md` stay on your computer, so keep knowledge the whole team needs in a document of your own in version control. Agents are told never to add or submit AgentKit's files.
  - Perforce: run once, with the quotes, in a command prompt (any folder works), the line setup prints: `p4 set "P4IGNORE=.p4ignore;.agentkit.p4ignore"` (`:` instead of `;` on macOS and Linux). Setup never runs it; the line it prints keeps the entries your P4IGNORE already has, and when P4IGNORE comes from an environment variable or your P4CONFIG file, setup and `uak doctor` tell you to change it there. Then `p4 reconcile` and P4V's Reconcile Offline Work skip AgentKit's files; do not reconcile before that.
  - git: AgentKit's files are listed in `.git/info/exclude`, never in `.gitignore`.
  - Plastic: a private `ignore.conf` lists them when none exists yet (an existing one is never changed; setup writes the lines to add to `AgentKit/.local/plastic-ignore-lines.txt`).
  - The list names the `ue_agentkit_setup.cmd` next to the `.uproject` too, so nobody commits or submits it by mistake (each person keeps their own copy there).
  - Uninstall follows the mode of the last setup and never deletes or changes a file in version control; it says which files it left and why.
- **Switching from shared to local** takes two runs.
  1. The first run changes nothing in the project. It saves the request, writes the file lists to `AgentKit/.local/` and prints the steps for you to do:
     - Perforce: `p4 -x <list> revert -k` for files an earlier setup only opened and never submitted. `p4 -x <list> sync` for AgentKit files a teammate added or changed since your last sync (not synced here, or not at the latest revision), so that you keep the team's latest copies and the removal can be submitted. For files in the depot, create a new, empty changelist (`p4 change`: type a description and delete the lines under Files: before you save, or your other open files move into it; in P4V: New Pending Changelist with no files ticked), run `p4 -x <list> delete -k -c <number>`, and submit that changelist only, never the default changelist (it holds your other work). Run these in a command prompt in the folder setup names (in P4V: right-click the workspace folder > Open Command Window Here), so that p4 uses this workspace; a new Command Prompt that starts in your user folder may use another workspace.
     - git: pull first, then `git rm -r --cached --pathspec-from-file=<list>`, then commit and push.
     - Plastic: `cm remove --nodisk ...`, then check in.
     - These keep your own copies. In the same change, remove AgentKit's entries from team files (its plugin entries in the `.uproject`, its ini keys, its block in a team ignore file); setup names each one. A team file AgentKit created that holds nothing else, such as the `.p4ignore` of a 5.5 setup, is deleted instead (with Perforce: `p4 delete -c <number>`, or Mark for Delete in P4V; not `p4 edit` and then a delete in Explorer, which cannot be submitted).
     - A file AgentKit created that your team added its own entries to (another MCP server in `.mcp.json`, permissions or env in `.claude/settings.json`, and the like) counts as a team file: it stays in version control, setup lists it with the team files, and you remove only AgentKit's entries.
     - Teammates: when they sync or pull that change, their copies are deleted, `AgentKit/custom/` included. First save what the team needs from `AgentKit/custom/` and from the notes in `AGENTS.md`, and keep a copy of the new `ue_agentkit_setup.cmd` (the one you ran). Each teammate then copies `ue_agentkit_setup.cmd` next to the `.uproject` and runs it once (local is the default).
  2. Then run that same `ue_agentkit_setup.cmd` again on your computer (setup names it; after an upgrade `AgentKit/agentkit.cmd` still runs the older copy until this run): it checks that the files left version control and finishes the switch. With Perforce it also makes AgentKit's own files writable again (`p4 delete -k` leaves your copies read-only, and agents must be able to write `AgentKit/custom/`). Plastic cannot be asked, so setup asks you whether you checked in the removal (a run without questions needs `--vcs-files local --removal-checked-in`). If Perforce cannot be reached (offline, not logged in) or git is not installed, setup changes nothing and asks you to run it again when it can.

  Until the second run, `AgentKit/project.json` still says shared, so agents keep working as before.
- **Switching from local to shared**: setup opens AgentKit's files for add in Perforce, `AgentKit/custom/` included (your default changelist; if p4 cannot be reached, the next run that reaches it opens them), or you add and commit them (git) or check them in (Plastic). Do it on one computer. Teammates:
  1. Before they sync or pull, they copy what they need from `AgentKit/custom/` (and their notes in `AGENTS.md`) somewhere else: the shared files replace their local copies.
  2. git: they pull, then run setup once. They never add or commit their own copies (setup run before the pull changes nothing and tells them to pull).
  3. Perforce: they run setup with `--vcs-files shared`. It changes nothing and prints a `p4 -x <list> sync -f` line that replaces their local copies with the team's; they run it (in the folder setup names), then run setup again.
  4. Plastic: they update their workspace, then run setup once.

  That run removes what local mode had added on their computer only (AgentKit's block in `.git/info/exclude`, `.agentkit.p4ignore`, its entries in `.claude/settings.local.json`).
- **Shared files** (`--vcs-files shared`, and every project set up before 5.6): Perforce: generated files are opened for add/edit/delete in your workspace. If `p4` cannot connect or you are not logged in, setup goes offline after the first failure, writes the files anyway, lists them and remembers them; the next run that reaches p4 opens them (or you `p4 reconcile`). `--offline` or `UAK_OFFLINE=1` skips `p4` from the start; `--vcs perforce|git|plastic|none` names the version control when an offline run cannot detect it.
- Agents check the login (`p4 login -s`) at the start of every task; `uak doctor` and the session-start hook report it.
- Git and Plastic with shared files: an AgentKit block in `.gitignore`/`.gitattributes` or `ignore.conf` keeps the machine-local files out.

## Editor link
- UE 5.8+: Epic's native MCP server (plugins and port written to the project with your consent; with local files through `Plugins/AgentKitMCP/` and `Config/UserEditorPerProjectUserSettings.ini` instead of the `.uproject` and the Default ini; on 5.8 the server starts with `uak editor` or the user's Auto Start Server preference, on the 5.9 preview with the editor). It has no login: while the editor runs, any program on your computer can call it, and its tools can change and delete things in the project. If Epic's MCP proxy is installed (`unreal-mcp-proxy` in `.mcp.json`), setup leaves its entry alone and uses its port.
- Epic's Unreal skills for Claude Code may be installed next to the kit. Where they and the project's rules differ, the project's rules win; `AgentKit/rules/ue-editor-link.md` ("Next to Epic's own skills") lists the differences, and `uak doctor` says so when it sees the plugin or its MCP proxy entry.
- UE 4.26 to 5.7: the AgentKitBridge plugin, a Python-only MCP server in the editor (`ue_run_python`, `ue_console`, asset and actor queries, `ue_run_tests`, log tail). Turned on by an editor-only entry in the `.uproject` (default) or, with `--bridge-activation uplugin`, by `EnabledByDefault` in its own `.uplugin`; with local files always by its own `.uplugin`. It serves only on machines that ran setup (or set `UAK_BRIDGE=on`); `UAK_BRIDGE_TOKEN` adds a shared secret (steps below).
- `uak test` and `uak py` never start a second editor while the project is open in one: with the bridge `uak test` runs the tests inside the open editor (reading only its own run's log lines), on UE 5.8 and newer it uses Epic's automation toolset, and otherwise it stops and tells you (`uak test --headless` and `uak py --force` run an isolated second instance whose Saved/ folder never touches yours).

**A shared secret for the editor link (only AgentKit's own plugin, UE 4.26 to 5.7; only useful when other people use the same computer):**
1. Think of a long secret word. Set the environment variable `UAK_BRIDGE_TOKEN` to it before you start the Unreal editor. The editor then answers only callers that send the secret.
2. Set the same variable in the command window (or the agent program) that runs `uak`. The `uak` commands (`uak py --live`, `uak console`, `uak test`, `uak doctor`) send it by themselves.
3. An agent program's own link to the editor does not send it by itself. In Claude Code, open `.mcp.json` in the project folder and add this line inside the `"unreal-mcp"` entry, after the `"url"` line (put a comma at the end of the `"url"` line): `"headers": { "Authorization": "Bearer ${UAK_BRIDGE_TOKEN}" }`. Setup keeps an entry you edited (it says "kept your edited ..."), so if you change the editor port later, change it in that entry by hand too. For another agent program, look in its manual for "MCP server headers"; until then its agents reach the editor through the `uak` commands.
4. Check with `AgentKit/tools/uak doctor`: when the secret is missing or wrong, the "editor MCP" line says so and what to do.
5. To go back, start the editor without the variable.

**The editor's port is already in use:** run the setup file again with `--editor-port N` (N is a free port, for example 8614), then restart the editor. Setup writes the port for the editor and for every agent. Do not type a port into `AgentKit/project.json` by hand: the next setup run would undo it.

## Answers file
For a team or a build machine you can give setup its answers in a JSON file: `ue_agentkit_setup.cmd --yes --answers answers.json` (macOS/Linux: `python3 ` in front). What the file leaves out keeps its saved or detected value. Example:

```json
{"agents": ["claude", "cursor"], "game_mode": "multi", "net_topology": "dedicated", "delegation": "strict"}
```

| Key | Values |
|---|---|
| `agents` | a list of agent ids (`--list-agents` shows them) |
| `game_mode` | `single`, `multi`, `single_online`, `local_coop`, `undecided` |
| `net_topology` | `listen`, `dedicated`, `both` |
| `net_backend` | `none`, `eos`, `steam`, `custom` |
| `lang` | `cpp`, `hybrid`, `bp` |
| `autonomy` | `ask`, `balanced`, `autonomous` |
| `delegation` | `flexible`, `strict` |
| `spawn_agents` | `never`, `ask`, `always` |
| `editor_link` | `native`, `bridge`, `none` |
| `editor_port` | a port number from 1 to 65535 |
| `editor_consent`, `hooks`, `overlay`, `graph_plugin`, `exclude_platform_folders` | `true` or `false` |
| `bridge_activation` | `uproject`, `uplugin` |
| `vcs_files` | `local`, `shared` |
| `workspace` | the folder agents are opened in, relative to the project folder |
| `features`, `platforms`, `roles_enable`, `roles_disable`, `readonly_mcp` | lists of names |

Setup refuses a file with a value that is not in this table and changes nothing. It warns about a key it does not know.

## Diagnosing problems
- `AgentKit/tools/uak doctor` (command line): engine (and whether it is newer than the kit was checked against), toolchain, plugins (and the graph plugin's compile and self-test state), editor link, what each agent's own MCP file connects to, Epic's skills when installed, hooks (which agents have them, where they load, when they last ran), delegation, touched log, new crashes, offline setups, `.agentkit-new` conflicts, Perforce login, where AgentKit's files live (with Perforce and local files, whether P4IGNORE names `.agentkit.p4ignore`, and the exact line to fix it).
- `uak-kit-doctor` (inside a session): brief it when a rule seems ignored, a specialist is missing or edits what it should not, or hooks, editor link or version control fail. It is read-only and reports exact fixes, plus issues to report upstream in a fixed shape.
- `uak-housekeeper` and `/uak-cleanup` (7.96): when the notes, the agents' memory or the scratch folder get long or repeat themselves, type `/uak-cleanup` in Claude Code (other agents: "Clean up the notes and memory"). You choose what to clean and how; the Housekeeper does only that. `uak tidy` only shows what there is. Since 7.97 the agent reminds you once a week when the notes get long, and the overlay's right-click menu has **Clean up notes and memory...**.
- `AgentKit/tools/uak status` (since 7.1): one screen with the hooks' state, a waiting question, the last build and test result, and what needs your attention.
- `ue_agentkit_setup.cmd --doctor`: the generator's own health check (drift against the manifest, size limits, config validity).

## Customizing
Everything under `AgentKit/custom/` is yours: `notes.md` (project knowledge every agent reads), `notes/<role>.md` (one per specialist; other files there reach the roles in their `roles:` frontmatter), `roles/`, `rules/`, `skills/` (add or override; frontmatter-only files change just those fields, `skills+:`/`rules-:` patch lists), `adapters/` (support another agent with a JSON spec; add a `hooks` key to wire hooks for it), `overrides/` (replace any built-in template). Re-run setup after changing anything there. Since 7.1 three of these folders are yours alone, because a file there can take a safety wall down: `roles/` (it can make a read-only role writable), `overrides/` (it can replace the program the safety hooks run from) and `adapters/` (it decides an agent program's hook lines). The hooks ask you before an agent changes anything in them, and setup uses a new or changed file of that kind only after you said yes: run setup yourself and answer its question, or add `--accept-overrides`. With local files `AgentKit/custom/` stays on your computer, so teammates do not get it: keep knowledge the whole team needs in a document of your own in version control, or use shared files. Details: `AgentKit/custom/README.md` and `AgentKit/README.md` in your project.

## Maintaining the kit itself
To have an agent change the kit: open the agent in the newest release folder and ask it to follow `MAINTAINING.md`. The agent copies that folder to a work folder next to it (`UE_AgentKit_v<version>_work`) and works only in the copy, never in the shipped folder. If it stops before the work is done, it tells you the work folder's full path: open the next session in that folder. `MAINTAINING.md` starts with one checklist for each session; it ends every session with a handoff note ("Current state": what changed, what is not tested, unfinished work; the open bugs are in `OPEN_BUGS.md`) and makes a new release with one command into a new folder next to the work folder (it never replaces or deletes a release). Every agent rates bugs from 1 (cosmetic) to 5 (critical) and reports them as a severity list, highest first. Every merge to `main` bumps the version by `+0.01` with two decimal places (`10.41`, `10.50`, `11.01`); a larger minor bump needs `--owner-approved-bump` and a major bump (`X.00`) can be suggested by an agent but is made only when the owner says so, and the build refuses it without `--owner-approved-major`.

## Extending the setup file itself
The single file is a bundle of `src/agentkit/*.py` and `content/**`. `ue_agentkit_setup.cmd --extract DIR` unpacks it into a new or empty folder; `tools/bundle.py` in this archive rebuilds it. Run the tests with `bash tools/run_tests.sh DIR` in a copy of the release folder, never in the shipped one (on Linux, or in WSL on Windows; see `MAINTAINING.md`, "Testing"); `tools/package.sh` tests, builds and packages a release into a new folder. `MAINTAINING.md` lists every place the version lives (`VERSION`, `UAK_VERSION`, `BRIDGE_VERSION` and both `.uplugin` files).

## Files in this archive
Unzip the archive outside your project. Only `ue_agentkit_setup.cmd` goes into a project, next to its `.uproject`.
- `UE_AgentKit_Setup_10.55.exe`: the Windows installer for the UE AgentKit desktop app (bundles Python).
- `ue_agentkit_setup.cmd`: the setup file (also a Python program).
- `QUICKSTART.md`: the two-minute version of this page.
- `README.md`, `CHANGELOG.md`, `MAINTAINING.md`: this page, what changed, and the rules for changing the kit (with the 1-5 bug severity rule and the handoff note).
- `OPEN_BUGS.md`: the bugs known to be in the kit, highest severity first (since 7.0; before, they were in `MAINTAINING.md`).
- `AGENTS.md`, `CLAUDE.md`: a short note for an agent opened in this folder: use the kit with `QUICKSTART.md`, change it with `MAINTAINING.md` (in a work copy), and the 1-5 bug severity scale. Not needed in a project.
- `NOTES_RESOLVED.md`: the issues found with 4.2 and what 4.3 does about each.
- `tools/bundle.py`, `tools/header.txt`, `tools/tail.txt`, `tools/released.txt`: rebuild the setup file from an extracted tree and record the released version.
- `tools/run_tests.sh` and the other scripts in `tools/`, with the fake engines, project and Perforce in `tools/fixtures/`: the kit's tests (see `MAINTAINING.md`, "Testing"). The fake project's file is `MyGame.uproject.fixture`, so setup never mistakes it for a project.

## Unreal 5.9 preview and the Unreal Assistant panel
The kit's version (10.55) is its own number, not an Unreal Engine version: kit 10.55 does not mean Unreal Engine 10. The kit was checked on Unreal Engine 4.26 to 5.8. Checked means: what the kit says and does was compared with Epic's documentation for those engines, and the kit's own tests run against stand-in engines. The tests never started a real Unreal Editor. Unreal 5.9 is a preview, and what the kit says about it comes from Epic's preview documentation (read in November 2026). Nothing was tried in a 5.9 editor. Setup and `uak doctor` print a "newer engine" note on 5.9.

Confirmed by Epic's documentation, and now in the text a 5.9 project gets:
- The Unreal MCP plugin is on by default and its server starts with the editor (on 5.8 only when asked to). It has no login. Setup still writes this project's own port, with your consent. This also holds in a project that uses AgentKit's own plugin or no editor link: setup then says so, and where to turn the server off.
- The server's tools changed: `describe_toolsets` and `describe_tools` replace `describe_toolset`.
- Its settings moved to Editor Preferences > Agentic Workflows > Model Context Protocol.
- There is a tool that runs editor Python (`execute_python`). It can change anything in the project.
- The Unreal Assistant panel can run Claude Code, Codex, Cursor, OpenCode or a custom agent inside the editor, and connects it to the editor's MCP server.

Not known, so not promised:
- **Which folder the panel starts an agent in.** Epic does not say. Claude Code loads the kit's hooks and deny rules only when it starts in the folder setup names (or next to the `.uproject`). Started elsewhere, the agent has no hooks. Ask the agent in the panel whether its session started with "UE AgentKit 7.1 hooks are active" (the line names the installed version). If not, count on the rules only, or use the agent outside the panel, started in the folder setup names.
- **The name the panel gives the editor's MCP server.** The kit's walls no longer depend on that name.
- **Whether the panel can show the kit's questions** (before a submit, a push, a `.uproject` edit). Epic's page says Claude Code in Manual mode can hang on "Waiting for your approval". What the hooks deny stays denied in every mode.
- **`uak` and the 5.9 editor.** `uak build` (Live Coding), `uak test` in the open editor and `uak py --live` now read tool names and arguments from what the editor lists. That was built from Epic's page, not tried in a 5.9 editor. `uak test --headless` starts a second editor: whether its MCP server then clashes with the open editor's port on 5.9 is not known.
- `uak doctor` checks the `claude` on your PATH. The panel runs its own copy (`claude-agent-acp`).

Epic says preview builds are not meant for production projects.

## New in 10.3
**Fixes from a review of 10.2.** Two independent reviewers attacked 10.2 and found 15 problems rated 3 or higher (out of 5). All 15 are fixed here. The lower-rated ones are listed in `OPEN_BUGS.md`.

### 1. The rules can no longer be loosened behind your back
- **Before:** the promise "agents can never change the rules" did not hold. One command the hook could not understand (for example a `find ... | xargs sed -i` over the rule files) switched every check off.
- **Now, part 1:** the app keeps its own copy of the rules you set, outside the project. The hooks go by the **stricter** of the two: a check is off only when the project's file and the app's copy both say so, and an entry on your lists holds when either has it. So whatever changes the files without you can make the rules stricter, never looser.
- **Now, part 2:** when the files were changed outside the page, the **Project rules** page shows a box at the top that lists each change, with two buttons: **Undo these changes** and **Accept them**. `uak doctor` reports the same.
- **Now, part 3:** a command that names the rule files and is not a plain read (`cat`, `grep`) is refused. This covers the commands the review used: `perl -pi`, `python -c`, `git mv`, a hard link, `dd`, `unzip`, a patch after `cd`.
- **Now, part 4:** the same check protects what the hooks themselves stand on: AgentKit's own program (`AgentKit/tools/`) and the agent programs' hook settings (for example `.claude/settings.json`). A command the hook cannot read that names them is refused or put to you. Running the kit's tools (`AgentKit/tools/uak ...`) and reading them is not affected.
- **If you edit the files by hand:** what you add holds at once. What you take out or switch off counts only after you accepted it: on the page, or without the app by running this in your own terminal, in the project folder:

```bash
AgentKit/tools/uak rules --accept
```

`AgentKit/tools/uak rules` (without `--accept`) shows what the hooks go by. The accept command only works when you type it in a terminal window yourself: the hook refuses it to agents, and it refuses to run without a terminal.

### 2. "Never touch" now covers the ways files really get changed
- **The editor link.** Assets in a never-touch folder can no longer be changed or deleted through the Unreal editor connection. `Content/Core` on the list also covers `/Game/Core/...` in an editor call. Reading stays allowed.
- **git and Perforce.** `git mv`, `git rm`, `git checkout -- <path>`, `p4 delete`, `p4 edit` on a never-touch path are refused. Looking (`git diff`), staging (`git add`) and committing stay allowed.
- **Archives and others.** `tar -x`, `unzip`, `chmod` into a never-touch folder are refused.
- **Restore.** `uak backup --restore` of a never-touch file is refused.
- **Big folders.** With an entry like `*.pem`, deleting a large folder (for example `Intermediate`) was always refused with a wrong reason. Now the folder is really looked through.
- **Entries that matched nothing.** These now work: `/Content/Core` (leading slash), `/Game/Core`, `Content//Core`, and a folder name with `[ ]`. The page and `uak doctor` flag an entry that names nothing in the project.

### 3. "Never run" now reads the command, not the text
- An entry is read as a program plus the words it is run with. `rm` means the program `rm`.
- **No longer refused by mistake:** `cat rm.txt`, a commit message or a search that only mentions the words.
- **Now caught:** `git -C . reset --hard`, `git reset HEAD --hard`, the command split over two lines, `/bin/rm`, `sudo rm`, `find ... -exec rm`, `rm -fr` for an entry `rm -rf`.

### 4. Two switches opened more than they said
- **Outside project** off no longer lets an edit tool change an agent program's own settings (for example `~/.claude/settings.json`). That is asked under **Agent hook settings**.
- **Version control** off no longer removes the only question before `rm -rf AgentKit/.local` (snapshots and logs).

### 5. A typo in a hand-edited `hooks.json` no longer drops your lists
- A trailing comma, a `//` comment, a wrong letter case in a list's name, or a file saved by Windows PowerShell (UTF-16) are now read.
- A file that cannot be read at all: every change an agent makes is put to you until the file is fixed. Setup and `uak doctor` name the fault.

### 6. The Project rules page
- **No hooks, no false comfort.** In a project where the hooks are off, or where no agent runs them, the page and `uak doctor` now say "NOT ENFORCED" instead of "all 15 are on". With a mix, the page names which agents the rules hold in and which not.
- **Perforce.** A rule file that is read-only because it is in Perforce is checked out (`p4 edit`) before it is written. If that fails, the page says what to do.
- **Errors you can read.** A failed save is shown in full on its own line under the title, with the file's name.
- **All off is all or nothing.** If one file cannot be written, nothing is changed.

### 7. The update notice
The update line now shows on whichever page is open (projects, Project rules, setup, check-up). The menu line "... is online: show..." brings it back after you closed it.

### 8. Your PC name
The setup file no longer contains your PC name. (In 10.4 the repository was recreated so the setup files of 10.2 and earlier are gone from history too.)

### What is still not covered
- An agent that deliberately looks for the app's own folder and writes there with a command the hook cannot read. The hook refuses every form it can read; no hook can read every command.
- Asset paths a script builds while it runs (the hook reads the text of the call).
- Agents without hooks (OpenCode, Kilo Code, Amp, Cline and others).
- Not tried on a real Windows PC, with a real agent program, a real Unreal editor or a real Perforce server: tested with stand-ins on Linux.

How to get it: install `UE_AgentKit_Setup_10.55.exe` (or click **Update now** in the app). Then click **Update AgentKit to 10.55** on each project: the hooks live in the project's own AgentKit files.

## New in 10.2
**Your own rules for agents, and a switch for every check.**

Where: open the UE AgentKit app, click your project, click **More...**, then **Project rules**. Every click on that page is saved at once and counts from the agent's next step. No setup run is needed.

### 1. Your own rules (per project)
Four lists. Type an entry in the line under a list and click **Add**. Click **Remove** next to an entry to take it out.

| List | What it does | Example entry |
|---|---|---|
| **Never touch** | Agents cannot change, delete or move these folders and files. | `Content/Core` |
| **Ask me first** | An agent may change these only after you said yes. | `Config/DefaultGame.ini` |
| **Never run** | Agents cannot run these commands. | `git reset --hard` |
| **Ask before running** | An agent may run these only after you said yes. | `npm publish` |

How to write an entry:
- A folder or file: its path from the project folder, for example `Content/Core`. A folder covers everything inside it.
- A kind of file: a name with `*`, for example `*.pem` (every file with that ending, anywhere in the project).
- A command: its words, for example `git reset --hard`. The command is stopped when these words appear in it, in this order, next to each other. `*` in a word stands for any letters (`docker *` is every docker command).

The lists are kept in `AgentKit/custom/hooks.json` in the project. You can also edit that file by hand.

### 2. A switch for each of AgentKit's own checks
Under your own rules, the page lists AgentKit's 15 checks. Each has an **On / Off** button, one or two lines on what it enforces, and a note when it is one you should keep on. Each check's name is the name of its file in `AgentKit/custom/hooks/` (`binary-assets.json` is "Binary assets"). **All on** and **All off...** switch every check together (All off asks first).

| Check | What it enforces | Keep on? |
|---|---|---|
| Binary assets | Agents cannot write `.uasset`, `.umap` and other binary Unreal files directly. | Yes |
| Delete project files | You are asked before an agent deletes or moves an asset, a map or a source file. | Yes |
| Bulk delete | You are asked before a command that deletes files it does not name one by one. | Yes |
| Version control | You are asked before git push/reset/clean, Perforce submit/revert, Plastic checkin, GitHub pull requests and releases, recursive deletes. | Yes |
| Engine files | Agents cannot change files of the Unreal Engine itself. | Yes |
| Build and saved folders | Agents cannot write in Binaries, Intermediate, DerivedDataCache or Saved. | |
| Outside project | You are asked before an agent writes a file outside the project. | |
| Project settings files | You are asked before an agent changes the `.uproject`, a `.uplugin` or (at autonomy "ask") a Config `.ini`. | |
| MCP servers | You are asked before an agent changes which MCP servers the agents can call. | |
| Agent hook settings | You are asked before an agent changes an agent program's own hook and permission files. | Yes |
| Kit files | Agents cannot change AgentKit's own files. | Yes |
| Snapshots | Agents cannot change the snapshots `uak backup` keeps. | Yes |
| Unreadable changes | A patch or command the hook cannot read is sent back to the agent or put to you. | Yes |
| Strict delegation | Only the specialist agents change project files (in projects set up with strict delegation). | |
| Role limits | Read-only roles cannot change files; the Housekeeper only changes notes. | |

A switched-off check says nothing any more; the other checks stay as they are. A stock check that refuses still wins over one of your "ask me first" entries.

Two things have no switch:
- Agents can never change the rules on this page (the files in `AgentKit/custom/hooks/` and `AgentKit/custom/hooks.json`).
- While `AgentKit/project.json` cannot be read, every change is put to you.

`AgentKit/tools/uak doctor` (in the app: **More...**, **Check up**) lists which checks are off, warns about the ones that should stay on, and lists your own rules.

### 3. "Never open the overlay by itself"
In the app's **...** menu (top right): **Open a project's overlay by itself when an agent starts: on / off**. It is one switch for all projects. On (the default): the project's tab opens when an agent starts a session, in each of the nine agent programs that run AgentKit's hooks. Off: nothing opens by itself; you open the overlay with **Open overlay**.

### 4. The update check at start
Before, "Check for updates at start" asked the release page once a day at most, a failed check counted as that day's check, and the result was only shown on the home page (hidden when a project tab is in front). Now it asks at every start, tries again twice (one minute apart) when the page cannot be reached, and a newer version also shows as a blue dot on the **...** button and as the first line of that menu.

### What these rules do not cover
- They hold in the nine agent programs that run AgentKit's hooks: Claude Code, Cursor, Gemini CLI, GitHub Copilot, Antigravity, Codex, Qwen Code, Factory Droid, Goose. Other agents (OpenCode, Kilo Code, Amp, Cline and more) have no hooks and are not held by them.
- A switch turns off the hook's check only. The written rules the agents read (`AGENTS.md`) stay the same, so an agent may still ask you in the chat before it does the thing.
- "Never touch" stops changes, not reading.
- "Never run" matches the words you typed. Another spelling of the same command (`rm -fr` for `rm -rf`, an alias, a script that runs it) is not stopped. Add each spelling you care about.
- A project must be on 10.2 for any of this: the hooks live in the project's own AgentKit files. The "never open by itself" switch also needs the project on 10.2.
- Not tried on a real Windows PC or with a real agent program: it was tested with stand-ins on Linux.

How to get it: install `UE_AgentKit_Setup_10.55.exe`. Then click **Update AgentKit to 10.55** on each project.

## New in 10.1
**A patch is checked before anyone is asked.**

Background: agents sometimes change files with a "patch" (one block of text that says which lines to change in which files). The hooks must know which files a patch touches to check it. Until now, a patch in a form the hooks did not know was either put to you as a question, or, in some cases, let through without a look.

What the hooks do now, in this order:
1. **Read more forms of patch.** Besides the form Codex and Copilot use, the hooks now read the common "diff" form (lines starting with `--- a/` and `+++ b/`). Most patches that used to be "unreadable" are of this kind. They are now checked like any other edit, with no question to you.
2. **Open the patch file.** When a command applies a patch from a file (`git apply fix.patch`, `patch -p1 < fix.patch`), the hook opens that file and checks every file it would change. Until 10.0 such a command was not checked at all: a patch file could change a `.uasset`.
3. **Send it back to the agent first.** A patch the hook still cannot read (for example one piped in from a download) is refused with a note that tells the agent how to send it so it can be checked. The agent fixes its own call. Only when the same session sends an unreadable patch a third time are you asked.

What stays the same: a patch that touches a protected file (a `.uasset`, build output, `Saved/`) is refused; a patch that deletes a source file is put to you, as any delete is; strict delegation applies to patches as to other edits.

How to get it: it is part of 10.2 too. Install `UE_AgentKit_Setup_10.55.exe`, then click **Update AgentKit to 10.55** on each project: the hooks live in the project's own AgentKit files.

Not tested: inside the real agent programs. The hook was run with made-up calls in each agent's form and with real patch files.

## New in 10.0 (experimental)
**A phone companion: see on your iPhone what the project tabs of the UE AgentKit window show.**

It shows, for every project tab that is open in the app on your PC: who is working, what they are doing and why, your request, the plan with its steps ticked off, the latest actions, the team, the changed files, the last build and test, and the report. It updates by itself every two seconds. It only shows: nothing can be changed from the phone.

What it is: a page the UE AgentKit app serves on your home network. You open it in Safari and put it on the Home Screen; from then on it opens like an app, full screen with its own icon. It is not an App Store app: that needs a Mac with Xcode and an Apple developer account, which can come later if this proves useful.

### Set it up (once)
1. Install `UE_AgentKit_Setup_10.55.exe` on the PC and open UE AgentKit.
2. Click the three lines in the window's top right corner, then **Phone companion (experimental)**.
3. Click **Switch on**. If Windows asks whether to allow access, allow it for **private networks**.
4. Make sure the iPhone is on the same Wi-Fi as the PC.
5. Point the iPhone's camera at the QR code in that window and tap the link. It opens in Safari.
6. In Safari tap the **Share** button, then **Add to Home Screen**, then **Add**.
7. Open "AgentKit" from the Home Screen. Open a project's overlay on the PC and it shows up on the phone.

### Good to know
- **Off by default.** Nothing listens on the network until you switch it on. **Switch off** closes it again.
- **At home or away.** The steps above are for home: phone and PC on the same Wi-Fi. For anywhere else (mobile data, another Wi-Fi) see "Away from home" below.
- **Only open tabs.** It shows the projects that are open as tabs in the app, and the sessions at work in them. The projects do not need updating for this: it is part of the app.
- **The code is the key.** The address in the QR code holds a long random pairing code. Whoever has it and is on your network can read what the phone shows. **New code** locks out every phone until it scans the new code.
- **Not encrypted.** It is plain HTTP on your own network. Do not switch it on on a network you do not trust (a café, a hotel).
- **If the phone says "PC not reachable":** check that the app is running and the companion is on, that both are on the same Wi-Fi, and that the Windows Firewall allows UE AgentKit on private networks. If your PC got a new address from the router, scan the code again and add it to the Home Screen again.

### Away from home
The companion window asks **Where will the phone be?** and gives the phone a different address for each answer.

**Recommended: Tailscale.** Tailscale is a program that links your own devices over the internet, privately and encrypted. It has a free plan for personal use. Nothing of your PC is opened to the public internet. UE AgentKit sets it up on the PC for you:
1. In UE AgentKit: corner menu, **Phone companion (experimental)**, **Switch on**, then choose **Anywhere, through Tailscale**.
2. Click **Set up Tailscale on this PC**. UE AgentKit has Windows install Tailscale (Windows downloads it from Tailscale and checks the file).
3. Windows asks "Do you want to allow this app to make changes?". Click **Yes**. No program can do this click for you.
4. A browser page opens. Sign in to Tailscale there (you can create a free account with a Google, Microsoft, Apple or GitHub account). No program can do this for you either.
5. Wait. The window goes on by itself and shows a QR code when the PC is connected.
6. On the iPhone: install **Tailscale** from the App Store, sign in with the same account, and switch it on (it asks to add a VPN: allow it).
7. Scan the QR code with the iPhone's camera, open the link in Safari, then **Share**, **Add to Home Screen**.
8. Use that icon from now on. It works on mobile data and on any Wi-Fi, and at home too, as long as Tailscale is switched on, on the phone. The PC must be on, with UE AgentKit running.

If step 2 says Windows could not install it: it opens Tailscale's download page instead. Install it from there, sign in, and click **Look again**. If Tailscale is already on the PC and signed in, the QR code is there right away.

**Other way: another address.** If you run a tunnel program on the PC (for example Cloudflare Tunnel or ngrok) or have a domain of your own, choose **Another address**, type the address the tunnel gives you for the companion's port (the window names the port), and click **Use**. Know what this means: such an address can be opened from anywhere on the internet, and only the pairing code in it keeps others out. Use an https address. Many free tunnel addresses change each time the tunnel starts; then you scan again.

**What is not there:** a way that needs nothing installed and no tunnel. That would need a relay server on the internet that someone runs and pays for, and your projects' activity would pass through it. It is not built.

### Not tested
It was tried in a desktop browser set to an iPhone's screen size, and the app side was tried on Linux. It was not tried on a real iPhone, on Windows, or through the Windows Firewall. The Tailscale choice and its automatic setup were tried with stand-ins for Tailscale and for Windows' package manager (their documented commands and answers), not on Windows and not with a real Tailscale network; a tunnel was not tried at all. That is why it is called experimental.

## New in 9.91
**Fixed: after you had the agent revise a plan, the overlay's PLAN box showed your own directions instead of the plan's steps.**

What went wrong: a revised plan usually gains a section such as "Changes from the previous plan", "Your feedback" or "Decisions", often as a numbered list ("1. Use a Timeline instead of Tick", "2. Do not touch the camera"). The overlay took that list for the steps of the plan, because a numbered list won over a bulleted one.

What it does now:
- The PLAN box shows the steps from the section that describes the work ("Steps", "Implementation", "Tasks" and the like), whatever kind of list it uses.
- Sections that are about the plan are not steps: what changed since the last plan, feedback, decisions, requirements, constraints, instructions, directions, rules. Sub-sections below such a heading are not steps either.
- The planned report (the file list you see before you approve) no longer lists a file as "will edit" when the plan's line says to leave it alone ("Do not touch Camera.cpp", "Leave DefaultInput.ini alone"). Such a file is listed as checked, not changed.

How to get it: it is part of 10.1 and later (9.91 was built and never put online). Install `UE_AgentKit_Setup_10.55.exe`, then click **Update AgentKit to 10.55** on each project. The fix is in the project's own AgentKit files, so a project that is not updated keeps the old behaviour. A plan that is already on screen is not re-read; the next plan (or the next revision) is.

If you still see lines in the PLAN box that are not steps, send me that plan's text (Claude Code keeps it in your user folder under `.claude\plans\`) and I will add its shape.

## New in 9.9
**Safety hooks for four more agents, checks an agent can run without the editor window, and the last test run kept as a file.**

How to get it: it is part of 10.1 and later (9.9 was built and never put online). Install `UE_AgentKit_Setup_10.55.exe`, then click **Update AgentKit to 10.55** on each project.

Important: none of this could be tried with a real Unreal Engine or inside the real agent programs where the kit is built. Everything was run against stand-ins (see "Not tested" at the end of this section). Please try each part once on your project.

### 1. Hooks for Codex, Qwen Code, Factory Droid and Goose
Hooks are the checks that run before each action of an agent: they refuse edits to `.uasset` files, build products and `Saved/`, and they stop for your yes before a push, submit, revert or bulk delete. Until now five agents had them. Now nine do.

What to do:
1. Run setup (or **Update AgentKit to 9.9**) and choose the agent as before. Qwen Code is a new entry in the list.
2. Start the agent in the project folder.
3. Approve the hooks when the agent asks: Codex and Qwen Code only run a project's hooks after you have trusted them. Codex also needs the project itself trusted.
4. Check: a session that has hooks starts with a line "UE AgentKit ... hooks are active". `AgentKit/tools/uak doctor` lists the agents with hooks.

What differs per agent:
- **Codex and Goose cannot ask you from a hook.** Where another agent would show a yes/no question (a `git push`, for example), these two refuse the command and tell the agent to ask you in chat. After your yes, the agent runs the command again with `UAK_HUMAN_OK=1 ` in front of it. The hook lets that through and records it.
- **Factory Droid and Qwen Code** can ask, like Claude Code.
- **Goose** gets a small plugin folder of its own, `.agents/plugins/ue-agentkit/`. Goose has no hook for a session's start, so there is no "hooks are active" line there.
- **Codex on Windows:** start Codex in the folder setup names at its end ("Open your agent in"). Started in a subfolder, its hook line does not find AgentKit and Codex works without hooks.
- **Factory Droid:** once `.factory/hooks.json` exists, Droid no longer reads hooks in `.factory/settings.json`. If you keep hooks of your own there, move them into `hooks.json` (setup keeps what it did not write).
- **If you switch an agent's hooks off yourself** (Qwen Code's `disableAllHooks`, Goose's `disabledPlugins`), `uak doctor` says so.
- **Factory Droid and Goose on Windows** run their hook line with `sh`, which comes with Git for Windows. Without `sh` on the computer their hooks do not run (the session then has no checks). Factory Droid's documentation does not say how it runs hook lines on Windows, so check there with the test in step 4.
- **OpenCode, Kilo Code, Amp and Cline still have no hooks.** They need a small plugin each, and their documentation could not be read where the kit is built, so nothing was written for them on a guess.

### 2. `uak check`: code checks without opening the editor
Run these in a terminal in the project folder (Windows: `AgentKit\tools\uak.cmd`, others: `AgentKit/tools/uak`). Agents run them by themselves; the commands are in their instructions.

| Command | What it does | How long |
|---|---|---|
| `uak check headers` | Runs only Unreal's header tool. Finds mistakes in `UCLASS`, `UPROPERTY`, `UFUNCTION` and similar lines. Compiles nothing. Works while the editor is open. Needs UE 5.1 or newer. | About a minute |
| `uak check includes` | Compiles every file on its own, without the shortcuts a normal build uses. Finds a file that is missing an `#include`. Editor must be closed. | As long as a full build, or longer |
| `uak check analyze` | Runs Unreal's built-in static analyzer, which looks for likely bugs. Fails when it finds something in your own files. Editor must be closed. `--analyzer clang` picks Clang. | Long |

- `--module <Name>` limits `includes` and `analyze` to one module. With an engine built from source, only your project's own modules are compiled unless you name others.
- `includes` and `analyze` are told not to link, so the editor's and the game's program files should stay as they are. If the editor says afterwards that its modules are out of date, run `uak build`.
- A finding of `analyze` stays listed until its file changes. Unreal only compiles a file again when it changed, so a second run prints nothing for a file that still has its problem; the check remembers it (marked "from an earlier run").
- A check that could not start or was stopped is kept as "did not finish". It never leaves an older "OK" in place.

### 3. `uak check assets` and `uak check refs`: content checks
- `uak check assets` runs Unreal's Data Validation on every asset, with the editor closed. It lists each asset that fails a validation rule.
- `uak check refs` lists redirectors (which are broken, which are still used) and assets that point at something that no longer exists. `uak check refs --path /Game/Characters` looks at one folder. `uak check refs /Game/Characters/BP_Hero` shows what uses one asset and what it uses.
- A folder with no assets in it fails the check, so a mistyped `--path` is not reported as "all fine".
- Data Validation runs only validators written in C++ unless your project has set up Blueprint or Python ones (this is Unreal's default).
- **Both only report. No asset is saved, moved, deleted or fixed.** Fixing redirectors rewrites assets, so that stays a step you do in the editor (Content Browser, right-click the folder, Fix Up Redirectors).

Every check writes its result to a file, `AgentKit/.local/checks/last-<name>.json`. `uak check --last` shows the last result of each check again without running anything. `uak check` alone lists the checks.

### 4. The last test run as a file
- Every `uak test` run now also writes `AgentKit/.local/last-test.json`: how many tests passed and failed, and every test by name with pass, fail or skipped and its error messages. It is the same for a run with the editor closed and a run in the open editor.
- `uak test --last` prints that run again without running the tests. It exits with 0 only when that run is known to have passed.
- It names files under `Source/`, `Plugins/`, `Config/` and `Content/` that were changed after the run (it looks at the files' own times, so it sees your edits and a sync too). `uak test --last --fresh` then fails, so an old "all passed" is not mistaken for a current one.
- A run that broke off (the editor's connection died, the command was stopped) is kept as "did not finish". A run in the open editor through Epic's own tools, where the kit cannot read the counts, is kept as "not known", never as passed.
- The QA and code review roles are told to use this file, so a reviewer checks "the tests pass" against the real result. (The detailed report of a run with the editor closed existed before; new is one file in one form for every kind of run, and the command to read it.)

### What the second review found
Two independent reviewers tried to break this version before it was packaged. They found 36 problems rated 2 or higher (on a scale of 1 to 5). All 36 are fixed, each with a test. The most serious ones:
- [5] `uak test --last` and `uak check --last` could show an older "OK" after a run that broke off. Fixed: a run marks its result "did not finish" before it starts.
- [5] `uak check analyze` could say OK on its second run although the problems were still there. Fixed: findings are kept until their file changes.
- [5] A test the editor crashed in was counted as "all tests passed". Fixed.
- [5] A long check could lose its log to the clean-up of another check and then say OK. Fixed: young folders are never cleaned up, and a missing log is a failure.
- [4] A patch whose file names the hook could not read was let through (Codex, Factory Droid). Fixed: such a patch is refused or put to you.
- [4] Goose's names for tools of other extensions were not recognised. Fixed.
- [3] In Qwen Code, a helper that is not one of the kit's specialists could edit files under strict delegation. Fixed.
- [3] A hook line whose launcher was missing would have blocked every action of the agent. Fixed: it now ends quietly.

Still open (rated 1, not fixed): a few harmless oddities, for example a temporary script file left in `AgentKit/.local/tmp/` after `uak check refs`, and "N error lines" counting lines, not assets.

### Not tested
- The four agents' hooks were written from each agent's own documentation and run with made-up actions in each agent's form. They were not run inside Codex, Qwen Code, Factory Droid or Goose.
- `uak check` and the test file were run against a stand-in for the engine (small programs that answer like UnrealBuildTool and the editor). The command lines follow Epic's documentation. One option, `-NoLink` (compile without replacing program files), is from memory of UnrealBuildTool and could not be confirmed there; if your engine refuses it, the check says so in plain words.
- The references report was run against a stand-in for the editor's asset list, not a real project.

## New in 9.8
**Click a changed file in the overlay to see exactly what changed in it, and why.**

How to get it: in the app, click **Update now** when it offers 9.8 (or install `UE_AgentKit_Setup_9.8.exe`). Then click **Update AgentKit to 9.8** on each project: the changes are recorded by the project's own AgentKit, so a project that is not updated records nothing.

How to use it:
1. Open a project's overlay and look at the **Files** box (bottom right). Each square is a file of the current task; a filled square is a file that was changed.
2. Point at a filled square: the tip names the file and says "Click to see what changed and why".
3. Click it. A window opens with every change to that file in this task, oldest first. For each change it shows:
   - who made it and when;
   - **What**: the action, in the agent's words;
   - **Why**: the reason the agent gave for that step;
   - the lines: removed lines in red with a "-", added lines in green with a "+", a few unchanged lines around them, and the file's line numbers on the left.
4. Close the window with its close button or Esc. Clicking another file's square shows that file instead.

Good to know:
- Changes are recorded from 9.8 on. Tasks from before have none.
- Only edits an agent makes with its edit tools are recorded, and only in agents with hooks (Claude Code, Copilot, Cursor, Gemini CLI, Antigravity). Files changed by a command, a build or the Unreal editor are not.
- Files that are not text (`.uasset`, `.umap`, pictures) say so instead of showing lines.
- A very large change keeps its first 400 lines.
- The record is `AgentKit/.local/changes.jsonl` in the project. It stays on your computer and is never shared or submitted. Deleting history (the overlay's menu, **History**) deletes the recorded changes of those tasks too.

## New in 9.7
**The app now gets its updates from files kept in the GitHub repository itself, so new versions appear without anyone uploading a release by hand.**

Install 9.7 by hand once: download `UE_AgentKit_Setup_9.7.exe` from the repository's `releases` folder (click the file, then the download button) and run it. (Today that folder is https://github.com/joshua-woloszyn/ue-agentkit/tree/main/releases and holds the newest version only: see "New in 10.4".) From then on the app updates itself, as described under "New in 9.6": a line on the home screen says when a newer version is ready, and **Update now** installs it.

What changed from 9.6: only where the app looks. 9.6 looked at GitHub's "Releases" page; 9.7 reads the `releases` folder of the repository (`latest.json` names the newest version, and the installer is next to it). A 9.6 app does not see versions published this way: install 9.7 over it.

## New in 9.6
**The app can now check online for a newer version and install it by itself.**

(Since 9.7 new versions are in the repository's `releases` folder: see "New in 9.7".)

How it works:
1. **The app checks by itself**, a few seconds after it starts, at most once a day. If there is nothing new, it says nothing.
2. **When a newer version is online**, a line appears at the top of the home screen: "UE AgentKit ... is ready", with a blue **Update now** button.
3. **Click Update now.** The app downloads the installer, checks that the file is the one the release names (its checksum), closes, installs, and opens again. Your projects and settings stay.
4. **Your projects are not changed by this.** Each project still shows **Update AgentKit to ...**, and is updated only when you click that.

To check yourself: click **...** (top right), then **Check for updates**. The home screen then says either that a newer version is ready, or "You have the newest version".

To turn the app's own check off: **...**, then **Check for updates at start: on**.

Good to know:
- The check reads one small file from GitHub and sends nothing about you, your computer or your projects.
- Windows may still show "Windows protected your PC" when you run an installer you downloaded yourself. **Update now** runs the installer without that step.
- On a Mac or Linux (no installer) the line offers **Open the download page** instead.
- If something goes wrong, the line says why, and `%LOCALAPPDATA%\UE AgentKit\app.log` has the details.

## New in 9.5
**On the home screen, Open overlay is now the blue button, and running setup again moved into More.**

How to get it: install `UE_AgentKit_Setup_9.5.exe` over 9.4 (your projects and settings stay). Then click **Update AgentKit to 9.5** on each project once.

What changed (the buttons on the right of the home screen, for the project you picked):
1. **A project that is up to date:** **Open overlay** (blue) and **More...**. Running setup again is in **More...**, as **Run setup again (change the setup answers)**.
2. **A project with an update waiting:** **Open overlay** (blue), then **Update AgentKit to 9.5** (not blue), then **More...**.
3. **A project that is not set up yet:** **Set up AgentKit** is the blue button, because there is no overlay to open yet.

## New in 9.4
**The app no longer closes by itself after an install, it keeps a record of errors, the views are Full and Small, and "Fade when the mouse is near" is back.**

How to get it: install `UE_AgentKit_Setup_9.4.exe` over 9.3 (your projects and settings stay). Then click **Update AgentKit to 9.4** on each project once.

The crash ("it just disappears", since 9.0):
1. **The cause.** The installer leaves a note that asks a running UE AgentKit to close. When no app was running, the note stayed, and the next start of the app read it and closed itself within a second. That is why it happened mostly on the first open after installing. Now the installer removes its note, and the app ignores a note that is older than its own start.
2. **A record: `app.log`.** Until now the installed app had nowhere to write an error. Now it writes to `%LOCALAPPDATA%\UE AgentKit\app.log`: each start, any error, and what it was doing if Windows stops it. A normal close ends with "closed normally".
3. **An error no longer stops the app's updates**, and one request that fails no longer takes the others with it.
4. **A start that fails says why** in a message box, instead of nothing appearing.
5. **Two possible crash causes in the taskbar preview (9.2) are closed**: Python's memory clean-up can no longer run inside it, and it lets go of the window before the window is rebuilt for minimizing.

What changed in how the app works:
1. **Two views: Full and Small.** The two arrows (top right, next to **...**) switch between them. Full shows everything. Small shows only the headline: who is working, what and why. The tabs and the window's buttons stay in both. The collapsed bar is gone (the taskbar icon shows that information when you hover over it).
2. **Fade when the mouse is near** (off at first). To turn it on: click **...**, then **Fade when the mouse is near**. Then:
   - When the mouse is over the window of a project tab, everything under the top row goes away, so you can see and click what is behind it.
   - Click the top row: everything comes back, and stays until the mouse leaves the window.
   - When the mouse is away from the window, everything is shown.
   - The home screen never fades.
   - Different from the old overlay window: the part under the top row disappears completely instead of turning faint.

If the app still closes by itself:
1. Open File Explorer, click the address bar, type `%LOCALAPPDATA%\UE AgentKit` and press Enter.
2. Open `app.log` with Notepad and send its last part (from the last line that starts with "=== UE AgentKit").

## New in 9.3
**Windows' own title bar is gone: minimize, maximize and close are now at the right end of the app's one dark row, next to the tabs, as you asked.**

How to get it: install `UE_AgentKit_Setup_9.3.exe` over 9.2 (your projects and settings stay). Then click **Update AgentKit to 9.3** on each project once.

What changed (on Windows; on a Mac or Linux the window keeps the system's own title bar):
1. **One row at the top.** The light Windows title bar above the app is gone. The app's own row now runs from the house icon and the tabs on the left, through what the agents are doing, to **...**, **minimize** (–), **maximize** (□) and **close** (×) at the right end. Close turns red when you point at it, as in Windows.
2. **Moving the window.** Drag any empty part of the top row (also inside a project tab, and the collapsed bar).
3. **Maximizing.** Click □, or double-click an empty part of the top row. The window fills the screen (the taskbar stays visible). Click the button again (it shows two squares then), or double-click again, for the size before. The app remembers a maximized window for the next start.
4. **Resizing.** The window has a thin edge. Drag its left or right side, its bottom, or a bottom corner.
5. **The collapsed bar** keeps **minimize** and **close** at its right end, next to its expand button. Drag it to move it. (9.4: the collapsed bar is gone; the views are Full and Small.)
6. **Minimize** sends the window to its taskbar icon as before; click the icon to bring it back.

How to check it:
1. Open the app: there is no light title bar, just the dark row with the tabs and, at the right, ..., –, □, ×.
2. Drag an empty part of the row: the window moves. Double-click it: the window fills the screen; double-click again: back.
3. Drag the window's right edge or bottom edge: it gets wider or taller.
4. Click –: the window goes to the taskbar; click its icon there: it comes back.
5. Open a project's overlay and click the two arrows (collapse): the slim bar has – and × at its right end.

## New in 9.2
**New user help is back (also on the home screen and the tabs), the home screen matches the rest of the app, and hovering over the taskbar icon shows who is working, what and why, as you asked.**

How to get it: install `UE_AgentKit_Setup_9.2.exe` over 9.1 (your projects and settings stay). Then click **Update AgentKit to 9.2** on each project once.

What changed:
1. **New user help.** Rest the mouse on any part of the window for a moment: a small box says what it does and why it is there. This now works on the home screen (the house icon, the tabs, the project list, the buttons) as well as inside a project's tab. It is on at first. To turn it off (or on again): click **...** (top right corner), **New user help (explains what you point at)**. It applies to every tab.
2. **A nicer home screen.** The project list is now a column of dark cards in the app's colours, instead of a white Windows list. Each card shows: a coloured dot, the project's name, what AgentKit says about it (not set up, update available, up to date), the Unreal version and the folder. The picked project has a pink mark on its left. The scroll bar is a thin bar in the same colours, and it only shows when the list is longer than the window. The buttons on the right are a shade lighter, so you can see them. The setup and check-up pages use the same thin scroll bar.
3. **Taskbar preview.** Hover the mouse over the UE AgentKit icon in the Windows taskbar. Windows shows a small card above it instead of a tiny picture of the window. The card shows the project's name, who is working and what they are doing, and why. A coloured line along its top shows the kind of work: blue for working, yellow for waiting for your yes, red for stopped by a safety rule, green for done. It updates by itself. If several projects are open, it shows the one that needs you most.

How to check it:
1. Open the app. Rest the mouse on the **Refresh** button: after a moment a box explains it.
2. Look at the project list: dark cards, no white list. With many projects, a thin bar on the right scrolls them (the mouse wheel works too).
3. Click **...** (top right): **New user help (explains what you point at): on** is in the list.
4. Open a project's overlay, then hover the mouse over the UE AgentKit icon in the taskbar (bottom of the screen): the card shows who is working, what and why.

## New in 9.1
**The app's tabs and the overlay's top bar are one row now, the collapsed view is one slim bar, and the window looks like one piece, as you asked.**

How to get it: install `UE_AgentKit_Setup_9.1.exe` over 9.0 (your projects and settings stay). Then click **Update AgentKit to 9.1** on each project once.

What changed:
1. **One row at the top.** The tabs (the house icon and one tab per project) are now part of the overlay's top bar: tabs on the left, then the task's timer, the replay and report icons, what the agent is doing, the collapse button, and the **...** menu in the corner.
2. **Collapsed view.** Click the collapse button (the two arrows pointing up, top right). The window becomes one slim bar: who is working, what and why, the timer, and a button to expand again. There are no tabs in the collapsed view. Click the arrows again (now pointing down) for the full view. The small view is gone.
3. **One colour scheme.** The house icon, the tabs, the home page, the setup page and the menus all use the overlay's colours.
4. **No double buttons.** The overlay's own "–" and "x" are gone from the top bar. The window's own minimize and close buttons (in its title bar; since 9.3 at the right end of the app's own row) do that.
5. **Keep on top is on by default.** To turn it off: click **...** (top right corner), **Keep on top: on**.
6. **The ... menu** has: **View of the project tabs** (full or collapsed), **Text size**, **Fit the text** (makes the text smaller instead of cutting it off), **See-through** and **Keep on top**. These apply to all project tabs. "Close UE AgentKit" is gone from it: use the window's close button.
7. **Snap to a corner is removed**, in the app and in the overlay window.

How to check it:
1. Open a project's overlay: the tabs and the overlay's top bar are one row, with no "–" or "x" in it.
2. Click the two arrows at the top right: the window becomes one slim bar without tabs. Click them again: everything comes back.
3. Click **...** in the top right corner: Text size, Fit the text, See-through and Keep on top (on) are there.

## New in 9.0
**UE AgentKit is now an app: it finds your Unreal projects, sets up AgentKit in them, and shows each project's overlay as a tab of one window, as you asked. On Windows it comes with a real installer.**

### Install the app (Windows)
1. Double-click `UE_AgentKit_Setup_10.55.exe` (in this folder; 9.0's was `UE_AgentKit_Setup_9.0.exe`).
2. If Windows shows "Windows protected your PC": click **More info**, then **Run anyway**. (The installer is not signed with a paid certificate; Windows says this for every program like that.)
3. Click **Next**, then **Install**. It installs for you only, so no administrator question. It brings its own Python, so nothing else has to be installed.
4. Leave **Start UE AgentKit now** ticked and click **Finish**.

From then on, start it from the **Start menu** or the **desktop** ("UE AgentKit"). To remove it: Windows **Settings**, **Apps**, **Installed apps**, **UE AgentKit**, **Uninstall**.

On a Mac or Linux there is no installer: run `python3 ue_agentkit_setup.cmd --app` for the same app.

### Use the app
1. **Home** (the house icon, top left) lists your Unreal projects. The app finds them in Unreal's own list of recently opened projects, in the folders where you made projects, and in **Documents\Unreal Projects**.
2. A project is missing? Click **Add a folder...** and pick the folder that holds your projects. The app looks up to 4 folders deep. To stop looking in a folder, click the line "Looked in: ..." at the bottom.
3. Click a project. The panel on the right says what AgentKit knows about it:
   - **Set up AgentKit**: the project has no AgentKit yet. Setup asks its questions right there in the app.
   - **Update AgentKit to 9.0**: an older version set it up. Update keeps your answers.
   - **Open overlay**: shows what the agents do in that project, as a tab.
   - **More...**: **Check up** (the kit's health check), **Change settings** (the setup questions again), **Clean up notes and memory...**, **Open in Unreal Editor**, **Open the project folder**.
4. Each open project is one tab next to the house icon, with a small dot: blue working, amber waiting for your yes, red stopped by a safety rule, green finished. Click a tab to see it, its **x** to close it, the house icon to go back to the list.
5. (Since 9.1 Keep on top is on by default and is in the **...** menu; the collapsed view replaced the small and bar views; Snap to a corner is gone: see "New in 9.1".) **Keep on top** (top right) keeps the window above Unreal, like the overlay window before. The **...** next to it has the view of the project tabs (full, small, bar), **See-through** and **Snap to a corner**.

### What happens by itself
- When an agent starts working in a project that was set up or updated with 9.0, the app opens (if it was closed) and shows that project's tab. A second project working at the same time gets a second tab in the same window, never a new window.
- The window's taskbar button shows the most urgent project: the coloured dot, the bar, and a flash when an agent waits for your yes.
- Projects not updated yet still open their own overlay window. Click **Update AgentKit to 9.0** on them once.

### How to check it
1. Install the app and start it. Your projects are in the list (add a folder if one is missing).
2. Pick a project that was set up before and click **Update AgentKit to 9.0**. Setup runs in the window. Click **Back to projects** at the end.
3. Click **Open overlay**: the project's overlay is a tab of the window.
4. Start your agent in that project and ask it for something: the tab's dot turns blue. In a second project, the same opens a second tab.

The drop-in way still works the same: copy `ue_agentkit_setup.cmd` next to your `.uproject` and run it. Teammates without the app get the overlay window as before.

## New in 8.3
**Two fixes you asked for: minimizing the overlay window no longer closes it, and a window snapped to a corner now sits right against the edges of the screen, with no gap.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **Minimize works again (Windows).** In 8.2, clicking "–" closed the whole overlay instead of putting it on the taskbar. Now "–" puts the window down to its taskbar button, and a click on the button brings it back.
2. **Snapping without a gap.** Until now a snapped window stayed a few pixels away from the edges (8 pixels at 100% display scaling, 12 at 150%). Now it touches both edges of its corner. On the taskbar's side it touches the taskbar, not the screen's edge under it, so the taskbar never covers it. A window that is not snapped stays where you put it, and a brand-new window still opens a little in from the lower right corner.

How to check it:
1. Click "–" in the overlay's top bar. The window goes down to its taskbar button and the overlay keeps running. Click the button: the window comes back.
2. Right-click the overlay window, **Snap to a corner**, **Bottom right**. The window's right edge touches the screen's right edge, and its lower edge touches the taskbar.
3. Try **Top left**: the window touches the top and left edges of the screen.

## New in 8.2
**The icon by the clock is gone, and the overlay window always has its own taskbar button, with the kit's own icon instead of Python's, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed (Windows):
1. **No icon by the clock.** The round icon by the clock (from 7.93) is removed, with its right-click menu and its pop-up messages.
2. **The taskbar button is always there.** The overlay window always has its own button on the taskbar, like any program. Its picture is the kit's icon (a dark tile with a dot and two lines), not Python's. On it, as in 8.1:
   - a small coloured dot: blue working, amber waiting for your yes, red stopped by a safety rule, green finished
   - a coloured bar under it: green working (it fills up as the plan's steps get done), yellow waiting for your yes, red stopped
   - it flashes when an agent waits for your yes (this replaces the pop-up messages)
   - point at it to read who is working, on what, and why
3. **Click it like any program's button.** Click the button: the window goes down to the taskbar. Click it again: it comes back. The "–" in the window's top bar does the same, and the button stays where it is.
4. **No switches.** The right-click menu no longer has **Hide the window**, **Taskbar notifications**, **Taskbar icon** or **Taskbar button**. Only if Windows refuses the button does a greyed line in the menu say why.
5. A window you had hidden to the icon by the clock now opens normally.

On a Mac or Linux nothing changes.

How to check it (Windows):
1. Run setup once. Look at the taskbar: the overlay has its own button with the dark tile icon. There is no round icon by the clock any more (also not under **^**).
2. Ask an agent for something. The button gets a blue dot and a green bar.
3. Click the button: the window goes down. Click it again: it comes back.
4. Right-click the overlay window: there are no taskbar entries in the menu.

## New in 8.1
**Two fixes you asked for: dragging on the replay's bar now goes through the task, and the taskbar strip is replaced by Windows' own way to show a program's status: the overlay's own taskbar button.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

**1. Scrubbing the replay.** In a replay, press on the bar with the marks and drag left or right. The replay goes through the steps as you move, and the window stays where it is. Let go to stay on that step. A replay that was playing plays on from there. Before, dragging there moved the whole window.

**2. The taskbar button (Windows).** Windows does not let programs write text on the taskbar. The "Market updates" spot belongs to Windows' Widgets, and Microsoft opens it only to packaged apps in the European Economic Area, as a preview, shown when Windows decides. So the strip (a small window laid over the taskbar) is gone. Instead the overlay window gets its own taskbar button, drawn by Windows itself, like any other program's:
- **A small dot on the button**, the same dot as the icon by the clock: blue working, amber waiting for your yes, red stopped by a safety rule, green finished. No dot when nothing is going on.
- **A coloured bar under the button:** green while an agent works (it fills up as the plan's steps get done, and moves back and forth until the first step is done), yellow while an agent waits for your yes, red when a safety rule stopped it. No bar when the task is finished or nothing is going on.
- **The button flashes** when an agent starts waiting for your yes.
- **Point at the button:** the window's name says who is working and on what, then why. Alt+Tab shows the same.
- **Its own icon:** a dark tile with a dot and two lines, instead of Python's or Tk's icon. It is a program of its own on the taskbar (Windows offers no "Pin to taskbar" for it, because a pinned Python would start nothing).

How to turn it on (since 8.2 there is nothing to turn on: the button is always there and this menu entry is gone):
1. Right-click the overlay window.
2. Click **Taskbar button (status on the window's own taskbar button): off**. It switches on and stays on next time. If you had the strip on, the button is already on.
3. To hide the window but keep the button, click the "–" in the window's top bar (or right-click, **Minimize**). Click the button to bring the window back.

To see the words on the taskbar all the time: open Windows **Settings**, then **Personalization**, **Taskbar**, **Taskbar behaviors**, and set **Combine taskbar buttons and hide labels** to **Never**. On Windows 10 it is **Settings**, **Personalization**, **Taskbar**, **Combine taskbar buttons**: **Never**. The button then shows the window's name next to its icon. (Windows 11 before its 2023 update has no such setting: there, point at the button.)

To switch it off: the same menu entry. The window then has no taskbar button again (as before). (Since 8.2 it cannot be switched off.)

## New in 8.0
**The taskbar strip's dot now looks exactly like the taskbar icon by the clock, as you asked.** (Since 8.1 the strip is gone: the overlay's own taskbar button replaces it, see "New in 8.1".)

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
- The strip's dot is now drawn from the very same picture as the round icon by the clock: the same colours, the thin white rim, the soft highlight and the smooth edge. It used to be a plain flat circle.
- It is the same size as that icon at your display scaling (100%, 150% or 200%), so it stays sharp, on a light or a dark taskbar.
- It still changes colour with what is going on: blue working, amber waiting for your yes, red stopped by a safety rule, green finished, grey nothing going on.
- The version number is now 8.0 (your choice). Nothing else changes: a 7.x project updates the usual way.

## New in 7.991
**A taskbar strip on Windows, like Windows' own "Market updates" item, as you asked.** (Since 8.1 the strip is gone: the overlay's own taskbar button replaces it, see "New in 8.1".)

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

How to turn it on:
1. Right-click the overlay window.
2. Click **Taskbar strip (status on the taskbar): off**. It switches on, and stays on next time.

What it shows: a small coloured dot (blue: working, amber: waiting for your yes, red: stopped by a safety rule, green: finished, grey: nothing going on) and two lines of text: who is working and on what, then why. It sits on the taskbar just left of the clock area, in the taskbar's own colour (light or dark).

- **Click it** to bring the overlay window back or to the front.
- **Right-click it** to hide the overlay window (the strip keeps you posted) or to switch the strip off.
- It **steps aside** while a full-screen game, video or presentation runs, and it is not shown on a taskbar that hides itself or stands at the side of the screen. The menu entry then says why.

Windows does not let other programs write into its own taskbar item, so the strip is a small window laid on the taskbar. If it covers taskbar buttons on a crowded taskbar, switch it off the same way. It is Windows only: on a Mac or Linux the minimized window's name still shows what the agents are doing.

## New in 7.99
**The plan shows up in more situations, and you can delete single tasks from the history, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **Claude Code's checklist is switched on.** On newer models Claude Code no longer makes a step list unless a setting asks for it, so the PLAN box had nothing to show. With the overlay on, setup now adds that setting to the project's Claude Code settings (`CLAUDE_CODE_ENABLE_TODO_TOOLS`). Start a new Claude Code session after setup for it to take effect.
2. **The plan follows "clear context".** Approving a plan with the option that clears the context starts a new session. The plan used to stay behind with the old one. Now the new session takes the plan and its planned report with it.
3. **The plan is read at the moment you approve it**, where Claude Code always passes it, so plan mode fills the PLAN box even when the plan was missing earlier.
4. **No checklist? The planned report's steps are shown.** When the agent made a planned report but no checklist, its steps now fill the PLAN box.
5. **Long logs no longer wipe the plan.** When the activity log grows past about 1 MB, the kit moves it into the history at the next request. The window then lost the agent's checklist. The kit now carries the checklist over into the new log.
6. **Delete a single task.** In the list of earlier tasks (the clock icon), right-click a task and choose **Delete this task...**. You can also right-click while you look at an earlier task. You are asked first, and a task that is still running can't be deleted.

How to check it: click the clock icon in the overlay window, right-click an old task, choose **Delete this task...**, and confirm: it disappears from the list.

## New in 7.98
**The PLAN box shows the plan more reliably, the replay has its own icon, and it plays up to 20 times as fast, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The plan shows up.** The PLAN box was sometimes empty, showed only one step, or showed the wrong list. The causes that were fixed:
   - Plans written with numbered headings ("### 1. Add the key check") or "Step 1:" headings gave no steps, or showed the plan's "Verification" list instead. The kit now reads the plan by its sections and takes the steps of the work.
   - When you typed a message while the agent was working, the list disappeared, and only came back one step at a time. The next request still starts without the old list (as you asked in 6.8), but as soon as the agent goes on with that list, the **whole** list comes back.
   - After "go ahead" on a plan, the plan's steps disappeared until the agent made its own list. They stay now.
   - A helper agent's own small to-do list could replace the main plan. It no longer does.
   - In a crowded window the whole box could vanish. Now the heading stays ("3 of 7 done"), and pointing at the box shows every step.
   - Gemini CLI's and GitHub Copilot's to-do lists now fill the PLAN box too.
2. **A replay icon in the top bar.** Next to the report icon there is now a play sign in a ring. Click it to replay the task you are looking at, step by step; click it again to stop. It replaces the "Replay" button on an earlier task's strip.
3. **Faster replay.** The speed button now goes 1x, 2x, 5x, 10x, 20x (it was 1x, 2x, 4x). During a replay, right-click the window and point at **Replay speed** to pick one directly.

How to check it: click the new replay icon at the top of the overlay window; click **20x** in the replay strip a few times until it says 20x.

## New in 7.97
**Two reminders to clean up, as you asked after 7.96. Neither one cleans anything: you still choose with `/uak-cleanup`.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **A reminder when a task starts.** When the notes or the memory get long, the agent tells you once, at the start of a task, that you can type `/uak-cleanup`. It says this at most once a week, so it does not nag. It counts as "long" when a notes file is over 16 KB, when 3 or more lines in the notes say the same thing, when Claude Code's memory index (`MEMORY.md`) is over 12 KB, or when 10 or more scratch files are older than two weeks.
2. **The same reminder in `uak status` and `uak doctor`**, every time you run them, under "Needs your attention".
3. **"Clean up notes and memory..." in the overlay window.** Right-click the window and pick it (it is under History). A box lists what could be cleaned (for example "Project notes: 11 files, 27 KB; 1 line said twice") and how to start the cleanup. The window itself never deletes or changes anything.

How to check it: right-click the overlay window, pick **Clean up notes and memory...**: a box with the list (or "There is nothing to clean up right now") appears after a moment.

## New in 7.96
**A cleanup helper for the notes, the agents' memory and scratch files, as you asked. It asks you what to clean before it changes anything.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once.

How to use it:
1. In Claude Code, type `/uak-cleanup`. In other agents, ask: "Clean up the notes and memory."
2. The agent first looks at what there is (this changes nothing) and shows you the choices: **what** to clean (project notes, agent memory, scratch files, setup's leftover `.agentkit-new` copies) and **how** (only merge repeated lines; also list lines that may be out of date; remove out-of-date lines after you have seen them; or only report).
3. Pick your answers. The **Housekeeper**, a new specialist, does only what you picked. It saves a copy of each notes and memory file first, so every change can be undone.
4. At the end you get a short summary: what changed, how to undo it, and what is left for you to decide.

What it may touch: only the project notes (`AgentKit/custom/notes.md` and `AgentKit/custom/notes/<role>.md`), the agents' memory, the scratch folder `AgentKit/.local/scratch/` and setup's `.agentkit-new` copies. In agents with working hooks (the session starts with the line "UE AgentKit ... hooks are active"), the safety hooks stop it from touching the game's files, the editor, version control and the kit's own records (task history, the touched-files log), from deleting a whole notes file and from deleting by wildcard. In other agents its instructions say the same, but nothing enforces them.

To only see what could be cleaned: `AgentKit\tools\uak.cmd tidy` (macOS/Linux: `AgentKit/tools/uak tidy`). It changes nothing.

Calling the Housekeeper directly (`@agent-uak-housekeeper` in Claude Code) without saying what to clean: it only lists the options and changes nothing. A helper agent cannot show you the question form; `/uak-cleanup` can.

Why not in the Kit Doctor: the Kit Doctor is read-only on purpose. It checks the setup without being able to change it, so you can trust what it reports. It now points you to `/uak-cleanup` when the notes get long or repeat themselves.

## New in 7.95
**The names in the overlay's TEAM box no longer go missing, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **Names stay inside the box.** The TEAM box shows every specialist, plus helper agents that worked on the task you are looking at (for example Claude Code's own helpers). With more than ten, the names of the last row fell below the box and were cut off; with more than about fifteen, all names disappeared and only dots were left. That is why it seemed to come and go: it depended on the task. Now every row has room for its badges and names (in a slightly smaller size when that makes them fit). When even that is not enough, the last place says "+3 more", and pointing at it lists who they are.
2. **Point at a badge** to see who it is and whether it is working now, worked on this task, or has not been in this task yet.
3. **The full view keeps its height.** If you made the full view taller, it used to shrink back to its first height after you clicked the arrows (next to "–") through the small view and the bar. It now comes back at the height you gave it.

How to check it: open a task where many helpers worked: every badge in the TEAM box has its name under it (or the last place counts the rest). Make the full view taller, click the arrows three times: it is as tall as before.

## New in 7.94
**Far fewer needless "approve this?" questions, with every safety check still in place, as you asked after the session report.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once.

What changed:
1. **Scratch scripts no longer wait for you.** Claude Code keeps its own scratch files in a folder inside your computer's temp folder, and its instructions tell it to use that folder. The kit asked you before every one of those files (36 of the 45 questions in the report). Claude Code's own scratch folder now counts as the agent's notebook, like its plans and its memory. The rest of the temp folder, your home folder, other projects and the agents' settings still need your yes.
2. **A scratch folder in the project.** The agents are now told to keep scripts and notes they make for themselves in `AgentKit/.local/scratch/`. It is inside the project, never goes into version control, and never needs your yes.
3. **The read-only reviewer asks less.** Read-only commands with `timeout` in front (`timeout 60 git diff`), commands inside `$( )` (`echo "$(git rev-parse HEAD)"`), and awk comparisons (`awk 'NR>1 ...'`) no longer stop for a question. A write or delete hidden inside them is still refused. What the kit cannot see into (Python sent through a pipe, an awk program that writes a file) is still asked about.

What stays asked, on purpose: publishing to version control (submit, push), deleting assets or source files, writing outside the project (other than the scratch places above), the agents' own settings and hook files, and your personal `~/.claude/CLAUDE.md` (it holds instructions for every project).

How to check it: let an agent work for a while. The window's "Waiting for your yes" should now come only for the things listed just above.

## New in 7.93
**The windows open at the right size on screens with Windows scaling, the overlay window snaps to any corner, and on Windows a taskbar icon keeps you posted even with the window hidden, as you asked.** (Since 8.2 the icon by the clock is gone: the overlay's own taskbar button is its taskbar icon, see "New in 8.2".)

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The right size.** On a screen set to 150% or 200% in Windows' display settings, the overlay window and the setup window came out at two thirds or half the size of other windows. They now follow that setting. An overlay window that was still at its first size grows once, its lower right corner where it was; one you had made larger yourself keeps its size. The right-click menu's **Size** now means: 100% = as large as Windows' setting makes other windows.
2. **Snap to a corner** (removed in 9.1). Right-click the window, **Snap to a corner**, then **Top left**, **Top right**, **Bottom left** or **Bottom right**. The window goes into that corner (just inside it, above the taskbar; since 8.3 right against the edges) and stays there when you switch views or change its size. You can also drag it near a corner and let go: it snaps in. Drag it anywhere else, or choose **None**, and it stays where you put it.
3. **The taskbar icon (Windows).** A round icon by the clock shows what the agents are doing: blue working, amber waiting for your yes, red stopped by a safety rule, green finished, grey nothing to do. Point at it for the same words the small view shows (who, what, why). Click it to hide or show the overlay window. Right-click it for **Show the window**, **Hide the window (keep this icon)**, **Notifications on or off** and **Close**. While the window is hidden or minimized, a Windows notification pops up when an agent waits for your yes, is stopped by a safety rule, or finishes. The overlay's right-click menu has **Hide the window (the taskbar icon stays and keeps you posted)**, **Taskbar notifications** and **Taskbar icon** (on or off). A hidden window stays hidden at the next session; click the icon, or type `AgentKit\tools\uak.cmd overlay` in a command window in the project folder, to bring it back. Windows 11 may put a new icon in the hidden part (the **^** by the clock) at first: drag it onto the taskbar to keep it in sight.
4. **On a Mac or Linux:** there is no such icon (it would need extra software), but a minimized window's name in the dock or taskbar now says what is being done.

How to check it:
1. Run setup once. The overlay window should now be as large as your other windows' text suggests (not half size).
2. Right-click the window, **Snap to a corner**, **Top left**: it jumps to the top left. Click the arrows (next view): it stays in the top left.
3. Find the round icon by the clock (or under **^**). Point at it: it says what the agent is doing. Click it: the overlay window hides. Click again: it comes back.
4. Hide the window and ask the agent for something that needs your yes: a notification should pop up.

## New in 7.92
**Setup now suggests the recommended answers (files on this computer only, strict delegation), it finds your Perforce workspace by itself when none is set, and it runs in a setup window instead of the command window, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and double-click it.

What changed:
1. **The suggested answers are the recommended ones.** The question about AgentKit's files now has "On this computer only" picked, and the delegation question (under "Customize more" or "Change project settings") has "Strict" picked, also when your project uses the other answer now. The question then says so, for example "(This project shares them now.)". Press Enter, or click Next, to take the suggestion. A run without questions (`--yes`) still keeps what the project has, so nothing changes without you choosing it.
2. **Perforce with no workspace set.** When no workspace is set for the project folder, p4 uses the computer's name as the workspace (that was "DevPC" in your message), and the server has no workspace by that name. Setup now looks up your own workspaces, picks the one whose root folder holds the project, and uses it. It changes nothing in Perforce to find it: it only asks the server. At the end it tells you which one it used, and the one command that makes p4 and P4V use it in that folder too: `p4 set P4CLIENT=<name>`. If two of your workspaces hold the folder, setup does not guess: it tells you how to pick one.
3. **A setup window.** Double-clicking the setup file now opens a window: the question at the top (click an answer, then **Next**; or **Yes** / **No**), and below it, "What setup does", the same text the command window showed, with each of your answers. At the end it says "Setup is finished", shows the folder to open your agent in, and has **Close** and **Open the folder**. When setup needs you to do something first (for example the first step of switching shared files to "this computer only"), it says so instead and shows those steps from their start. **Cancel** (or the window's X) while a question is open stops setup without changing anything more. The window needs a Python with tkinter (the one from python.org has it). Without it, setup says so in one line and asks its questions in the command window, as before. To use the command window anyway: `ue_agentkit_setup.cmd --console`.

How to check it:
1. Double-click `ue_agentkit_setup.cmd` in your project folder. The setup window should open and the black command window should disappear.
2. Choose **Change project settings**, then **Next**: the question about AgentKit's files has "On this computer only" picked.
3. Click **Next** until the delegation question: "Strict" is picked.
4. With Perforce: if setup used a workspace it found, the notes at the end name it. Run the `p4 set P4CLIENT=...` line it shows once in a command window.

## New in 7.91
**Questions waiting for your yes stay on the window, the window keeps one width in all three views, editor work is described in plain words, there is a replay of a task step by step, a "New user help" that explains whatever you point at, and the See-through menu now says how see-through the window is, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **"Waiting for your yes" no longer gets missed.** The window sometimes showed the next action instead of the question, because the two notes about it can arrive in either order. Now the question stays on the window until the agent that asked moves on. Other agents' work goes into the Actions list instead of over it. Claude Code also gets one more hook line for its own "needs your permission" notice, which covers a case the first one misses.
2. **One width for all three views.** Full, small and bar view now keep the same width. A long bar opens a full view just as wide and comes back just as long. The size of the text is its own setting: the right-click menu's **Size**, or the bar's height. Pulling the corner of the full view now gives more room instead of bigger text. Only when a view is too narrow for its boxes does it get wider, and then the bar still comes back at its own length.
3. **Editor work in plain words.** Instead of "Working in the Unreal editor", the window says what is done and to what, for example "Adding a variable to BP_VaultDoor", "Placing an actor in the level: BP_Key" or "Changing properties of BP_VaultDoor_2". The line under it names the editor tool.
4. **Replay.** Click the replay icon in the top bar (a play sign in a ring, next to the report icon; since 7.98), or right-click the window and choose **Replay this task, step by step**. For an earlier task, open it from the clock icon first. The window goes through the task one action at a time and shows it exactly as it was then: the agent's picture, what it did and why, the plan, the actions so far, the team, and the files (the step's own files lit). A strip on top shows the step, how far into the task it was, the files of that step and why, and a bar with a mark for every file change (click it to jump, or drag along it to go through the steps; since 8.1). Buttons: first, back, play/pause, next, last, speed (1x, 2x, 5x, 10x, 20x since 7.98), close.
5. **New user help (on at first).** Point at any part of the window and wait a moment: a tooltip says what that part shows and why it is there (the picture, who is working, the plan, the actions, the team, the files, every button). Where a part already had a tooltip, the explanation comes after it. Turn it off in the right-click menu: **New user help (explains what you point at)**.
6. **See-through that makes sense.** The right-click menu's **See-through** now says how see-through the window is: **0% (solid)**, 5%, 15%, 30%, **50% (half see-through)**. The one in use has a tick. (Before, the numbers said how solid it was: 100% meant not see-through at all.)

How to check it:
1. Ask the agent for something that needs your permission (a command it must ask about). The window should say "Waiting for your yes" and keep saying it until you answer.
2. Make the bar long, then click the arrows: the full view should be as wide as the bar, and the bar should come back as long.
3. Let an agent work in the Unreal editor: the window should say what it does there, not "Working in the Unreal editor".
4. Right-click, **Replay this task, step by step**: watch it play, then try the buttons.
5. Point at the moving picture in the window and wait a second: a tooltip explains it. Right-click to switch **New user help** off and on.
6. Right-click, **See-through**, choose 30%: the window gets more see-through.

## New in 7.9
**The two arrows next to "–" now go through all three views, the bar view can be resized, pulling the corner all the way up makes the bar, long text can shrink instead of being cut, and the plan shows in the window while it waits for your yes, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The arrows go through the three views.** Each click on the two small arrows (left of "–") goes to the next view: full, then small, then the bar, then full again. No right-click needed. The arrows point up while the next view is smaller, and down in the bar (the next click opens the full view). A double-click on the window does the same as the arrows.
2. **The arrows stay under the mouse.** The window keeps its top and right edges when the view changes, so you can click the same spot again.
3. **The bar can be resized.** Its grip is at its right end, right of the "x" (three small dots; the mouse pointer turns into a resize arrow there). Drag it sideways to make the bar longer or shorter, and up or down to make it smaller or larger (the text grows with it). The window remembers the bar's size, also after closing.
4. **The size carries over.** A larger bar opens a larger full view (the same size of text), and the bar comes back as long as you left it.
5. **Pull the corner all the way up for the bar.** In the full or small view, drag the lower right corner up past the small view: the window becomes the bar while you drag. Drag back down before you let go and it stays the small view.
6. **"Fit the text" (right-click menu).** When it is on, what the agent is doing and why are drawn smaller instead of being cut off with "…": in the bar, in the rows of the Actions box and in the headline. The text shrinks to about half its size at most; if it still does not fit, it is cut there (make the bar or the window wider to see all of it). It is off until you turn it on, and the window remembers it.
7. **The plan in Claude Code's plan mode.** In plan mode the agent cannot run commands before you approve, so the planned report only came after your yes. Now, when the agent asks you to approve the plan, the kit makes the planned report from the plan itself (its steps and every file it names) and attaches it to the window at once. The PLAN box shows the plan's steps until the agent makes its own list. The plan file Claude Code writes for itself no longer counts as a changed project file (it made the planning look like work, so plan and work ran together in the history).

How to check it:
1. Click the two arrows left of "–" three times: full, small, bar, then full again.
2. In the bar, put the mouse on the very right end, right of the "x": the pointer becomes a resize arrow.
3. Drag it to the right and down: the bar gets longer and larger.
4. Click the arrows: the full view opens, larger. Click twice more: the bar is back at the size you made it.
5. Open the full view and drag its lower right corner straight up, all the way: it becomes the bar.
6. Right-click, choose "Fit the text": long lines get smaller instead of ending in "…".
7. In Claude Code, switch to plan mode (in the terminal: press Shift+Tab until it says plan mode) and ask for a small change. When it asks you to approve the plan, the window should already show "files planned" in its PLAN box; click it to see the planned report.

## New in 7.8
**The report is only in the overlay window now, never in the chat; there is a bar view that is just one strip; and the history icon is a whole clock, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The report stays out of the chat.** When a task is finished, the agent attaches its report to the task in the overlay window. In the chat it says at most one line, such as "The report is in the overlay window." Click the list icon in the window's top bar to read it. A plan's planned report is attached the same way.
2. **It is called "the report" everywhere.** The kit's own problem notes (for whoever maintains AgentKit) are now `uak problems` (it was `uak report`).
3. **Bar view.** Right-click the window and choose "Bar view: just the bar". The window becomes one strip that shows who is working, what they are doing and why. It never goes see-through when the mouse comes near. Click its first button (the two arrows) to go back. (Since 7.9 the arrows also lead to it: see "New in 7.9".)
4. **History icon.** The clock in the top bar is a whole clock now.

How to check it:
1. Ask the agent for a small change and let it finish.
2. The chat should not show the list of files. At most one line says the report is attached.
3. Click the list icon in the window's top bar: the report opens.
4. Right-click the window, choose "Bar view: just the bar", and move the mouse over it: it should stay solid.

## New in 7.7
**The window's history groups (planning, work, changes after the report) now work with more agents, and a repeated "why" shows as ▼, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **Cursor, Copilot and Gemini CLI** now tell the window what you typed, like Claude Code. Their history is grouped the same way: "Plan", then "Work" until the report, then your next request.
2. **Every other agent** (Antigravity, and the agents without safety checks) is grouped too, by what the agent does: the turns of a plan are one entry, the work is one entry until the agent sends its report, and anything after the report is a new entry.
3. **The report** shows in the window for Cursor and Gemini CLI too, when the agent sends it as text.
4. **"▼"**: in the Actions box, when an action has the same "why" as the action under it, it shows "▼" instead of repeating the words. Point at the row to see the whole "why".

How to check it:
1. In Cursor, Copilot or Gemini CLI, ask for a change, answer the agent's questions, then say "go ahead".
2. Click the clock icon in the window's top bar. You should see one entry marked "Plan" and one marked "Work" for that task.
3. Open the "Work" entry. Actions that share the same "why" should show "▼" after the first one.

## New in 7.6
**The window's history keeps a task's planning together and its work together, the touched-files list is now called "the report", and scrolling is smoother, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The planning is one group.** From your request to the final plan, everything is one entry in the window's history: the agent's questions and your answers, each plan it made, your questions about the plan and the changes you asked for. Open that entry and click the list icon: you see the final plan.
2. **The work is one group.** Your "go ahead" starts it, and everything until the agent sends the report belongs to it, also what you say in between ("yes, build it"). It carries the plan's name.
3. **Revisions are their own group.** What you ask after the report is a new entry.
4. **The list of tasks says which is which:** "Plan" or "Work" stands in front of each entry's time.
5. **"The report".** The touched-files list is called the report everywhere: in the window ("Report", "Planned report") and in what the agents say.
6. **Smoother scrolling.** Turning the mouse wheel over the actions of a long task no longer lags behind: the window draws about twice as fast and draws once for several quick turns.

Points 1 to 3 work fully in Claude Code, the agent whose reports reach the window. With other agents, each request mostly stays an entry of its own, as before.

How to check it:
1. Ask the agent for a change, answer its questions, ask about the plan, then say "go ahead".
2. Click the clock icon in the window's top bar. You should see two entries for that task: one marked "Plan" and one marked "Work".
3. Click the "Plan" entry, then the list icon in the top bar: it shows the last plan the agent sent.

## New in 7.5
**The overlay window's boxes fold, the plan's preview shows in it, and the touched-files list is sent only once, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **The list is sent once.** After the agent draws the touched-files list, a "continue" message from the app no longer makes it send the list again as text. It answers with one short line instead.
2. **The plan's preview shows in the window.** When the agent presents a plan with its list of planned files, the list icon appears in the top bar right away, and the PLAN box says "5 files planned". Click either one to open the list. It stays there while the work goes on, until the finished list replaces it.
3. **The boxes fold.** Click a box's heading (PLAN, ACTIONS, TEAM or FILES) to fold the box to its heading; click again to open it. The other boxes get the room. The window remembers what you folded.
4. **The resize grip** in the lower right corner now fits the corner.
5. **The team view's bubbles** have no initials; the names stand under them.

## New in 7.4
**The window's own shapes are now as smooth as its pictures, and "Build OK" and the tests' result sit side by side, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **Smooth edges everywhere.** Everything the window draws itself now has soft edges instead of stair steps: the dot, chips and buttons in the top bar (clock, list, arrows, minimize, close), the team view's circles, lines and moving dots, the file squares, the plan's check boxes and ticks, the progress bars and the small signs in the chips.
2. **Build and tests side by side.** "Build OK" and the tests' chip ("Tests: not run", "Tests: 12 passed" ...) sit next to each other, like "Editor running" and "Link connected". When the window is too narrow for both, the tests' chip says it shorter ("12 passed"); hold the cursor over it to see the whole words.

What it costs (measured on the test computer, a Linux virtual screen, the window at 150%):
- While agents work: about 1.3% more of one processor core than 7.3 (about 15.6% instead of 14.3%). When nothing happens: the same as 7.3 (0.4%).
- Memory: about 95 MB while agents work (7.3: 87 MB), 67 MB when nothing happens (7.3: 60 MB).
- Size: the same as 7.3 (no new pictures).

## New in 7.3
**The window's pictures now look like the example sheet you sent, play back smoothly, and the rest of the window has soft gradients, as you asked.**

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **New pictures, copied from your sheet.** Each kind of work has a dark glass tile in its own colour, with a thin glowing edge, a glowing line drawing and a crisp shadow under the drawing. The pictures are drawn ahead of time and the window plays them back like short clips, 30 frames a second, so the motion is smooth and the edges are soft. Every clip loops with no jump.
2. **Version control** is now a row of saved changes: the row slides along, a new one fades in at the end, and its branch label appears above it.
3. **Soft gradients.** The window, its top bar and the boxes run gently from lighter at the top to darker at the bottom, in a slate blue. The boxes have smooth round corners.
4. **Small pictures in the list of actions.** Each row shows a small still version of its kind's picture.
5. **When nothing happens** (idle, done, no news), the picture stands still, as in 7.2, so the window then uses almost no computer time.

What it costs (measured on the test computer, a Linux virtual screen, the window at 150%):
- While agents work: about 1% more of one processor core than 7.2 (about 15.7% instead of 14.8%, in the demo, which changes the picture every two seconds). When nothing happens: the same as 7.2 (0.4%).
- Memory: about 89 MB while agents work (7.2: 43 MB), and 60 MB when nothing happens. The window keeps the pictures of the last four kinds of work ready.
- The first time a kind of work shows, reading its pictures takes about 0.03 seconds.
- Size: the setup file is about 18.6 MB (7.2: 2.9 MB) and the zip about 12 MB (7.2: 1.5 MB), because they carry the pictures (about 15 MB as text). The `AgentKit` folder of each project grows from about 4.5 MB to about 34 MB: the pictures, and the bigger copy of the setup file in `AgentKit/setup`.

If a computer cannot show the pictures (an old Tk, or the picture files are missing), the window draws the 7.2 pictures instead.

Not tried on a real Windows or Mac screen.

## New in 7.2
**The overlay window has a new look, as you asked:** a graphite design with vivid colours (after the picture you sent), every picture redrawn, and smoother motion.

How to get it: copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once. An open overlay window is closed and opened again by setup.

What changed:
1. **New colours and shapes.** Dark grey cards with rounded corners, small coloured labels ("chips") for the kind of work, the agent and the build and test results, and headings with a small triangle.
2. **Every picture was redrawn, with the same idea as before:** a page being read, a magnifier, a pencil writing, two gears, a checklist, a cube in the Unreal editor, a branch, a terminal, a globe, a step list, a hand-off between two people, a question, a shield, a thought, a check, a speech bubble and a pause sign. Each sits on a tile in its own colour, and each kind of work also has a small sign of its own in the rows and in the top bar.
3. **Smoother motion.** The moving parts (the picture, a light that runs along the line under the headline while an agent works, a glow around whoever works in the team) move 30 times a second. Only those parts are redrawn, so the window uses less computer time than before: on the test computer about 9% of one processor core while agents work (7.1: about 14%) and 0.3% when nothing happens (7.1: 1%).
4. **The "why" of each action now stands right after the action, in the row itself** (in slanted letters). The pop-up when you held the cursor over an action is gone, as you asked. A row with no "why" shows only the action. The labels on the file squares and on the top bar's buttons are still there.
5. **The thing under the cursor lights up:** the row of an action, a task in the list of tasks, and the top bar's buttons (the close button turns red).

Not tried on a real Windows or Mac screen. On Windows the window's round shapes and slanted lines may look a little rough at the edges (Windows draws them without smoothing); on a Mac they are smooth.

## New in 7.1
**The problems rated 3, 4 and 5 that the bug check of 7.0 found are fixed, the safety rules now ask unless they know a call is harmless, and the window got the things you asked for.**

How to get it:
1. Copy the new `ue_agentkit_setup.cmd` into your project folder, next to `YourGame.uproject` (replace the old one).
2. Run it, as for every update (Windows: double-click; macOS/Linux: `python3 ue_agentkit_setup.cmd`).
3. If the Unreal editor is open, close it and open it again once. The editor then loads the new AgentKit plugin, which `uak test` needs to read every test result.
4. If the overlay window was open, setup closes it and opens it again.

### The window (what you asked for)
1. **File names on hover.** Hold the cursor over a file square in the Files box: a small label names the file and says who changed it last.
2. **The "why" on hover.** Hold the cursor over a row in the Actions box: a label shows the action in full and why it was done (the agent's own "why", or your request when the agent gave none). (Since 7.2 the "why" stands in the row itself, and this label is gone.)
3. **With "Fade under the cursor" on,** click the window's top bar first. The labels show only while the window is fully shown, never while it is faded.
4. **The "–" button now minimizes the real window.** It goes to the taskbar (Windows) or the dock (Mac). Click it there to bring it back, or type `AgentKit\tools\uak.cmd overlay` (macOS/Linux: `AgentKit/tools/uak overlay`). The window always starts shown.
5. **A button of its own switches the amount of information:** the two small arrows left of "–" switch between the small view (one line) and the full view. A double-click on the window and the right-click menu still do the same.
6. **No more command windows popping up (Windows).** The window asked `uak` for the editor's state every few seconds, and each time helper programs opened a command window for a moment. They now run hidden.
7. **A question from another session is always shown.** When one session waits for your yes while another one works, an amber line at the top says so and quotes the question. Click the line to see that session. The list of tasks says "waiting" for it.
8. **Dates of tasks from another year show the year,** and no size in the menu makes the window larger than your screen.

### Read-only agents and Python (what you asked for)
The code reviewer and the Kit Doctor no longer ask for your yes each time they use Python to read and check work. The safety hook now reads the Python code first:
- Code that only reads (opens files to read, prints, searches, or runs a read-only command such as `git diff`) runs without a question.
- Code that writes, deletes, goes to the internet, starts an unknown program, or that the hook cannot read is still put to you first. So a question now means there is something to look at.
- In Claude Code the hook's yes also answers Claude Code's own permission question, so no question comes at all. In the other agent programs with hooks the kit's hook no longer asks either, but the program itself may still ask by its own settings.

### New command: `uak status`
One screen that answers "is everything all right?". In a command window in the project folder type `AgentKit\tools\uak.cmd status` (macOS/Linux: `AgentKit/tools/uak status`). It shows:
- whether the safety hooks are on, and for which agent programs;
- whether a question is waiting for your answer;
- what the agents are doing right now;
- how the last build and the last test run ended;
- a numbered list of what needs your attention (nothing, most days).

`uak doctor` is still the full check.

### Safety rules: they now ask unless they know a call is harmless
1. [5] **An agent could switch off every safety hook.** It could put its own copy of the kit's program into `AgentKit/custom/overrides/` (or loosen a read-only role in `AgentKit/custom/roles/`) and run setup again, and nothing asked you. Now: the hook asks you before an agent changes anything in `AgentKit/custom/overrides/`, `custom/roles/` or `custom/adapters/`; setup names such files loudly on every run and uses a new or changed one only after a person said yes (answer its question in a terminal, or add `--accept-overrides`; a run with `--yes` alone stops and changes nothing); and the hook asks you before an agent runs setup with that option. `uak status` names such a file too.
2. [4] **Tools of other programs (Serena, JetBrains, a filesystem server) are judged by their own name.** A tool counts as one that may change files unless its name clearly reads. Before, tools such as `insert_after_symbol` or `update_file` passed unchecked.
3. [4] **A version control command the kit does not know is put to you first.** Before, only a list of known risky commands was asked about, so `p4 populate`, `p4 unsubmit`, `cm merge`, `git svn dcommit` and others passed. Everyday commands (status, diff, log, add, commit, a preview with `-n`) pass as before. If the kit asks about a command you find harmless, tell me and it goes on the list.
4. [4] **Every form of `git checkout` that throws changes away is asked about** (for example `git checkout HEAD .`).
5. [4] **Windows copy commands are checked** when their switches come last (`xcopy A B /Y`, `robocopy A B /MIR`, `copy A B /Y`).
6. [3] **A `cd` that goes back is followed.** A write after `(cd X && ...)`, `popd` or `cd -` is now checked in the folder it really happens in. Before, this was a way round every rule.
7. [3] **Strict delegation: the Director cannot change source through a loop or a variable** (`for f in Source/*.cs; do ...`), and `uak backup --restore FILE` is checked like an edit of FILE in every way of writing it.
8. [3] **Deleting files with another program's tool is asked about** (Copilot's patch that deletes a file, a "Delete" tool), and moving a file onto an asset with such a tool is refused.
9. [3] **Snapshots cannot be deleted without your yes** (`uak backup --keep N`, deleting the snapshot list or a snapshot).

### `uak` fixes
1. [4] **`uak test` in the open editor could say "all tests passed" although a test failed.** When the editor wrote many log lines at once, some results were never read. The kit now reads every line, and when it cannot (an editor that was not restarted since the update), it says "NOT a pass" instead of "passed".
2. [3] **Two test runs started in the same second no longer share a report folder** (the second could show the first one's result).
3. [3] **The list of touched files keeps the whole current task.** In a long task the first files were dropped without a word; `uak touched` and the task undo then missed them.
4. [3] **"Delete all of the history" no longer deletes the task that is running** when its specialists are at work or its question waits for you.
5. [3] **`uak doctor` warns when the Blueprint graph plugin must be rebuilt after an update.** (The README said it never needs a rebuild after 5.2; 6.9 did change it. Coming from 6.8 or older: close the editor, run `uak build`, open it again.)
6. [3] **A port that is already in use:** the message now names the way that lasts, `--editor-port N` on the setup file (see below). A port typed into `project.json` by hand was undone by the next setup run.
7. [3] **A shared secret for the editor link (`UAK_BRIDGE_TOKEN`) now has steps,** below under "Editor link", and `uak doctor` says what to do when the secret is missing or wrong.

### Setup fixes
1. [3] **A `CLAUDE.md` that is one file with `AGENTS.md` (a hard link) stays one file.** 6.9 split them, and Claude Code then lost the guide.
2. [3] **A hook line of AgentKit's that you edited (a timeout, say) is kept as yours, and setup no longer adds a second one on every run.** `--overwrite` puts AgentKit's line back. Uninstall removes every line that runs AgentKit's hook, and tells you when a file still holds one (a line left behind would call a program that is gone).
3. [3] **A typing mistake in a file under `AgentKit/custom/` gives a plain message with the file and the line,** not a Python error listing. Uninstall and `--doctor` work even then.
4. [3] **The port question asks again after a typing mistake** and takes only 1 to 65535. New: `--editor-port N` sets the port in one line.
5. [3] **An `AGENTS.md` that is a link to a file outside the project:** setup now writes its guide to `AgentKit/AGENTS.local.md`, points the agents to it and says so. Before, every agent was left without the guide and nothing said so.
6. [3] **Without a terminal, setup no longer throws typed answers away without a word.** It says that it cannot ask. `--uninstall` then removes nothing unless you add `--yes` (before, "n" piped into it removed everything).
7. [3] **Perforce with shared files:** an uninstall no longer reports a `p4 delete` failure that was none, and a first run that was stopped half-way is repaired by running setup again (it goes on with the same answers).
8. [3] **The editor skill no longer tells agents to save whole folders or the open level.** They save only what they changed, by name, and ask before saving a level you had left unsaved.
9. [3] **Epic's MCP chosen, but setup was not allowed to switch its plugins on:** the agents' texts now say that it is not enabled yet and what you do, in place of describing a link that is not there.
10. [3] **Gemini CLI with a team settings file in version control (local files):** setup now writes a pointer into `GEMINI.md` and puts the lines for your settings file into `AgentKit/.local/gemini-settings-lines.json`, with a note. Before, Gemini CLI got no guide.
11. [2] **`--list-agents` works in a folder without a project.**

Uninstall and recovery were tried on purpose with things going wrong (stopped at several points, read-only folders, ten kinds of broken files): setup ends with a plain message, a second run finishes the job, and an uninstall always removes AgentKit. One case is as before: with a damaged `AgentKit/manifest.json` the uninstall stops and tells you to restore or delete that file; after you delete it, the uninstall works.

### Startup detection, double-checked
You asked for a second look at everything setup detects when it starts. Each row was tried again on purpose. Five things were wrong and are fixed:
1. **Two `.uproject` files in one folder:** a run with `--yes` took the first by alphabet without a word. It now stops and lists them (pass `--project`), or takes the one the project was set up with.
2. **A project file with odd content** (for example a number in its list of modules) ended in a Python error listing. Now a plain message.
3. **An engine named by a path in the project file** (`"EngineAssociation": "../UE58"`) was not found.
4. **A typing mistake in `--engine` on a later run** rewrote 26 texts as "engine unknown". Now one warning, and the engine found before is used.
5. **Subversion** was passed over without a word. Now a note says the kit has no Subversion support.

Found right as they were: the engine by version, by its ID and inside the engine's own folder tree; C++ or Blueprint project, modules, targets and plugins; Git, Perforce (also with only `P4CLIENT` set) and Plastic; the installed agent programs; which editor link fits the engine; whether there is a terminal. On the `uak` side (what each session start checks): the session start text now says so when `AgentKit/project.json` cannot be read. Not checked: everything on Windows and Mac (the Windows registry, the Epic launcher's list of engines), because the tests run on Linux.

What to know:
- **Not tried on a real Windows or Mac computer, in a real agent program or in a real Unreal editor,** like the releases before. This matters most for three things in this version: that no command window pops up any more, that "–" minimizes and brings back the window, and the labels with "Fade under the cursor". They were built from how Windows works and tried on Linux. If one of them does not work for you, tell me what you see.
- **The other problems the bug check found (rated 2 and 1) are not fixed yet.** `OPEN_BUGS.md` lists them.
- **The duplicate folders `UE_AgentKit_v6.10` and `UE_AgentKit_v6.91` are deleted,** as you agreed. They were the same build as 7.0.

## New in 7.0
**The list of known open bugs has a file of its own: `OPEN_BUGS.md`, next to `MAINTAINING.md`.** You asked for it. `MAINTAINING.md` now only points to that file.

**About the number:** this is what was sent before as 6.10 and then as 6.91, renamed 7.0 as you asked. Nothing else changed between them, and nothing breaks: a project set up with 6.x updates as usual. If you have the 6.10 or 6.91 files, use 7.0 instead. Versions are read as decimal numbers, so a number like 7.10 (which reads as 7.1) is never used: after 7.0 come 7.1 ... 7.9, then 7.91, 7.92 and so on.

Also fixed: [2] **Undoing a task (`uak backup --restore --task`) could put back a copy from the task before**, when that copy was made in the same second the new task began. The kit now records those moments to the thousandth of a second. (Found while making this version: a test failed now and then because of it.)

How to get it: as for every update, copy the new `ue_agentkit_setup.cmd` next to your `.uproject` and run it once.

## New in 6.9
**The problems the bug check of 6.8 found are fixed: the serious one, all sixteen that got in the way, and the ones that were new in 6.8.** Nothing new to learn: the kit works as before.

How to get it:
1. Copy the new `ue_agentkit_setup.cmd` into your project folder, next to `YourGame.uproject` (replace the old one).
2. Run it, as for every update (Windows: double-click; macOS/Linux: `python3 ue_agentkit_setup.cmd`).
3. If the overlay window was open, setup closes it and opens it again, so it runs the new version. (If it cannot open it again, it says so: it then opens with your next session, or with `uak overlay`.)

Fixed (rated 4 = serious, 3 = gets in the way, 2 = minor):
1. [4] **Snapshots of two files with the same name no longer mix.** `uak backup` of two files outside the project with the same name (two plugins' `Settings.ini`) kept one snapshot for both, and restoring one put the other's content into it. Each now has its own.
2. [3] **Setup writes each file in one step.** If setup is stopped while it writes (Ctrl+C, a crash, the power), the file is left as it was before or as it should be after, never empty or cut. (One exception: on Windows, a file that another program holds open at that moment is written the old way.)
3. [3] **A damaged `AgentKit/project.json` is no longer ignored without a word.** The hooks then put every change to you as a question, until you run setup again (setup says what is wrong with the file).
4. [3] **A snapshot cannot be used to get round the safety rules.** Agents cannot change a snapshot or the snapshot list, a snapshot that was changed is not put back, and `uak backup --restore FILE` gets the same answer an edit of FILE gets.
5. [3] **Two snapshots of one file in the same second no longer overwrite each other.**
6. [3] **An old unanswered question no longer takes over the window.** A session that ended while it asked for your yes stops showing "Waiting" after four hours, and it no longer jumps in front of the session you work with.
7. [3] **The list of tasks shows every task,** not only the newest 200.
8. [3] **A damaged history file no longer blocks the history.** `uak overlay --history` names it and counts the rest; deleting goes on and leaves that file ("Delete all of it" removes it too).
9. [3] **An open window is restarted after an update** (see "How to get it").
10. [3] **Setup no longer stops with a Python error on a file in an old text format.** When such a file (for example `AGENTS.md` saved by an old editor) cannot hold the kit's lines, setup saves it as UTF-8 and says so at the end. Your own text in it stays the same.
11. [3] **Windows: `uak` works when Python is in a folder with an accented letter** (for example `C:\Users\Jürgen`). Not tried on Windows: I have no Windows computer to try it on.
12. [3] **File tools of other tool servers (Serena, JetBrains, a filesystem server) are checked by the safety rules.** Deleting or moving a source file or an asset with them is put to you as a question, as in a command window.
13. [3] **More version-control commands that publish or throw away work are put to you as a question:** `git checkout -f`, `git checkout -- .`, `git switch --discard-changes`, `gh pr create` and `gh pr merge` (and other `gh` commands that change a pull request, release, issue or repository), `p4 clean`, `p4 undo`, `cm partial checkin`, `cm undochange` and `cm push`.
14. [3] **Copilot's `apply_patch` is checked by the safety rules,** by the files its patch names.
15. [3] **Copilot's "view file" is a read again,** so the Director can read files that way under strict delegation.
16. [3] **The asset-audit skill writes its report into `AgentKit/.local/`,** where agents may write (it named `Saved/`, which the safety rules refuse).
17. [3] **Blueprint graph plugin: a failed "set replication" call no longer removes the variable's replication.** Not tried in a real editor.
18. [2] **With two sessions, deleting history no longer deletes the other session's running task,** and deleting never cuts a task in two.
19. [2] **The command line and the window count tasks the same way,** so "older than a month" deletes exactly the tasks the window shows as older.
20. [2] **The README no longer says agents are told to leave the history alone.** No agent text says that; what keeps agents out is the hooks, in the five agents that have them.
21. [2] **The idle window uses less computer time:** it redraws once a second instead of four times. With two months of history it went from about 4% of one CPU core to about 1% (measured on the Linux test computer).
22. [2] **Deleting from the window's menu says so when it fails,** and when it leaves a damaged file.
23. [2] **Undoing a task right after another undo no longer can put back the wrong copy of a file.** (Found while testing 6.9; it happened only when both fell in the same second.)

What to know:
- **Not tried on a real Windows or Mac computer, in a real agent program or in a real Unreal editor,** like the releases before: the tests use stand-ins. If something looks wrong, tell me.
- **The other problems the bug check found (rated 2 and 1) are not fixed yet.** `OPEN_BUGS.md` lists them (since 7.0; in 6.9 they were in `MAINTAINING.md`).

## New in 6.8
**The history is kept until you delete it, every `uak` call starts faster, and the nine problems of the 6.7 bug test are fixed.** You asked for all of it.

What is new:
- **The history is kept for good.** Until 6.7 the oldest tasks were cut away once the kit's log reached about 3 MB. Now nothing is cut. Every task stays in the list of tasks (the clock icon), with its actions and its touched-files list, until you delete it yourself.
- **You can see how much room the history takes.** The window says it in its menu and on the list of tasks, for example "405 earlier tasks · 494 KB on the disk".
- **You can delete the history up to a point.** The menu has "Delete tasks older than a week", "a month", "3 months", "6 months", "a year" and "Delete all of it". The window asks before it deletes anything.
- **Every `uak` call starts faster.** Each hook is one `uak` call, so each action of the agent waits less. Measured on the Linux test computer: one hook call took about 0.25 seconds before and takes about 0.07 seconds now. You do not have to set anything.
- **The plan is cleared with each new request.** The checklist of the last request no longer stays under the next one. If the agent goes back to a step of its old list, that step shows up again.

How to see how much room the history takes:
1. Right-click the window. (With "Fade under the cursor" on: right-click its top bar.)
2. Point at **History**. The first line says how many earlier tasks there are and how much room they take on the disk.

The same line is at the top right of the list of tasks (click the clock icon). In a command window in the project folder, `AgentKit\tools\uak.cmd overlay --history` says it too (macOS or Linux: `AgentKit/tools/uak overlay --history`).

How to delete old history:
1. Right-click the window.
2. Point at **History**.
3. Click how far back to delete, for example "Delete tasks older than a month...".
4. The window asks "Delete the tasks older than a month?" and says how many tasks will be gone. Click **Yes**. ("No" is the button that is picked first, so a slip of the Enter key deletes nothing.)

In a command window the same is `AgentKit\tools\uak.cmd overlay --clear-history 30d`. In place of `30d` you can write `2w` (two weeks), `6m` (six months), `1y` (a year), a date such as `2026-11-01` (everything before that day) or `all`. It asks you to type yes; `--yes` skips the question, and `--dry-run` in front of `overlay` only says what would be deleted.

What to know about the history:
- **How to get it:** run the new setup file on your project once, as for every update. The tasks your log holds now stay in the history.
- **Where it is.** In `AgentKit/.local/history/` in your project, on your computer. When the log of now has grown to about 1 MB, the kit moves it into that folder at the start of your next request and compresses it there. Nothing is sent anywhere.
- **How big it gets.** A made-up 40 days of heavy use (about 400 tasks with 30,000 actions) took about 500 KB. A year at that pace is about 5 MB.
- **Whole tasks only.** Deleting removes whole tasks: a task that began before the point you picked goes, a task that began later stays. The task that is running now always stays.
- **What is deleted is gone.** There is no undo.
- **Only you delete it.** The kit never deletes history by itself. In the five agents with hooks, a write into the history folder is refused, and a command that deletes history is put to you as a question first (when the session began with the line "hooks are active").
- **Uninstalling the kit removes the history.** Copy the folder `AgentKit/.local/history/` somewhere else first if you want to keep it.
- **`uak.py` and `uak_main.py`.** `AgentKit/tools/` has one more file, `uak_main.py`. It is the kit's program. `uak.py` is now a short file that starts it and keeps a ready-to-run copy of it in `AgentKit/.local/`, which is what makes the start faster. Keep calling `uak` (Windows: `uak.cmd`) as before, not `uak_main.py`. If the copy is missing, old or damaged, the kit makes a new one by itself. To switch the copy off, set the environment variable `UAK_NO_CODE_CACHE=1`.

Fixed (the problems the bug test of 6.7 found):
1. **A request that begins with `[`, `/` or `<` is a task now.** Before, such a request was added to the task before it. A slash command (`/deploy`) becomes a task when the agent starts to work on it. One that does no work (`/clear`, `/model`) makes no task.
2. **After an interrupt the window no longer counts on forever.** When you interrupt the agent (Esc), or it ends with an error, the agent program tells the kit nothing. The window now notices the silence: it says "No news since 17:31", shows the last thing the agent did, and the timers stand still. It waits 5 minutes for this, or 20 minutes during a build, a test run, a command, an editor call, a web lookup, or while a specialist works, because those can take long without news.
3. **A double-click on a task row, an icon or "Back to now" no longer switches to the small view.** Only a double-click on the window itself does.
4. **Clicks and the mouse wheel show at once,** also while no agent is working. Before, the window could take a quarter of a second.
5. **Two sessions in one project are kept apart.** Each session of your agent program has its own tasks. The window shows the session you last sent a request to. The other session's task is in the list of tasks, marked "running" while it works.
6. **Agents without hook lines (Codex and the others) now show their own status lines.** The line an agent writes with `uak now` is the big line of the window, and each one is a row in the Actions box. Before, the window said "No agent is working".
7. **One line of the log that cannot be read no longer stops the window.** The line is skipped.
8. **`uak overlay --text` prints no bare "list" and "task" rows any more.** A sent list reads "Sent the touched-files list".
9. **The plan of the last request no longer shows under the next request** (see above).

What to know about the rest:
- **"No news" is a guess from silence.** An agent that thinks for more than 5 minutes without doing anything also gets "No news since ...". The window goes back to normal with the agent's next action.
- **Two sessions: one thing to know.** The lines an agent writes with `uak now`, `uak build` or `uak test` find their session through a small line the kit adds when a Claude Code session starts. A session that was already open when you updated has no such line yet: its `uak` lines go to the session the window shows. Start a new session and it is right.
- **Not tried on a real Windows or Mac screen,** like the rest of the window: the menu, the question before deleting and the faster start were tried on Linux, the window with a virtual screen and a simulated mouse. If something looks wrong on your screen, tell me.

## New in 6.7
**The overlay window keeps a history.** Every action of a task stays in a box you can scroll. The tasks before this one can be looked at again, each with its own touched-files list.

What is new:
- **The Actions box.** The part that was called "Last steps" is now "Actions". It holds every action of the task, newest on top, not only the last few. The number at its top right says how many there are ("37"), or which ones you see when you have scrolled ("10–13 of 37").
- **Earlier tasks.** A clock icon in the top bar opens a list of tasks: the task of now on top, then the earlier ones, newest first. Each row says when the task started, what you asked for, how long it took, how many actions it had and how many files it changed. A small list icon marks a task that has a touched-files list.
- **Each task on its own.** A task is one request of yours: from your message until the agent has finished. The box of the current task shows only that task's actions. Earlier tasks are in the history and nowhere else. A request you send while the agent is still working is a new task too.

How to scroll the actions:
1. Put the cursor over the window.
2. Turn the mouse wheel. Or drag the thin bar at the right of the box.

With "Fade under the cursor" on, click the top bar first. The window then stays solid until the cursor leaves it, and you can scroll.

How to look at an earlier task:
1. Click the clock icon in the top bar. The list of tasks opens.
2. Click a task. The window now shows that task: its name, when it ended, all its actions, who worked on it, its files and its build and test results. A purple strip under the top bar says "Back to now".
3. If the task has a touched-files list, the list icon is in the top bar. Click it to open that task's list.
4. To go back, click the strip "Back to now". Or click the clock icon and pick the top row ("now").

The window goes back to now by itself when you send a new request, and when the agent asks for your yes.

The right-click menu has the same: "Earlier tasks", "Back to now" and "Touched files of this task". Since 6.8 it also has "History": how much room the history takes, and deleting it up to a point.

What to know:
- **How to get it:** run the new setup file on your project once, as for every update.
- **How far back it goes.** Since 6.8 the history is kept until you delete it (see "New in 6.8"). In 6.7 it was the kit's activity log on your computer, which grew to about 3 MB and was then cut back to the newest 2 MB: dozens of long tasks, or hundreds of short ones.
- **Tasks from before this update** are in the list as far as the old log still holds them. Their touched-files lists are not: a task's list is kept from 6.7 on.
- **Changed from 6.6:** the list icon now always belongs to the task you are looking at. The grey icon for an older list is gone; older lists are in the history.
- **In Claude Code a task is one request.** The other agents do not tell the kit when you ask for something. There a task ends where the agent's turn or session ends, and it is named after the agent's first words.
- **The window is a little taller,** to make room for the Actions box. A window you resized by hand keeps its size.
- **To see it without an agent:** `AgentKit\tools\uak.cmd overlay --demo` plays a made-up task with two earlier tasks in its history.
- **Everything stays on your computer.** Nothing is sent anywhere, and agents cannot change the log.
- **Not tried on a real Windows or Mac screen,** like the rest of the window: the mouse wheel and the dragging were tried on Linux with a simulated mouse. If scrolling does nothing on your screen, tell me.

## New in 6.6
**The touched-files list, one click away.** When a task is finished, a small icon appears in the top bar of the overlay window. Click it, and the same touched-files list that the agent sent at the end of its message opens in a window of its own.

What you see:
- **The icon:** a small sheet with a green, a yellow and a red row. It sits in the top bar, left of the word "Done" or "Idle".
- **The list:** the same parts in the same order as in the chat: the task line, what was done and why, project files, helper files, affected files, the legend, mistakes. The colours are the same too: green for created, yellow for edited, red for deleted, blue for touched but not changed, and a yellow dot for a file that is checked out.

How to use it:
1. Let the agent finish a task that changes files. It ends its message with the touched-files list, as before.
2. Look at the top bar of the overlay window. The icon is there; its frame blinks for a few seconds.
3. Click the icon. The list opens beside the overlay window.
4. Click a path in the list to copy it, for example to paste it into the Unreal editor.
5. To close the list: click the icon again, press Esc, or close its window.

The right-click menu has the same: "Touched files of the last task".

What to know:
- **How to get it:** run the new setup file on your project once, as for every update.
- **No list, no icon.** The agent sends the list at the end of a finished task that changed files. After a question or a task that changed nothing there is no new list.
- **It is the list of that task.** Since 6.7 the icon only opens the list of the task you are looking at, and earlier lists are in the history (see "New in 6.7"). In 6.6 a grey icon stood for an older list. The first line in the list's window says when it was sent.
- **Not while agents work.** The icon goes away when you send a new request and comes back when the work has ended.
- **Claude Code only.** It is the one agent that lets the kit see the list, in both of its forms: the visual of the desktop app, and the text form. In the other agents there is no icon.
- **It works with "Fade under the cursor":** the top bar never fades, so the icon can always be clicked.
- **To see it without an agent:** `AgentKit\tools\uak.cmd overlay --demo` plays a made-up task. It ends with a list after about 50 seconds.
- **The list stays on your computer,** in `AgentKit/.local/touched-list.json`. Agents cannot change that file, and nothing is sent anywhere.
- **Not tried in a real Claude Code session, or on a real Windows or Mac screen.** It was tried on Linux with a virtual screen and with made-up inputs in the shape Claude Code's documentation gives. If the icon does not appear after a list, tell me.

## New in 6.5
**The overlay window shows more, and you choose which parts you see.**

What is new in the window:
- **The plan as a checklist.** The agent's own list of steps: a tick on each finished step, a dot on the step in work, and a count with a bar ("2 of 5 done"). Claude Code only: it is the one agent that passes its step list on. In the other agents this part is not drawn and takes no room.
- **Every specialist that works at the same time.** When two or more specialists run at once, the big line shows the one with the newest action. Each of the others gets a line of its own below, with a pulsing dot and what it is doing.
- **The editor's state.** One thin row: "Editor running" or "Editor closed", "Link connected" or "Link not connected", and in red "1 new crash" when the editor crashed and nobody has looked at it yet.
- **Timers.** Next to the project's name: how long the task has run so far. On the big line: how long the current step has run. That one turns amber after 5 minutes on the same step, which often means the agent is stuck.
- **Which tests failed.** Under "Tests: 2 failed" stand the names of the first two failed tests, and "+3 more" when there are more. The names come from `uak test`.
- **The window cannot get lost.** If the place it was last at is not on a screen any more (a monitor you unplugged), it opens in the lower right corner of the main screen.

How to switch parts of the window off and on:
1. Right-click the window. (With "Fade under the cursor" on: right-click its top bar.)
2. Point at **Show**.
3. Click a part to switch it off. Click it again to switch it on. A tick marks the parts that are on.

The parts are: Timers, Editor status, Plan, Last steps (called Actions since 6.7), Team, Files, Build and tests. The top bar and the big line (who, what and why) always stay. The parts that are left use the room. Your choice is kept for the project.

If you cannot find the window:
1. Open a command window in the project folder.
2. Type `AgentKit\tools\uak.cmd overlay --reset` (macOS or Linux: `AgentKit/tools/uak overlay --reset`).

The window moves to the lower right corner of the main screen. The right-click menu has the same: "Move to the corner of the main screen".

What to know:
- **How to get it:** run the new setup file on your project once, as for every update. Close the window and start a session, or type `AgentKit\tools\uak.cmd overlay`.
- **The window is taller.** A window from 6.3 or 6.4 that still had its first height grows by itself, upwards. One you resized by hand keeps its size: pull its lower right corner if it looks crowded, or switch parts off.
- **The editor's state costs a little.** Every 12 seconds while agents work, and every 45 seconds otherwise, the window runs one small check in the background. Switch "Editor status" off in **Show** and it runs none.
- **Not tried on a real Windows or Mac screen,** like the rest of the window. If something looks wrong, say what you see.

## New in 6.4
**A new setup starts with strict delegation.** Until now the default was flexible.

What strict means: the Director (your main chat) plans the work, hands each piece to a specialist and checks the result. It changes no project file itself. Every change, however small, goes to a specialist. In Claude Code and GitHub Copilot the hooks refuse a project-file change by the Director (these two tell the hook who is acting); in the other agents it is the written rule.

What this means for you:
- **A new project:** setup makes it strict and says so in its notes. Nothing to do.
- **A project you already set up:** it keeps the delegation it has, and the update tells you so once. To switch it to strict, open a command window in the project folder and type `ue_agentkit_setup.cmd --yes --delegation strict` (macOS or Linux: `python3 ` in front).
- **If you want flexible** (the Director may do small work itself): type `ue_agentkit_setup.cmd --yes --delegation flexible`, or answer "Customize more" in setup's questions and pick it there.

What to expect from strict: small jobs take longer and use more of your agent's allowance, because even a one-line fix is a short brief to a specialist. In return every change is made by the role that owns that part of the project, and the list of touched files says who made it.

## New in 6.3
**A small window that shows what the agents are doing.** It stays on top of your other windows and says in plain words what is happening right now and why. You can drag it anywhere and make it bigger or smaller.

What it shows:
- **Who, what and why.** Who is working (the Director or a specialist), what they are doing ("Adding a key check to the door") and why ("the door must stay shut without the red key").
- **A small moving picture for the kind of work:** reading, searching, editing, building, testing, working in the Unreal editor, version control, handing work to a specialist, planning, looking something up, waiting for you.
- **The last few steps,** newest first.
- **The team.** The Director on top, the specialists below. Whoever works is lit; whoever worked earlier in this task keeps a dot. The picture follows your project: a specialist you add in `AgentKit/custom/roles/` gets its own dot after the next setup run, and a helper the hooks see start appears by itself. A big team gets more rows, then smaller dots without names.
- **The files of this task,** as small squares per folder: filled means changed, hollow means only read.
- **The last build and test results.**
- **When an agent needs your yes,** the frame blinks amber and the window says what it is waiting for. When a safety rule refused an action, it says so in red.

How to use it:
1. Run the new setup file on your project, as for every update. The overlay is on unless you add `--no-overlay`.
2. Start your agent as usual. In Claude Code, Copilot, Cursor, Gemini CLI and Antigravity the window opens by itself when a session starts. In any other agent, or to open it by hand, type in a command window in the project folder: `AgentKit\tools\uak.cmd overlay` (macOS or Linux: `AgentKit/tools/uak overlay`).
3. Drag the window where you want it. Pull its lower right corner to resize it. Double-click it, or click the two small arrows in its top bar, for the small view (one line of who, what and why) and again for the full view. The "–" next to them minimizes the window to the taskbar or dock (since 7.1; before, it switched the view). Right-click it for the menu: small or full view, size, see-through, which parts to show (since 6.5), the earlier tasks (since 6.7), the history's size and deleting old history (since 6.8), fade under the cursor, stay on top, close.
4. To close it, click the cross, or type `AgentKit\tools\uak.cmd overlay --stop`. It comes back with the next session. To switch it off for good, run setup with `--no-overlay`; `--overlay` switches it on again.
5. To see what it looks like without an agent: `AgentKit\tools\uak.cmd overlay --demo` plays a made-up task.

Two options in the right-click menu:
- **Size.** 75, 100, 125, 150 or 200 percent: text, pictures and spacing grow or shrink together. Pulling the lower right corner does the same by hand.
- **Fade under the cursor** (off until you switch it on). With it on, the window gets out of your way: when the cursor is over the window, everything below its top bar goes nearly see-through, and a click there goes to the program behind it, as if the window were not there. The top bar never fades. Click the top bar and the window is back at its normal look, and you can use it (resize it, double-click it) until the cursor leaves the window; then it fades under the cursor again. Drag it by the top bar, and right-click the top bar for the menu. Clicks pass through on Windows and on Linux (X11). On a Mac the window fades as a whole and clicks do not pass through.

What to know:
- **Where the words come from.** Two places. First, the kit's hook lines see each action and name it ("Reading DoorActor.cpp", "Building the project"). Second, the agents write one short line of their own at the start of each step: `uak now "what" --why "why"`. The texts of 6.3 tell them to. In an agent without hook lines (Codex and the others) the window shows only the agents' own lines (since 6.8 as its big line and as rows of the Actions box).
- **No AI model runs for the window,** so it costs no usage by itself. The agents' own line is one short command per step. In Claude Code one small program runs in the background for each action; Claude Code does not wait for it.
- **It needs a Python that has tkinter** (Python's own window toolkit). AgentKit looks for one by itself: the Python it runs on, then `python3`, `python` and `py`. `AgentKit\tools\uak.cmd overlay --status` says whether it found one, and `uak doctor` has a line `overlay`. If there is none, install Python from python.org (leave "tcl/tk" ticked; on Linux install the package `python3-tk`) and type `uak overlay` again. Until then `uak overlay --text` prints the same lines in the command window.
- **It only reads.** The window reads one file, `AgentKit/.local/activity.jsonl`, on your computer, and since 6.8 the older tasks in `AgentKit/.local/history/`. It changes nothing in your project and sends nothing anywhere. In the five agents with hooks, agents cannot write those files. The one thing the window can change is the history, when you pick "Delete ..." in its menu and say yes.
- **Not seen on a real Windows or Mac screen yet.** It was built and tried on Linux with a virtual screen. On a Mac it keeps the normal window frame. If something looks wrong on your screen, say what you see.
- **One window per project.** A second start for the same project does nothing.

## New in 6.2
Five fixes from a check of 6.1. Nothing new to learn, and an existing project only needs the usual update: paste the new setup file over the old one and run it.

- **The file that names AgentKit's Python is now closed to agents.** `AgentKit/.local/python.txt` says which Python starts AgentKit's tools and hooks. An agent could overwrite it, and then no hook ran any more and nothing said so. In the five agents with hooks, a write to it is now refused. If your Python moves, run setup again: it writes the file anew.
- **An agent is asked before it runs setup with other settings.** An agent could run `AgentKit/agentkit --yes --no-hooks` or `--uninstall` by itself. Now you get a question first when a setup run changes a setting, uninstalls, or has no `--yes`. A plain re-run with your saved answers (`AgentKit/agentkit --yes`) still passes, because the kit's own texts tell agents to do that after a change in `AgentKit/custom/`.
- **A shell command that writes to an agent program's own settings is asked about.** This covers the folders `.claude`, `.gemini`, `.cursor`, `.copilot` and `.codex` in your home folder (Claude Code's own plan and memory files still pass), the files a shell reads at every start (`.bashrc`, `.zshrc`, `.profile`, `.gitconfig` and the like), and `/etc`. Before, only the edit tools were asked about there. Other files outside the project still pass in a shell command, because agents keep scratch files there.
- **`uak doctor` gives the right advice for `--readonly-mcp`.** If you named a server first and added it to your MCP file later, the doctor said the role file was "your own copy" and pointed at a file that did not exist. It now says to run setup again.
- **An answers file with a wrong value is refused.** `--answers FILE` takes a JSON file with your answers, for teams and build machines. A value that is none of setup's own choices (for example `"game_mode": "multiplayer"`, where the choice is `multi`) used to be taken without a word and gave a setup that fit nothing. Setup now stops, names the value and the choices, and changes nothing. A key it does not know is named in a warning. The keys and their values are listed under "Answers file" below.

## New in 6.1
**The code reviewer and the Kit Doctor can read your other MCP servers.** Until now these two read-only roles got no tool of any MCP server (one exception: AgentKitBridge's read-only tools). Now you can let them use a server of yours, such as a documentation or ticket server, to read. Nothing changes until you do it.

How to do it:
1. Find the server's name in your agent's MCP file in the project folder. For Claude Code that is `.mcp.json`, for example `"docs": {"type": "http", "url": "https://docs.example.com/mcp"}`: the name is `docs`. Claude Code needs the `"type"` part: without it, Claude Code skips the entry.
2. Open a command window in the project folder. On Windows, open the folder in File Explorer, click the address bar, type `cmd` and press Enter. Type `ue_agentkit_setup.cmd --yes --readonly-mcp docs` and press Enter. On macOS or Linux, open a terminal in the project folder and type `python3 ue_agentkit_setup.cmd --yes --readonly-mcp docs`. For several servers, separate the names with commas: `--readonly-mcp docs,jira`.
3. Read setup's notes. They say, per agent, what the two roles got. Later runs keep your answer. You can also run setup without options: on a first run it asks; on a later run choose "Change project settings".
4. To take it back: `ue_agentkit_setup.cmd --yes --no-readonly-mcp`. On macOS or Linux, put `python3 ` in front, as in step 2.

What to know:
- It works in Claude Code, GitHub Copilot and Gemini CLI: their documentation shows how to give a role one whole server. Antigravity, Devin and Kiro give the roles nothing. Antigravity's documentation shows no way. AgentKit could not read Devin's and Kiro's documentation, so it does not know of one. In the other agents nothing changes: their roles could already reach every server, and only their text holds them back.
- The editor's MCP server is never allowed, whatever it is called. Setup refuses AgentKit's own `unreal-mcp` and Epic's MCP proxy. It also refuses any entry that runs a proxy to the editor, or that points at the editor's port on an address that may be your computer (`localhost`, your PC's name, `host.docker.internal` and the like). An entry whose address is filled in later from a variable, such as `${UE_PORT}`, is refused too: setup cannot tell where it goes. In Claude Code the hooks check this again at every call, because an entry can change later. In Copilot and Gemini CLI no hook sees these calls: after you change an MCP file, run setup again.
- The roles' own text tells them to use the server only to read, and to ask the Director before anything that would change something there. In Claude Code the hooks let a call through without a question only when the tool's name reads as reading (get, list, search and the like). They ask you before any other tool of that server. They refuse a tool that creates or edits something there, and the editor's own tools.
- If you changed the code reviewer's or the Kit Doctor's file yourself, setup keeps your file, so that role does not get the servers. Setup's notes and `uak doctor` name the file. Copy the change from the `.agentkit-new` file next to it, then run setup again.
- If you also added a server of the same name to Claude Code yourself (`claude mcp add` without `--scope project`), Claude Code uses that one, not the project's. Setup and `uak doctor` tell you, and the hook asks you before each call to it.
- `uak doctor` has a line `read-only MCP`: which servers the two roles may use, and a warning when something keeps a role from a server or a name now points at the editor.

## New in 6.0
There is no 5.9 release: 6.0 follows 5.8. The number jumps because this is a big release. Nothing changes in how you update: run the new setup file on your project as before.

Three things changed outside the kit: Google moved most Gemini CLI users to Antigravity, Epic released its own plugin for Claude Code (with an optional MCP proxy), and the Unreal 5.9 preview came out. 5.8 was tested against all three, and 6.0 itself was checked several times before it was sent. These are the fixes, most serious first.

Words used below. A **hook** is a check the kit runs before and after an agent's action. A **wall** is anything that keeps an agent from what it must not do: a hook, a list of allowed tools, or only the rule text. The **MCP server** is the editor's door for agents; Epic's **MCP proxy** is an optional program in front of that door. A **read-only role** is the code reviewer or the Kit Doctor: it must change nothing. The **editor link** is the connection agents use to reach the open editor: Epic's MCP server, or AgentKitBridge, the kit's own editor plugin. A **specialist** is one of the kit's agents with one job. With **strict delegation** only specialists change the project, never the Director.

- **Fixed: Epic's MCP proxy switched off the read-only wall.** Epic's optional proxy renames the editor's MCP server to `unreal-mcp-proxy`. Every wall named only `unreal-mcp`, so the read-only code reviewer and Kit Doctor could change or delete assets through the editor. Now no wall depends on the name. On Claude Code those two roles get no tool from any MCP server (one exception: the read-only tools of AgentKitBridge, in projects that use it). The hook checks every MCP call. A change to the MCP servers (`.mcp.json`, the proxy installer, `claude mcp add`) needs your yes.
- **Fixed: Claude Code started in another folder had no hooks, while its text said it had.** Claude Code loads hooks and deny rules only from the folder it is started in. With the `.uproject` in a subfolder of your repository, that subfolder now gets its own copy. `CLAUDE.md` tells the agent to stop and tell you when its session did not start with "UE AgentKit <version> hooks are active" (the line names the installed version, 7.1 now).
- **Google Antigravity gets hooks.** Antigravity (the App, the IDE and `agy`) has had hooks since June 2026, and the kit wrote none for it. Setup now writes them to `.agents/hooks.json`: they check edits to assets and build products, ask before submits, pushes and reverts, and log touched files. They follow Google's documentation and were not tried in a real Antigravity yet, and Antigravity does not stop when a hook line fails. So check once: start Antigravity in the project folder, trust the folder, and ask it whether its session started with "UE AgentKit 6.0 hooks are active" (in `agy`, `/hooks` lists what it loaded). `uak doctor` (line `hooks seen`) shows when each agent's hooks last ran.
- **Fixed: every agent was told that hooks protect it.** With one agent that has hooks and one that has none (Gemini CLI and Codex, for example), `AGENTS.md`, the rules, the Director and the Kit Doctor told both that hooks deny bad edits and log every file. Now the text names the agents that have hooks and says what an agent without hooks must do instead. Setup and `uak doctor` name the agents with no hooks.
- **Fixed: setup took an Antigravity computer for a Gemini CLI one.** Both keep files in `~/.gemini`. Setup now looks for the `gemini` command for Gemini CLI, and for Antigravity's own folders when `agy` is not on PATH. A project that 5.8 set up as Gemini CLI on such a computer keeps its agents (a teammate may use Gemini CLI); setup and `uak doctor` now tell you, with the command that adds Antigravity.
- **Fixed: Gemini CLI's hooks and a folder name with a space.** With the game in a subfolder such as `My Game` of your repository, Gemini CLI's hook line broke at the space, and Gemini CLI then blocked every edit and command. The line now keeps the path in quotes. A `$`, a backquote or a quote in a folder name is no longer read by the shell in any agent's hook line.
- **Gemini CLI and Antigravity on Windows:** Gemini CLI runs hooks in PowerShell and Antigravity through cmd.exe, where the kit's `sh` hook lines do not run. With local files (or no version control) setup now writes lines those shells can run; they were not tried on a real Windows PC. With shared files the `sh` lines stay, so Windows teammates who use Gemini CLI or Antigravity have no hooks: setup and `uak doctor` now say so. Local files avoid this (`--vcs-files local`).
- **Fixed: setup and Epic's MCP proxy.** Setup moved the editor's port away from the one a proxy setup uses, and a re-run put a second connection next to the proxy. Setup now takes the port from the proxy entry and leaves that entry alone. Where the project uses Epic's MCP server and the proxy connects to the editor's port, setup adds nothing next to it. With AgentKitBridge, or while the proxy points at another port, the kit's own `unreal-mcp` entry stays, because it is the one that reaches the editor; a note says which entry is whose. Setup, `uak doctor` and the Kit Doctor say per agent what keeps a read-only role away from the proxy. For Cursor, OpenCode, Kilo, Augment, Codex and some others that is only the rule text, and they warn about it.
- **Fixed: "it has no Python tool".** Setup's security note said that about Epic's MCP server. Epic's own README says its script tool runs Python inside the editor, and Unreal 5.9 has a tool that runs any editor Python. The note and the agents' texts now say only what is confirmed: the server has no login, any program on your computer can call it while the editor runs, and its tools can change and delete things in the project.
- **Fixed: ways around the hooks.** Six are closed:
  - On Windows, the read-only code reviewer and Kit Doctor could run any program through PowerShell (`& "C:\Program Files\Git\bin\git.exe" push`).
  - A push or submit was not asked about when it was written with quotes (`git -C "my repo" push`), behind another program (`timeout`, `sudo -u`, `watch`, `ssh host`), or through PowerShell's `Start-Process`.
  - `sed -Ei` (the option `-i` written together with another one) was not seen as a change to a file. With it the code reviewer could change any file, and any agent the generated agent files, assets and `Saved/`.
  - A very long command line made the hook so slow that the agent stopped waiting and ran the command unchecked. Such a line is now read in well under a second, and when the hook cannot finish in time you are asked (Gemini CLI and Cursor deny that one call).
  - An agent could rewrite the generated agent files that hold a role's tool limits, also with a wildcard such as `uak-*.md`, and could move the `AgentKit` folder away.
  - Gemini CLI could write into `Saved/` or the engine folder by naming another folder for its shell command.

  Gemini CLI's Plan Mode can save its plans now. The plan, task and memory files that Antigravity and Claude Code keep in their own folders are no longer asked about.
- **Antigravity: tools for the specialists, and the folder rules.** Each specialist now gets a short list of tools (Google's texts disagree on what a specialist without such a list may do). The rules for `Source/` and `Config/` go to `.agents/rules/`, because Antigravity does not read an `AGENTS.md` inside those folders. Both follow Google's documentation and were not tried in a real Antigravity: ask a specialist there to change one file, and see "If an Antigravity specialist hangs" below if it cannot.
- **Fixed: "Tool hooks installed" when they were not.** When setup could not change an agent's settings file (comments, broken JSON), or the file switches the hooks off (`"disableAllHooks": true`, Antigravity's `"enabled": false`), setup and `uak doctor` still said the hooks were installed. They now say that this agent has NO hooks, why, and how to fix it. For a switch they name the file that holds it, also when that file is your own Claude Code settings (`~/.claude/settings.json`). Claude Code does not read a settings file that has a comment: setup now says so and tells you to take the comment out. The agents' texts no longer count it among the agents with hooks.
- **Fixed: "Hooks are off" when they were not.** In a project where none of your agents has hooks (Codex alone, for example), the Kit Doctor said that hooks were off in `project.json` and that you should enable them in setup. That changes nothing: the kit has no hooks for Codex. The Kit Doctor and `uak` now tell three cases apart: hooks switched off; hooks on, but none of your agents has them (not a fault); hooks on in some agents.
- **Fixed: the code reviewer and the Kit Doctor were sent to the editor.** In every agent except Claude Code, the files of these two read-only roles told them to use the live editor, to start it and to run `uak py`. In every agent they now read: never start the editor, never run `uak editor` or `uak py`. What the line says about editor tools fits what that agent's file really gives the role.
- **Fixed: the first lines of this README and of QUICKSTART promised too much.** They said that hooks stop the agent, with no condition. They now say in which agents hooks exist, that hooks can be off without a word, and how you see that they run.
- **Next to Epic's own skills.** With Epic's Unreal skills for Claude Code installed, the agent has two sets of instructions that disagree in places. The kit now says which wins: the project's rules win, because they know your engine, your version control and what setup already did. The differences it names:
  - Building: a full build with the editor closed after a new or changed `UPROPERTY` or `UFUNCTION`. Epic's skill says Live Coding.
  - Saving: never save your unsaved work. Epic's skill says "save first".
  - Turning MCP on: no `.uproject` edit. Setup did that (with local files through `Plugins/AgentKitMCP`).
  - On UE 5.7 and older, `unreal-mcp` is the kit's own server, not Epic's.

  The new `uak pystub PATTERN` searches the editor's Python stub file, which Epic's toolset skill needs and agents may not read directly. `uak doctor` and setup say the rule in one line when they see Epic's plugin or its MCP proxy entry.
- **Unreal 5.9 preview:** a project on 5.9 no longer gets 5.8 steps as if they were true there. See the next section.
- **Fixed: `uak` and an editor that closes, crashes or hangs.** When the editor went away in the middle of an answer, `uak` showed a Python error listing and stored a false kit problem. It now says what happened in plain words. An editor that waits at a dialog box no longer makes `uak` wait far beyond `--timeout`.
- **Also fixed:**
  - Strict delegation now covers the Director's changes through the editor link (Claude Code).
  - `uak doctor` reads each agent's own MCP file, names MCP plugins the engine does not have, and says which `claude` it checked.
  - Setup no longer ends in a Python error listing on a broken `.uproject` or engine version file, and refuses an `--answers` path that does not exist.
  - The code reviewer is no longer told to run `git` where it has no shell or the project has no version control.
  - The report no longer asks how often each specialist ran where no hook can count that (Gemini CLI, Antigravity).
  - With strict delegation, the Director is no longer told that the hook log names who made every edit. Cursor, Gemini CLI and Antigravity do not tell the hooks who made a call.
  - `uak doctor` now names every `.agentkit-new` copy, also one inside AgentKit's own editor plugin.
- **Still true from 5.8:** with shared files, every Windows teammate who uses Claude Code needs Git for Windows. Claude Code's documentation gives no hook line that works on every system without it. Local files avoid this.
- What to do: run setup once (Regenerate) in each project; with shared files, commit or submit the changes as usual. If you use Antigravity, re-run setup and add "Google Antigravity".

## New in 5.8
- **Fixed (Claude Code on Windows):** the safety hooks now also check commands Claude runs in PowerShell, which is its main shell on Windows, and with its Monitor tool. Before, those commands skipped the checks (no question before `p4 submit`, no block on writing `.uasset` files) and were missing from the touched-files list. The hook now also reads every line of a command, not only the first, and asks before bulk deletes (`... | Remove-Item`, `find -delete`, `xargs rm`).
- **Windows teammates need Git for Windows** when AgentKit's files are shared and they use Claude Code: without it, Claude Code 2.1.299 or newer blocks their file edits, shell commands and editor calls. Setup and `uak doctor` say so. With local files, or without version control, the hook lines on Windows need no Git Bash (Claude Code 2.1.139 or newer).
- **Fixed:** `uak logs --errors` now shows Blueprint problems that Unreal logs as warnings, such as "Accessed None", so the Director's final log check can find them. A message that repeats is shown once with a count, and errors and ensures come first, so a flood of warnings never hides them.
- **Fixed (Claude Code):** the read-only code reviewer and Kit Doctor lose the editor link's writer tools, and the hooks now check their shell commands and stop the ones that change files. This is a seatbelt, not a lock: the check reads the command text. It needs Claude Code 2.1.69 or newer (`uak doctor` checks it).
- What to do: run setup once (Regenerate) in each project; with shared files, commit or submit the changes as usual.

## New in 5.7
- **For whoever maintains the kit:** `MAINTAINING.md` now starts with one checklist (work in a copy of the release folder, test, change, ship into a new folder, hand off), rates every bug 1-5 (severity list, highest first), maps the code and ends with a handoff note, and the tests ship in `tools/` (`bash tools/run_tests.sh`, run in a copy of the release folder).
- **Fixed:** with Perforce, files an offline setup wrote are now opened on the next online run also when the project's path is long; two `uak impact` runs at once no longer lose cache entries in a project without `AgentKit/.local/` yet; `uak doctor` and `uak start` no longer call an unreachable Perforce server an expired login when p4's answer is long; new projects get a corrected `AgentKit/custom/README.md` (it pointed to a file that does not exist). Existing projects keep their old copy, which holds no settings: to get the new one, delete `AgentKit/custom/README.md` (with shared files in Perforce, check it out first) and run setup again. Apart from these, the version number and the header comment of `AgentKit/tools/uak.py`, projects get the same files as with 5.6.

## New in 5.6
- **AgentKit's files can stay on your computer only.** With Perforce, git or Plastic, setup asks whether to keep them local (the default for a new setup) or share them through version control; the whole team makes the same choice. Local means nothing to check out, submit or clash over: setup opens nothing in version control and changes no file that is in it (the `.uproject` and `Default*.ini` stay as they are; AgentKit's plugins turn themselves on), and lists its files in a local ignore list (Perforce: `.agentkit.p4ignore`, once you run the `p4 set "P4IGNORE=..."` line setup prints, which keeps your existing P4IGNORE entries; git: `.git/info/exclude`; Plastic: a private `ignore.conf`). The trade-off: `AgentKit/custom/` and your notes in `AGENTS.md` stay on your computer too.
- **Your team's files stay as they are.** If your team's own `AGENTS.md` is in version control, AgentKit's guide goes to `AgentKit/AGENTS.local.md`: Claude Code gets it by itself, the session-start hook tells Cursor (and Copilot, when its own instruction file is the team's) to read it first, and setup names the other agents you must tell. A team `AGENTS.md` in `Source/` or `Config/` works the same way: AgentKit's rules for that folder go to `AgentKit/folders/`, and the guide names them. Claude Code's hooks go to your own `.claude/settings.local.json`; another agent whose settings file is in version control gets no hooks, and setup says so.
- **Switching from shared to local takes two runs.** The first changes nothing and prints the steps: the commands that take AgentKit's files out of version control while keeping your copies (with Perforce in a new changelist, submitted on its own), the entries to remove from shared files, and what teammates must do (their copies, `AgentKit/custom/` included, are deleted when they sync). The second run checks that the files left version control and finishes. A project set up before 5.6 keeps sharing until you switch.

## New in 5.5
- **Fill the impact map on demand:** type `/uak-map` in the Claude Code app (or run `AgentKit\tools\uak.cmd impact --fill`). It reads every asset the map does not have yet, keeps going until the map is complete, and saves as it goes, so later `uak impact` answers are complete and fast.

## New in 5.4
- **`uak impact <name|file|asset>`** lists what else a change touches: code, config, data and notes that use the name, Blueprint children and map instances of a C++ class, assets that reference an asset (also through leftover redirectors), and renamed names that lack a redirect line. Agents run it before renaming or changing anything assets may use. A cache in `AgentKit/.local/` keeps later runs fast, with nothing for you to maintain.
- **`uak report`** collects kit problems (uak and hook errors, items the Director filed, doctor results, a short asset scan probe) into one redacted file for whoever maintains the kit. A reminder line appears while something is waiting: run `AgentKit\tools\uak.cmd report` (Mac/Linux: `AgentKit/tools/uak report`) or ask the Director, and read the file before you hand it over.

## New in 5.3
- **`uak start "task name"`** starts a task in one step: timer, Perforce login and the task changelist, editor state, unseen crashes and the last handoff note.
- **One changelist per task** (Perforce): `uak cl` creates and shows it, `uak cl --reopen FILE` moves a task file out of the default changelist.
- **Handoff note** (`uak handoff`): rewritten by the hooks at the end of each turn and session, with open items agents add, so the next session can continue without you re-explaining.
- **Rule reminder after a chat is compressed** (Claude Code): the must-follow rules (`AgentKit/tools/digest.md`) and the task state come back automatically.
- **Undo a whole task**: `uak backup --restore --task` puts back every file snapshotted during the task; the hooks ask you first.

## New in 5.2
- **`uak graph-selftest`** proves the compiled AgentKitGraph plugin works: it builds, edits, lays out, comments, compiles and deletes a throwaway Blueprint and prints one line per step. `uak doctor` remembers the result.
- **Graph screenshot**: with the AgentKitGraph plugin and the bridge, `ue_graph_screenshot` captures a Blueprint graph to a PNG under `AgentKit/.local/screenshots/` so the agent can look at its layout before handing back (live editor only). On a 5.1 project: re-run setup, close the editor, run `uak build`, run `uak graph-selftest`, then open the editor again.
- **Fixed**: in 5.1 every `ue_graph_*` bridge tool failed because the bridge never imported `json`.
- **Crash watcher**: a new editor crash (crash folder, or a fatal log line when no report was written) is listed with its first error line at session start and by `uak info` and `uak doctor` until an agent runs `uak logs --crash`, which shows it and marks it seen. Ensures are not reported as crashes.
- **Time and runs**: `uak touched --new-task` starts a task; `uak touched` now lists only the current task (`--all` for every task), and `uak touched --task --summary` gives the time and how many times each specialist ran, which the touched-files list shows in its header.
- **Per-area notes**: `AgentKit/custom/notes/<role>.md` for every specialist, named in its agent file; extra notes files reach roles through `roles:` frontmatter.
- **`uak-graph-explain` skill**: a read-only, fixed-shape explanation of a Blueprint graph from its exported text; the reviewer and the Director use it before judging or changing graphs nobody can explain.

## Blueprint graphs on UE 5.7 and older (5.1)
Stock editor Python cannot place nodes, but the editor's copy and paste text can carry a whole graph: positions, pins, links, comment boxes and colours. The kit uses that in two ways. With the **AgentKitGraph plugin** (opt-in in setup, compiled by `uak build`), agents read and write graphs themselves through `unreal.AgentKitGraphLibrary` and the bridge's `ue_graph_*` tools: export the closest existing nodes as a template, compose the new text, import it, arrange, add comment boxes, set RPC flags, compile and save. Without the plugin, agents write the finished graph as paste-able text into `AgentKit/.local/graphs/` for you to paste once with Ctrl+V. The `uak-graph-text` skill carries the workflow and the pitfalls. The plugin ships as source and has not been compiled in the environment that produced this release; if your build reports an error in it, the build-tools engineer fixes it from the error.

## Readability rules (5.0)
- **Blueprints** (`rules/ue-blueprint-format.md`, always on where a project has Blueprints): every graph an agent creates or changes reads left to right with no avoidable wire crossings, crowded groups are collapsed into named functions or macros, and every significant group (more than about five nodes) ends up inside a comment box that says what it does and why, in a colour of the agent's choice. Untouched graphs are left alone. Where the engine's editor link cannot place nodes (UE 5.7 and older), the layout and the boxes are written into the steps for the human.
- **C++** (`rules/ue-cpp.md`): the project's conventions first, Epic's where it has none; braces on their own line, short single-purpose functions, early returns, named constants, names that say what and why, a comment per class and non-trivial function. Agents format only what they write or change.
