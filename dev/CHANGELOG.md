# UE AgentKit changelog

Versioning rule (see `MAINTAINING.md`): every merge to `main` bumps the version by `+0.01` with two decimal places (`10.4` -> `10.41` -> ... -> `10.49` -> `10.50` -> `10.51`; `11.00` -> `11.01`), or more when the owner asks. Versions are ordered as decimal numbers. Larger minor bumps need `--owner-approved-bump` and major bumps (`X.00`) need `--owner-approved-major` (without approval, `X.99` steps to `X.991`).

## 10.45

Fixes all multi-session close/reopen, session priority, tab reuse, waiting alert, and Antigravity question-detection bugs when running two or more agents in the same project.

What generated projects get that differs from 10.44: updated `AgentKit/tools/overlay.py` (running-over-waiting priority in `Board`, stale pin fallback, tab-aware waiting banner suppression and click-to-switch, standalone Agent session menu, pinned history scoping), updated `AgentKit/tools/uak.py` (Antigravity `ask_question` and blocking `notify_user` wait detection, session ID passed in `app_open` from `session-start`, per-session `notice_line` dedup), and 10.45 version strings. Neither plugin's code changed: no rebuild is needed after this update. What an existing project must do: click "Update AgentKit to 10.45" in the app (or run the new setup file once).

### Fixed
- [5] Closing and reopening the app window dropped which session and tab you were watching - `app.py`, `projects.py` - now saves per-tab session IDs (`open_tabs`) and `active_tab`, reopens tabs for all live (running + waiting) sessions on startup, and focuses the actively running session right away (severity 5).
- [5] Pinned tab stayed stuck on a stopped/finished session while a newer agent ran - `app.py` (`_reconcile_project_sessions`, `open_tab`) - an auto-pinned tab whose session finished or stopped now automatically switches to a new running session even when only one session is live, while keeping separate tabs whenever 2+ sessions are live at once (severity 5).
- [5] Older waiting or stopped session beat the actively running session - `overlay.py` (`Board._best_feed`, `Board.active_sessions`), `app.py` (`_best_tab`) - actively running sessions now always outrank waiting-for-input and stopped sessions, and `active_sessions()` orders running first then waiting (severity 5).
- [4] Closing tabs blocked the running session from reopening when opening the project again - `app.py` (`do_open_overlay`, `open_tab`, `_request`) - manually opening a project's overlay now clears prior tab dismissals, opens all live sessions, and focuses the actively running tab (severity 4).
- [4] Antigravity `ask_question` (and blocking `notify_user`) logged as generic `"Working"` instead of waiting for your answer - `uak.py` (`describe_call`) - now mapped to `kind="wait"` so paused questions are clearly distinguished from active work (severity 4).
- [4] Session-start auto-open dropped the session ID and focused the first/stopped tab - `uak.py` (`app_open`, `cmd_hook`), `app.py` (`_request`) - `session-start` now sends `call.session` so the app opens or reuses a tab for that exact session and focuses it, with a 30s grace window before its first activity line arrives (severity 4).
- [4] Clicking `+` (New tab) cloned Tab 1 instead of opening another session - `app.py` (`_pick_unclaimed_session`, `open_tab`) - manual new tabs now pick an unclaimed live or recent session even when auto-open is off (severity 4).
- [3] Running tab turned amber and flashed when another tab already showed a waiting session - `overlay.py` (`others_waiting`, `_release`), `app.py` (`Tab.status`, `Tab.open_sessions`, `Tab.focus_session`) - each tab's dot now shows strictly its own session's status; waiting banners and amber borders are suppressed when that waiting session already has its own open tab, and clicking an unshown waiting banner opens/switches to that session's tab (severity 3).
- [3] Multi-tab labels did not distinguish tasks - `app.py` (`Tab.display_name`, `_statuses`) - multiple tabs of the same project now show short task names (`MyGame · Fix doors`, falling back to `MyGame #2` when unnamed) and resize the tab strip dynamically as task names appear (severity 3).
- [3] Saved pinned session became a blank tab after log rotation or history clear - `overlay.py` (`Board.front`), `app.py` (`_reconcile_project_sessions`) - stale missing pins now fall back cleanly to the live/latest session without polluting `Board.feeds` (severity 3).
- [3] Multiple tabs for one project raced on `overlay.show` and history auto-exit - `overlay.py` (`show`, `_feed`), `app.py` (`Tab.focus_best_tab`) - `overlay.show` now focuses the best active tab, and pinned tabs only exit history view on new requests in their own session (severity 3).
- [3] Pinning a session from the menu was not saved immediately - `app.py` (`Tab.session_changed`) - now persists `open_tabs` right away and tracks manual pins so the app does not override an intentionally pinned historical session (severity 3).
- [3] Phone companion only sent the first tab of a project - `app.py` (`companion_tabs`) - now selects the most active tab per project so a stopped Tab 1 never hides a running Tab 2 (severity 3).
- [2] Standalone overlay hid the Agent session switcher - `overlay.py` (`_menu`) - now shown in standalone windows too, ordered running first then waiting then stopped/idle (severity 2).
- [2] Delayed permission notice could log a duplicate wait across concurrent sessions - `uak.py` (`notice_line`) - now filters `_last_log_line` by `call.session` (severity 2).

### Still open
See `OPEN_BUGS.md`.

## 10.44

Fixes the glitchy duplicate loading bar in the overlay window so there is one smooth loading bar at the top under the headline.

What generated projects get that differs from 10.43: updated `AgentKit/tools/overlay.py` (fixes `sweep()` closure variable capture in `_draw_body`) and 10.44 version strings. Neither plugin's code changed: no rebuild is needed after this update. What an existing project must do: click "Update AgentKit to 10.44" in the app (or run the new setup file once).

### Fixed
- [3] Glitchy loading bar at the top and a second glitchy bar between docked panels - `overlay.py` (`Overlay._draw_body`) - the panel layout loop reused the local variable `y0` captured by the `sweep()` animation closure, causing full redraws to flash the bar at the top while 30 fps animation frames drew it between the Actions and Team/Files boxes; `rule_y` is now bound by value in `sweep()` and never overwritten (severity 3).

### Still open
See `OPEN_BUGS.md`.

## 10.43

Adds drag-and-dock overlay layouts with moveable borders and named presets, themed dark borders on Plan and File Inspect windows, multiple concurrent tabs for the same project, a remembered Home filter and drag-to-reorder project list, and fixes missing Antigravity file diffs.

What generated projects get that differs from 10.42: updated `AgentKit/tools/uak.py` (Antigravity `write_file`/`edit_file` diff capture, `rootConversationId` grouping, non-Claude shell session attribution, session-scoped wait tracking), updated `AgentKit/tools/overlay.py` (full docking layout engine, moveable borders, saved layouts, themed frameless Plan/File Inspect popups, per-tab session pinning, session-scoped file diffs), and 10.43 version strings. Neither plugin's code changed: no rebuild is needed after this update. What an existing project must do: click "Update AgentKit to 10.43" in the app (or run the new setup file once).

### Added
- **Dockable overlay sections, moveable borders, and saved layouts (`overlay.py`, `app.py`):** drag **Actions**, **Team**, or **Files** headers onto the left, right, top, bottom, or center of another section to split or swap layouts; sections expand to fill the area they are placed in (and remaining sections fill the space when another is folded or hidden); drag the borders between sections to resize; right-click > **Layout** to **Save layout as...** (custom name), switch or delete saved layouts, or **Reset to default**. Layouts are shared across all projects in the app's `settings.json`.
- **Themed Plan and File Inspect windows (`overlay.py`):** both popups now match the main overlay's frameless dark border (`LINE`), dark draggable title bar with close button, bottom-right resize grip, and dark scrollbars (`_DarkScroll`) instead of white native OS frames and scrollbars.
- **Multiple tabs for the same project (`app.py`, `overlay.py`, `uak.py`):** open extra overlay tabs for the same project via the **+** button on the tab strip, right-clicking a tab (**New tab for ...**), overlay right-click (**New tab for this project**), or Home **More...** > **Open another overlay tab**; a second concurrent active agent session on the same project also opens a new pinned tab automatically (respecting manual dismissal and **Open a project's overlay by itself**). Tabs of the same project share one `overlay.lock`, number themselves `#1`/`#2`, let you pin any tab to a specific session (**Agent session** menu), and attribute `uak now`/`report`/`start`/`build`/`test` lines across non-Claude hooked hosts via `AgentKit/.local/shell-sessions.json`.
- **Home screen filter and drag-to-reorder (`app.py`):** toggle **Hide not set up** to filter out projects without AgentKit, and drag project cards into your own order. Both preferences are remembered across restarts in `settings.json`.

### Fixed
- [4] Inspecting file changes in Antigravity showed "No kept changes for this file in this task" (`uak.py` `change_records`, `HookCall`, `overlay.py` `read_changes`) - Antigravity's `write_file` (`Path`, `Content`, `Append`) and `edit_file` (`Path`, `Target`, `Replacement`) argument names were missed by the case-sensitive diff recorder; `change_records()` now handles all Antigravity and casing variants (including `Append`), and `read_changes()` tolerates path case differences and filters by session (severity 4).

### Still open
See `OPEN_BUGS.md`.

## 10.42

Standardizes the formats for git commits and pull requests, Plastic SCM / Unity Version Control checkins, and approval plans (matching the Perforce submission format from 10.41 and `uak.py`'s overlay plan parser).

What generated projects get that differs from 10.41: updated `AgentKit/rules/vcs-git.md` (git projects), `AgentKit/rules/vcs-plastic.md` (Plastic projects), `AgentKit/roles/director.md` (and Director adapter files), `AgentKit/rules/reporting.md`, `AgentKit/tools/digest.md`, `AGENTS.md` (git/Plastic Essentials line), and 10.42 version strings. Neither plugin's code changed: no rebuild is needed after this update. What an existing project must do: click "Update AgentKit to 10.42" in the app (or run the new setup file once).

### Added
- **Git commit and pull request formats (`rules/vcs-git.md`, `roles/director.md`, `tools/digest.md`):** standardized plain, team-facing commit messages (imperative subject line, blank line, `What:` bullets, `How verified:` bullets, saved via `AgentKit/.local/commit.txt`) and pull request descriptions (`## Summary`, `## What`, `## How verified`, optional `## Notes for reviewers`), with no AI, agent, AgentKit, role, user, or `Co-Authored-By:` attribution lines.
- **Plastic SCM checkin and merge request format (`rules/vcs-plastic.md`, `roles/director.md`, `tools/digest.md`):** standardized plain, team-facing checkin comments and merge request descriptions matching Perforce (summary line, `What:` bullets, `How verified:` bullets, plain ASCII `- ` dashes, saved via `AgentKit/.local/checkin.txt` for `-commentsfile=`), with no AI, agent, AgentKit, role, or user mentions.
- **Plan format for approval (`roles/director.md`, `rules/reporting.md`):** fixed Markdown template (`# Plan:`, `## Goal`, `## Steps`, `## Affected (not changed)`, `## Verification`, optional `## Risks and decisions`, and `## Revision notes` for revisions) aligned with `uak.py`'s `plan_steps()` and `plan_to_report()` overlay parsers, verified by `t_vcs_and_plan_formats` in `tools/test54_r3tx.py`.

### Still open
See `OPEN_BUGS.md`.

## 10.41

Merges the full `dev/` audit pass (fixing every rating 5, 4, and 3 issue across runtime, setup, plugins, installer, tools, and docs), adds the Perforce submission description formatting rule, and adopts the standing `+0.01` per-merge two-decimal versioning rule.

What generated projects get that differs from 10.4: updated `AgentKit/tools/uak.py` and `overlay.py` (hook hardening, `uak backup --restore` label fix, clean Perforce changelist descriptions, project-rules session-start summary), updated rules/roles/skills (Perforce submission description format, Live Coding and `AgentKitGraph` accuracy, Kit Doctor/Director project-rules awareness, report scratch path), updated `AgentKitBridge` and `AgentKitGraph` plugin sources, and 10.41 version strings. What an existing project must do: click "Update AgentKit to 10.41" in the app (or run the new setup file once). Projects with the opt-in `AgentKitGraph` C++ plugin should close the editor and run `uak build` then `uak graph-selftest` once after updating.

### Added
- **Perforce submission description format:** `AgentKit/rules/vcs-perforce.md`, `AgentKit/roles/director.md`, `AgentKit/skills/uak-task/SKILL.md`, and `AGENTS.md` now define a plain, team-facing changelist description layout (brief summary line, indented `What:` bullets, indented `How verified:` bullets, ASCII `- ` dashes, no mention of AI/agents/AgentKit/roles/user). `uak cl` no longer appends AgentKit boilerplate to new changelist descriptions.
- **Standing `+0.01` merge-to-`main` versioning rule:** every merge to `main` bumps the version by `+0.01` with two decimal places (`10.41`, `10.50`, `11.00`, `11.01`), enforced in `tools/bundle.py` and `tools/package.sh` (with `--owner-approved-bump` for larger minor bumps and `--owner-approved-major` for `X.00` major bumps), and documented in root `AGENTS.md`, `.agents/rules/development-rules.md`, `dev/AGENTS.md`, `dev/MAINTAINING.md`, and `docs/CONTRIBUTING.md`.
- **Developer documentation & repository hygiene:** added root `.gitignore`, root `AGENTS.md` / `CLAUDE.md`, `docs/ARCHITECTURE.md`, `docs/CONTRIBUTING.md`, `dev/HISTORY.md` (archiving 5.x–10.3 maintainer notes), and `libegl1` in `.agents/environment.json`.

### Fixed
- [5] Running tests in a fresh git checkout failed and wrote temporary files into `.git` (`dev/tools/testpaths.py` now defaults its scratch folder outside any enclosing `.git` repo) (severity 5).
- [4] Agents could overwrite setup launchers (`AgentKit/agentkit`, `agentkit.cmd`, `ue_agentkit_setup.cmd`) without asking; `uak.py` now denies edit and shell writes to setup launchers (severity 4).
- [4] Fresh CLI-only setups without an existing app folder left default rules unsealed so hand edits immediately loosened checks; `cli.py` (`seal_new_rules`) now creates `app_home()` and seals rules on every OS (severity 4).
- [4] Goose plugin hook configs, `~/.qwen`/`~/.factory`/`~/.config/goose`, `apply_patch` `Move to`, and `ue_graph_compile(save=true)` had hook policy gaps; all are now guarded in `uak.py` (severity 4).
- [4] Windows installer (`installer.nsi`) deleted `runtime` and `app` in any chosen folder; deletions are now guarded on AgentKit-owned markers, and `launcher.c` bounds-checks paths and command lengths; `build_installer.sh` avoids C octal errors on leading-zero two-decimal minor versions (severity 4).
- [4] `run_setup.sh` and `package.sh` allowed outputs inside a git checkout and skipped previous-release checks in `dev/`; both refuse `.git` targets and fall back to `../releases/ue_agentkit_setup.cmd` (severity 4).
- [3] A typo in `--agents` silently dropped agents and hooks; explicit unknown agent IDs now abort with an error while stale saved IDs still warn and filter (`cli.py`) (severity 3).
- [3] `state.version_tuple` compared integer tuples instead of decimal ordering; aligned with decimal ordering across setup, app, and updater (`state.py`) (severity 3).
- [3] Hook detection missed `f="..."` lines, Codex `commandWindows`, Qwen `disableAllHooks`, and Goose `disabledPlugins`, and `uak doctor` crashed on Qwen Code projects when reading `.qwen/settings.json` (`writer.py`, `generate.py`, `uak.py`) (severity 3).
- [3] `loads_jsonc` could strip commas inside string literals, `AgentKitBridge` had coercion/UTF-16/line-cap issues, and `AgentKitGraphLibrary` mutated graphs before full validation (`util.py`, `agentkit_bridge`, `AgentKitGraphLibrary.cpp`) (severity 3).
- [3] `uak backup --restore` showed "Saving a backup copy" in status/overlay; session-start and agent texts ignored per-project rule switches, claimed Live Coding worked without an editor link, omitted `AgentKitGraph`, and pointed `/report` at the system temp folder (`uak.py`, `overlay.py`, rules/roles/skills) (severity 3).
- [3] Full test run from a path with spaces omitted `art/` and `installer/` (`run_tests.sh`), test fixtures contained non-placeholder workspace names (`test_60.py`, `fakep4_state.py`), and `QUICKSTART.md` / `README.md` / `OPEN_BUGS.md` / `MAINTAINING.md` had stale or buried sections (severity 3).

### Still open
See `OPEN_BUGS.md`.

## 10.4

The owner, asked how the old setup files (which held the PC name) should leave GitHub: "You recreate the repo", and, of the new repository's name: "Keep name ue-agentkit".

What generated projects get that differs from 10.3: the version strings. What an existing project must do: click "Update AgentKit to 10.4" in the app (or run the new setup file once). What the owner of an installed app must do: install `UE_AgentKit_Setup_10.4.exe` by hand once.

### Changed
- The app's updates come from https://github.com/joshua-woloszyn/ue-agentkit (`updates.py` `REPO`; the repository's name had a dash at its end until 10.3). An app of 10.3 or older asks the old address and finds nothing there.
- For whoever changes the kit (`AGENTS.md`, `MAINTAINING.md`): the owner's standing rule, "for all large file group checks or reviews any suggested actions, bug reports, or other suggestions made by the agent are grouped in a 1-5 rating where 5 is the most intense suggestion/bug issues/highest priority, and 1 is cosmetic/ low priority".

## 10.3

The owner: "Do a adversarial code review, send me the bugs list before fixing anything", then, to the list: "Fix 3 on up". Two independent reviews of 10.2 (the hook; the app, setup and docs) and the maintainer's own attacks; every finding rated 3 or more is fixed.

What generated projects get that differs from 10.2: a changed `AgentKit/tools/uak.py` (the hook, `uak rules`, `uak doctor`), the version strings, and for a NEW project other words in the 16 starter files and `AgentKit/custom/README.md` (an existing project keeps its own). What an existing project must do: click "Update AgentKit to 10.3" in the app (or run the new setup file once). Outside the project: the app's folder gets `rules/<project>.json`, the accepted copy of the project's rules.

### Fixed
- [5] The wall round the rule files was passed by commands the hook's reading found no write in (`find | xargs sed -i`, `perl -pi`, `python -c`, a patch after `cd`, a hard link, `git mv`, `dd`, `unzip`, a script in the editor). Now: the accepted copy outside the project (`effective_rules`: the stricter of the files and the copy), `named_decisions` / `named_editor_decisions` (a call that names the rule files and does not only read is refused), the patch folder (`cd`, `-d`, `--directory`, `-C`), `uak rules --accept` (refused to agents, and it wants a terminal), the same check for what the hooks stand on (`hooks_stand_on`: `AgentKit/tools/`, the Python they start with, the agents' hook settings; this hole was older than 10.2), a place a variable of the line holds, a line that makes a link and then writes (asked), a note after the tool call that changed the files, Accept / Undo on the page.
- [4] Never-touch did not hold in the editor link (`named_editor_decisions`).
- [4] "Outside project" off let edit tools change agent programs' own settings (`_classify_stock`: "Agent hook settings").
- [4] A slip in a hand-edited `hooks.json` dropped all four lists without a word (`_rule_json`, `_custom_lists`; an unreadable file puts each change to the human; setup names it).
- [3] A wildcard never-touch entry made every folder of more than 4000 files undeletable (`custom_path_holds`).
- [3] Never-touch and ask-first did not hold for git and Perforce commands, `tar -x`, `unzip`, `chmod` (`named_decisions`).
- [3] `uak backup --restore` put an older copy over a never-touch asset.
- [3] Entries that could never match were accepted and shown as saved: a leading `/`, `/Game/...`, a doubled `/`, `[ ]`, more than 200 entries (`custom_path_pattern`; the page and `uak doctor` name entries that fit nothing; 2000 entries are read).
- [3] A never-run entry refused lines that only held its words (`cat rm.txt`, a commit message) and missed the same command with a word in between (`custom_command_entry`, `custom_command_fits`).
- [3] "Version control" off left `rm -rf AgentKit/.local` unasked; moving that folder was never asked.
- [3] In a project without hooks the page and `uak doctor` presented the rules as in force.
- [3] The page could not save rule files that Perforce holds read-only, and wrote past Perforce on Linux (`hookrules.make_writable`, `_write`).
- [3] A failed save was shown cut off, and "All off..." could change some files and not others (`set_switches`).
- [3] The update's line and "Check for updates" showed nothing while the rules page, a setup or a check-up was open (`_bar`, `show_update`).
- [3] The owner's PC name stood in the maintainer notes and a code comment inside the setup file (made-up names since 10.3).

### Also changed by these fixes
- A deeply nested rule file is no crash any more (it was rated 2).
- `uak doctor`: "1 of 15 checks is switched off"; a note when Strict delegation is switched off in a strict project.

### Still open
- The findings rated 1 and 2: `OPEN_BUGS.md`.

## 10.2

The owner: "is there a way to add customizability with hooks? like a way to set per project what directories it can never touch, or specific actions it can never do? rather than having that be stock", then "do 2" (a page in the app), "the option to turn on or off ALL hooks, with a brief description of what they enforce, and a warning if they are ones that should probably be kept on. take the name of the hook from its file name", "an option to set it to never auto open", and "the check for updates on startup doesnt seem to work". Asked, the owner chose one switch per safety rule and one auto-open switch for all projects.

What generated projects get that differs from 10.1: a new folder `AgentKit/custom/hooks/` with 15 switch files, a new file `AgentKit/custom/hooks.json` (both created once and then the owner's), a changed `AgentKit/tools/uak.py`, and the version strings (`AgentKit/custom/README.md` has a new paragraph only where the file did not exist yet). What an existing project must do: click "Update AgentKit to 10.2" in the app (or run the new setup file once). Until then the project's hooks read no project rules and the app's Project rules page says so.

### Added
- The app: **More...**, **Project rules**: the owner's four lists (never touch, ask me first, never run, ask before running) with Add and Remove, and one On/Off switch per stock check with what it enforces and a keep-on warning; **All on**, **All off...**. `src/agentkit/hookrules.py`; `app.py` `RulesPage`.
- The hook: `AgentKit/custom/hooks/<name>.json` switches every stock rule (15: binary-assets, delete-project-files, bulk-delete, version-control, engine-files, build-and-saved-folders, outside-project, project-settings-files, mcp-servers, agent-hook-settings, kit-files, snapshots, unreadable-changes, strict-delegation, role-limits). `AgentKit/custom/hooks.json` adds the owner's own paths and commands, for every caller.
- The one check without a switch: no agent changes `AgentKit/custom/hooks/` or `AgentKit/custom/hooks.json` (edit tool, redirect, sed, wildcard, delete, move; also unnamed targets).
- `uak doctor`: "project rules" (which checks are off; a warning for the ones that should stay on; unreadable files) and "your own rules".
- The app's corner menu: "Open a project's overlay by itself when an agent starts: on/off" (settings.json `auto_open`; the hook reads it at a session's start).

### Changed
- The app's update check at start asks at every start (it was once a day at most), tries a failed check again twice, counts only an answered check as checked, and shows a newer version as a dot on the menu button and the menu's first line (it stood only on the home page).
- A shell command with `AgentKit/` as a whole as its target is put to the human (it holds the rules folder).

### Not covered
- Agents without hooks; reading of never-touch files; other spellings of a never-run command. Nothing here was run on real Windows or with a real agent program.

## 10.1

The owner, on a patch whose files the hook cannot read: "is there a way to audit it before asking ... ?", then, to the three ways offered (read more forms, open the patch file, send it back to the agent first): "yeah then push to git".

What generated projects get that differs from 10.0: a changed `AgentKit/tools/uak.py` (the hook) and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 10.1" in the app.

### Changed
- `patch_targets`: a patch written as a diff is read (`--- a/F` / `+++ b/F`, `diff --git`, `rename from` / `rename to`, `Index:`; `+++ /dev/null` is a delete), next to the envelope form (`*** Update File:`). The patch tools of every agent use it (`HookCall`), whatever the argument is called.
- `shell_runs_patch` / `shell_patch_targets`: a shell line that applies a patch (`apply_patch`, `patch`, `git apply`, `git am`; not `--check`, `--stat`, `--dry-run`, not `git stash apply`) is judged by the files of its patch: the patch in the line, or the patch FILE the line names, which the hook opens (up to 4 MB; `patch -pN` takes N folders off). Until 10.0 `git apply file` and `patch < file` were not checked at all.
- `_patch_unreadable`: a patch whose files still cannot be read is sent back to the agent (a deny that says how to send it) `PATCH_BOUNCES` (2) times per session in 15 minutes (`AgentKit/.local/patch-bounces.json`); then the human is asked (10.0: asked at once for four agents, and let through for the others' patch tools).
- A file a patch deletes or moves away is asked about as that delete or move is.
- `tools/test_60.py`: H101-1 to H101-6; H99-50 says what 10.1 does.

Not tested: inside the agent programs (made-up calls in their forms; real patch files).

## 10.0

The owner: "Is there any way to make there be a companion app that shows what the overlay shows? Including the plans, it just needs to see connected sessions. For now this can just be an iOS app. This can be v10 and experimental". A major version by the owner's word; nothing breaks: a 9.x project updates as before.

What generated projects get that differs from 9.91: the version strings only. The companion is part of the app (the Windows installer), not of a project's files. What an existing project must do: nothing for the companion; the usual update for the version.

### Added (experimental)
- The phone companion (`src/agentkit/companion.py`, `app.py`): the app serves one page on the local network that shows what its open project tabs show (the headline with who, what and why; the request; the plan's steps; the latest actions; the team; the files; the last build and test; the report), for every session at work in a tab. The iPhone opens it in Safari and "Add to Home Screen" makes it an app of its own. Not an App Store app (that needs a Mac, Xcode and an Apple developer account).
- Off by default; the corner menu's "Phone companion (experimental)" opens its window: Switch on / off, the address as a QR code (made by the app itself: `qr_matrix`, byte mode, level M, versions 1 to 9) and as text, "New code".
- How it is kept safe: the picture needs a 128-bit random pairing code (in the address; compared in constant time; a wrong one costs 0.3 s); the server answers GET only and serves no file; the page writes every text as text (never as HTML) and may load nothing from elsewhere (Content-Security-Policy); answers are never cached. It is plain HTTP: the window says so.
- The picture is made in the window's own thread (`App._companion`: every second while a phone asks, else every ten) and handed to the server's threads as bytes (`Hub.publish`): no Tk object is touched from another thread.
- Away from home (the owner, after the first build: "I want to get it running in not local WiFi"): the window asks where the phone will be and gives it the address for that: the local network's; this PC's address in the owner's Tailscale network (found with `tailscale status --json`, in a thread of its own; steps to install it when it is not there); or an address the owner types (a tunnel's https address, a name of their own: `normalize_base`; a plain http address on the internet gets a warning). The server is the same in all three. A phone that names the mark of the picture it has (`tag`) gets a few bytes back until the picture changes (mobile data).
- "Set up Tailscale on this PC" (the owner: "an auto install feature so I don't need to do anything on the pc"): `companion.TailscaleSetup`, in a thread of its own: `winget install --id Tailscale.Tailscale --exact --source winget --silent --accept-package-agreements --accept-source-agreements` (Windows downloads Tailscale's installer and checks its SHA-256 against the package list), then `tailscale up`, the sign-in page it names opened in the browser (https only, once), and a wait on `tailscale status --json` until the PC is "Running"; the window then shows the code by itself. What stays with the owner: Windows' permission question and the sign-in. Where winget is missing or refuses, Tailscale's download page is opened and the window says so.
- `tools/test_90_app.py`: P100-1 to P100-13.

Not tested: on a real iPhone (the page was looked at in Chromium at an iPhone's screen size); on Windows, with the Windows Firewall's question; Safari's "Add to Home Screen" (the page has the tags iOS documents for it); with a real Tailscale network, a real winget or a real tunnel (stand-in programs gave their documented answers: the winget package's id and scope from microsoft/winget-pkgs, the sign-in line and the status fields from Tailscale's source).

Not built: a hosted relay (reaching the PC with nothing installed on either side needs a server on the internet).

## 9.91

The owner: "When I had Claude make a plan and then revise it for me, a bunch of random directions got put in the plan that shouldn't have in the overlay, is there a way to fix this?"

What generated projects get that differs from 9.9: a changed `AgentKit/tools/uak.py` (how a plan's steps are read), one shorter line in `AGENTS.md`, and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.91" in the app.

### Fixed
- `plan_steps` (the PLAN box, and "What I will do and why" of the planned report): a revised plan's notes were taken for its steps. Reproduced with plans in the shapes an agent writes after a revision: a numbered "Changes from the previous plan" (or "Your feedback", "Decisions") above steps written as bullets gave the numbered list, because the kind of list was chosen before the section, and because "Changes ..." and "... plan" count as names of a step section. Now the section is chosen first (a section named for the steps, with whatever list it has; then any section about the work; a section about the plan only when nothing else has a list); `_PLAN_SKIP_RX` knows the sections a revision adds (revision, feedback, addressed, changes from/since, what changed, decisions, requirements, constraints, instructions, directions, rules, "do not" ...); a section below such a heading counts as one too; the plan's own title (its only first-level heading) is never read as a section name.
- `plan_to_report`: a file named in a line that says to leave it alone (`_PLAN_HANDS_OFF_RX`: "Do not touch ...", "Leave ... alone", "Keep ... as it is") is listed under "Affected (not changed, checked)", not as "will edit".
- `AGENTS.md`: the `uak check` line reads "checks" (it read "more checks"): with the version number one character longer, the root text no longer fitted its size limit for one mix of agents, and setup then lists the specialists by name only.
- `tools/test_60.py`: H991-1 to H991-4 (they fail on 9.9).

Not tested: with a real Claude Code session on Windows (the hook was run with ExitPlanMode calls in Claude Code's form). The exact plan the owner saw was not available; the fix covers the shapes reproduced here.

## 9.9

The owner, on the list of researched additions: "Do 1-4 then do a adversarial review and bug fix run of anything 2 and over before pausing to let me decide on next actions". Items 1 to 4: safety hooks for more agents; code checks without opening the editor; asset checks (report only); test results as a file.

What generated projects get that differs from 9.8: a changed `AgentKit/tools/uak.py` (the new agents' hook forms, `uak check`, `uak test --last`), hook files for Codex (`.codex/hooks.json`), Qwen Code (`.qwen/settings.json`), Factory Droid (`.factory/hooks.json`) and Goose (`.agents/plugins/ue-agentkit/`) where those agents are chosen, a few new lines in `AGENTS.md`, the `uak-test`, `uak-build` and `uak-asset-audit` skills and the QA and code reviewer roles, and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.9" in the app.

### Added
- Hooks for OpenAI Codex, Qwen Code (a new agent in setup's list), Factory Droid and Goose, each in the form its own documentation gives (`adapters.py`: the four `hooks` entries, format "goose" for Goose's project plugin, `command_windows` and `inner_quote` for Codex; `uak.py`: four `HOOK_AGENTS` entries, the `answer` shape, `name_subagent` for Qwen Code, `change_from_patch` for patches given as text). A host that cannot ask from a hook (Codex, Goose) gets a deny with the way on: ask the human in chat, then the `UAK_HUMAN_OK=1` prefix. `uak doctor` and `uak status` read the four hook files.
- `uak check headers | includes | analyze`: UnrealBuildTool's header-tool mode (Epic's documented form, target and project in one argument, `-WarningsAsErrors -NoOutput -NoLog`), a compile with `-DisableUnity -NoPCH -NoSharedPCH -NoLink`, and `-StaticAnalyzer=<Default|VisualCpp|Clang> -DisableUnity -NoLink`. The output is read into issues (file, line, severity, code, message; the project's files apart from the engine's).
- `uak check assets`: the Data Validation commandlet in a headless editor with a Saved/ folder of its own; `uak check refs [ASSET] [--path]`: redirectors and references to packages that are not in the asset registry, through editor Python (in the open editor over the bridge link, else headless). Both only read.
- Every check writes `AgentKit/.local/checks/last-<kind>.json`; `uak check --last [kind]`; the run folders are pruned to the newest twelve. Read-only roles may run `uak check`.
- `AgentKit/.local/last-test.json` after every `uak test` (headless, in the open editor over the bridge, through Epic's toolset), in one shape; `uak test --last [--json]` prints it, exits 0 only when that run passed, and says when files changed after it.
- `tools/test_60.py`: H99-1 to H99-35 (H99-36 to H99-60: the review's findings, below).

### Changed
- Texts that count the agents with hooks say nine and name them. `REPORTING_AGENTS` and `_hook_settings_files` include the four new ones; `MCP_CLIENT_FILES` has Qwen Code's file.
- `tools/test_60.py`, G-2: the agent without hooks in those checks is OpenCode (it was Codex, which has hooks now).

### Fixed before release (two adversarial reviews, every finding rated 2 or higher: 36)
- Results: `mark_test_started` / `_check_started` write "started, did not finish" before a run, and the error of a run that broke is written over it, so `--last` never shows an older run's OK; `last_test_doc` says ok only for a run known to have passed (a test left "in process" or "not run" fails the run; unreadable counts of the native link are "unknown"); `read_last_test` / `read_check` accept only files this kit wrote; `files_changed_after` (the files' own times under Source/, Plugins/, Config/, Content/) replaces the kept-changes count, `uak test --last --fresh`.
- `uak check`: a run folder younger than 12 hours is never pruned and an unreadable log fails the check; analyzer findings are carried (`checks/analyze-findings.json`) until their file changes or is compiled again; relative file names are resolved against Engine/Source and paths are compared after `realpath`; any error line fails a check; a source-built engine gets `-Module=` for the project's modules; `-WaitMutex` for the header tool; options of another check are refused; PVS-Studio is no longer a choice; only errors and the project's lines are echoed; `check assets` adds `-stdout -FullStdOutLogOutput`, reads the run's own log file too, and reads the validation's closing lines ("Files Checked: N, Passed, Failed"); `check refs` fails on an empty scope, keeps a one-asset look in `last-refs-asset.json`, and reads a redirector to nothing as broken.
- Hooks: patch markers with spaces in front are read, a patch tool whose files cannot be read asks (denies where the host cannot ask), `apply_patch` inside a shell line is judged; Goose's `<extension>__<tool>` names are MCP tools; Qwen Code's subagent names are lines in `AgentKit/.local/subagent-names.jsonl` and a known non-specialist name is refused under strict delegation; `.codex/hooks.json`, `.factory/hooks.json`, `.factory/settings.json`, `.qwen/settings.json` and `.config/goose/settings.json` are protected files; the `sh` lines end with 0 when the launcher is missing; Factory Droid and Goose get project-folder copies; Codex's SessionEnd timeout is 3; `qwen mcp add` asks; `notebook_edit`; `uak doctor` reads Qwen Code's `disableAllHooks` and Goose's `disabledPlugins`, names the start folders, and warns on Windows without `sh`; the texts no longer tell a Goose session that no hooks ran.
- `tools/test_60.py`: H99-36 to H99-60.

Open, rated 1: `uak check refs` leaves its script in `AgentKit/.local/tmp/`; "N error line(s)" counts lines, not assets; a few harmless parser oddities.

Not built: hooks for OpenCode, Kilo Code, Amp and Cline (each needs a plugin; their documentation sites could not be read from the build environment, so their plugin folders are not confirmed).

Not tested: inside Codex, Qwen Code, Factory Droid or Goose (their hook lines were run with made-up payloads in each agent's documented form); `uak check` with a real UnrealBuildTool or editor (a stand-in engine answered; `-NoLink` is not confirmed by Epic's pages); `uak check refs` against a real asset registry (a stand-in `unreal` module); Codex's `commandWindows` line on Windows.

## 9.8

The owner: "make it so that when you hover over files in the overview window, you can click to see exactly what changed in each file along with the description of why it was changed (the same what and why) it can look similar to the code changes shown in the claude app. push this as 9.8".

What generated projects get that differs from 9.7: a changed `AgentKit/tools/uak.py` (the hook keeps what each edit changes) and `AgentKit/tools/overlay.py` (the window that shows it), and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.8" in the app; changes are kept from then on.

### Added
- `uak hook` keeps what each edit an agent's edit tool makes is about to change: one line per edited file in `AgentKit/.local/changes.jsonl`, under the same time as the action's line in the activity log: the lines taken out and put in with the file's line numbers and three lines around them (from the tool's own input: the old and the new text, a list of such edits, or the whole new file compared with the file as it is). At most 400 lines of 240 characters per change; a file that is not text says so; the file is rotated at 6 MB (one older file is kept). Nothing is kept when the project has no overlay, and nothing for a refused edit. An edit is never held up or refused for it.
- The overlay's Files box: a click on a changed file's square opens a window with that file's changes in the task on view, oldest first, each with its action's who, time, what and why, removed lines red, added lines green. The square's tooltip and the box's help say so.
- Deleting history (`uak overlay --clear-history`, `--delete-task`, the window's menu) deletes the kept changes of those tasks; the two files are among those a helper may not write.
- `tools/test_60.py`: H98-1 to H98-6.

Not tested: with a real agent session on Windows (the hook was run with made-up Edit and Write calls in Claude Code's form; other agents' edit tools are read by their argument names and show "no kept changes" where those are not known).

## 9.7

The owner, told that the maintainer's session may not make GitHub release pages and offered three ways on: "Do this all yourself, and do B" (B: the installer is kept in the repository itself and the app reads it from there).

What generated projects get that differs from 9.6: the version strings only. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.7" in the app.

### Changed
- The app's updates come from the repository's own files: `releases/latest.json` on the main branch of joshua-woloszyn/ue-agentkit- names the newest version, its installer `UE_AgentKit_Setup_<version>.exe` (in the same folder) and the installer's SHA-256 and size; the app fetches only that file from that folder and keeps it only with that checksum. 9.6 read GitHub's release pages (none was ever made); a 9.6 app sees no version published this way.
- Publishing a version is an ordinary push of `releases/` (the installer, `ue_agentkit_setup.cmd`, `latest.json`; the installer of the version before is removed) and the repository's README.
- `tools/test_90_app.py`: P96-2 and P96-3 read latest.json.

Not tested: "Update now" from end to end on a real Windows PC.

## 9.6

The owner: "How can we set it up so that it doesn't need to be downloaded on my computer each time and versions are automatically updated online so I can have it check for updates ?", then: "Leave the "update agentkit to..." as the users option to update. Here's the web address https://github.com/joshua-woloszyn/ue-agentkit-".

What generated projects get that differs from 9.5: the version strings only. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.6" in the app.

### Added
- `agentkit/updates.py` and the app's update line: the app asks GitHub for the newest release of joshua-woloszyn/ue-agentkit- (a while after its start, once a day at most, and from "Check for updates" in the corner's menu; "Check for updates at start" switches its own check off). A newer version is said on the home page; in the installed Windows app "Update now" fetches the release's `UE_AgentKit_Setup_<version>.exe` (only from that repository's release files, kept only with the SHA-256 GitHub names for it), runs it without its pages and closes; the installer starts the app again. Elsewhere, or for a release without an installer or checksum, the download page is offered. Projects are not touched: "Update AgentKit to ..." stays the human's click.
- The installer run with /S starts the app when it is done.
- Releases are published on the repository's release page: the installer and `ue_agentkit_setup.cmd` (not the maintainer's tools).
- `tools/test_90_app.py`: P96-1 to P96-5.

Not tested: "Update now" from end to end on a real Windows PC (the download, the silent install, the restart).

## 9.5

The owner: "Can you switch the open overlay and rerun when startup buttons and make it so the open overlay is the blue button and the other is not blue like it currently is, make that lower button be all under "more" rather than having the rerun agent kit setup be a separate button from "more"".

What generated projects get that differs from 9.4: the version strings only. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.5" in the app.

### Changed
- The home page's side panel: "Open overlay" is first and blue. A project that is up to date has no setup button of its own: "Run setup again (change the setup answers)" is in "More..." (it was "Change settings" there, and a second button). A project with an update waiting has "Update AgentKit to ..." under Open overlay, not blue; a project that is not set up has "Set up AgentKit" as its blue button, above Open overlay.
- `tools/test_90_app.py`: P95-1.

Not tested: on a real Windows PC.

## 9.4

The owner: "It has a big problem with crashing, especially on first open. Investigate before doing anything then propose fixes"; "Fix all these issues then do a adversarial review to catch any new issues that may have come from these fixes and report before acting on any new fixes ... When it crashes it just disappears and this has been since v9"; then: "Do everything recommended above, then do a full app code review and make sure features work as intended, and Flows well with usage of the app. Some features are missing like the option to make the app opaque when the mouse gets near (except for the top bar and then everything reappears when clicking on the top bar and it resets when the mouse leaves the window area), or the cycling of full window view, small window view, and bar only view( remove bar only view and make it only be full window view and small window view, collapsed window view of just the bar can be removed since the taskbar app displays that information), etc."

What generated projects get that differs from 9.3: a changed `AgentKit/tools/overlay.py` (a tab's two views and the app's fade, the preview's hook, the cycle collector) and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.4" in the app.

### Fixed
- The app closed itself a moment after its start, most often at the first start after an install (since 9.0): the installer asks a running app to close with a request file and left it there when no app ran; the next app read it in its first round. The installer removes its request after waiting; the app drops a request to quit that is older than its own start. (The review of the first fixes found this; the first diagnosis, "each tab makes one more manager of the taskbar button", was wrong: a tab never made one.)
- The installed app (pythonw.exe, no console) lost every error, and writing one raised a second error: the app's rounds stopped for good and a failed start closed the app without a word. Now: `app.log` in the app's folder (each start and its steps, errors, errors of window events, Python's fault handler, the C library's stderr; an error that repeats is written once and then counted; kept under 512 KB, the one before as `app.log.old`); the rounds go on after an error; each request is handled on its own; a failed start says why (a message box on Windows, in front, while the app's lock is still held).
- A tab that failed while opening kept its project's overlay.lock for the session. Closing the app goes through to the end whatever goes wrong on the way.
- The preview's hook (9.2): Python's cycle collector is off once a window is hooked and runs in the window's rounds (it could run inside the window's procedure and free a closed tab's fonts and pictures there: a Tk call in the procedure stops Python); a window is never hooked twice; before the window gets or loses its frame (minimizing with a frame) the taskbar button lets go of it first.
- The app's files are written again for a moment while Windows says the file is in use (a virus scanner).

### Changed
- The views of a project tab are Full and Small (the overlay's small view: the headline; the window is `SMALL_H` tall at the text's size); the collapsed bar (9.1 to 9.3) is gone from the app. The row (tabs, menu, the window's buttons) is there in both. A saved "bar" view reads as Small. The overlay's own window (without the app) keeps its three views.
- "Fade when the mouse is near" in the corner's menu and a tab's menu (off at first): while the pointer is over the window of a project tab, the page under the top row goes away (the window is as short as the row); a click on the top row brings it back until the pointer leaves; the home page never fades. One window cannot be faint in part, so the page goes altogether (the overlay's own window makes its body faint).
- `tools/test_90_app.py`: P94-1 to P94-6, and P90-15, P91-3, P93-1, P93-4 for the two views; `tools/test_60.py`: H94-1 to H94-5.

Not tested: on a real Windows PC.

## 9.3

The owner: "The top of the window still doesn't look like it works with the rest of the app, if anything the minimize, exit app, etc. should be on the same row as the rest of it instead of being a jarring extra row that doesn't match color".

What generated projects get that differs from 9.2: a changed `AgentKit/tools/overlay.py` (a tab's top bar leaves the row's end to the app's window buttons and moves the window) and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.3" in the app.

### Changed
- On Windows the app's window has no system frame (its title bar was a row of its own in Windows' colours). Minimize, maximize and close are drawn at the right end of the app's row, after "...", as the overlay's own top bar buttons (close red under the pointer); the collapsed bar keeps minimize and close. `UAK_APP_FRAMELESS=1` or `0` asks for it, or not, on any system; a Mac and Linux keep the system's frame.
- An empty part of the row (the strip of tabs, a tab's top bar, the collapsed bar) moves the window; a double-click there maximizes it to the screen's work area (the collapsed bar expands, as before) and back. Maximized is kept with the size before.
- A thin edge round the page (the row's colours beside the row, a hairline round the window) resizes the window from its sides, bottom and bottom corners.
- The taskbar button of the frameless window is made as the overlay window's (ButtonWin32.ensure); minimize asks it by a posted message and, where Windows did not minimize the window, gives the window a frame for the time it is away (as the overlay window does).
- `tools/test_90_app.py`: P93-1 to P93-6 (with UAK_APP_FRAMELESS=1 on a virtual screen).

Not tested: the frameless window on a real Windows PC (its taskbar button, minimizing and bringing it back, the keyboard in setup's questions, at 150 and 200 percent).

## 9.2

The owner: "after 9,1, for 9.2 add back in the "new user hints mode", and make the home screen more aesthetically pleasing, right now the scroll and project window are contrasting the rest of the apps design. if theres any way to add in the "what and why" when hovering over the icon in the task bar, add that".

What generated projects get that differs from 9.1: a changed `AgentKit/tools/overlay.py` (the taskbar preview, the help of a tab's view button and timer, "New user help" in a tab is the app's) and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.2" in the app.

### Added
- New user help for the app's own parts: the house icon, the tabs and their close buttons, the corner's menu, the project list, the details and the buttons beside it, "Add a folder...", "Refresh" and the list of folders. On at first; "New user help (explains what you point at)" in the corner's menu switches it for the window and every project tab (the overlay's own menu item does the same in a tab). A tab's view button and timer have their own help.
- The taskbar preview: on Windows the preview over the taskbar button is a picture of its own (DWM's iconic thumbnail): the project, who is working and what, why, with the colour of the work along its top. It is asked for anew when the words change; Windows' own preview stays where Windows refuses this.

### Changed
- The home page's project list is drawn in the window's colours: a card per project (status dot, name, what AgentKit says in its colour, the engine, the folder), the card under the pointer lighter, the picked one marked with the accent; the arrow keys pick, Enter or a double-click opens the overlay. A thin scroll bar of the window's colours (shown only when the cards do not fit) replaces Windows' scroll bars there, on the setup page and on the check-up page. The side panel has a hairline round it and its buttons are a shade lighter than the panel.
- `tools/test_90_app.py`: P92-1 to P92-3; `tools/test_60.py`: H92-1 to H92-7.

Not tested: the app and the taskbar preview on a real Windows PC (Windows draws the preview; this was checked with the same layout drawn on Linux).

## 9.1

The owner: "is there any way to make the top bar collapse to be a part of the tabs bar? and the tabs switch to not be there in collapsed view and instead its just the what and why, with no ability to switch tabs? make sure the color scheme matches so it looks better, also remove the extra minimize and exit window buttons since the buttons are already there. make keep on top the default with the ability to turn it off next to the see through options and such, remove the corner snapping feature all together, and remove the option to "close ue agentkit" from the options in the corner", and: "theres also no text scale or "forced text fit" options in the corner options, add those". Asked, the owner chose one collapsed bar (no small view).

What generated projects get that differs from 9.0: a changed `AgentKit/tools/overlay.py` (the top bar in a tab of the app, no snapping) and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.1" in the app.

### Changed
- The app's tabs and a project tab's top bar are one row: the house icon and the tabs over the top bar's left part, the overlay's timer, icons, chip and view button after them, the corner's menu at its right end. The home page has the same row.
- The view of the project tabs: full, or collapsed (the overlay's bar view: who is working, what and why, the timer and the button to expand), with no tabs and no menu; the small view is gone. The window is as tall as the bar while a project tab is collapsed.
- The app's window, its home and setup pages, the strip of tabs and the menus are in the overlay's colours.
- In a tab, the overlay's top bar has no minimize or close button of its own (the window's title bar has them), and its menu no "Minimize".
- Keep on top is on by default. The corner's menu: the view, Text size, Fit the text (for every tab), See-through, Keep on top; no "Snap to a corner" and no "Close UE AgentKit".
- Snapping to a corner is gone, in the app and in the overlay window (its menu entry, snapping when let go near a corner, the saved corner).
- `tools/test_90_app.py`: P91-1 to P91-3; `tools/test_60.py`: H793-2 to H793-5, H793-15 and H83-1 check that snapping is gone.

Not tested: the app on a real Windows PC (as 9.0).

## 9.0

The owner: "can we rework this project to make it into an actual application where it detects your unreal projects (or you can set an additional directory for it to check) you can select your unreal project and it gives the option to do the agentkit setup (or update, check up, etc.) or to open the agentkit overlay manually (which would be another tab of this application) where a home icon would be in the top left corner to take you back to the "project select" area. if the user happes to have multiple projects open at once it adds another tab to this application rather than adding a new window for the agentkit overlay. for this advance it to v9." Asked, the owner chose a normal window with "Keep on top", a real Windows installer, a tab that opens by itself when an agent starts working, and "Check up", "Change settings", "Clean up" and "Open in Unreal / folder" behind one "More..." button. A major version by the owner's decision ("advance it to v9"), with no breaking change: an 8.x project updates as before.

What generated projects get that differs from 8.3: a changed `AgentKit/tools/overlay.py` (it can be a tab of the app) and `AgentKit/tools/uak.py` (`uak overlay` and the session start ask the app for the project's tab when the app is installed), and the version strings. What an existing project must do: run the new setup file once, or click "Update AgentKit to 9.0" in the app.

### Added
- The UE AgentKit app (`ue_agentkit_setup.cmd --app`; on Windows `UE AgentKit.exe`): a window with a home tab (the house icon, top left) that lists the Unreal projects on the computer, from Unreal's own list of recently opened projects, the folders projects were made in (Unreal's and the Epic Games Launcher's), Documents/Unreal Projects and the folders the human adds (4 levels deep). Each project shows what AgentKit says of it: not set up, an update to 9.0, up to date.
- For the project picked: "Set up AgentKit" or "Update AgentKit to 9.0" (setup runs as a program of its own and asks its questions on the home tab), "Open overlay", and "More...": Check up (`uak doctor`), Change settings (the setup questions again), Clean up notes and memory (`uak tidy`), Open in Unreal Editor, Open the project folder.
- Each open project's overlay is a tab of the same window (its status dot on the tab); a second project working at once is a second tab, never a new window. "Keep on top", See-through, Snap to a corner and the small and bar views are the window's. The window's taskbar button shows the most urgent project.
- When an agent starts working in a project set up with 9.0, its `uak` asks the app for the project's tab (a request file in the app's folder) and starts the app when it is closed. While a tab is open the app holds the project's overlay lock, so `uak overlay`, `--stop` and older kits' `uak` reach the tab. Without the app, each project's own overlay window as before.
- The Windows installer, `UE_AgentKit_Setup_9.0.exe`: for this user only (no administrator question), into %LOCALAPPDATA%\Programs\UE AgentKit, with a Start menu and a desktop shortcut and an entry in Settings > Apps to remove it; it brings the official Python 3.13.17 for Windows with Tk (from python.org, checked against pinned checksums). `tools/build_installer.sh` builds it on Linux (NSIS, mingw-w64, msitools); `tools/installer/` holds UE AgentKit.exe's source, the NSIS script and the icon maker.
- `tools/test_90_app.py`: finding projects, the app's files and requests, uak's way to the app, setup's JSON protocol, the real window on a virtual screen (tabs, views, Keep on top, closing a tab, setup's page), and the installer build.

### Changed
- `content/runtime/overlay.py`: `Overlay(..., host=, tools_dir=)` draws in a tab of the app; what a window does goes to the app. On its own it works as before.
- `src/agentkit/gui.py`: the setup window can be a page of the app (`parent`, `on_close`) and setup can run with its questions and answers as JSON lines (`--pipe-ui`).

Not tested: the installer and the app on a real Windows PC (the installer was built and its contents checked here; Wine does not start in the build container); Unreal's settings files on a real Mac (their place is from the engine's source code); the taskbar button and the shortcuts' program id on Windows.

## 8.3

The owner: "the snap to the corners leaves a gap between the edge of the window and the edge of the screen, fix that", and: "minimizing it causes it to close, fix that one".

What generated projects get that differs from 8.2: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Fixed
- On Windows, minimizing the overlay ("–") closed it (8.2). 8.2 minimized the window with a direct Windows call (ShowWindow); during that call Windows runs Tk's window procedure, which ran the window's "taken off the screen" handler, a Python function, while Python was still inside the call, and Python stopped the program on the spot (with no console, nothing was shown). The minimize is now posted to the window as a message, which Tk handles a moment later as a click on the taskbar button; if the window is not minimized a moment later, it goes the 7.1 way. No other direct Windows call shows, hides or moves the window (severity 4).
- A window snapped to a corner stayed 8 pixels (at 100% display scaling; 12 at 150%, 16 at 200%) away from the screen's edges. It now touches the corner's two edges: the screen's, or the taskbar's where the taskbar is (severity 2).

### Changed
- A new window's first place (not snapped) keeps its small distance from the lower right corner, as before.
- `tools/test_60.py`: the group `t_83_snap_flush` (H83-1 to H83-6; H83-6 shows on a real Python and Tk that a window handler run inside a direct foreign call stops Python, and one run by Tk's loop does not); H793-2, H793-4, H793-5, H793-15 and H81-6 follow (H793-15 now also checks where the real windows are on the screen).
- Released without the full test run, by the owner's decision ("you dont need to do a full build test for this one"): the overlay's test groups and the release comparison ran.

Not tested: on a real Windows PC: "–" and the taskbar button after this fix; a snapped window against a real screen and taskbar (checked with Windows-like screen areas and with real windows on a virtual screen).

## 8.2

The owner: "Okay now completely remove the previous earlier taskbar icon dot by the clock (the 9.93 one) and make it so that the overlay always has the new taskbar icon present (make it so that that's its taskbar icon itself if possible rather than the current python icon) with the updates you put in it before. Remove the options to show or hide either of these since that will be its dock icon by default" (9.93: the 7.93 icon).

What generated projects get that differs from 8.1: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- The icon by the clock (7.93) is removed, with its right-click menu, its notifications and the overlay menu's "Hide the window", "Taskbar notifications" and "Taskbar icon". A window hidden to it starts on the screen. When an agent waits for your yes, the taskbar button flashes (since 8.1).
- The overlay window always has its own taskbar button on Windows (8.1's badge, bar, flash and hover text): no "Taskbar button" switch in the menu any more. Only when Windows refuses the button, a greyed line in the menu says why. overlay.json drops "tray", "notify", "tray_only", "button" and "strip".
- A click on the button puts the window down and brings it back, as any program's; "–" puts it down to the button without making the window anew (the button stays where it is).
- `tools/test_60.py`: the group `t_82_one_taskbar_button` (H82-1 to H82-7); `t_793_scale_snap_taskbar` and `t_81_taskbar_button` follow the removal.

### Fixed
- The overlay's taskbar button showed Python's icon (the owner: "rather than the current python icon"). The overlay now tells Windows it is a program of its own before its first window (SetCurrentProcessExplicitAppUserModelID), and gives each new window the kit's icon (WM_SETICON) before its button is made (severity 2).
- A click on the overlay's taskbar button while the window was shown did nothing: Windows minimizes on a click only a window with a minimize box, and a window without a frame has none. The button's window now has one (it shows nothing, having no frame) (severity 2).

Not tested: on a real Windows 10 and 11: the icon on the button, a click on it putting the window down and bringing it back, "–", Windows+M and Windows+D. The calls were checked against a made-up Windows in memory; Wine does not start in the build container.

## 8.1

The owner: "it looks like the taskbar strip was done in a jank way, i want it done in the official way so it integrates seamlessly. scrubbing in the replay doesnt work, right now it just drags the window, fix it". Asked how (Windows lets no program write text into the taskbar; Widgets feed announcements are the only way, a preview for packaged apps in the European Economic Area, shown when Windows decides), the owner chose the overlay's own taskbar button.

What generated projects get that differs from 8.0: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Fixed
- Dragging on the replay's bar moved the whole window instead of going through the steps. A press on the bar now goes to that step; a drag goes through the steps (the window stays put, the replay holds still meanwhile); letting go stays there, and a replay that was playing plays on (severity 3).

### Changed
- The taskbar strip (7.991, a window of its own laid on the taskbar) is replaced by the overlay window's own taskbar button, drawn by Windows (ITaskbarList3): the clock-area icon's dot as a badge, a bar (green at work, filled by the plan's steps done; yellow waiting for your yes; red stopped by a safety rule), a flash when an agent starts waiting for your yes, and the two lines as the window's name and over its preview. The window is a program of its own on the taskbar (its own group and icon, no "Pin to taskbar"). Off by default: right-click the overlay, "Taskbar button (status on the window's own taskbar button)". A window that had the strip on starts with the button.
- The window has its own icon (a dark tile with a dot and two lines) on every system; until 8.1 Tk's feather.
- `tools/test_60.py`: the groups `t_81_replay_scrub` (H81-1, H81-2) and `t_81_taskbar_button` (H81-3 to H81-9); `t_7991_taskbar_strip` and `t_80_strip_dot` now check that the strip is replaced.

Not tested: the taskbar button on a real Windows 10 and 11. The calls were checked against Windows' header files and a made-up Windows in memory; Wine does not start in the build container.

## 8.0

The owner: "Make the taskbar strip's dot look exactly like the earlier taskbar icon dot by the clock (the 7.93 one): same colours, the thin white rim, the soft highlight and the smooth edge. Right now the strip draws a plain flat circle." And: "this can be version 8". A major version by the owner's decision, with no breaking change: a 7.x project updates as before.

What generated projects get that differs from 7.991: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- The taskbar strip's dot is the clock-area icon's own picture (`tray_pixels` with `TRAY_COLORS`, mixed over the strip's background as Windows lays the icon on the taskbar), at that icon's size for the display scaling (16, 24, 32 pixels at 100, 150, 200 percent), on whole pixels; one per state. Until 7.991 a flat circle.
- `tools/test_60.py`: the group `t_80_strip_dot` (H80-1, H80-2; both fail on 7.991).

Not tested: next to the real clock-area icon on a real Windows taskbar (the picture read back from Tk is identical to the icon's).

## 7.991

The owner, with a photo of Windows' own taskbar item (an icon and two lines, "Market updates / Dow jones adva..."): "When on windows, and any other os that's compatible with this idea, can you make there be a taskbar indicator option to have the basic information displayed like this".

What generated projects get that differs from 7.99: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Added
- The taskbar strip (Windows): a dot in the state's colour and two lines (who and what, then why) on the taskbar, left of the clock area, in the taskbar's colour; a click shows the overlay window, a right-click hides the window or switches the strip off. It steps aside for full-screen programs and presentations, and is not shown on a taskbar that hides itself or stands at the side of the screen. Off by default: right-click the overlay, "Taskbar strip (status on the taskbar)". Kept in overlay.json.

### Changed
- With the strip on, the overlay window can be hidden without the taskbar icon (the strip brings it back).
- `tools/test_60.py`: the group `t_7991_taskbar_strip` (H7991-1 to H7991-4).

Not tested: the strip on a real Windows 10 and 11 taskbar (the pictures used a stand-in taskbar). Not done: a Mac menu-bar text item and Linux panel applets.

## 7.99

The owner: "the plan still doesn't seem to show in the overlay sometimes, take a look at that and fix it. also add the ability to right click and delete specific tasks from the history viewer."

What generated projects get that differs from 7.98: Claude Code's settings get `env.CLAUDE_CODE_ENABLE_TODO_TOOLS = "1"` (with the overlay on) and its PostToolUse activity hook also matches ExitPlanMode; a changed `AgentKit/tools/uak_main.py` and `AgentKit/tools/overlay.py`; the version strings. What an existing project must do: run the new setup file once, then start a new Claude Code session.

### Fixed
- The PLAN box stayed empty on newer models: Claude Code's step-list tools are off by default there; setup turns them on with the overlay on.
- The plan stayed behind when its approval cleared the context (a new session): the new session takes over the plan's steps and its planned report (a "session" line from the session-start hook, or its first news within five minutes of the approval).
- ExitPlanMode's plan under other field names, or only in its PostToolUse answer: read there too; an "approved" line carries the steps and the planned report is attached if this plan's is missing.
- A planned report's steps never reached the PLAN box: they fill it when the agent has no list of its own.
- After the log moved into the history (past 1 MB, at a new request) the window lost the agent's list: a "carry" line at the top of the new log keeps it.

### Added
- Deleting one task: right-click a task in the window's list of earlier tasks (or while one is on view), "Delete this task..."; `uak overlay --delete-task SESSION --from T0 --until T1 [--yes]`. A running task cannot be deleted; the hooks ask before an agent runs it.

### Changed
- `tools/test_60.py`: the group `t_799_plan_sessions_delete` (H799-1 to H799-7); W-1 and A71-9 follow the changes.

Not tested: a real Claude Code session on a newer model with the setting; the exact lines of an approval that clears the context (both ways are handled); deleting a task with the window open on Windows.

## 7.98

The owner: "the plan dropdown doesnt always show the plan, also make the replay an icon you can click up by where the report also is, add up to a 20x speed".

What generated projects get that differs from 7.97: a changed `AgentKit/tools/uak_main.py` and `AgentKit/tools/overlay.py`, and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Fixed
- The PLAN box: a plan written with numbered headings or "Step 1:" headings gave no steps or its Verification list (the plan is read by section now); a word from the human in the middle of the work left only the step the agent touched next (the next request still starts without the list, 6.8, but the whole unfinished list comes back when the agent goes on with it); "go ahead" after a plan dropped the plan's steps; a helper's own to-do list replaced the Director's; a crowded window dropped the box, heading and all (the heading stays, the whole list is a tooltip).
- An ExitPlanMode call without the plan's text or file: the plan file written in the last 15 minutes is read.

### Added
- The replay's icon in the top bar, left of the report's: it replays the task on view; a second click closes the replay (the earlier task's strip has no button of its own any more).
- Replay speeds 1x, 2x, 5x, 10x, 20x (until 7.97: 1x, 2x, 4x), and "Replay speed" in the right-click menu during a replay.
- The step lists of Gemini CLI (write_todos), GitHub Copilot (manage_todo_list) and Cursor (todo_write, with merge) reach the PLAN box.

### Changed
- `tools/test_60.py`: the group `t_798_plan_and_replay` (H798-1 to H798-7); A71-9, H791-10, H791-11 and Z-6f follow the changes.

Not tested: the other agents' list tools with real agents; real Claude Code plans beyond the tested formats; 20x on a slow Windows PC.

## 7.97

The owner, after the suggestions that came with 7.96: "Add your suggestions".

What generated projects get that differs from 7.96: a changed `AgentKit/tools/uak_main.py` and `AgentKit/tools/overlay.py`, a changed Director (playbook and agent files) and `uak-task` skill, and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Added
- A cleanup reminder: `uak start` adds a `Cleanup:` line, at most once a week, when a notes file is over 16 KB, 3 or more lines in the notes are said twice, Claude Code's MEMORY.md is over 12 KB, or 10 or more scratch files are older than 14 days (`--json`: "cleanup"). The Director tells the human once that they can type `/uak-cleanup` and cleans nothing unasked. `uak status` (Needs your attention) and `uak doctor` (an info line) say it every time.
- The overlay's right-click menu: "Clean up notes and memory..." (after History) runs `uak tidy --json` beside the window and shows one line per group that has something, and how to start `/uak-cleanup`. The window changes nothing.

### Changed
- `tools/test_60.py`: the group `t_797_cleanup_reminders` (H797-1 to H797-5; all fail on 7.96).

Not tested: the "Clean up" box in a real Windows window; whether a Director passes the weekly line on to the human.

## 7.96

The owner: "Can you add in a sub agent that can get called by the user to specifically clean up notes, memory, etc. it can ask for user input on how or what to cleanup giving them options. If you have any other suggestions, then let me know. For example, just wrapping this into the kit doctor?"

What generated projects get that differs from 7.95: the Housekeeper's files (`AgentKit/roles/housekeeper.md`, `AgentKit/custom/notes/housekeeper.md`, and an agent file per agent: `.claude/agents/uak-housekeeper.md`, `.codex/agents/uak-housekeeper.toml`, `.cursor/agents/`, `.gemini/agents/`, `.github/agents/` and the others), the `uak-cleanup` skill in each agent's skill folder, a changed Director and Kit Doctor, one more line in the root `AGENTS.md` specialist list, a changed `AgentKit/tools/uak_main.py` and the version strings. What an existing project must do: run the new setup file once.

### Added
- `uak tidy` (`--json`): what can be cleaned up, how large and old it is, what it found (lines said twice, a notes file over 16 KB, a MEMORY.md too long for Claude Code to load whole, scratch files older than 14 days, `.agentkit-new` copies) and who cleans each. It changes nothing; every role may run it.
- The `uak-cleanup` skill (`/uak-cleanup` in Claude Code): the main session surveys with `uak tidy`, asks the human what to clean and how (Claude Code's question form with several choices; a numbered list elsewhere), briefs the Housekeeper, runs the kit-record commands itself after the human's yes, and reports what changed and how to undo it. The main session asks because a subagent cannot: Claude Code gives subagents no question tool.
- The Housekeeper (`uak-housekeeper`), a specialist that cleans only what the human chose: merges repeated lines, lists lines that may be out of date and removes them only when the human agreed, keeps `MEMORY.md` a short index, deletes chosen scratch files and `.agentkit-new` copies; `uak backup` first. Called without choices, it only lists the options.
- The hooks keep the Housekeeper to the notes, the agents' memory, `AgentKit/.local/scratch/` and `.agentkit-new` copies: no game files, generated files, custom roles or rules, editor or other MCP tools, scripts or version-control changes; deletes only by name (no wildcard, variable, search, whole folder or whole notes file); `uak backup FILE` only for its files; the kit's records (touched log, overlay history, hand-off items) are the Director's.

### Changed
- The Kit Doctor stays read-only: it may run `uak tidy` and points to `/uak-cleanup` when notes are long, repeat themselves or disagree.
- The Director routes cleanup to the Housekeeper and follows the `uak-cleanup` skill when the human asks to clean up.
- `tools/test_60.py`: the group `t_796_housekeeper` (H796-1 to H796-4; H796-1 to H796-3 fail on 7.95).

Not tested: a real Claude Code session running `/uak-cleanup`; Claude Code's memory folder name on a real Windows PC; the Housekeeper in agents whose hooks do not name the subagent (there only its playbook holds it).

## 7.95

The owner: "For some reason in the overlay, some of these sub-agents sometimes lose their labels. It might have to do with minimizing the window, but there might be another cause."

What generated projects get that differs from 7.94: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Fixed
- The overlay's TEAM box: from a third row of badges on (more than ten in the team, helpers the hooks saw included) the last row's names were cut off below the box and names ran into the next row; with more than about fifteen no names were shown at all. Rows are now as tall as a badge and its name need (a smaller size when that fits them all); what still does not fit is counted in the last place ("+N more", named in its tooltip); every badge's tooltip says who it is and what it did in the task.
- The full view came back at its first height after the small view and the bar (the arrows), so a window made taller for the names lost them again: it keeps its own height now (overlay.json "full_h").

### Changed
- `tools/test_60.py`: the group `t_795_team_names` (H795-1 to H795-3; all fail on 7.94).

Not tested: the team box with a real agent's helpers on a real Windows screen (made-up teams of 9 to 29 were used).

## 7.94

The owner sent a session's report (45 questions from the hooks in one session, none of them blocking anything, about six hours of waiting) and asked whether its findings are right and whether a rule or a scratch folder in the project should prevent this, with the hooks intact.

What generated projects get that differs from 7.93: a changed `AgentKit/tools/uak_main.py`, the agent-safety rule (one line more in `AGENTS.md` and a "Scratch files" part in its details) and the version strings. What an existing project must do: run the new setup file once.

### Changed
- The hooks count Claude Code's own temp folder (its session scratchpad: `claude-<uid>` or `claude` in CLAUDE_CODE_TMPDIR or the system's temp folder, /tmp on macOS) as the agent's own data, like its plans and auto memory: a file tool writing there is no longer asked about. The rest of the temp folder still is, and so is everything around a project that lies in that folder.
- The agent-safety rule names `AgentKit/.local/scratch/` for scratch files (inside the project, never in version control, no question) and says that elsewhere outside the workspace waits for the human.
- Read-only roles: the commands inside $( ), backquotes and <( ) are judged like any other; GNU `timeout` judges the command it runs (Windows' `timeout /t` only waits); in awk a > is a file write only in a print or printf statement outside parentheses, a single | is a pipe.
- `tools/test_60.py`: the group `t_794_fewer_questions` (H794-1 to H794-4; three fail on 7.93). `tools/test_hooks58.py`: `echo $(ls Source)` now passes for a read-only role; `echo $(npm install)` is the asked example.

### Fixed
- 36 of the report's 45 questions: Claude Code's scratch scripts in its own scratchpad were asked about as writes outside the project, while a shell command writing the same file passed.
- An awk comparison (`NR>1`) was taken for a file write; `timeout` before a read-only command and a command substitution around read-only commands were always asked about.

Not tested: Claude Code's scratchpad path on a real Windows PC (the docs say `<temp>\claude\`).

## 7.93

The owner's request after 7.92: "The window size comes in 1/2 as big as it should by default, could it also have snapping options for each corner? Maybe when you right click it it gives you options for each one. When it detects windows (or any other comparable system) make it so there's a task bar display that shows the same thing as the small overlay, that way there's an option if you don't have any overlay up but still want updates"

What generated projects get that differs from 7.92: a changed `AgentKit/tools/overlay.py` and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- Snap to a corner: the overlay's right-click menu has "Snap to a corner" (top left, top right, bottom left, bottom right, None); a snapped window stays in its corner (inside the work area, 8 pixels at 100 percent from its edges) through view and size changes; let go near a corner it snaps there, anywhere else it is unsnapped (overlay.json "snap"). "Move to the corner of the main screen" is gone from the menu (`uak overlay --reset` still does it).
- The taskbar display. Windows: an icon in the notification area, coloured by what happens (working, waiting for your yes, stopped, finished, nothing to do), with the small view's lines as its tooltip; a click shows or hides the window; its right-click menu shows, hides, switches notifications and closes; with the window off the screen a notification comes when an agent waits for the human's yes, is stopped by a safety rule or finishes. The overlay's menu: "Hide the window (the taskbar icon stays and keeps you posted)", "Taskbar notifications", "Taskbar icon" (overlay.json "tray", "notify", "tray_only"; a hidden window starts hidden next time, only with the icon there). Every system: a minimized window's name says what is being done.
- `tools/test_60.py`: the group `t_793_scale_snap_taskbar` (H793-1 to H793-16). `UAK_SCREEN_SCALE` (1 to 3) stands in for the screen's scaling (the tests).

### Fixed
- On Windows with display scaling (150%, 200%) the overlay window and the setup window opened at two thirds or half the size of other windows: they asked Windows for sharp text, which gives them real pixels, and laid themselves out in 96 dpi pixels. Both follow the scaling now (overlay.json saves it with the zoom; a 7.92 window at its first size grows once; the Size menu's 100% is the scaling).

Not tested: the taskbar icon on a real Windows PC (Win32 calls through ctypes, menu, notifications, Explorer restarting); the sizes on real 150% and 200% Windows screens and on two screens with different scaling.

## 7.92

The owner's requests after 7.91: "even though during setup it says that local is recommended rather than shared agentkit files, the default is still on shared, can you fix that? it also has delegation by default set to flexible rather than strict, it should always default to strict. when setting up with perforce on windows i got this: Setup could not check whether AgentKit's files are in Perforce (`p4 fstat` failed: ... - must create client 'DevPC' to access local files ...) ... one last thing is maybe we can make a actual setup window rather than having the setup run in a command window?"

What generated projects get that differs from 7.91: the version strings only (setup itself changed). What an existing project must do: nothing; to use the new setup, run the new setup file.

### Changed
- A question a person answers suggests the recommended answer: files on this computer only (local) and strict delegation, also when the project has the other one now; the question says so ("(This project shares them now.)", "(This project is flexible now.)"). A run without questions keeps the project's own answers.
- The setup window: double-clicking the setup file on Windows (or `--gui`) asks the questions in a window (option buttons, tick boxes, Yes/No, a text box with Browse), shows setup's output with each answer below them and ends with "Setup is finished", the agent's folder, Close and Open the folder (or, when setup ends with steps for the person, "Setup needs you to do something" and the text from those steps). Cancel while a question is open stops setup as Ctrl+C does. Without tkinter or a screen setup says so and asks in the console. `--console` keeps the console; `--yes`, other options and `UAK_NO_GUI` never open the window.
- `tools/test_60.py`: the group `t_792_defaults_p4_window` (H792-1 to H792-15; seven of them fail on 7.91). `tools/test56_local.py`: `PREV_P4_NEW`, the read-only p4 calls a release adds (7.92: `p4 -ztag info` when no workspace is named); emptied with `PREV_CHANGED` when a release starts.

### Fixed
- Perforce with no workspace set for the project folder: p4 used the computer's name, the server had no workspace by that name, and setup stopped ("must create client"). Setup now finds the user's workspace whose root holds the folder (read-only: `p4 info`, `p4 clients -u`), uses it for the run and says how to keep it (`p4 set P4CLIENT=<name>`); with no single such workspace it says in plain words what to do.

Not tested: the setup window on a real Windows PC and on macOS (the console window hidden, high-DPI screens, Windows Terminal); whether Unreal's bundled Python has tkinter; the workspace search with a real Perforce server.

## 7.91

The owner's requests after 7.9: "Sometimes it doesn't catch a approval needed stop, and when it minimizes to the bar and you expand it again the width of the window changes when I have it longer for the bar only view, it should stay consistent. It would be cool if there was a way to get a better description of what it was doing instead of working in the unreal editor that's too vague. And can we add a replay mode that takes the user through a summary of what all the agent did every step and why while showing the agent visual and what files were touched when they were touched and why as well?"; then "add a new user mode that's on by default that tells you what anything you're hovering your mouse over does/displays and why it's there. Also make it so that the see through options make more sense".

What generated projects get that differs from 7.9: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`, a new Notification hook line in Claude Code's settings (with the overlay on), and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- A question to the human stays on the window until it is over: the agent that asked does something else, the call it asked about has run, the turn ends or a new request comes. The line of the very call it asks about (written by another background hook, a moment later) and other agents' work no longer replace it. Every activity line names its tool.
- Claude Code: a background hook line for its notice of a question (Notification: permission_prompt and the dialogs of MCP servers), written once; it also covers a sandboxed command's network request, where PermissionRequest does not run.
- One width for the three views: full, small and bar keep the window's width (and its top and right edges); the size of the text (zoom) is its own setting, set by the menu's Size or the bar's height. The corner of the full and small view changes their size, not the text. A full or small view is at least 400 pixels wide at 100 percent; a shorter bar comes back at its own length.
- Editor actions in plain words: what is done and to what ("Adding a variable to BP_VaultDoor", "Placing an actor in the level: BP_Key", "Compiling BP_VaultDoor"), from AgentKitBridge's tools and Epic's toolsets, with the tool as the line under it. `uak py` shows the script's name.
- Replay: "Replay this task, step by step" in the menu, "▶ Replay" on an earlier task's strip. The window goes through the task one action at a time, as it stood then (headline with the agent's picture, what and why; plan; actions; team; files with the step's lit), with a strip: the step, how far into the task, the step's files and why, a bar of the whole task with a mark for each change (click to jump), and first, back, play/pause, next, last, speed and close.
- "New user help" (on at first; the menu switches it, overlay.json "help"): pointing at any part of the window shows what it shows and why it is there, after the part's own tooltip where it has one.
- The menu's See-through says how see-through the window is: 0% (solid), 5%, 15%, 30%, 50% (half see-through), the one in use ticked (until 7.9 it said how solid: 100% ... 50%). A new window is 5% see-through (it was 6%).
- `tools/test_60.py`: the group `t_791_waits_width_editor_replay` (H791-1 to H791-14; they fail on 7.9); E79-7, E79-9, E79-11 follow the shared width; W-6c follows the made-up task's new editor words.

### Fixed
- A question about a call the window has no words for (a `uak now`, a tool it leaves out) wrote no line at all.

Not tested: the new Notification hook and the question rules in a real Claude Code (the fields come from the documentation); the editor descriptions with Epic's real toolsets (names vary between engine versions; an unknown tool says "Using the editor tool <name>"); the replay of a long real task on Windows.

## 7.9

The owner's requests after 7.8: "make it so that rather than needing to right click to get to small (bar only) view, it cycles through to it when you click on the down arrows icon next to the minimize icon again, i also want to be able to resize it when in the bar only view"; "it would be nice to have the option to make the text size so it fits all the text instead of cutting it off with a ... also make sure you have the option to just grab the resize corner and drag it all the way up to make it be the bar only view"; "there also seems to be something wrong with the plan showing correctly in the overlay, and the report for the plan didnt show in the overlay until the job already started".

What generated projects get that differs from 7.8: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`, the changed reporting rule (also in `AGENTS.md`) and `report` skill, and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- The two arrows in the window's top bar go to the next view at each click: full, small, bar, full again (until 7.8 they switched between full and small, and the bar view was only in the right-click menu). A double-click on the window does the same. They point up while the next view is smaller and down in the bar; their tooltip names the next view.
- When the view changes, the window keeps its top and its right edge, so the arrows stay under the mouse for the next click.
- The bar view can be resized: drag its right end (right of "x", three small dots) sideways for its length and up or down for its size (the text and the buttons grow with it). The window keeps the bar's size. A larger bar opens a larger full or small view (the same size of text), and the bar comes back as long as it was. The menu's Size works in the bar view too.
- The pointer turns into the resize arrow over the resize grip, in every view.
- Pulling the lower right corner of the full or small view all the way up makes the window the bar (during the drag; pulled down again before letting go, it stays the small view).
- "Fit the text" in the right-click menu (off at first, kept): what the agent does and why get smaller instead of being cut with "…", in the bar, the rows of the Actions box and the headline, down to about half their size; past that they are cut as before.
- Claude Code's plan mode: when the agent asks for the yes on its plan, the hooks make the planned report from the plan (its steps, every project file it names with what will happen to it, the files it leaves alone under Affected) and attach it to the task in the window at once; the PLAN box shows the plan's steps until the agent makes its own list. The reporting rule and the `report` skill: attach the planned report before presenting the plan; in a plan mode that allows no command before the yes, name every file in the plan instead (Claude Code: the hooks make the planned report; other agents: attach it right after the yes).
- `tools/test_60.py`: the group `t_79_cycle_and_bar_size` (E79-1 to E79-11; they fail on 7.8); D78-9 and D78-10 follow the new arrows and grip.

### Fixed
- Right after the window changed its size or place under a mouse that did not move (a click on the arrows), its tooltip could name the button that had been under the mouse before ("Minimize").
- Claude Code's plan mode: the planned report came only after the owner's yes (the agent may run no command before it), and the plan file Claude Code writes for itself (`~/.claude/plans/`) showed as a changed project file, so the planning looked like work and the history put plan and work in one group. It is "Writing the plan" now, and the questions for the yes stay in the plan's group.

Not tested: the arrows, the bar's grip, the corner pulled up and the resize arrow on a real Windows or Mac screen (a virtual Linux screen was used, driven with clicks and drags); plan mode in a real Claude Code (its hook calls were replayed from the documentation's fields: `plan` and `planFilePath` in ExitPlanMode's input); Gemini CLI's plan mode gets "Writing the plan" but no planned report made by the hooks.

## 7.8

The owner's requests after 7.7: "Change the report (or touched files list) so it's only attached to the task in the overlay and not sent through chat, this means we can remove or rework any references to the touched files list / report or tools/skills/hooks they may use. Also make sure you officially change these and any others to be report only"; "make an even smaller option for the overlay that's literally just the bar (and doesn't ever have the see through when the mouse gets near), showing what the agent is working on and what they're doing and why"; "change the history icon to just be a full clock with no break in its circle".

What generated projects get that differs from 7.7: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`; the skill `touched-files-list` is replaced by the skill `report` (setup removes the old folder); a rewritten `reporting` rule; the Director, the specialists' footer, several rules and skills call a specialist's reply its "hand-back"; Claude Code's settings no longer allow the visual tools; Cursor loses the `afterAgentResponse` hook line of 7.7; the version strings. What an existing project must do: run the new setup file once (an open window is restarted). The window reads the history's files again once.

### Changed
- The report is attached to the task in the overlay window and never sent through the chat. The Director writes it in plain words and runs `uak report` with it (`uak report --plan` for the planned report); in the chat it says at most one line that the report is attached. `uak report --facts` shows what the report is built from (the task, its time and runs, the files the hooks logged, the version-control command), `uak report --show` prints the last one. The report needs no colours or symbols any more (the window adds them), so it survives any shell, also Windows PowerShell 5.1.
- The hooks no longer copy a report from the chat (the visual, or the text at the end of the last message), Claude Code no longer gets permission entries for the visual tools, and Cursor no longer gets the `afterAgentResponse` line 7.7 added for it.
- One name, "report": the skill is `report`; its old name `touched-files-list` in a custom override still means it. The kit's notes for its maintainer are `uak problems` now (until 7.7 `uak report`), written to `AgentKit/.local/problems/kit-problems-<date>.md`. A specialist's reply to the Director is its "hand-back", so "report" means only the task's report.
- The bar view: a third view that is the top bar alone, with who is at work, what they do and why (as a row of the Actions box), the task's time and the three buttons; it never goes see-through under the pointer. Right-click the window and choose "Bar view: just the bar" (or `uak overlay --view bar`); its first button leads back to the view it came from.
- The history icon is a whole clock (a full circle with its hands).
- `tools/test_60.py`: the group `t_78_report_and_bar` (D78-1 to D78-12; they fail on 7.7). The checks of the report copied from the chat (X-1, X-2, A75-7, A75-10, Y-1, Z-5j, C77-9, C77-11 to C77-13, B76-12) now check that nothing is copied and that `uak report` is the way; texts and the made-up task follow the new words and the plan's own group. The kit-problem checks (test54_*, test_hooks58) use `uak problems`.

### Fixed
- A request that made its own plan and went straight on to the work, right after an open question, kept plan and work in one group (7.7); they are two groups now, as without the question.

Not tested: a real agent writing the report through `uak report` in Claude Code, Cursor, Copilot, Gemini CLI or any other agent (the skill's words changed; the agents were not run); the PowerShell way of handing the report over on a real Windows PC; the bar view on a real Windows or Mac screen.

## 7.7

The owner's requests after 7.6: "Try to get this new task grouping to work on more providers"; "rather than repeating the why in the agent task report, if it's the same as the previous add a ▼ symbol indicating it's the same as the previous".

What generated projects get that differs from 7.6: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`, the changed `touched-files-list` skill in every agent's files, with the overlay on new hook lines for Cursor (`beforeSubmitPrompt`, `afterAgentResponse`), Copilot (`userPromptSubmitted`) and Gemini CLI (`BeforeAgent`, `AfterAgent`), and the version strings. What an existing project must do: run the new setup file once (an open window is restarted). The window reads the history's files again once.

### Changed
- The history's groups (the planning, the work until the report, what comes after) now work in more agents:
  - In Cursor, Copilot and Gemini CLI the window now learns your request, as in Claude Code, so it groups the same way. Cursor and Gemini CLI also hand over the agent's final text, so a report sent as text shows in the window there too.
  - In every agent, the report skill now runs `uak touched --summary --for report` (or `--for plan`) when it gathers its facts; that tells the window a report is being sent, so it knows where the work ends.
  - For an agent that never tells the window your request (Antigravity, and the agents without hook lines), a new turn stays in the same entry while the plan waits for your answer or the work has no report yet; the turn after the report starts a new entry, named by the agent's own words.
  - A plan followed by work with no request between (the agent went straight on) is now a "Plan" entry and a "Work" entry, as when you say "go ahead".
- In the box of actions, a "why" that is the same as the one of the row under it (the action before) is shown as "▼" instead of the same words again. The earliest row keeps the words, and the pointer over any row still shows the whole why.
- `tools/test_60.py`: the group `t_77_more_agents` (C77-1 to C77-15; they fail on 7.6); B76-4, B76-5, B76-8, B76-16 and G-4 follow the new rules.

### Fixed
- The hook lines marked "only with the overlay" were only left out for Claude Code when the overlay was off; now for every agent (no shipped line was marked so before 7.7).

Not tested: the new hook lines in a real Cursor, Copilot or Gemini CLI (they follow those agents' documentation and examples); that the agents run the new `--for report` step as the skill asks; on a real Windows or Mac screen.

## 7.6

The owner's requests after 7.5: "from a task start, to the final plan being made (including any revisions and feedback on the plan) to be a single group in the overlays history (with the final plan being the one that's shown when you open the planned touched files list)"; "the entirety of the work is a single group in the overlays history (until it sends the touched files list, and any revisions are a separate group)"; "call it the report instead of touched files list"; "some lag when scrolling to see the agents task history for the current task".

What generated projects get that differs from 7.5: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`, the changed `touched-files-list` skill, `reporting` rule and Director text in every agent's files (the word "report"), and the version strings. What an existing project must do: run the new setup file once (an open window is restarted). The window reads the history's files again once, to group them the new way.

### Changed
- The window's history groups a task the way you work: from the request to the final plan is one group (the agent's questions and your answers, every plan, your questions on it and the words that changed it); its planned report is the newest plan. The work is one group until the report is sent: your "go ahead" is its first row, and anything you say during the work is a row of it. What you ask after the report (a revision) is a group of its own. The page of tasks says "Plan" or "Work" in front of each group's time. A question answered before any task stays on its own; agents other than Claude Code (only Claude Code's report reaches the window) keep one group per request, as before; work quiet for more than three hours ends its group; when the agent starts a new task (`uak start`) with something you said during the work, the work's group ends before it.
- The touched-files list is called "the report" everywhere you read it: the window ("Report", "Planned report", "N files planned"), its menu and tooltips, `uak overlay --text`, and what the agents are told (the skill now names the visuals `report_<task>` and `planned_report_<task>`; the old names still count).
- Scrolling the box of actions is smoother: the turns of the wheel that come in together make one drawing, the widths of words are measured once, and only the part of the window's still picture that changed is laid in again. Measured on a virtual screen (the made-up task at 150%): a drawing 26.9 ms -> 12.6 ms; 60 quick turns were all drawn 1.6 s after the first one in 7.5, 0.32 s in 7.6.
- `uak hook` does not move the log into the history while a group waits for its report, so a group stays in one file.
- `tools/test_60.py`: the group `t_76_overlay_groups` (B76-1 to B76-17; they fail on 7.5); X-1, Y-6a, Z-5j and A75-8 to A75-10 follow the new words and the new groups.

### Fixed
- Nothing of a shipped release.

Not tested: with a real agent's log on Windows (made-up logs and a Linux virtual screen were used), and how the wheel feels with a real Windows mouse.

## 7.5

The owner's requests after 7.4, with a bug report: the touched-files list was sent twice (once as the visual, then again as text after the host said "Your previous response had no visible output. Please continue"); "the preview of what will change in the plan list doesn't show in the overlay, and it should"; "the bottom right corner resize icon should be flipped so it fits the corner"; "the agentkits initials shouldn't be shown in their bubbles in the visualizer"; "the dropdown function for each window segment doesn't function, fix that".

What generated projects get that differs from 7.4: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak_main.py`, the changed `touched-files-list` skill and `reporting` rule text in every agent's files, and the version strings. What an existing project must do: run the new setup file once (an open window is restarted).

### Fixed
- The touched-files list could be sent twice: after the visual was drawn, a host's "no visible output, please continue" made the agent send the text version too (severity 1). The skill and the reporting rule now say the list is sent once: such a message gets one short line ("The touched-files list is shown above."), and the text version is only for no visual tool or a visual that failed to draw.
- The "dropdown" triangle of each box did nothing. A click on a box's heading (PLAN, ACTIONS, TEAM, FILES) now folds the box to its heading and the next click opens it; the window remembers it. A folded box gives its room to the others; a folded TEAM or FILES box is a strip at the bottom that still says who is at work, or how many files changed and how the build and tests went. The list of tasks' heading folds nothing and has no triangle.
- The resize grip in the lower right corner pointed the wrong way; its corner now sits in the window's corner.

### Changed
- The plan's preview (the planned touched-files list the Director sends with a plan) shows in the overlay: the list icon appears in the top bar at once and stays while the work goes on, the PLAN heading says "N files planned" and a click on it opens the list ("Planned files"). `uak hook` keeps it in `AgentKit/.local/planned-list.json` (the finished list keeps its own file). The preview carries over to the next request (your "go ahead"), and the task's finished list replaces it.
- The team view's bubbles have no initials (the names stand under them).
- `tools/test_60.py`: the group `t_75_overlay_folds` and A75-7; X-1, X-2 and X-5 follow the new rule that the planned list is kept.

Not tested: against the real Claude Code desktop app (the skill's words changed; the host's behaviour was not reproduced), and on a real Windows or Mac screen.

## 7.4

The owner's request after 7.3: "Make the "build ok" and "tests not run" side by side like the editor running and link connected indicators. Some of the other drawn elements still look choppy, make them match the smoothness of the icons (ex: the top bar elements, the team visualizer parts, or the files boxes)".

What generated projects get that differs from 7.3: a changed `AgentKit/tools/overlay.py` and the version strings. The picture files, hook lines, settings files and texts do not change. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- Every shape the window draws itself (circles, lines, curves, polygons, arcs, rounded boxes: the top bar's dot, buttons and chips, the team view's circles, lines and moving dots, the file squares, the plan's boxes and ticks, every small sign) has smooth edges: each is drawn into a small picture whose edge pixels are partly see-through (`overlay.py`, the block "7.4: smooth shapes": `Smooth`, `_oval`, `_line`, `_poly`, `_arc`, `rrect`, `_cover_fill`, `_cover_stroke`, `_png`). Where Tk cannot show such pictures the window draws its own shapes, as 7.3 did.
- So that this costs little, the still part of each drawing is laid into one picture per canvas (the words stay on top), and the moving parts of each frame are laid on a copy of what is under them (solid pictures). A drawing that changed only words lays nothing again.
- The last build's and the last tests' chips sit side by side, as the editor's chips do. Where the box is too narrow for both, the tests' chip says it shorter ("12 passed") and the whole words show under the pointer; only when even that does not fit are they one under the other.
- `tools/test_60.py`: the group `t_74_overlay_smooth` (A74-1 to A74-10; they fail on 7.3). A73-8 also reads what was laid into the still picture; the test's stand-in PNG reader also takes bytes.

### Fixed
- Nothing of a shipped release.

Measured (the demo at 150% on a Linux virtual screen, 30 seconds a run, two runs each, alternating): while agents work 15.6% of one core for the window and the screen server together (7.3: 14.3%), memory 93 to 98 MB (7.3: 87 MB); idle 0.4% (7.3: 0.5%), 67 MB (7.3: 60 MB). Drawn the simple way (each shape its own see-through picture on the canvas) it cost 21% to 26%.

Not tested: on a real Windows or Mac screen.

## 7.3

The owner's requests after 7.2: "Rework the icons and style again, here's an example of the style I want, don't draw it in real time and instead generate icons with animations in this style, make the rest of the color in the ui slightly gradient as well. Also make sure the animations are smooth. I also don't like the current vcs design and animation", then "I want the icons to look exactly like the references that I sent you", "Reduce the glow slightly and keep a slightly harsher drop shadow on the elements on top of the main shape, also use a centered version of the previous option B for version control", "Lighten the darker tones in the icons", and, after the cost was measured, "Go ahead and integrate".

What generated projects get that differs from 7.2: a changed `AgentKit/tools/overlay.py`, four new files beside it (`overlay_art_64.txt`, `overlay_art_96.txt`, `overlay_art_128.txt`, `overlay_art_small.txt`: the window's pictures) and the version strings. No hook line, settings file or text changes. What an existing project must do: run the new setup file once (an open window is restarted).

### Added
- The window's pictures are made ahead of time by `tools/art/build_art.py` (with `style.py`, `icons.py` and `minis.py` next to it; needs skia-python, numpy and Pillow, on a maintainer's machine only) and shipped as text in `content/runtime/art/`: every kind's animation at 30 frames a second at the tile sizes 64, 96 and 128 (frames side by side, laid on the window's colour, zlib-compressed PPM), and the small signs of the action rows at eight sizes (PNG). `build_art.py TREE --check` tells whether the files match their source.
- `overlay.py`: `Art` (reads a kind's strip when first shown, keeps the last four), `art_size`, `small_size`, `Overlay._art_tile` (the headline's animation, played as a moving part), `_small_sign`, `picture`, `gradient_image`, `box_image`, `_card`, `ground`.
- `tools/test_60.py`: the group `t_73_overlay_pictures` (A73-1 to A73-14; they fail on 7.2). `tools/package.sh` copies `tools/art`.

### Changed
- Colours: a slate blue; the window is `BG_TOP` behind the headline and runs to `BG_BOTTOM` below it in 24 bands; the top bar and the boxes are gradient pictures, the boxes with smooth round corners. A72-4 accepts the new background colour; A71-14 reads the window's frame from outlined rectangles only (the background's bands have no outline).
- The version-control picture is a row of commits (the owner's "option B", centred).
- Where the pictures cannot be shown (no files, a damaged file, a Tk without photo images), the window draws exactly as 7.2 did.

Measured (the demo at 150% on a Linux virtual screen, 45 seconds a run, three runs each, alternating): while agents work 15.7% of one core for the window and the screen server together (7.2: 14.8%), memory 89 MB (7.2: 43 MB); idle 0.4% (7.2: 0.4%), 60 MB. A kind's frames take about 0.03 s to read. The setup file is 18.6 MB (7.2: 2.9 MB).

Not tested: on a real Windows or Mac screen.

## 7.2

The owner's request after 7.1: "Rework the ui and its animations (keep the idea of the icons but redesign them), I want them top notch", after a picture of a dark design tool, and "when hovering over the agents actions remove the pop up and just list the "why" right after the action that's already next to the agent instead".

What generated projects get that differs from 7.1: a changed `AgentKit/tools/overlay.py` and the version strings. No hook line, settings file or text changes. What an existing project must do: run the new setup file once (an open window is restarted).

### Changed
- The overlay window's look: new colours (graphite with vivid accents), rounded cards behind the plan, the actions, the team and the files, chips for the kind of work, the agent and the results, headings with a triangle, strips for another session's question and for an earlier task drawn as notices, the team as round badges with initials joined by soft curves, a lit row or button under the pointer (the close button red).
- Every picture redrawn with its old idea (`icon_*`), on a tinted tile; a small sign per kind (`glyph`) in the rows and the top bar's chip. The gears keep their meshing geometry.
- Motion: the moving parts are drawn again on their own 30 times a second; the whole window twice a second while an agent works (it was 15 times), once a second while the news is fresh, every 10 seconds when nothing on it changes by the second. Measured with the demo on the Linux test computer: busy 8.9% of one core (7.1: 13.6%), idle 0.3% (7.1: 1.0%).
- The rows of actions write the why right after the action; their tooltip is gone (`action_tip` removed). Files and the top bar's buttons keep their tooltips.
- `tools/test_60.py`: the group `t_72_overlay_look` (A72-1 to A72-5; they fail on 7.1). A71-1, A71-3, A71-4, A71-6, A71-14 and Y9-20 follow the new look. `tools/test56_local.py`: `PREV_CHANGED` holds the hunks of `overlay.py` against 7.1.

Not tested: on a real Windows or Mac screen.

## 7.1

The owner's request after the bug check of 7.0 (83 findings): "Fix all the level 3, 4, and 5 issues. Also do suggestions 1-5. Do quality of life 1, 2, and 8. Double check the whole process of checking startup detections for the agent kit", plus five requests for the overlay window and the read-only agents: file names when the cursor is over a file square (only while the window is fully shown with "fade under the cursor"), the "why" of an action when the cursor is over it, no more command windows popping up, a minimize button that minimizes the real window with a separate control for the amount of information, and read-only agents that no longer ask before Python that only reads.

What generated projects get that differs from 7.0: a changed `AgentKit/tools/uak_main.py` and `AgentKit/tools/overlay.py`; the bridge plugin's `tools.py` and `mcp_server.py`; the skill `uak-editor`, the Kit Doctor's role file, `AgentKit/README.md` and (in new projects) `AgentKit/custom/README.md`; a line about Python in the read-only roles' files (Claude Code); and, where they apply, `roles/world-builder.md`, `rules/ue-testing.md`, `skills/uak-test`, and the texts about Epic's MCP that is not enabled yet. No hook line and no settings file changes. New local files: `AgentKit/.local/results.json`, and `overlay.show` while a window is asked to come back.

What an existing project must do: run the new setup file once, as for every update, and restart the Unreal editor once (it then loads the new bridge). A project that has files in `AgentKit/custom/overrides/runtime/`, a role file that makes a read-only role writable, or an adapter for a built-in agent: setup stops on a run with `--yes` until a person accepted them once (answer its question in a terminal, or add `--accept-overrides`). `--uninstall` without a terminal needs `--yes`.

### Added
- `uak status`: one screen with the hooks' state per agent program, a waiting question, what the agents do, the last build and test result (`AgentKit/.local/results.json`, written by `uak build` and `uak test` also with the overlay off) and a numbered list of what needs the human; `--json` for programs. A read-only role may run it.
- The overlay window: a tooltip on each file square (the file's path, who changed it last) and on each row of Actions (the action in full and its why, or the human's request); tooltips for the top bar's buttons. With "Fade under the cursor" on they show only while the window is fully shown. The "–" button and the menu's "Minimize" minimize the real window; `uak overlay` brings a minimized window back (`AgentKit/.local/overlay.show`). A button of its own (two arrows) switches between the small and the full view. An amber line shows a question of another session; the list of tasks says "waiting" for it.
- Setup: `--editor-port N` (1 to 65535) and `--accept-overrides`. `--list-agents` works outside a project.
- Read-only roles (Claude Code): Python that only reads runs without a question. The hook reads the code (`-c`, a here-document, a script file) and answers yes itself when it finds only reading; anything else is asked about as before, and a redirect into a file stays denied.

### Changed
- The hook asks unless it knows a call to be harmless. A version control command that is on no list of harmless or known commands is asked about (git, p4, cm, gh); a tool of another program counts as one that may change files unless its own name reads, and every file argument is judged (also `from`, `to`, `src`, `dst`, `uri`).
- A change in `AgentKit/custom/overrides/`, `custom/roles/` or `custom/adapters/` needs the human's yes (it was open to agents). Setup names files there that replace the kit's program, loosen a read-only role or change a built-in agent's hooks, on every run, and uses a new or changed one only after a person accepted it; the acceptance is kept in `AgentKit/project.json` (`accepted_overrides`).
- Deleting a snapshot, the snapshot index, or `uak backup --keep N` needs the human's yes; a write into an existing snapshot folder is denied.
- A hook entry of AgentKit's that the owner edited is kept as the owner's (a note on every run; `--overwrite` restores AgentKit's). Uninstall, `--no-hooks` and removing an agent take out every entry that runs this project's hook program, with a backup copy.
- Without a terminal, setup says that it cannot ask; `--uninstall` then needs `--yes`. A stopped run keeps its answers (`machine.json`, `run_started`) and the next run goes on with them.
- The bridge's `ue_log_tail` with an offset returns the lines that follow the offset, oldest first, and `next_offset` is the end of what it returned (`in_order=1`, `more=1` while lines remain). It returned the newest lines and the end of the file.
- Every `uak test` run has a report folder of its own and every headless Python run a log of its own, also within one second.
- The touched-files log keeps every line of the task of now when it is trimmed (up to 40,000 lines; beyond that a line records how many were dropped, and `uak touched` and the task undo say so).
- `MAINTAINING.md`: two new rules that must not break (ask unless known harmless; the three `custom/` folders are the human's), the owner's exception for read-only Python, and the README and QUICKSTART sentences in the list of version places. `OPEN_BUGS.md`: the fixed entries left, the findings of the 7.0 bug check that stay open came in.
- `tools/test_60.py`: twelve new groups `t_71_*` (hooks, read-only Python, uak, overlay, setup: 93 checks; all but a few "still denied" ones fail on 7.0). F-21 and H-6 follow the new rules; `tools/test54_r2a.py` and `tools/test54_r3rt.py` call `--uninstall --yes`. `tools/test57_handoff.py`: the pinned copy of "Rules that must not break". `tools/test56_local.py`: `PREV_CHANGED` holds the hunks against 7.0.

### Fixed
Rated 5:
- An agent could switch every hook off: write `AgentKit/custom/overrides/runtime/uak.py` (or a role file with `readonly: false`) and run `AgentKit/agentkit --yes`; each step was allowed. Closed in the hook (both writes are asked about, and a setup run with `--accept-overrides`) and in setup (a new or changed such file stops the run until a person accepted it).

Rated 4:
- `uak test` in the open editor reported "all tests passed" when the editor wrote more log lines between two reads than one answer held: the bridge skipped them. The bridge now loses none; with a bridge that still does (an editor not restarted since the update) the run ends "NOT a pass".
- The hook guessed what an MCP tool does from words anywhere in its name: `insert_after_symbol`, `insert_at_line`, `reformat_file`, `update_file` passed, and a server named `text-editor` had its reads refused.
- Not asked about: `p4 populate`, `p4 push`, `p4 unsubmit`, `cm merge`, `cm branch delete`, `cm changeset delete`, `cm repository delete`, `cm replicate`, `git svn dcommit`, `git subtree push`.
- Not asked about: `git checkout HEAD .`, `git checkout @ Source`, `git checkout -q .`, `git checkout --ours .`, `git checkout HEAD~1 FILE`.
- Windows copy commands with their switches last were never judged (`xcopy A B /Y`, `robocopy SRC DST /E /MIR`, `copy A B /Y`).

Rated 3:
- The hook's folder tracking never went back: a write after `(cd X && ...)`, `pushd`/`popd`, `cd -` or a failed `cd` was judged in the wrong folder (a way round every rule).
- Strict delegation: the Director could change source through a loop or a variable; `uak backup --restore FILE` was not judged for the strict Director, after a `cd`, with `"--restore"` in quotes, or with a Windows path.
- The version control rules of 6.9 missed an option whose value was written in quotes (`git -C "My Projects/G" checkout -f`).
- Copilot's `apply_patch` with `*** Delete File`, and a tool named Delete, were not asked about; an MCP move onto a binary asset was asked about as a delete in place of denied, and `from`/`to` arguments were not read.
- Snapshots could be deleted without a question (`uak backup --keep 1`, `rm` of the index or of a snapshot).
- Two `uak test` runs in one second shared a report folder, and the second could report the first one's result.
- A long task lost the first lines of its touched-files log without a word.
- "Delete all of the history" deleted the running task when the Director had handed off more than 20 minutes ago, or when its question had waited that long.
- A question of another session was not shown while another session worked.
- The README said the graph plugin needs no rebuild after 5.2 (6.9 changed its C++), and `uak doctor` called an old binary "compiled".
- `UAK_BRIDGE_TOKEN` as the QUICKSTART described it cut the agents off from the editor; the README had no steps and `uak doctor` no hint.
- The bridge's advice for a port in use (edit `editor.port`) was undone by the next setup run.
- `MAINTAINING.md`'s list of version places missed the README and QUICKSTART sentences that name the version.
- Setup: a `CLAUDE.md` hard-linked to `AGENTS.md` was split from it (new in 6.9); an edited AgentKit hook entry was duplicated on every run and left behind by uninstall; a template typo in `custom/` or a missing Director role ended setup, `--doctor` and `--uninstall` in a Python error listing; the port prompt crashed on a typo and took 0 and 99999; a root `AGENTS.md` linked outside the project left every agent without the guide; answers typed or piped without a terminal were ignored without a word; a shared-Perforce uninstall reported a `p4 delete` failure that was none; a stopped first shared-Perforce run was not repaired by a re-run.
- Texts: the `uak-editor` skill told agents to save whole folders and levels; with Epic's MCP chosen but not enabled the texts described a link that was not there; Gemini CLI with a team settings file in version control got no guide.

Found on the way and fixed:
- Startup detection: two `.uproject` files with `--yes` (the first by alphabet was taken without a word), odd descriptor content (a Python error listing), a path as `EngineAssociation` (not found), a typo in `--engine` on a re-run (the texts were rewritten as engine unknown), Subversion (passed over without a word), a damaged launcher list.
- A second session's request cut in two a task whose question had waited more than 20 minutes.
- A folder copy onto an existing snapshot folder was allowed.
- `p4` previews with `-n` (`sync -n`, `revert -n`, `resolve -n`, `integrate -n`) were asked about.
- A PowerShell path with backslashes was judged as one file name on Mac and Linux.
- The overlay window in 200% size ran off a small screen; dates of another year showed no year.
- A helper program started by a `uak` without a console window opened a command window of its own (Windows).

Not tested: nothing of this on Windows or a Mac, in a real agent program or in a real Unreal editor. That matters most for the command windows, the minimize button and the tooltips with the fade. The owner's suggestion 5 (try the kit once on a real Windows PC) could not be done: no computer was connected to the session.

## 7.0

First shipped as 6.10. The owner then asked: "make it 6.91, make it a rule to never version with numbers like "6.10" since it's the same as "6.1"", and once 6.91 was shipped: "Just make it 7.0". A major step by the owner's decision, with no breaking change: a 6.x project updates as before. The build is the same as 6.10 and 6.91 apart from the number, the versioning rule and the wording that named those numbers.

The owner's request before that: "move the open bugs into a separate file to have separation from the maintaining file. Instead there can just be a pointer to the file if needed".

What generated projects get that differs from 6.9: a changed `AgentKit/tools/uak_main.py` (the task clock below) and the version strings. What an existing project must do: run the new setup file once, as for every update. 7.0 is a major step the owner approved (`BUNDLE_FLAGS=--owner-approved-major`); a project set up with the 6.10 or 6.91 build updates to 7.0 as usual.

### Changed
- The versioning rule (`MAINTAINING.md`, "Versioning"): a version is read as a decimal number; the next one raises the last digit after the point by one, and after a 9 a 1 is added (6.9, 6.91, 6.92 ... 6.99, 6.991); no version ends in 0 after the point or has a 0 right after it, apart from X.0. `tools/bundle.py` (`version_problem`, `next_version`; `RENAMED` reads a `released.txt` of 6.10 as 6.91) and `tools/package.sh` refuse any other version; checks M-3 (`tools/test_60.py`) and the package refusals (`tools/test57_handoff.py`).
- The open bugs moved word for word from `MAINTAINING.md` ("Current state", "Open bugs") into their own file, `OPEN_BUGS.md`, which ships next to `MAINTAINING.md` (source: `content/kit/OPEN_BUGS.md`; `tools/package.sh` copies it). "Open bugs" in `MAINTAINING.md` is a pointer to it now, and "Reporting bugs" and the handoff note say where open bugs go.
- `tools/test57_handoff.py` checks the list in `OPEN_BUGS.md` (a severity list, highest first, or "none known") and that the note points to it; its pinned copy of "Reporting bugs" follows. `tools/test56_local.py`: `PREV_CHANGED` holds the hunks of `uak_main.py` against 6.91. `tools/test_60.py`: the group `t_70_task_clock` (check Y70-1; it fails on 6.9).
- The task's start (`session.json`: `task_started_ts`), each snapshot index line and each touched-files line carry the time to the millisecond (`ts`) next to the time to the second.

### Fixed
- `uak backup --restore --task` took a snapshot (or a change in the touched-files log) made in the second the task began, but before it, for one of the task, and could put the previous task's copy back over the file. It compares the precise times now; lines written before 7.0 (6.10, 6.91) have none and are compared by the second as before. Found when the integration check "task undo refuses a file changed before its first snapshot" failed now and then (6.9 fixed only the case of an earlier undo's safety snapshot) (severity 2).

## 6.9

The owner's request after the bug check of 6.8: fix the serious problem and all sixteen that get in the way, plus the problems that were new in 6.8.

What generated projects get that differs from 6.8: a changed `AgentKit/tools/uak_main.py`, `AgentKit/tools/overlay.py` and `AgentKit/tools/uak.cmd`; the skills `uak-asset-audit` and `uak-replication-audit` name `AgentKit/.local/` in place of `Saved/`. No settings file and no hook line changes. On each computer `AgentKit/.local/python.txt` holds the short (8.3) form of a Windows Python path with letters outside ASCII.

What an existing project must do: run the new setup file once, as for every update. An open overlay window is closed and opened again by setup.

### Added
- `tools/test_60.py`: the groups `t_69_snapshots`, `t_69_hooks`, `t_69_setup_safety` and `t_69_history` (23 checks; all but one fail on 6.8, the one left was already right there). Z-5a, Z-6d, Y-4, S-3 and R-13 follow the new rules; `tools/test56_local.py` has the 6.9 `PREV_CHANGED`.

### Changed
- A tool of another program whose name says delete, move, rename, copy or remove is judged as a change of files (`_guess_tool_kind`), unless its name begins with list, get, read, view, search, find, show, describe, count, query or stat. For a read-only role on a server the owner allowed (`--readonly-mcp`) such a tool is refused now; it was asked about.
- An idle overlay window draws once a second (four times while something blinks; at once on news, a click or the wheel), not four times a second.
- `uak backup` index lines hold the copy's `sha256`; a snapshot of a file outside the project is `_outside_/<8 hex digits of its path>/<name>`.
- `_task_starts` (the kit's count of tasks) follows the window's rules: work no line announced is a task; a slash command during an open request is a task when the request's last news is over a minute old; a line without a session counts for the latest session. `_cut_index` decides where a log may be cut: never inside a task.

### Fixed
- `uak backup` of two files outside the project with the same name kept one snapshot for both; restoring one put the other's content into it (severity 4).
- Setup wrote files in place: stopped half-way, it left an empty or cut file (`util.write_bytes` now writes a temporary file and replaces) (severity 3).
- A `project.json` that cannot be read left the hooks on their defaults without a word; now every call that may change something is asked about (severity 3).
- An agent could edit a snapshot and put it back with `uak backup --restore`, past every rule on that file. Snapshots and the index are refused to agents, a snapshot whose checksum changed is not restored, and a `--restore FILE` gets FILE's answer (severity 3).
- Two snapshots of one file in the same second shared a folder; the second replaced the first (severity 3).
- A session that went silent while it asked the human ("wait") stayed "Waiting" for good and took the window over each time another session ended a turn (severity 3).
- The window's list of tasks held at most 200 tasks of the log and of each history file (`HISTORY_MAX`, now a guard of 20000) (severity 3).
- A damaged history file stopped `uak overlay --history` and every delete with a Python error listing; the window's delete failed without a word (severity 3).
- An open window kept running the old `overlay.py` after an update; setup now closes it and opens it again (severity 3).
- Setup stopped with `UnicodeEncodeError` on a file in an old text format that cannot hold the kit's lines; such a file is saved as UTF-8, with a note. A file that is not UTF-8 is read as Windows' cp1252 before Latin-1 (severity 3).
- Windows: `uak.cmd` found no Python when its path holds letters cmd's code page cannot spell; it runs `py -3` or `python` itself then, and setup writes the short path into `python.txt`. From reading only: not run on Windows (severity 3).
- File tools of other MCP servers (Serena, JetBrains, filesystem servers) were not checked: their file arguments (`relative_path`, `pathInProject`, `source`, `destination` ...) are judged now, their deletes and moves as a shell's (severity 3).
- `git checkout -f` / `-- <paths>`, `git switch --discard-changes`, `gh pr|release|repo|issue` changes, `p4 clean`, `p4 undo`, `cm partial checkin`, `cm undochange` and `cm push` ran without a question (severity 3).
- Copilot's `apply_patch` was not checked; it is judged by the files in the patch (severity 3).
- Copilot's `str_replace_editor` with `view` was judged as an edit (refused for the strict Director); it is a read (severity 3).
- The skills `uak-asset-audit` and `uak-replication-audit` told agents to write into `Saved/`, which the hooks refuse (severity 3).
- Graph plugin: `SetVariableReplication` in repnotify mode without a function name cleared the variable's replication, then failed. From reading only (severity 3).
- With two sessions, "delete all of it" deleted the other session's running task; a cut could split a task (severity 2).
- `uak overlay --history` / deleting and the window counted tasks differently (severity 2).
- The README said agents are told to leave the history alone; no agent text says that (severity 2).
- An idle window drew four times a second, which grew costly with a long history (about 4% of a CPU core with two months of history, now about 1%) (severity 2).
- A delete from the window's menu that failed said nothing (severity 2).
- `uak backup --restore --task` could take an earlier undo's safety snapshot ("before task undo") taken in the second the task began for a file's first snapshot of the task, and put that copy back. Found when an integration check failed now and then while 6.9 was packaged; those snapshots are left out now (severity 2).

## 6.8

The owner's request after the bug test of 6.7: fix all nine problems it found; check that the faster hook start is valid and breaks nothing, then build it; clear the plan after each new request; keep the history for good, with a way to see how much room it takes and a way to delete it up to a point. README, "New in 6.8", says how to use it step by step.

What generated projects get that differs from 6.7: `AgentKit/tools/uak.py` is now a short start file and the program is the new file `AgentKit/tools/uak_main.py`; a changed `AgentKit/tools/overlay.py`. No settings file, no hook line and no text file of a project changes. On each computer `AgentKit/.local/` gets a kept compiled form of the program (`uak-code-<python>.bin`) and, once the log has grown long, the folder `history/`.

What an existing project must do: run the new setup file once, as for every update. Nothing else. The log a project has becomes the start of its history.

### Added
- The fast start. Python compiled the 17,000 lines of `uak.py` anew at every start: about two thirds of each `uak` call, every hook among them. `tools/uak.py` (source: `content/runtime/uak_start.py`) now keeps the compiled form of `tools/uak_main.py` in `AgentKit/.local/uak-code-<python>.bin` and runs it. The kept form is used only when the file holds a copy of the program that is byte for byte the program of now, was made by exactly this Python for this place on the disk, and is whole (lengths and a checksum). In every other case, and whenever anything fails, the program is compiled as before. `UAK_NO_CODE_CACHE=1` switches the kept form off. Measured on Linux: a hook call takes about 70 ms, was about 250 ms.
- In the program: the web modules are loaded only when a call needs them (`_Later`), and its patterns (about 90) are compiled only when one is used (`_rx`).
- The history on the disk. The activity log is never cut any more. When it is longer than `ACTIVITY_ROTATE_BYTES` (1000 KB) and a task begins while no other request is open, the whole log moves into `AgentKit/.local/history/<time of its first line>-<number>.jsonl.gz` (`rotate_activity`). A turn that never ends gets its log moved at `ACTIVITY_FORCE_BYTES` (4000 KB).
- `uak overlay --history`: how many tasks the history holds and how much room it takes. `uak overlay --clear-history WHEN [--yes]`: delete it up to a point (`all`, `30d`, `2w`, `6m`, `1y`, or a date), whole tasks only; the task that is running stays. `uak overlay --status` has a line on the history.
- The window: the list of tasks holds the tasks of the history's files too (`Archive`: it keeps notes on each file in `history/index.json.gz` and reads a file again only when one of its tasks is opened). The menu has **History**: the size, and "Delete tasks older than a week / a month / 3 months / 6 months / a year" and "Delete all of it", each after a question.
- One feed per session (`Board`): two sessions of an agent program in one project each have their own tasks. The session-start hook hands the session's name to the `uak` commands of a Claude Code session (`UAK_SESSION`, through the file Claude Code gives the hook), so their lines find their session.
- "No news": after `QUIET_AFTER` (300 seconds; `QUIET_AFTER_LONG`, 1200, during a build, a test run, a command, an editor call, a web lookup or while a specialist works) without a line and without the end of a turn, the window says "No news since ..." with the last thing that happened, and the timers stand.
- The hooks: a write into `AgentKit/.local/history/` or to `uak-code-*` is refused; an agent's `uak overlay --clear-history` is asked about, and refused for a read-only role.
- `tools/test_60.py`: the groups `t_68_fast_start`, `t_68_history_kept` and `t_68_overlay_fixes` (37 checks). `tools/test56_local.py`: a `PREV_CHANGED` entry can say that a file moved (`file: moved from <path>`) or that its content is another file altogether (`file: replaced`).

### Changed
- The plan (the agent's own step list) is cleared with each new request, also an unfinished one. A step the agent comes back to shows up again with its words. Until 6.7 an unfinished list went on into the next request.
- An agent's own status line (`uak now`) is a row in the Actions box, and the headline when there is nothing else.
- A click, a turn of the wheel and a switch of the view draw at once (`redraw`); an idle window still looks for news four times a second.
- The task on view is found by its session and its start time (`Feed.key`), not by its start time alone.
- `uak overlay --history --json` and the texts count tasks, as the window does (`_task_starts`).

### Fixed
- A request that begins with `[`, `/` or `<` did not start a task; its actions went to the task before it. Only the agent program's own notices are left out now (`program_notice`: its bracket lines and its tags); a slash command is a task once work follows it (severity 3).
- After an interrupt or an error of the agent the window showed the last action for good and the task's timer counted on (severity 3).
- Two sessions in one project had their actions mixed in one task (severity 3).
- In an agent without hook lines the window said "No agent is working" while the agent wrote status lines, and the Actions box stayed empty (severity 3).
- One line of the log that could not be read stopped the window: it did not open, or it froze. Every round of the window now survives an error, and a broken line is skipped (severity 2).
- A double-click on a task's row, on "Back to now" or on an icon also switched between the small and the full view (severity 2).
- An idle window showed a click up to a quarter of a second late and scrolled in jumps (severity 2).
- The plan of the last request was shown under the next request (severity 2).
- `uak overlay --text` printed bare "list" and "task" rows (severity 1).

### Still open
- The fast start, the History menu and the question before deleting were tried on Linux only. On Windows a kept file that another `uak` reads at the same moment may not be replaceable; the start then compiles as before and tries again at the next call (severity 2, not tried).
- "No news" is a guess from silence: an agent that thinks for more than five minutes without a tool call gets it too, until its next action (severity 2).
- The `uak` lines of a session that was open before the update, or of an agent program that gives the hook no file for its session's settings, go to the session in front (severity 2).
- A turn that never ends can be cut in two in the history when its log passes 4000 KB (severity 1).
- Uninstall removes the history with the rest of `AgentKit/.local/`; README says to copy the folder first.
- The open bugs of 6.7 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.7

New: a history in the overlay window. Every action of a task is kept and shown in a box that scrolls, and the tasks before this one can be looked at again, each with its own touched-files list. The owner asked for this, with one rule: a task's box never shows another task's information. README, "New in 6.7", says how to use it step by step.

What generated projects get that differs from 6.6: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak.py`. No settings file and no text file of a project changes.

What an existing project must do: run the new setup file once, as for every update. Nothing else.

### Added
- The window keeps every action of the task (`Feed.steps`, up to `STEPS_MAX`; until 6.6 the last 40) and shows them in the Actions box, newest first. The mouse wheel turns it, and its bar at the right can be dragged. Rows that come in while it is turned do not move the rows in view.
- The history (`Feed.history`, the last `HISTORY_MAX` tasks): when a task ends, it is kept whole as a `Feed` of its own that nothing is added to any more (`snapshot`): its name, actions, plan, files, results, who worked and its touched-files list.
- The page of tasks (the clock icon in the top bar, or "Earlier tasks" in the menu): the task of now, then the earlier ones, newest first. A click on a row shows that task in the window, with the strip "Back to now". The list icon then opens that task's own list.
- `uak hook`: the `list` line of the activity log carries the list itself (`html` or `text`, up to `TOUCHED_LIST_INLINE`), so every task keeps its own.
- `overlay.py --tasks`, `--task N`, `--scroll N` (for pictures and for trying).
- `uak overlay --demo`: the made-up task has two earlier tasks, one with a touched-files list.
- `tools/test_60.py`: the group `t_67_overlay_history` (10 checks).

### Changed
- A task is one request: every request of the human starts a task, also one made while the last was still running (before, its actions went on under the new name). `uak start` inside a request no longer starts a task; the task keeps the human's words. For an agent that reports no requests, a task ends with the turn or the session.
- The activity log is the history, so it is long: it is cut at `ACTIVITY_MAX_BYTES` (3 MB, was 300 KB) to its newest `ACTIVITY_KEEP_BYTES` (2 MB), from the first line of a task on.
- The list icon belongs to the task on view. The grey icon of 6.6 for an older list is gone. The menu line reads "Touched files of this task".
- The part "Last steps" is called "Actions" and has a header with the count.
- The window's first height is 460 (was 424). A window saved at an older version's own height grows once.
- The history is put away when a new request starts and when a question for the human comes in.

### Still open
- Looked at on Linux with a virtual screen and a simulated mouse only. Not tried: the mouse wheel on Windows and on a Mac (Tk reports it differently there; the code reads both forms), a drag of the bar on a real screen (severity 2, with the window's other parts).
- Touched-files lists sent before 6.7 are not in the history (the log did not carry them), except the newest (severity 1).
- With "Fade under the cursor" on, the wheel reaches the window only after a click on its top bar: a faded window lets everything through (as designed; README says so).
- In agents that report no requests a task is a turn or a session, not a request (severity 1).
- The open bugs of 6.6 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.6

New: the touched-files list in the overlay window. When a task is finished, an icon in the window's top bar opens the same touched-files list the agent sent at the end of its message. The owner asked for this. README, "New in 6.6", says how to use it step by step.

What generated projects get that differs from 6.5: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak.py`. No settings file and no text file of a project changes: the list is taken from hook lines that are there already.

What an existing project must do: run the new setup file once, as for every update. Nothing else.

### Added
- `uak hook` keeps the last touched-files list an agent sent, in `AgentKit/.local/touched-list.json`, and writes a `list` line to the activity log. Two forms (Claude Code, with the overlay on): the visual, which is the call of the visualize server's `show_widget` whose title starts with `touched_files` or whose code is the skill's template (`touched_list_widget`, taken when the call passes); and the text form, which is the part of the agent's last message from its last `**Task:**` line on, when it holds `**What I did and why**` (`touched_list_text`, from `last_assistant_message` at the end of a turn). The planned list, another picture and a specialist's own call or message are not kept.
- The window (`overlay.py`): both forms are read into the same blocks (`parse_list_html`, `parse_list_text`); the icon in the top bar once the work has ended (coloured for the request that just ended, grey for an older list, a blinking frame when new); a click opens the list in a window of its own beside the overlay (the same parts, order and colours as the visual; a click on a path selects and copies it; Esc, the window's close button or a second click on the icon closes it); a new list while the window is open replaces its content.
- The right-click menu: "Touched files of the last task".
- `uak overlay --demo`: the made-up task ends with a touched-files list.
- `touched-list.json` is one of the kit's own local files: an agent's write to it is refused, like the activity log.
- The activity line for the visual tool says "Drawing the touched-files list" (before: "Using the visualize tools").
- `tools/test_60.py`: the group `t_66_overlay_list` (7 checks).

### Not built, by the owner's decision
- Four suggestions for more in the window: a closing result line, counts of what was refused or asked, a note on uncommitted files, a notice when the agent's memory was shortened.

### Still open
- Claude Code only: no other agent's hook lines carry the list. And it was not tried in a real session: that the desktop app's visual tool goes through the PreToolUse line with its `widget_code`, and that `last_assistant_message` holds the whole last message, rest on Claude Code's documentation (severity 2).
- The list's window was looked at on Linux with a virtual screen only (severity 2, with the window's other parts).
- A touched-files list that an agent draws far from the skill's template may lose parts in the window: text outside the template's parts is shown as plain lines (severity 1).
- The open bugs of 6.5 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.5

New: more in the overlay window, and its parts can be switched off. The owner picked these from a list of suggestions. README, "New in 6.5", says how to use them step by step.

What generated projects get that differs from 6.4: a changed `AgentKit/tools/overlay.py` and `AgentKit/tools/uak.py`. With the overlay on, Claude Code's settings get one more hook line (PostToolUse for `TaskCreate`; it runs in the background and answers nothing). No text file of a project changes.

What an existing project must do: run the new setup file once, as for every update. Nothing else.

### Added
- The plan as a checklist. Claude Code only: `uak hook` passes the agent's own step list on. `TodoWrite` gives the whole list at once; `TaskCreate` gives one step, and its number comes from the tool's answer (the new background hook line); `TaskUpdate` gives a step's new state. The activity log has a new kind of line for this, `task`. An unfinished list goes on into the next request; a finished one is cleared.
- Several specialists at once: each specialist that runs beside the one on the big line has a line of its own with what it is doing.
- The editor's state, one row: editor running or closed, link connected or not, new crashes. The window asks `uak overlay --state` in the background (every 12 seconds while agents work, every 45 otherwise; never while the part is switched off). The link is asked only while the editor runs, with a time limit of 2 seconds.
- Timers: the task's time next to the project's name, the step's time on the big line (amber after 5 minutes).
- The names of the tests that failed: `uak test` writes up to six into its result line, the window shows two and counts the rest.
- The right-click menu: **Show** (Timers, Editor status, Plan, Last steps, Team, Files, Build and tests; kept in `AgentKit/.local/overlay.json` as `hide`) and "Move to the corner of the main screen".
- `uak overlay --reset`: an open window moves to the lower right corner of the main screen; with no window open, the saved place is forgotten.
- A saved place that is on no screen any more is not used: the window starts in the corner.
- `tools/test_60.py`: the group `t_65_overlay_more` (12 checks).

### Changed
- The window's first height is 424 (was 348, at 100 percent). A window that 6.3 or 6.4 saved at 348 for its width grows once, upwards; one resized by hand keeps its size.
- The made-up task of `uak overlay --demo` has a plan of five steps, two specialists at once and a test run that fails before it passes.

### Not built, by the owner's decision
- File names when the cursor rests on a file's square: with "Fade under the cursor" on, the window fades when the cursor is over it.

### Still open
- The checklist needs Claude Code. No other agent passes its step list on.
- The new parts were looked at on Linux with a virtual screen only, like the window itself. Not tried: a real Windows or Mac screen; the check for "is this place on a screen" on Windows (`MonitorFromRect`) and on a Mac with a second screen; the background check on Windows (it is started so that no command window should flash up); Claude Code's background hook lines in a real session (severity 2).
- The open bugs of 6.4 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.4

Changed: a new setup starts with strict delegation. The default was flexible until 6.3. The owner asked for this.

What generated projects get that differs from 6.3: a new project set up without naming a delegation is strict: the Director's playbook has its strict section, the root guide and the agent files carry the strict wording, and `project.json` says `"delegation": "strict"`. A project set up with `--delegation flexible`, and every project that has flexible saved, gets the same files as from 6.3 apart from the version strings, one sentence in `AgentKit/README.md` and one line less in `AgentKit/tools/overlay.py`.

What an existing project must do: nothing. It keeps the delegation it has saved, and the update says so once. To switch it, run setup with `--delegation strict`.

### Changed
- `delegation` defaults to `strict` (setup's `default_answers`; `profile.DEFAULT_DELEGATION`). `--delegation flexible`, an `--answers` file with `"delegation": "flexible"` and "Customize more" in the questions give flexible as before.
- Setup's notes: on a setup that is strict by default, one note says what strict means and how to get flexible. On the first update of a project that has flexible saved, one note says that it stays flexible and how to switch.
- `--help`, `AgentKit/README.md`, README and QUICKSTART name strict as the default.
- A project from before the setting existed (4.2 or older, no `delegation` in its `project.json`) becomes strict when 6.4's setup runs on it, with the same note.
- `tools/test_60.py`: the group `t_64_strict_default` (7 checks). The older tests name flexible in their own setups (`pin_delegation`), because they were written for it.

### Still open
- The hooks hold the Director to strict delegation in Claude Code and GitHub Copilot only: these two tell the hook who is acting. In the other agents it is the written rule, as before; a new setup there now relies on that rule from the start (severity 2).
- The open bugs of 6.3 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.3

New: the overlay window. A small window that stays on top of your other windows and says in plain words what the agents are doing right now and why, with a small moving picture for the kind of work, the team (who is working), the files of the task and the last build and test results. README, "New in 6.3", says how to use it step by step.

What generated projects get that differs from 6.2: a new file `AgentKit/tools/overlay.py` (the window) and a changed `AgentKit/tools/uak.py`. With the overlay on, which is the default: three more hook lines in Claude Code's settings (they run in the background and answer nothing), and the status-line text in the reporting rule's details, the Director's playbook and every agent file. The root guide `AGENTS.md` is as it was. With `--no-overlay` only the two files differ.

What an existing project must do: run the new setup file once, as for every update. The window then opens with the next session. To keep things as they were, run setup with `--no-overlay`.

### Added
- `uak overlay`: opens the window (`--stop` closes it, `--status` says whether it is on, open and which Python shows it, `--text` prints the same lines in the command window, `--demo` plays a made-up task). The session-start hook opens it by itself when the overlay is on. One window per project.
- The window (`AgentKit/tools/overlay.py`, Python's own tkinter, nothing to install where Python has it): who, what and why; a moving picture per kind of work (read, search, edit, build, test, Unreal editor, version control, command, online, plan, hand-off, waiting for you, stopped by a safety rule, thinking, idle, done); the last steps; the team with the working specialist lit (it follows the project's roles, custom ones included, and any helper the hooks see; any number fits); the files of the task per folder (filled: changed, hollow: read); the last build and test results. Drag to move, pull the lower right corner to resize, double-click for the small view, right-click for the menu (see-through, stay on top, close). It remembers its place, size and view per project. Two options in its menu: Size (75 to 200 percent) and "Fade under the cursor" (off by default: under the cursor the part below the top bar goes nearly see-through and lets clicks through to the program behind; the top bar stays, and a click on it brings the window back until the cursor leaves it).
- `uak now "what" --why "why" [--who ROLE]`: the agent's own status line. The session-start hook's text, the Director's playbook, the reporting rule and every agent file ask for it at the start of each step (specialists with their role id). The root guide does not: it has a size limit and no room.
- The activity log `AgentKit/.local/activity.jsonl`: `uak hook` writes one plain line per action it sees (in all five agents with hook lines), a question when it asked ("Waiting for your yes"), a stop when it refused, specialist starts and ends, the end of a turn; `uak build` and `uak test` write their results; `uak start` writes the task's name. The file is cut back when it passes 300 KB. Agents cannot change it.
- Claude Code only: three background hook lines (`"async": true`) for what the blocking hook lines never see: reads, searches, hand-offs and the plan (PreToolUse without a matcher), your request (UserPromptSubmit) and Claude Code's own permission question (PermissionRequest). Claude Code does not wait for them, and they answer nothing.
- Setup: `--overlay` and `--no-overlay`, the answer `overlay` (also in an `--answers` file), a question under "Customize more", a note, and the `uak doctor` line `overlay`. Uninstall asks an open window to close first.
- `tools/test_60.py`: the group `t_63_overlay` (18 checks: setup on and off, the lines the hooks write, `uak now`, `uak overlay`, the window's own logic without a screen).

### Still open
- "Fade under the cursor" was tried on Linux only (a simulated mouse on a virtual screen: the fade, the clicks that pass through, the click on the top bar, leaving and coming back). The Windows way of letting clicks through (a window style set through `ctypes`) follows Microsoft's documentation and was never run. On a Mac there is no such way: the window fades as a whole (severity 3).
- The window was never seen on a real Windows or Mac screen: it was built and tried on Linux with a virtual screen. Python's tkinter draws the same shapes everywhere, but fonts, screen scaling and the frameless window can look different (severity 3).
- Whether Unreal's own Python has tkinter on every engine version is not known. Without one, and without another Python on the PC, the window cannot open; `uak overlay --status` and `uak doctor` say so, and `uak overlay --text` works everywhere (severity 3).
- Claude Code's background hook lines rest on its documentation ("Run hooks in the background"); they were not tried in a real session. A Claude Code that does not know `"async"` would run them as blocking lines: about a third of a second per action, nothing else (severity 2).
- A question stays on the window until the asked action has run. During a long action that you allowed, it can still say "Waiting for your yes" until the action ends (`uak build` and `uak test` are not affected: they report by themselves) (severity 2).
- In Cursor, Copilot, Gemini CLI and Antigravity the window shows edits, commands and editor calls, but not reads and searches: their hook lines do not see those (severity 2).
- The open bugs of 6.2 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.2

Five fixes from a check of 6.1 (first setup, upgrades, `--readonly-mcp`, the hooks on everyday commands, the `uak` commands). No new feature.

What generated projects get that differs from 6.1: nothing but the version strings and `AgentKit/tools/uak.py` (the hook's three new answers and the doctor's advice). Every agent file, rule, skill and setting is as 6.1 wrote it.

What an existing project must do: run the new setup file once, as for every update.

### Fixed
- An agent could switch every hook off with one allowed write. `AgentKit/.local/python.txt` names the Python that AgentKit's tools and hooks start with, and it was the one kit file the hook did not refuse. With a wrong line in it no hook answered any more, and `uak doctor` through the launcher printed nothing either. The hook now refuses a write to it or a delete of it, by the edit tools and by shell commands. Came with 4.3 (severity 4).
- An agent could run setup itself with other settings, without a question: `AgentKit/agentkit --yes --no-hooks`, `--delegation flexible`, `--uninstall`. The hook now asks before a setup run that changes a setting, uninstalls or has no `--yes` (also behind `python`, `sh`, `cmd /c`, `bash -c`, and with a shortened option). A plain re-run with the saved answers and a run that writes nothing (`--dry-run`, `--diff`, `--doctor`, `--version`) pass as before. A read-only role's setup run is refused. Came with 4.3 (severity 3).
- A shell command that wrote outside the project was never asked about, also not for the agent programs' own settings, where a line can switch the hooks off (`echo ... > ~/.claude/settings.json`). The same write by an edit tool was asked about. The hook now asks before a shell write to `.claude`, `.gemini`, `.cursor`, `.copilot` or `.codex` in the home folder (not Claude Code's own plan and memory files), to `.claude.json`, to a shell or git start file in the home folder, to a PowerShell profile file, and under `/etc`. It now reads `~`, `$HOME` and `%USERPROFILE%` at the start of a shell path as the home folder; before, such a path counted as a file in the project. Came with 4.3 (severity 3).
- `uak doctor` gave the wrong advice for `--readonly-mcp` when the server was added to the MCP file after setup had run: "is your own copy ... copy what changed from X.agentkit-new", a file that was not there, and "no agent in this project can give it". It now says the role file does not give the server yet and to run setup again. The own-copy advice stays for a role file setup really kept. Came with 6.1 (severity 3).
- An `--answers` file was only checked for types. A value that is none of setup's choices (`"game_mode": "multiplayer"`, `"lang": "cpp_only"`, `"editor_link": "Native"`) or a port such as 99999999 was taken without a word and gave a setup that fit nothing: a multiplayer game without its network roles, an MCP address nobody can open. Setup now refuses such a file in plain words and changes nothing, warns about a key it does not know, and README has the section "Answers file" with every key. Came with 4.3 or an earlier release (severity 3).

### Added
- `tools/test_60.py`: the group `t_62_check_fixes` (17 checks; 10 fail on 6.1).

### Still open
- A shell write elsewhere outside the project (another folder of your home folder, another drive) is still not asked about: agents keep scratch files there, and the hook cannot tell the two apart. PowerShell's `$PROFILE` variable is not read (a profile file written by its path is) (severity 2).
- Small findings of the same check, not fixed: typing `all` at the read-only MCP question saves a server named "all"; one setup question says "committed for the whole team" in a project without version control; Ctrl-C in the middle of setup can leave the hook lines without the tools they call, with no hint to run setup again (running it again repairs it); the hook asks about a few harmless git commands (`git clean -n`, `git restore --staged`); a `.vscode/mcp.json` with comments is skipped with only a "?" line; as root with shared Perforce files a read-only file is rewritten without `p4 edit`; an uninstall before the first Perforce submit prints a `p4 delete` failure although everything was cleaned (severity 2 each).
- The open bugs of 6.1 and 6.0 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.1

New: the code reviewer and the Kit Doctor can use other MCP servers of yours to read. You asked for this (Question 1 of the 6.0 report). Nothing changes until you use it.

How to use it:
1. Find the server's name in your agent's MCP file in the project folder (for Claude Code, `.mcp.json`; for example `"docs": {"type": "http", "url": "https://docs.example.com/mcp"}`, where the name is `docs`). Claude Code skips an entry without `"type"`.
2. Open a command window in the project folder (Windows: in File Explorer, type `cmd` in the address bar and press Enter) and run `ue_agentkit_setup.cmd --yes --readonly-mcp docs` (macOS/Linux: `python3 ue_agentkit_setup.cmd --yes --readonly-mcp docs`; several names: `docs,jira`). Without options, a first run asks; on a later run choose "Change project settings". An `--answers` file takes `"readonly_mcp": ["docs"]`.
3. Read setup's notes: they say, per agent, what the two roles got. Later runs keep the answer; `--no-readonly-mcp` takes it back.

What generated projects get that differs from 6.0: without the option, nothing but the version strings and `AgentKit/tools/uak.py` (the hook and `uak doctor` learned the option). With the option: in Claude Code the two roles' `tools` list gets `mcp__docs__*`, and `disallowedTools` names the editor's MCP servers one by one instead of `mcp__*`; in GitHub Copilot their `tools` list gets `docs/*`; in Gemini CLI `mcp_docs_*`. Their own text gets one line that names the servers and says: read only, ask the Director before a change. The Kit Doctor's wall check knows those entries.

What an existing project must do: nothing. To use the option, run setup with it as above.

Why this is 6.1 and not 7.0: the kit's rule is that walls only get narrower in a minor release. This option widens the two read-only roles' reach, but only when you turn it on, and you asked for it. Without it, every wall is exactly as in 6.0.

### Added
- `--readonly-mcp NAME[,NAME]` and `--no-readonly-mcp`, the answer `readonly_mcp` in `project.json` and in `--answers` files, and a setup question when your MCP files hold servers other than the editor's.
- The editor stays closed to the two roles, whatever you type. Setup refuses AgentKit's own `unreal-mcp`, Epic's MCP proxy, a wildcard, and any entry that runs `uak mcp-proxy` or Epic's proxy or names unreal-mcp. It also refuses an entry that points at the editor's port or Epic's default port 8000 on an address that may be your computer (`localhost` in any spelling, a plain number address, your PC's name, a name without a dot, `host.docker.internal`, `*.local` and the like), also written without `http://` in a gateway's arguments, and an entry whose address is filled in later from a variable (`${UE_PORT}`, `$UE_PORT`, `${input:port}`, `%UE_PORT%`).
- In Claude Code the hook checks the entry again at every call and refuses the call when it reaches or may reach the editor. On an allowed server it lets through without a question only a tool whose name reads as reading (get, list, search and the like). It asks about every other tool, refuses one that creates or edits something there, and refuses the editor's own tools (`call_tool`, `list_toolsets`, `describe_...`, `execute_...`, toolset tools) whatever their arguments.
- Names are compared as each agent compares them: allowing `a` never gives a server named `a__b`, `a_` or `a_b`. Gemini CLI cannot take a name with `_`. Antigravity's documentation shows no way to give a role one server; AgentKit could not read Devin's and Kiro's documentation. So their roles get none, and setup says so.
- Setup and `uak doctor` say when something keeps a role from an allowed server: an `.mcp.json` entry without `"type"` (Claude Code skips it), a role file you changed yourself (setup keeps it, so it gets nothing; copy the change from its `.agentkit-new` file), or a server of the same name in your own Claude Code settings (`~/.claude.json`), which Claude Code uses instead of the project's (the hook then asks before each call).
- `uak doctor`: the line `read-only MCP` (which servers the two roles may use, and a warning for each of the cases above, a name in no MCP file, or an entry that now points at the editor).
- `tools/test_60.py`: the groups `t_readonly_mcp` and `t_readonly_mcp_round2` (the option's flows, the files per agent, every editor trick at setup and at call time, name parsing, hook answers, `uak doctor`, and a project without the option against 6.0).

### Still open
- Not tried in a real agent session: that a Claude Code subagent spawned by the Director gets exactly these tools. Claude Code 2.1.327 was started with the role file as its main agent (`claude --agent`, no model reached): it got the allowed server's tools and no other MCP tool. Copilot and Gemini CLI were not run (severity 3).
- In GitHub Copilot and Gemini CLI no hook sees MCP calls, so an allowed entry changed later to point at the editor is only caught by the next setup run or `uak doctor` (severity 3).
- An allowed entry that reaches the editor through a name only your network knows (a company DNS name that leads back to your PC) is not recognized by its address. In Claude Code the hook still refuses the editor's own tools by name; in Copilot and Gemini CLI nothing does (severity 2).
- A tool whose name reads as reading can still change something through what it is given: a `query` tool that takes any SQL passes in Claude Code without a question. The hook judges tool names only (severity 2).
- A name that setup refuses (`*`, `unreal-mcp`) stays saved in `project.json`, and setup repeats its note on each run until you run setup with only the names you want (severity 1).
- The open bugs of 6.0 are unchanged; `MAINTAINING.md`, "Current state", lists them.

## 6.0

There is no 5.9 release: 6.0 follows 5.8. The number jumps because this is a big release. Nothing changes in how you update: run the new setup file on your project as before.

Fixes for what a test of 5.8 against three outside changes found: Gemini CLI and Google Antigravity, Epic's Claude Code plugin with its optional MCP proxy, and Unreal Engine 5.9 with its Unreal Assistant panel. The three bugs 5.8 left open were looked at again: two are fixed, one stays open and is said plainly. Each fix only narrows what agents may do, or makes the kit's text true. Before 6.0 was sent to anyone, its first build was checked once more, and the fixes for what that check found were checked again; what both checks found is fixed in this release too, and the bugs that 5.8 also has are in the list below. The number 6.0 is the kit's own version: it is not an Unreal Engine version (kit 6.0 does not mean Unreal Engine 6), and the kit was checked on the same engines as before, Unreal Engine up to 5.8. Checked means: compared with Epic's documentation and tested with stand-in engines; the tests never started a real Unreal Editor.

What generated projects get that differs from 5.8 (walls and editor link): the version strings (6.0 in the setup file, `uak`, AgentKitBridge and AgentKitGraph; both plugins' `Version` numbers go up by one); Claude Code's hook line for MCP tools now fires for every MCP server (`mcp__.*`) and is written with and without an editor link; the Claude agent files of the read-only roles get a `tools` list (reading tools only, plus AgentKitBridge's read-only tools by name) and, with Epic's MCP or no editor link, `mcp__*` in `disallowedTools`, and their live-editor line no longer names one server; in every other agent's files the last lines of the code reviewer and the Kit Doctor change (a read-only wording about the live editor that fits the file's own tool list), and in a project without an editor link they get one new line, in Claude Code's files too; `uak.py`; `AgentKit/project.json` gets the list of the read-only roles (`roles.readonly`), which the hook reads; text in `CLAUDE.md`, `AgentKit/README.md`, the Kit Doctor, and the details of the `agent-safety` and `ue-editor-link` rules; with strict delegation, the Director's text, the root `AGENTS.md` and the digest say that changes through the editor link go to a specialist too, and where not every agent with hooks tells them who made a call, the Director's and the Kit Doctor's text say for which agents the hook log names who. A project whose `.uproject` sits in a subfolder of the folder agents are opened in also gets a second settings file in that subfolder (`.claude/settings.json` or `.claude/settings.local.json`, and `.gemini/settings.json`). With local files, Claude Code's hook lines in `.claude/settings.local.json` change to a line that finds the launcher from any folder.

What generated projects get that differs from 5.8 (Google agents and hook text): a project with Antigravity gets `.agents/hooks.json` (AgentKit's hooks under the name `ue-agentkit`), the folder rules as `.agents/rules/uak-ue-cpp.md` and `.agents/rules/uak-ue-config.md`, a `tools` line in every specialist's file in `.agents/agents/`, and `inheritMcp: false` in its code reviewer and Kit Doctor files; a project with Gemini CLI gets one more hook line in `.gemini/settings.json` (`SessionStart`), and its hook lines now read `sh "${GEMINI_PROJECT_DIR}/..."`; on Windows with local files or without version control, Gemini CLI's hook lines start Python through PowerShell and Antigravity's run `uak.cmd` through cmd.exe. Where an agent other than Claude Code has hooks, the `agent-safety` rule (and so the root `AGENTS.md`) gets one more line: hooks that run say so at session start (Claude Code has that line in `CLAUDE.md`). In a project where one enabled agent has hooks and another has none, every sentence about hooks in `AGENTS.md`, the rules, the Director, the Kit Doctor, the digest and the `touched-files-list` and `uak-task` skills names the agents that have them, and says what holds for the others; a project where every agent has hooks keeps its sentences. The Kit Doctor's hook step is rewritten agent by agent, and its editor-link step says per agent what keeps a read-only role from Epic's proxy. The report rule and the `touched-files-list` and `uak-task` skills ask for specialist runs only where Claude Code, Cursor or Copilot has hooks. The code reviewer's step 1 changes. `AgentKit/README.md` names Antigravity. A project in which no agent has hooks gets the code reviewer's step 1, the Kit Doctor's lines on Antigravity and its new hook step ("no agent of this project has them", not "Hooks are off"), the Director's and the Kit Doctor's line on filing kit problems without its clause on hooks, and the `AgentKit/README.md` text. The root `AGENTS.md` has a size limit (12,000 characters), and the new lines must fit: with Claude Code alone nothing changes there; with the usual mixed sets (Claude Code and Codex; Claude Code, Codex, Cursor, Gemini CLI and Copilot) the specialists keep their one-line descriptions; with more agents, or with strict delegation on top, the root `AGENTS.md` lists the specialists by name and points to the Director's table for what each one does. `AgentKit/custom/README.md` (written once, for new projects) names the new hook facts for your own rules.

What generated projects get that differs from 5.8 (texts, Epic's own skills, Unreal 5.9): Claude Code's shell-form hook lines spell the project folder `"${CLAUDE_PROJECT_DIR}"` (5.8: `"$CLAUDE_PROJECT_DIR"`). `CLAUDE.md` gets one line on Epic's Unreal skills for Claude Code; the `ue-editor-link` rule gets the section "Next to Epic's own skills", new sentences on Python in Epic's MCP server and on saving; `agent-safety` gets a section on other tools' instructions; `ue-build` two sentences; `AgentKit/README.md` and the Kit Doctor one each. With Epic's MCP as the editor link, the sentences that said "no live Python" change in the root `AGENTS.md` (the "Live editor access" line), in every agent file's live-editor line, and in the `uak-editor` and `uak-asset-audit` skills, the `ue-content` rule and the Blueprint engineer, build tools engineer, tech artist and world builder roles. `AgentKit/tools/uak.py` changes (hints, tool discovery, `uak pystub`, the `Epic skills` doctor line, the question before Epic's MCP plugins go into the `.uproject`). A project on Unreal 5.9 gets its own text in those places and in `ue-version-notes` (5.8 gave it the 5.8 text); a project on 5.8 or older gets no 5.9 text; on an engine newer than 5.9, three texts say that the engine is newer than what they describe. Setup's note on Epic's MCP server is reworded for both engines. Nothing else.

What an existing project must do: run setup once (Regenerate); with shared files, commit or submit the changes as usual. On Claude Code the read-only roles (code reviewer, Kit Doctor) now get no tool of any MCP server except AgentKitBridge's read-only tools. In the five agents with hooks, an agent can no longer change the agent, skill and rule files setup generated (`.claude/agents/uak-*.md` and the like): put a change in `AgentKit/custom/` and re-run setup, or edit the file yourself. If you installed Epic's MCP proxy: setup leaves its entry alone. Where the project uses Epic's MCP server and the proxy connects to the editor's port, the proxy is the one connection and setup takes its own `unreal-mcp` entry out of that file. With AgentKitBridge, or while the proxy points at another port, AgentKit's own entry stays (it is the one that reaches the editor) and a note says so. If you use Antigravity: add "Google Antigravity" in setup (a computer with only Antigravity was taken for a Gemini CLI one; setup and `uak doctor` now tell you when a project still carries that mistake, with the command to run), then check its hooks once: start Antigravity in the project folder, trust the folder, and ask the agent whether its session started with "UE AgentKit 6.0 hooks are active". Gemini CLI shows its hook warning once more, because one hook line is new. If you use Epic's Unreal skills for Claude Code, nothing more is needed: after the re-run the agent is told which instructions win. On Unreal 5.9, read the README section "Unreal 5.9 preview and the Unreal Assistant panel" first. Still true from 5.8: with shared files, every teammate on Windows who uses Claude Code needs Git for Windows.

### Fixed
- Epic's optional MCP proxy took the read-only wall away. Its installer renames the editor's MCP server in `.mcp.json` to `unreal-mcp-proxy`, and every wall named only `unreal-mcp`: the tool lists of the code reviewer and Kit Doctor, the hook line, the hook itself and the role text. Those two roles could then change or delete assets through the editor, and nothing said so. The main agent could also make that swap itself without a question. Now the hook line fires for every MCP server, the hook knows the editor's server by its name (`unreal-mcp`, `unreal-mcp-proxy`, `unreal-mcp-5-8`) or by what the project's MCP files point at, the read-only roles get a tool list that gives them no MCP tool under any name, and a change to the MCP servers (`.mcp.json` and the other agents' MCP files, Epic's proxy installer, `claude mcp add`) needs your yes. The hook reads such a command word by word, so a path, quotes, `npx`, an option before `mcp` or a variable does not hide it, and a line that only mentions those words (a search, a commit message) is not asked about. A read-only role's call to an MCP server the kit does not know is asked about. The wall came with 5.8, the one-name hook line with 4.3 (severity 5).
- Setup moved the editor port away from a team's proxy setup. With Epic's proxy entry in `.mcp.json` (its real address kept under `_upstreamEntry`, usually port 8000), setup did not see that port and set the editor to its own, so the agents and the editor no longer met, with no note. Setup now takes the port from the proxy entry on a first run, and prints a port mismatch note when the two differ later, with the two ways to fix it. When it cannot read which port the entry connects to, it says so. This is only for a project that uses Epic's MCP server: with AgentKitBridge the proxy belongs to Epic's own server and is never taken for the project's editor connection. From 5.0 or earlier: setup never read the port of an entry it did not write (severity 4)
- Claude Code's walls were gone when it was not started in the folder setup names. Claude Code reads `.claude/settings.json` (hooks and deny rules) only from the folder it is started in. In a repository with the game in a subfolder, an agent started next to the `.uproject` had no hooks and no deny rules, while `CLAUDE.md` (which does load there) said the hooks were on. With local files the hooks loaded there, but their line did not find the launcher: on Linux that blocked every edit, on macOS the hooks failed without a word. Now the `.uproject` folder gets its own copy of the hook and deny settings, the local-files line finds the launcher from any folder of the repository, `CLAUDE.md` tells the agent to stop and tell you when its session start did not show `UE AgentKit ... hooks are active`, and setup's notes and `uak doctor` (line `hooks folder`) name the folders. Gemini CLI, which reads its settings the same way, gets the same copy. Came with 4.3 (severity 4).
- Google Antigravity got no hooks. Antigravity (the App, the IDE and the `agy` command) has had hooks since agy 1.0.8 (June 2026), in `.agents/hooks.json`; the kit wrote none, and its label said the adapter was checked in October. Since Google moved free, Google AI Pro and Ultra users from Gemini CLI to Antigravity on 18 June 2026, most individual Google users had no walls from AgentKit: nothing blocked edits to assets or build products, nothing asked before a submit or push, and no edit was logged. Setup now writes the hooks in Antigravity's own layout (hook names at the top, `PreToolUse` and `PostToolUse` for every tool, `SessionStart`, `Stop`; timeouts in seconds), and `uak hook --agent antigravity` reads its input (`toolCall.name`, `toolCall.args` with `TargetFile`, `CommandLine`, `Cwd`; both sets of file-tool names Google's texts use; MCP calls) and answers in its format (`deny`, `force_ask`, `allow`; always one JSON object and exit code 0). Built from Google's documentation and the agy changelog (1.5.8); not run in a real Antigravity. Antigravity does not stop when a hook line fails, so no text says these hooks protect: the session-start line and `uak doctor` (line `hooks seen`) are the proof. The hook leaves Antigravity's own plan, task and scratch files alone (the `brain` folder of its data folder under `~/.gemini`), judges an MCP tool called through `call_mcp_tool` by the tool it calls, reads text typed into a running task like a command, does not log a call that failed, and asks you when it cannot see which file an edit changes or when it fails itself. The Antigravity adapter is from 5.0 or earlier, and Antigravity has had hooks since June 2026: in 5.8 and the releases before it since then (severity 4)
- Every agent was told that hooks protect it, as soon as one enabled agent had hooks. With Gemini CLI and Codex, or Gemini CLI and Antigravity, the shared `AGENTS.md` said "Tool hooks enforce part of this", the reporting rule called the hook log the ground truth, the Director was told the hooks keep the handoff note current and ask before a task undo, and the Kit Doctor had the Director try an asset edit "to prove the wall" in any agent; setup said "Tool hooks installed for Gemini CLI" and never named the agents without. Now each of those sentences names the agents that have hooks when another enabled agent has none, says what holds for the others, and the wall test is only for an agent with hooks whose session got the `hooks are active` line. Setup's notes ("NO tool hooks for ...") and `uak doctor` (`hooks NONE for ...`) name the agents without hooks. With local files, an agent whose hook file is in version control no longer counts as having hooks in the text. In a project where no agent has hooks, no sentence speaks of hooks that read, deny or ask. Came with 4.3 (severity 4).
- Setup took an Antigravity computer for a Gemini CLI one, and missed Antigravity when `agy` was not on PATH. Every Antigravity product keeps its files under `~/.gemini`, which setup read as "Gemini CLI is installed"; it looked for Antigravity only in `~/.gemini/antigravity` (the App's folder) and on PATH, where `agy` often is not. `setup --yes` then turned on Gemini CLI, a tool Google no longer offers those users, and wrote no Antigravity files. Gemini CLI now counts as installed only when the `gemini` command is there (its old files in `~/.gemini` stay after a move to Antigravity); Antigravity is found by `~/.gemini/antigravity-cli`, `~/.gemini/antigravity`, `~/.gemini/antigravity-ide`, `~/.gemini/config`, `~/.gemini/bin/agy.version.json`, `~/.local/bin/agy` and `AppData/Local/agy/bin`. The agent list (`--list-agents`, the setup question) says who Gemini CLI is for now. A project that 5.8 set up as Gemini CLI on such a computer keeps its agent list (a teammate may use Gemini CLI): setup, `setup --doctor` and `uak doctor` now say that this computer has Antigravity and no `gemini` command, with the command that adds Antigravity, and a setup run with questions offers the switch. From 5.0 or earlier (severity 4)
- Gemini CLI's hooks did not run on Windows, and setup said they protect you. Gemini CLI runs hook lines in PowerShell there, and the kit's line is an `sh` line, which cannot run there: the hooks did not work (most likely every call went through unchecked), with only an info line in `uak doctor`. With local files or without version control, setup on Windows now writes a line PowerShell can run (Python started directly with the call operator; built from Gemini CLI's source, read by a test the way PowerShell reads that shape, not tried on a real Windows PC). With shared files the `sh` line stays (one file serves every teammate's system, and a settings file has no per-system field): setup now says on every system that Gemini CLI on Windows has no hooks then, `uak doctor` on Windows warns, and README and QUICKSTART say it. Gemini CLI also gets a `SessionStart` hook line, so its sessions show the `hooks are active` line. The same holds for Antigravity, which runs hooks through cmd.exe on Windows. As in 5.8 for the shared-files case (severity 4).
- Setup's security note about Epic's MCP server ended with "(it has no Python tool)", and the `ue-editor-link` rule, the `uak-editor` skill, the root `AGENTS.md`, every agent file and `uak`'s hints said "no live Python". Epic's own README for its Claude Code plugin says the server's script tool, `execute_tool_script`, "executes arbitrary Python inside the editor process", and Unreal 5.9 has `execute_python`, which runs any editor Python. So the note told the owner that the login-less server was less dangerous than Epic says it is. The note now says what is confirmed: the server has no login, any other program or user account on the computer can call it while the editor runs, and its tools can change and delete things in the project; on 5.8 it quotes Epic's README and says AgentKit could not confirm how far that goes; on 5.9 it names `execute_python`. The agents' texts say that this kit found no editor Python tool in stock 5.8, that `execute_tool_script` calls the other tools and so can change what they can, and that `PythonScriptingTools` (`execute_python`) is real editor Python where the editor lists it. The walls already treated both tools as writers (denied for the read-only roles; with strict delegation the Director's script is judged by its text); tests now pin that. The note came with 5.6, the agents' text with 5.0 or earlier. Unsure between 3 and 4; rated 4, because it is a security statement shown to an owner who is not an expert (severity 4).
- On Windows, the read-only roles could run any program through PowerShell without a question. PowerShell starts a program with the call operator (`& "C:\Program Files\Git\bin\git.exe" push`), by its path (`.\Scripts\deploy.ps1`) or from a variable (`& $tool`). The hook took all of these for plain values and let them pass, so the code reviewer and the Kit Doctor could push, submit, run a script or run editor Python, while the plain `git push` was denied. The hook now reads what is called as the command: the same commands are denied as in their plain spelling, and a program it cannot name is asked about. An expression that runs text or a script block (`$ExecutionContext.InvokeCommand.InvokeScript("...")`, `$sb.Invoke()`) is asked about too. Read from the command text only; not run on a real Windows PC. Came with 5.8 (severity 4).
- The question before a push, a submit or a recursive delete was skipped when part of the command was in quotes: `git "push"`, `git -C "my repo" push` (a folder with a space in its name), `p4 "submit"`; when the program came from a variable set on the same line (`G=git; $G push`); and for `/bin/rm -rf` and `git reset HEAD~1 --hard`. The same commands also went out unasked behind a program that runs another one (`timeout 60 git -C "my repo" push`, `sudo -u build ...`, `nice -n 10 ...`, `env -i ...`), with an escaped space (`git -C my\ repo push`), through PowerShell's `Start-Process -FilePath git -ArgumentList "push"`, and through `eval "..."`. The hook now also reads each command word by word, with the quotes taken off, and it looks for the program and its verb at any place of a command, so it no longer matters what stands in front (`watch`, `busybox`, `flock`, `npx`, `ssh host`, `docker run`, `find -exec`, `cmd /c`, or a program nobody listed). Text that is run later is read the same way: the text behind `eval`, `sh -c`, an alias or a trap, text kept in a variable, and a here-document. A command that an agent hides on purpose (a program name built from pieces, escaped quotes) can still get through. Came with 4.3. Unsure between 3 and 4; rated 4, because a push from a folder with a space in its name could go out unasked (severity 4).
- `sed` with `-i` written together with another option was not seen as a change to a file: `sed -Ei`, `sed -ri`, `sed -ni`, `sed -Ei.bak`, and `--in-place=.bak`. The hook only knew `-i` on its own. With `sed -Ei ...` the code reviewer and the Kit Doctor could change any file, the Director could change source files under strict delegation, and any agent could change AgentKit's generated files (the role files that hold the tool limits, `AgentKit/project.json`), binary assets and files under `Saved/`. The hook now reads sed's options the way sed does. Came with 4.3; the read-only roles' part with 5.8 (severity 4).
- Gemini CLI's hooks broke when the game sits in a subfolder whose name has a space. In a repository with the game in a folder such as `My Game`, the hook line in the repository's `.gemini/settings.json` was `sh $GEMINI_PROJECT_DIR/My Game/AgentKit/tools/uak hook ...`: the shell cut it at the space and failed. Gemini CLI then blocked every file write and shell command (or, where `sh` is bash, ran no hook at all while setup said they were installed). The line now keeps the whole path in quotes (`sh "${GEMINI_PROJECT_DIR}/My Game/AgentKit/tools/uak" hook ...`). Every hook line of every agent was run in the tests, the way its agent runs it, from folders with a space, a `$`, a backquote and a quote in their names. From 4.3; unsure between 3 and 4, rated 4: in that layout Gemini CLI could not edit or run anything (severity 4).
- A setup re-run put a direct `unreal-mcp` entry back next to Epic's proxy entry, so the agent had two connections to one editor (Epic says to keep one). Where the project uses Epic's MCP server and the proxy connects to the editor's port, setup now writes no second entry and takes its own entry out. It never removes the only entry that works: with AgentKitBridge its own entry is always written and kept, and while the proxy points at another port its own entry stays until the ports match. One note says which entry is whose, in every agent's MCP file. In 5.8 and older (severity 3)
- `uak doctor` said the editor link was fine while the agent's own MCP file was wrong: it only asked the address `uak` itself uses. It now reads each enabled agent's MCP file (line `MCP config`) and warns about another port than the project's, two Unreal connections in one file, a missing entry, hook lines that do not fire for every MCP server, and read-only roles without their tool list. For Epic's proxy it says per agent what keeps a read-only role from it: hooks and tool lists on Claude Code, a tool list on Copilot, Gemini CLI, Antigravity, Devin and Kiro, and a warning for every other agent, where only the rule text does. The Kit Doctor's own text says the same, agent by agent. In a project without an editor link, `uak doctor` still names an entry for the editor that an agent's MCP file holds. In 5.8 and older (severity 3)
- Strict delegation did not stop the Director's changes through the editor link: the hook denied its file edits but let `call_tool` with `set_properties` pass. The hook now denies the Director's editor writers, asks about scripts, console commands and tools it cannot judge, and leaves its own checks open (reading, compiling, tests, logs, screenshots). It judges every name in a call, so a second name cannot hide a writer and a name such as `GetAndDelete` or `CheckOutFile` is no read; it reads a script by what the script calls; it covers `uak py -c` and `uak console` in every spelling of the launcher (`python3 AgentKit/tools/uak.py ...`, behind `timeout`, with the code in a variable) and a shell command that talks to the editor's port; and a server that no project file names counts as the editor's when its call is shaped like one, or when Claude Code's own config (`~/.claude.json`) points it at the editor's port. On Claude Code only: the other agents' hooks do not tell which agent called. Came with 4.3 (severity 3).
- README and QUICKSTART never named Antigravity, and listed Gemini CLI as the Google agent with hooks. They now name Antigravity (the App, the IDE and `agy`), say that Gemini CLI is only for Gemini Code Assist and paid API keys since June 2026, and say which five agents have hooks and that the others have none. In 5.8 and older; Google's move was in June 2026 (severity 3)
- Antigravity's read-only roles (code reviewer, Kit Doctor) kept the editor's MCP tools: their `tools` list takes the edit and shell tools away, but Antigravity hands a custom agent the workspace's MCP servers apart from that list. Their agent files now set `inheritMcp: false`, the switch Google's documentation gives for it (not run in a real Antigravity). Unsure between 3 and 4; rated 3, because Antigravity asks you before an MCP call unless you turned that off. From 5.0 or earlier (severity 3)
- Next to Epic's Unreal skills for Claude Code, the agent had two opposite build instructions and nothing said which wins. Epic's `unreal-mcp` and `create-toolset` skills say to compile with Live Coding after C++ edits, a new `UPROPERTY` or `UFUNCTION` included; the kit says such a change needs a full build with the editor closed. Epic's Unreal MCP page says the same as the kit for tool functions (a new `UFUNCTION` needs an editor restart); Epic's Live Coding page says Live Coding can also take structural changes, with risks, and the kit still asks for the full build. `ue-build` now says its rule holds whatever another tool's skill says. A new section of `ue-editor-link`, "Next to Epic's own skills", says which side wins and why: this project's rules, because they know the project's engine, version control and setup. `CLAUDE.md` and `agent-safety` say it in one line each. `uak doctor` (line `Epic skills`) and setup's notes say the rule when they can see Epic's plugin (turned on in the project's or your own Claude settings, in a project `.claude/plugins` folder, or in your installed plugins) or Epic's MCP proxy entry in an agent's MCP file (the proxy's setup steps come with that plugin). In 5.8 and older: there since Epic's plugin exists (severity 3).
- With local files, nothing told agents that Unreal MCP is already on. Local files turn the plugins on through `Plugins/AgentKitMCP`, so the team's `.uproject` has no `ModelContextProtocol` entry; Epic's setup steps tell the agent to add `ModelContextProtocol` and `AllToolsets` there. The hook asked with a generic reason, and at autonomy `autonomous` it did not ask at all, so a file the whole team shares could change, which local files exist to avoid. The rule now says that MCP is already on and how, and the hook asks before such an edit at every autonomy level and says why. Came with 5.6 (severity 3).
- A project on Unreal 5.9 got Unreal 5.8 steps as facts: "its MCP server does not start by itself", "tick Editor Preferences > General > Model Context Protocol > Auto Start Server", "`list_toolsets`, then `describe_toolset`", "native 5.8 has no live Python tool". Epic's documentation of the 5.9 preview says the server starts with the editor, its settings are under Agentic Workflows, `describe_toolset` is gone (`describe_toolsets` and `describe_tools` replace it) and `execute_python` exists. A 5.9 project now gets what that documentation confirms, in the rules, skills, roles, version notes, setup's notes and `uak`'s hints, each marked as taken from Epic's preview documentation and not tried in a 5.9 editor; the version notes also say what is not known about the Unreal Assistant panel. A 5.8 project keeps its text. The report on 5.8 rated this 2 unless Epic's 5.9 pages confirmed the differences; they do, so it is a 3. From 5.0 or earlier: the text for Epic's MCP server was written for 5.8 only (severity 3)
- On Unreal 5.9 `uak` could not find the editor's tools. It asked for a toolset's tools with `describe_toolset`, which 5.9 no longer has, so Live Coding through the editor link, `uak py --live` and `uak console` said that the editor has no such tool. `uak` now uses `describe_toolsets` when that is what the editor lists, and reads the argument names of that tool and of `call_tool` from the tools' own descriptions, because Epic's page does not give them (`uak test` in the open editor does the same). Built from Epic's page and tested against a stand-in of that shape; not tried in a 5.9 editor. With the editor open and no mode given, `uak py` now says to try `--live` and no longer claims that the editor has no Python tool before it asked. From 5.0 or earlier: `uak` has asked that way since it knows Epic's MCP server (severity 3)
- An agent could rewrite the files that hold a role's limits, and the hook then forgot that the role was read-only. The tool lists of the code reviewer and the Kit Doctor are in agent files setup generates (`.claude/agents/uak-*.md`, and the same kind of file for the other agents). The main agent could change them without a question, although `AGENTS.md` said that edits to AgentKit's generated files are denied, and once `Write` was out of the file the hook took the role for a writing one. The hook now denies edits and shell writes to every whole file setup generated (agent files, skills, rule files; a change belongs in `AgentKit/custom/`, then setup), and it knows the read-only roles from `AgentKit/project.json` too, which agents cannot edit. That also holds when a command names those files through a wildcard, a loop or a variable, the usual way to change several files at once (`sed -i ... .claude/agents/uak-*.md`, `rm AgentKit/*.json`, `for f in ...; do ... "$f"; done`): every file such a name matches is judged like a named one, and a name the hook cannot spell out is asked about when one of AgentKit's files fits it. The same holds after `cd` into such a folder, inside `bash -c`, for a bash array, and in PowerShell for `$_.FullName` in a pipe or a `foreach` over `Get-ChildItem`. A search over the whole project (`for f in $(grep -rl Foo .); do sed -i ...`) is everyday work and is not asked about, so a loop like that can still reach a generated file. An agent can no longer move or delete the `AgentKit` folder itself either (without it no hook runs). Came with 5.8 (severity 3).
- Gemini CLI: a shell command run in another folder was judged as if it ran in the project folder. Gemini CLI's shell tool can name the folder a command runs in (`dir_path`); the hook ignored it, so `echo x > x.log` with the folder `Saved/Logs`, the engine folder or `AgentKit` passed. The hook now judges the command in that folder. Came with 4.3 (severity 3).
- Gemini CLI: Plan Mode could not save its plan. It writes plans into `~/.gemini/tmp/<project>/<session>/plans/`, which is outside the project; the hook denied that and told the agent to raise the autonomy level, which does not help there. Writes into Gemini CLI's own `~/.gemini/tmp` folder now pass (its settings and the rest of the home folder do not; also when `~/.gemini` is a link to a folder somewhere else), and the autonomy hint is given only where the autonomy level is the reason. Came with 4.3 (severity 3).
- Claude Code: every write of its own plan and memory files was asked about. Claude Code keeps its Plan Mode file in `~/.claude/plans/`, its saved memory in `~/.claude/projects/<project>/memory/` and the scratch files of a background session in `~/.claude/jobs/<id>/tmp/`, and writes them with its normal file tools. These folders are outside the project, so the hook asked "writing there needs the human's yes" for every plan and every saved memory, in the kit's main agent. Writes into these three folders now pass (also below `CLAUDE_CONFIG_DIR`); Claude Code's settings, `~/.claude/CLAUDE.md`, its agent files and the rest of the home folder are still asked about. The folders are from Claude Code's documentation; a live Plan Mode was not watched. Unsure between 2 and 3; rated 3, because the question came for every plan. In 5.8 and older (severity 3).
- When the editor closed or crashed in the middle of an answer, `uak py --live`, `uak console`, `uak test`, `uak build` and `uak doctor` ended with a Python error listing, `uak doctor` printed no report at all, and the error was stored as a kit problem, so the next `uak doctor` asked for a kit report. They now say that the editor closed the connection, point at `uak logs --crash`, end with exit code 3, and store nothing. On Unreal 5.9 a Python script can crash the editor, so this is where a plain message is needed. From before 4.3 (severity 3).
- Setup said "Tool hooks installed" for a settings file it could not change. When `.claude/settings.json`, `.gemini/settings.json` or another agent's hook file had comments, was not valid JSON or was not an object, setup left it alone, but its notes still said the hooks were installed and the shared texts told every agent that hooks enforce the rules. "Installed" is now decided from what the file really holds after the run. Such an agent counts as one without hooks in every text, a note says "Tool hooks NOT installed for ..." with the reason and the fix, and `uak doctor` says the same instead of "this kit has no hooks for it". For Gemini CLI, which reads comments, a file with comments that already holds the lines (added by hand) counts as installed; for Claude Code see the line after the next. `uak doctor` also no longer says "installed" for Cursor, Gemini CLI, Copilot or Antigravity when the lines that check a call before it runs are gone and only other hook lines are left. From 4.3 (severity 3).
- Hooks that a settings file switches off still counted as installed. Claude Code (`"disableAllHooks": true`), Gemini CLI (`"hooksConfig"` with `"enabled": false`, or AgentKit's hooks in its `"disabled"` list) and Antigravity (`"enabled": false` in the `ue-agentkit` group) each have a switch that leaves the hook lines in the file and stops them. Setup, the texts and `uak doctor` still said the hooks were there. They now say "switched OFF" and that the agent has NO hooks, and the texts treat it as an agent without hooks. The note names the file that holds the switch: for Claude Code that can be `.claude/settings.local.json` while the hook lines are in `.claude/settings.json`, or the other way round. Setup never changes the switch. A switch in Gemini CLI's own user settings, or in the Antigravity App's settings, is not seen. From 4.3 (severity 3).
- A comment in Claude Code's settings file switched its hooks off, and setup said they were installed. Claude Code does not read a settings file that has a comment (`//` or `/* */`) or a comma too many: it skips the whole file, so it has no hooks and no deny list from it (tried with Claude Code 2.1.325). Setup, `uak doctor` and `CLAUDE.md` still said the hooks were installed, and for a file with comments setup's own advice was to add its lines by hand, which leads to exactly this. They now say "Tool hooks NOT installed for Claude Code", name the file and tell you to take the comment out and run setup again. A switch inside such a file no longer counts as "switched OFF" either, because Claude Code never sees it. From 4.3 (severity 3).
- `"disableAllHooks": true` in your own Claude Code settings was not seen. That file (`~/.claude/settings.json`, or the folder `CLAUDE_CONFIG_DIR` names) counts for every project, and with the switch in it Claude Code runs no hook; setup and `uak doctor` said "installed". Setup's note, `setup --doctor` and `uak doctor` now say "switched OFF for Claude Code on this computer" and name that file. A project file that sets the switch to `false` wins, as in Claude Code. The files setup writes into the project stay the same, because your team shares them and a teammate has other settings. From 4.3 (severity 3).
- Antigravity never got the folder rules for `Source/` and `Config/`. The kit counted on Antigravity reading the `AGENTS.md` inside those folders, which Google's documentation says it does not do. Setup now writes them as `.agents/rules/uak-ue-cpp.md` and `.agents/rules/uak-ue-config.md` with `trigger: glob`, the way Google's rules page defines a rule that loads when the agent works on matching files, and the agent list no longer says "nested AGENTS.md" for Antigravity. Built from that page; not tried in a real Antigravity. From 4.3 (severity 3).
- The code reviewer and the Kit Doctor of every agent except Claude Code were sent to the live editor. Their files ended with the same line as the writing specialists: the editor's MCP server, "start it with `uak editor`", "use `uak py --headless`". These two roles must change nothing. With Epic's MCP server every tool can change the project, and on Codex, Cursor, OpenCode, Kilo and Augment nothing technical stops such a call; Antigravity's file said it although its own tool list gives the role no editor tool. Every read-only role of every agent now reads that it never starts the editor and never runs `uak editor` or `uak py`, and the line fits the file it stands in: "none for you" where the role's tool list names no editor tool; AgentKitBridge's read-only tools by name where the list grants them (a Blueprint-only project on the bridge: Copilot, Gemini CLI, Devin, Kiro); "you change nothing through it" where the agent has no such list. From 5.0 or earlier (severity 3)
- In a project where no agent has hooks (Codex alone, for example), the Kit Doctor was told "Hooks are off in `project.json`" and how to turn them on: "re-run setup, choose Customize more, enable hooks". Both were wrong: `project.json` said `"hooks": true`, and no setup answer gives Codex hooks. `uak` said "Hooks are off" in the same case (the task undo, the handoff note, `uak cl`), and the Director was told that "the hooks" read its commands. The Kit Doctor now tells three cases apart: hooks switched off in `project.json` (what they would add and how to turn them on); hooks on, but no agent of the project has them (not a fault, nothing to turn on; a fault only where the kit has hook lines for an agent and they are not installed); hooks on in some agents (agent by agent). `uak` says "no agent of this project has hooks", and `uak doctor` no longer tells a project without such an agent to turn hooks on. Came with 4.3 (severity 3)
- QUICKSTART's first paragraph said "hooks stop it from touching what it must not touch", and the README's first paragraph "tool hooks that enforce the safety rules", without saying when that holds. Hooks exist in five agents only; a hook line that cannot run does not block in Antigravity, and most likely not in Gemini CLI on Windows; Antigravity's hooks were never run. Both paragraphs now say that hooks check each action in five agents, that they can be off without a word, and that a session with hooks starts with the line "UE AgentKit ... hooks are active". A test now reads both files for such a promise. Came with 4.3. Unsure between 2 and 3; rated 3, because it is a safety promise in the first lines an owner reads (severity 3)
- A very long command line made the hook slow, and a hook that is too slow checks nothing. The hook looked for `git`, `p4`, `cm` and `uak` in a way that took four times as long for a line twice as long: about 6 seconds for 8,000 plain words, more than 20 seconds for 130 KB. The agents end a hook after 20 seconds and then run the command unchecked. Such a line now takes well under a second (8,000 words: 0.2 seconds; 1 MB: about 5 seconds). When the hook still cannot finish within 12 seconds, or a command names more files than it checks one by one (thousands of wildcards or names in braces), Claude Code, Copilot and Antigravity ask you, and Gemini CLI and Cursor deny that one call. Came with 4.3 (severity 3).
- In the test kit, a check failed on the first major version step. `tools/test57_handoff.py` asks the bundler for a version that is not the tree's, and it passed the next major version; when a release takes that step itself (6.0 after 5.8), that is the tree's own version, so the check failed and `tools/package.sh` would not have packaged the release. The check now picks a version that differs from the tree's, and `tools/test_60.py` (`t_major_version`) tries the step itself, also as a real build in a copy of the bundler. In `tools/` since 5.7. Unsure between 2 and 3; rated 3, because it would have stopped this release (severity 3).
- The code reviewer was told to run `git status` and `git diff` where it has no shell (Gemini CLI, Antigravity and others), and in a project with no version control. Step 1 now takes the change set from the brief, names the commands only for tools that allow them, and says to ask the Director for the file list otherwise. From 5.0 or earlier (severity 2)
- With strict delegation, the Director and the Kit Doctor were told that the hook log names who made every edit. Cursor, Gemini CLI and Antigravity do not tell the hooks who made a call, so for edits made there the log says "by unknown". In a project where every agent has hooks but not every one tells them (Cursor with Copilot and Gemini CLI; Claude Code with Antigravity or Cursor), the Director is now told to name the specialist itself for those agents, and the Kit Doctor is told for which agents the log names who. In 5.8 and older (severity 2)
- Setup said "Gemini CLI asks you to trust project hooks once". It does not ask: it shows a warning the first time and runs them. The note and `AgentKit/README.md` now say so. From 5.0 or earlier (severity 2)
- `uak doctor` did not name `.uproject` entries for Epic's MCP plugins the engine does not have (`ModelContextProtocol` or `AllToolsets` on UE 5.7, after steps written for 5.8). It now warns (line `missing plugins`). In 5.8 and older (severity 2)
- `uak doctor` checked the `claude` on PATH without saying so. A program that starts Claude Code itself (the Unreal Assistant panel, Zed, JetBrains) may run another copy. The line now names the program it asked and says this. Came with 5.8 (severity 2)
- An engine newer than the newest one the kit was checked against (5.8) was accepted without a word. Setup's notes, `setup --doctor` and `uak doctor` (line `engine newer`) now say so: setup and builds with the editor closed are not affected; Live Coding, tests in the open editor and `uak py --live` go through the editor link and were not tried there. A project that does not use Epic's MCP server as its editor link is told that what Epic changed in it does not touch its agents' instructions. On an engine newer than Unreal 5.9 the agents' texts also say that their engine is newer than anything the text describes. In 5.8 and older (severity 2)
- Epic's skill says "save first, then save again" (or to call the save tools); the kit says never to save over the human's unsaved changes. No text said which wins. The editor-link rule now says: ask the human to save, and save only what your task changed. In 5.8 and older: there since Epic's plugin exists (severity 2)
- Epic's toolset skill tells the agent to search `Intermediate/PythonStub/unreal.py`. The kit closes `Intermediate/` to agents (Claude's deny list, the rules) and tells them not to get around a denial, so that step was stuck. New command `uak pystub PATTERN` searches that one file (line numbers, the class a method is in, `--max`, `--json`); `Intermediate/` stays closed. On 5.9 the text also names Epic's own lookup tools. In 5.8 and older: there since Epic's plugin exists (severity 2)
- On UE 5.7 and older the kit's own editor server (AgentKitBridge) has the name of Epic's, `unreal-mcp`, so Epic's skill describes the wrong server there, and its troubleshooting asks for plugins that engine does not have. The rule and `CLAUDE.md` now say what `unreal-mcp` is in such a project, and the hook asks before `ModelContextProtocol` or `AllToolsets` go into the `.uproject` of a project whose engine has no such plugin, at every autonomy level; taking them out again is not asked about that way. In 5.8 and older: there since Epic's plugin exists (severity 2)
- In the test kit, the check "uak test refuses while editor open (bridge, no MCP)" and two more failed falsely when any program listened on port 8613, the fake project's editor port. They now run against a port the test itself holds closed. In `tools/` since 5.7; open in 5.8 (severity 2).
- When `uak hook` itself failed on a call, or got a tool input with brackets nested about 1,000 deep, it printed nothing and the call went through, also a call it would have denied. Before a tool call, Claude Code and Copilot now ask you ("AgentKit's hook could not check this call"), Gemini CLI denies an input that cannot be read, and the error is in `AgentKit/.local/hooks.log` as before. A hook error still never locks an agent out. Came with 4.3 (severity 2).
- An editor that takes the connection but does not answer (one that waits at a dialog box does this) made `uak test` wait 60 seconds whatever `--timeout` said, and `uak build` up to 15 minutes; an answer that only sent keep-alive lines made `uak` wait for ever; and these timeouts ended with exit code 1. The first requests now wait 10 seconds at most, `--timeout` counts for the whole answer, the message says that the editor may be busy or at a dialog box, and the exit code is 124 like `uak`'s other timeouts. From before 4.3 (severity 2).
- With another program on the editor's port, `uak` said `initialize failed: HTTP 200`. It now says that something answers there but it is not the editor's MCP server, names the port, and ends with exit code 3. From before 4.3 (severity 2).
- A `$`, a backquote or a quote in the name of the game's subfolder was read by the shell in the hook lines: `Game $HOME d` made the line look in another place (no hooks), and text between backquotes was run as a command on every tool call. Such characters are now escaped in every hook line. From 4.3 (severity 2).
- On macOS and Linux, with a backslash in the name of a folder between the workspace and the game, setup wrote the game's files into another folder (`Ga\me` became `Ga/me`). Setup now says that it cannot use that workspace and opens agents in the project folder instead. From 4.3 (severity 2).
- Setup ended in a Python error listing when the engine's version file (`Engine/Build/Build.version`) or the `.uproject` could not be read: an empty or cut-off file, a list, version-control conflict markers. It now names the file and says what is wrong; with a broken `.uproject` it stops and changes nothing. From before 5.8 (severity 2).
- `--answers` with a path that does not exist was passed over in silence: setup ran with the default answers and exit code 0. It now stops with a message that names the path and changes nothing. From before 5.8 (severity 2).
- With the graph plugin chosen but no yes to editor changes, `uak doctor` reported the plugin as missing and its hint ("re-run setup") did not fix it; with local files the setup note gave a wrong reason. The hint now names the missing yes (`--allow-editor-config`), and the note gives the true reason. From before 5.8 (severity 2).
- The report rule and the `touched-files-list` skill asked for "how many times each specialist ran" in a project whose only hooks are Gemini CLI's (and now Antigravity's). Those hooks have no event for a specialist's start, so `uak touched --summary` says "runs: none recorded". The texts now ask for the runs only where Claude Code, Cursor or Copilot has hooks, and a mixed project reads whose hooks count them. Came with 5.2 (severity 2)
- `uak doctor` did not name every `.agentkit-new` copy. Its line `conflicts` left out every folder called `Content`, also the one inside AgentKit's own editor plugin, so the copy next to a bridge file you changed (`Plugins/AgentKitBridge/Content/Python/...`) was missing from the list. Setup's own Changes list named it. `uak doctor` now looks inside AgentKit's plugins too. Came with 4.3 (severity 2).
- "Antigravity ignores rule files over 24 KB" (the Kit Doctor, `setup --doctor`): Antigravity cuts a rule file at 24,000 bytes, and `AGENTS.md` counts as one. The text says so, and `setup --doctor` checks `AGENTS.md` against that size too. From 5.0 or earlier (severity 1)
- Claude Code's shell-form hook lines spelled the project folder `$CLAUDE_PROJECT_DIR`, the spelling its hooks page warns about. They now use `"${CLAUDE_PROJECT_DIR}"`, as that page asks. Tried in Claude Code 2.1.323 on Linux: `sh` expands it from the environment like the old spelling, also with a `$`, a quote and a space in the folder name. What the line does is unchanged (on Windows it still needs Git Bash). Came with 4.3; open in 5.8 (severity 1).
- Taking AgentKit's hook lines out of a settings file the team already had (uninstall, `--no-hooks`, removing the agent) left an empty entry behind (`"hooks": {}`). The entry AgentKit made now goes with its last line; what the team wrote stays. From 4.3 (severity 1).
- The agent list called Antigravity "Google Antigravity (IDE / agy CLI)", without the App. It is now "Google Antigravity (App, IDE, agy)", and the README says that Google documents specialists (custom agents) for the App and `agy`. From 5.0 or earlier (severity 1)
- `uak doctor` said that generated files you edited "have a newer version beside them". Setup writes `<file>.agentkit-new` beside every generated file you edited, also when the kit's own text for it did not change, so "newer" was often untrue. The line now says "AgentKit's own version" and that it may be the same as before your edit. That setup writes the copy in that case too is still open. From 5.0 or earlier (severity 1)

### Added
- `tools/test_60.py`: checks for these fixes (hook answers under every server name, the tool lists, the MCP config question, strict delegation on the editor link, setup with Epic's proxy entry, the new doctor lines, the settings copy in the project folder and the hook line from any folder; Antigravity's hook file and its hook lines run with inputs shaped as its documentation shows them; the hook text per agent; detection with fake home folders; Gemini CLI's PowerShell line read the way PowerShell reads it and then run; the code reviewer's step 1).
- `uak doctor`: `hooks NONE for ...` (enabled agents without hooks), `hooks seen` (when each agent's hooks last announced a session start on this computer), `gemini hooks` and `antigravity hooks` (the hook lines against the shell that runs them).
- Every agent with hooks now gets the session-start line (Gemini CLI and Antigravity are new), and after Claude Code compacts a conversation the reminder ends with it too.
- `uak pystub PATTERN`: searches the editor's Python stub file (`Intermediate/PythonStub/unreal.py`). It only reads; every role may run it.
- `uak doctor`: the line `Epic skills` (a note, not a warning) when Epic's Unreal skills for Claude Code can be seen, with the one-line rule. Setup prints the same note.
- On Unreal 5.9 with AgentKitBridge or no editor link, setup's notes say that Epic's own MCP server is on by default there too (it starts with the editor and has no login), that AgentKit does not use it, and where to turn it off.
- Template facts for text that depends on the engine version: `mcp_autostart`, `mcp_prefs`, `mcp_describe` (and `{% if engine>=5.9 %}`).
- `tools/test_60.py` also checks this part: the setup note and the agents' texts on Python in Epic's MCP server, the text a 5.9 project gets, tool discovery on a stand-in shaped as Epic's 5.9 page describes, the rule next to Epic's own skills, `uak pystub`, the `.uproject` question, the `Epic skills` line, and the spelling in the hook lines.
- `tools/test_60.py` and `tools/test_hooks58.py`: their hook helpers tell a hook that failed from a call that was allowed (they read `AgentKit/.local/hooks.log`, the exit code and the error output), so a check that expects "allowed" cannot pass on a dead hook. New check groups for the fixes of the second 6.0 build: what PowerShell calls, the MCP-servers question word by word, the generated agent files, the ways around strict delegation, Gemini CLI's and Antigravity's own folders, and what `uak` says when the editor drops the connection, stays silent or is another program (a stand-in server on a port of its own).
- The texts of the second build have checks too. `tools/test_60.py`: the Kit Doctor's three cases for hooks, what covers Epic's proxy per agent, the live-editor line of every read-only role in every agent's files (six kinds of project), and the one-sentence corrections. `tools/test56_local.py`: the wall check also reads the text of every read-only role's file. `tools/test57_handoff.py`: no sentence in README or QUICKSTART promises that hooks stop or protect without the condition, and every fixed line of this entry names the release the bug came with.
- Checks for the last round before 6.0 shipped: `tools/test_60.py` (the groups named `t_ship_...`: `uak py -c` in every spelling of the launcher, generated files named through a wildcard, a loop or a variable, Claude Code's own folders, the file that holds a hooks switch, and sentences that were not true for the project that reads them) and `tools/test_hooks58.py` (`t_round4_calls`: the questions behind a wrapper program, an escaped space, `Start-Process -FilePath` and `eval`). The groups named `t_last_...` in `tools/test_60.py` check the fixes that came after that: `sed -Ei`, the push behind any first words and in text that is run later, generated files reached through `cd`, `bash -c` or an array, everyday loops that must stay open, long lines, and the limit on how many names one line may make the hook check; `t_last_claude_reads` checks Claude Code's settings files (a comment, a comma too many, a byte order mark, the switch in your own user settings, `CLAUDE_CONFIG_DIR`) in setup's notes, `setup --doctor`, `uak doctor` and `CLAUDE.md`, and that no file setup writes depends on the home folder.
- Checks for the version step to 6.0: `tools/test_60.py` (`t_major_version`: the version in every stamp of a new project, kit versions compared as numbers and never as text, a 5.8 project with your edits updated and run again, the 5.8 setup file on a 6.0 project, the bundler's major step) and `tools/test57_handoff.py` (no text writes the kit's number as an engine's; no fixed line says a bug came with 5.9, which was never a release).
- Template facts for hook text: `hooks_wanted` (the setting in `project.json`), `hooks_runs` and `hooks_runs_scope` (whose hooks count specialist runs), `hooks_missing_label`, `hooks_support_label`, `mcp_walls_hooked`; and `engine_beyond` (an engine newer than Unreal 5.9).

### Still open
- With shared files, every teammate on Windows who uses Claude Code needs Git for Windows; without it Claude Code blocks their edits. Claude Code's documentation gives no hook line that runs both in `sh` and in PowerShell, and none could be proved without a Windows PC. Setup, `uak doctor`, README and QUICKSTART say so; local files avoid it. As in 5.8 (severity 3).
- Antigravity's specialists and folder rules were not tried in a real Antigravity (severity 3). Google's three texts disagree on what a specialist without a `tools` line may do (every tool, none, or a small read-only set), so every specialist now gets an explicit list of documented tool names: reading, searching, editing and the shell. That and the new `.agents/rules/` files follow Google's documentation only. Please try once: ask a specialist in Antigravity to change one file. If it hangs or cannot edit, the README says what to do ("If an Antigravity specialist hangs": a shorter list of four tool names). It was rated 4 while the specialists had no list at all.
- The other open bugs are listed in `MAINTAINING.md`, "Current state": shared Gemini CLI and Antigravity hook lines do not run on Windows (3); Claude Code started in another folder than the ones setup names, the Unreal Assistant panel included, has no hooks and only the text tells it to stop (3); read-only roles of Cursor, OpenCode, Kilo, Augment and Junie may keep the editor's MCP tools (not confirmed, 3; setup, `uak doctor` and the Kit Doctor say so where Epic's proxy is in such an agent's file, and those roles' own files tell them to change nothing through the editor); twenty of severity 2: seven gaps in how the hook reads commands (file names from a pipe, from a search over the whole project or after `cd` to a folder the hook cannot work out, a push or a delete that an agent hides on purpose, a write behind a program the hook does not know such as `watch`, a program started through a variable in front of a read command, PowerShell text behind a block comment, `git checkout <revision> -- <file>`, and a few harmless commands that are asked about needlessly), three in `uak` and setup (an editor answer that comes in small pieces is waited for beyond `--timeout`, an unclear message when another program on the editor's port answers 404 or 500, and a settings file the system will not let setup write, which stops the run half-way), Cursor's own plan files (not confirmed), Claude Code's plan and memory files when their folders are links to another disk, an MCP plugin switched back on in the `.uproject` by an edit that does not hold its name, the two waits for a hook, Claude Code running each hook line twice with local files and the game in a subfolder of a git repository (twice the wait, the same answers), a hooks switch outside the project that is not seen (Gemini CLI's own user settings, an organisation's managed settings for Claude Code, the Antigravity App's Hooks switch), the specialists' descriptions in large mixed setups, a module's own `AGENTS.md` in Antigravity, and `.agentkit-new` copies of files whose kit text did not change; and six of severity 1.

## 5.8

Three fixes, found by a review of 5.7, and the fixes a second review found while 5.8 was being made, before it was sent (see "Versioning" in `MAINTAINING.md`). Each one only narrows what agents may do.

What generated projects get that differs from 5.7: the version strings (5.8 in the setup file, `uak`, AgentKitBridge and AgentKitGraph; both plugins' `Version` numbers go up by one); Claude Code's hook lines in `.claude/settings.json` (or `.claude/settings.local.json` with local files) name PowerShell and Monitor beside Bash, and with an editor link one more line runs the hook before the editor link's writer tools (with the bridge, its 8 writer tools by name; with Epic's MCP, every `unreal-mcp` tool); on Windows with local files or without version control, those hook lines start Python directly instead of `sh`; the Claude agent files of the code reviewer and the Kit Doctor take away the editor link's writer tools and the Monitor, SendMessage and TaskStop tools, and their live-editor line no longer sends them to `uak editor` or `uak py`; `AgentKit/tools/uak.py` (the shell parser, the PowerShell and Monitor tools, the read-only roles, the log filter, new `uak doctor` checks); the bridge's `tools.py` (the log filter); and text in `CLAUDE.md`, `AgentKit/README.md`, the Director, the code reviewer, the Kit Doctor and the `uak-logs` and `uak-graph-explain` skills. Nothing else.

What an existing project must do: run setup once (Regenerate) to get the new files; with shared files, commit or submit the changes as usual. With shared files, every teammate on Windows who uses Claude Code needs Git for Windows (Git Bash): without it, Claude Code 2.1.299 or newer blocks their file edits, shell commands and editor calls. Setup says so on every system, and `uak doctor` on Windows when it is missing.

### Fixed
- Claude Code's PowerShell tool skipped the safety hooks. On Windows, Claude Code uses PowerShell as its main shell (on by default with Git Bash for claude.ai and Console accounts, always without Git Bash), and the hook lines matched only Bash: commands it ran there were not checked (no question before `p4 submit` or `p4 revert`, no block on writing `.uasset`/`.umap` or engine files) and were missing from the touched-files list. The hook lines now name `Bash|PowerShell|Monitor`, the hook treats PowerShell like Bash, and it understands PowerShell's file commands: `Copy-Item`, `Move-Item`, `Remove-Item`, `New-Item`, `Rename-Item`, `Clear-Content`, `Tee-Object`, `Set-Content` (also `sc`), `Add-Content`, `Out-File` and `Export-Csv` with their options in any order (`-Encoding utf8` first, `-Path:file`), the `*>` and `3>` redirections, `[IO.File]::WriteAllText(...)` and the other .NET file calls, `-OutFile` and `-DestinationPath`, `Start-Process`, and the command text in `pwsh -Command`, `cmd /c` and `Invoke-Expression`; it asks before a recursive delete in every short form (`ri`, `rd`, `del`, `-r`) and before an encoded command (`-EncodedCommand`), which it cannot read. Without Git Bash, Claude Code runs the `sh` hook lines in PowerShell, where they cannot work: Claude Code 2.1.299 or newer then blocks every edit, shell command and editor call, older versions skipped the hooks without a word. With local files, or without version control, on Windows, setup now writes hook lines that start Python directly (no shell, so no Git Bash needed; they need Claude Code 2.1.139 or newer); with shared files (one settings file for every teammate's system), Git Bash stays needed, and setup and `uak doctor` say so plainly. `uak doctor` also warns when the hook lines leave PowerShell or Monitor out (an older setup), when the Python they start is gone, and when Claude Code is too old for them. Came with 4.3, the first release with hooks; it became a real gap when Claude Code made PowerShell its main shell on Windows (severity 5).
- Only the first line of a shell command with several lines was checked for file writes and deletes: `cd Content` and then `rm Maps/Main.umap` on the next line passed with no question, and so did a block on writing a `.uasset` on line 2. The hook now reads every command of the line: after `;`, `&&`, `||`, `|`, `&`, a new line, inside `( )`, a PowerShell script block `{ }` or `$( )`, never inside quotes, a here-string or a here-document; a `cd` before a command counts for its relative paths. Came with 4.3 (severity 4).
- Bulk deletes were not asked about: `find Content -name '*.uasset' -delete`, `ls ... | xargs rm`, and in PowerShell `Get-ChildItem Content -Recurse | Remove-Item` delete files whose names the command line never shows. They now always need your yes. Came with 4.3 (severity 3).
- A redirection that touches the word before it, `echo x>Content/BP_Door.uasset`, got past every wall (the same line with spaces was denied). Came with 4.3 (severity 3).
- Claude Code's Monitor tool (a command run in the background) never reached the hooks before Claude Code 2.1.314: its commands were not checked. The hook lines now name Monitor. Came with the Monitor tool (severity 3).
- A shell inside a shell, `bash -c 'rm Content/Maps/Main.umap'` or `sh -c "..."`, was not looked into. Came with 4.3 (severity 2).
- `uak logs --errors` and the bridge's `ue_log_tail` (with `errors_only`) showed Blueprint "Accessed None" problems only through Play In Editor's `PIE: Error: Blueprint Runtime Error` line, although the Director's final check, the gameplay engineer, the code reviewer and the `uak-build` skill tell agents to look for them there: Unreal logs them as warnings (`LogScript: Warning: Accessed None trying to read property ...`), and the filter kept only errors, so headless tests, game and server logs, `Script Msg:` lines, runaway loops and `LogBlueprint` warnings were all left out. The filter now also shows every `LogScript` warning (Accessed None, `Script Msg:` lines such as divide by zero or an array index out of range, access to a pending-kill object), `Blueprint Runtime Error` lines, `LogBlueprint` compile warnings, and the indented call-stack lines under them; other warnings and Print String output stay out. A message that repeats (an Accessed None in Tick comes every frame) is shown once with `[repeated N times, last at TIME]`; errors, ensures and assertions come first, and when there are more lines than `--tail` (200; 100 for `ue_log_tail`), older Blueprint warnings are left out first, never cut in the middle, with a line that says how many and how to see them all. The `uak-logs` skill and the Director's check say exactly what it shows. Came with 4.3 or earlier (severity 4).
- `ue_log_tail` with an offset (the lines of one test run) and `errors_only` looked for errors only in the last `lines` lines (100 by default): an error at the start of a run followed by 150 ordinary lines came back as "0 lines", which looks clean. It now searches everything after the offset (up to 16 MB, and says so when it had to stop) before it cuts to `lines`. Came with 4.3 (severity 3).
- `ue_log_tail` and `uak logs --errors` used different error patterns (an unprefixed `=== Critical error: ===` or `LogTemp: Error (code 5)` showed in one only). Both now use the same one. Came with 4.3 or earlier (severity 2).
- On Claude Code, the read-only code reviewer and Kit Doctor kept every editor-link tool and a shell nobody checked: they could run Python or console commands in the editor, import or edit Blueprint graphs, run `uak py`, or write files from the shell (`sed -i`, `>`), and they could resume a named specialist with SendMessage and have it change files. Their agent files now take away the editor link's writer tools (with the bridge: `ue_run_python`, `ue_console`, `ue_live_coding_compile`, `ue_run_tests`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`; with Epic's MCP on 5.8: the whole `unreal-mcp` server and `call_tool`) and the Monitor, SendMessage and TaskStop tools, and their text no longer sends them to `uak editor` or `uak py`. The hook now knows which role is calling (Claude Code's `agent_type`, from Claude Code 2.1.69; `uak doctor` warns on older versions): for a read-only role it denies edits, editor-link writer calls and shell commands that change files or version control (also `sed` scripts with `w` or `e`, `git diff --output`, `p4 print -o`, `rg --pre`, `uniq IN OUT` and writes inside a PowerShell script block), lets read-only commands through (file listing and search, also with `|`, `;` or `&&` inside a quoted search pattern, `xargs grep`, `find -exec grep`, `awk` that only prints; git/p4/cm status, diff and log; and the `uak` commands that change nothing: doctor, info, logs, impact, touched, report --show, backup --list, build, test), and asks you about commands it does not know. It decides by the role's own agent file, so a built-in role you made writable (`readonly: false` in `AgentKit/custom/roles/`) is treated as writable. The Director's and the specialists' commands are decided as before. The shell check reads the command text, so it is a seatbelt, not a lock. Came with 4.3 (severity 3).

### Added
- `tools/test_hooks58.py`: checks for these fixes (PowerShell, Monitor and multi-line hook answers, hook lines for each system and files mode, Git Bash and Claude Code version warnings, real Unreal log lines, log floods and repeats, the read-only roles' tool lists and hook answers, everyday searches the read-only roles may run, and that the Director's and the specialists' commands still pass).

## 5.7

For whoever maintains the kit: a full handoff guide, a bug severity rule, and the tests in the archive. Also four fixes for projects: Perforce files from an offline setup with long file paths, the impact cache of two `uak impact` runs at once, the Perforce login check of `uak doctor` and `uak start`, and `AgentKit/custom/README.md`. The fixes were found while 5.7 was being made, before it was sent, so they are part of it (see "Versioning" in `MAINTAINING.md`).

What generated projects get that differs from 5.6: the version strings (5.7 in the setup file, `uak`, AgentKitBridge and AgentKitGraph; both plugins' `Version` numbers go up by one), in new projects `AgentKit/custom/README.md` (commands to run from the project folder, with backslashes for Windows, and where to read the agent specs; an existing project keeps its copy, like every file in `AgentKit/custom/`), and in `AgentKit/tools/uak.py` the header comment, the `p4 login -s` check (it now reads all of p4's answer) and the impact cache lock (it now works in a new `AgentKit/.local/` folder). Nothing else.

### Added
- **Severity rule for bugs.** `MAINTAINING.md` and the archive's `AGENTS.md` tell any agent that changes or reviews the kit to rate every bug from 1 to 5 (5 critical: breaks what the kit is for or does harm; 4 serious; 3 nuisance; 2 minor; 1 cosmetic) and, in every reply that lists bugs, to list them highest first, one line each: `[5] short title - where - what goes wrong for the person using the kit`. When unsure between two ratings, the higher one, with the reason. A release summary always has two lists, fixed and still open ("none known" when empty), and CHANGELOG lines for fixed bugs end with "(severity N)".
- **Handoff guide in `MAINTAINING.md`:** one "Start here" checklist for every maintenance session (find an earlier session's unfinished work folder next to the newest release, or copy the newest release folder to a new one and mark it unfinished at once, and never work in a shipped folder; ask for kit reports; continue unfinished work in an existing `tree/` instead of extracting again; run the tests first; bump the version; change with a test; list changed generated lines in `PREV_CHANGED`; docs; handoff note; one ship command; report with the severity lists, and for unfinished work the work folder's full path), a map of the code, the rules a change must never break, how to run the tests, known limits, and a "Current state" note at the bottom, rewritten at the end of every session, even one with no build.
- **The test kit ships in `tools/`:** every test script, `validate_content.py`, `integration_test.sh`, the fake Unreal engines and project, the fake Perforce (`tools/fixtures/`), and `tools/run_tests.sh`, which runs them all and prints one line per test and a final pass or fail line. The tests find their files from where they are (the archive's `tools/` or a maintainer's own folders), read the version from the tree and the built setup file, and print SKIP when an optional old release or data folder is not given; a path that is given but does not exist is a FAIL. A folder that is not empty and that the tests did not make is never written into or deleted, and a scratch folder that cannot be made, listed or entered stops the tests before they write anything; a test that fails keeps its projects for a look (delete them when you are done). From a folder deep in other folders, or one with a space or a quote in its path, the scratch folder moves to a short folder in the system temp folder, and `run_tests.sh` runs a copy of the tools from there.
- **`tools/package.sh TREE OUT_DIR NAME`** runs every test, builds the setup file, and makes a new release folder and its `.zip`, with the tests and fixtures in `tools/`. It never replaces or deletes a release folder or zip. NAME must be exactly `UE_AgentKit_v` and the tree's version; it refuses an existing name, any other build of the same version in the output folder, a target that is, holds or is inside the work folder, the tools, the tree or the docs, and any `BUNDLE_FLAGS` but `--owner-approved-major`. It refuses to package without the previous release to compare with (by default the work folder's own setup file), and checks the version in the built file's header and in `tools/released.txt`.
- **`AGENTS.md` and `CLAUDE.md` in the archive root** send an agent opened in the release folder to `QUICKSTART.md` (to use the kit) or `MAINTAINING.md` (to change it, in a work copy), with the severity scale. They are not in the setup file, and say to ignore them if they are ever copied into a game project.
- A test with a project path of over 200 characters for the Perforce offline-then-online case.
- A check that projects the previous release set up update cleanly with the new build (shared, local and no version control): no `.agentkit-new` file, no "you modified it", and the same files as a new project.
- A check that read-only roles stay read-only and specialists cannot delegate, in every agent's generated files, against a table kept in the test (not read from the kit's own agent specs).
- A check that the archive's `AGENTS.md` and the main rules in `MAINTAINING.md` ("Start here", the severity scale, "Rules that must not break") change only on purpose (the test keeps exact copies and prints the difference), and that both files give the same five severity lines.

### Changed
- `ue_agentkit_setup.cmd --extract DIR` refuses a folder that exists and is not empty, and changes nothing in it (it may hold unfinished work).
- `tools/bundle.py --no-record` builds a test copy: it never writes `tools/released.txt` and skips the version-step check, so the tests also pass for a 6.0 tree; the real build still refuses a major bump without `--owner-approved-major`, and refuses when `tools/released.txt` is missing or `--version` differs from the tree.
- The check that shared files are the same as the last release compares with the previous release (`UAK_PREV_RELEASE`) for every agent, with the bridge on UE 5.7 and Epic's MCP on UE 5.8, covers projects without version control too, and allows only the exact changes each release lists in `PREV_CHANGED`, each with the two lines before and after it (so the same line in another place fails), for every project type; when something else differs, it prints the whole entry to add.
- `tools/run_setup.sh` uses only a new or empty folder, or one it made before; it refuses a file, a link (also written with a trailing slash) and an empty name, and stops on the first failed step.
- The fake project in `tools/fixtures/` holds `MyGame.uproject.fixture`, so setup never finds it as another project when the archive is unzipped inside a repository (unzip the archive outside your project anyway).

### Fixed
- Perforce files that an offline setup wrote stayed unopened when a file's path, as p4 printed it, was about 180 characters or more (the deepest files AgentKit writes sit about 75 characters below the project folder, so project paths from about 105 characters were hit): the next online setup counted them as opened without running `p4 edit`, emptied the list of unopened files, and `uak doctor` stopped warning. Setup now reads all of p4's answer, not a line cut at 200 characters. Came with 5.6 (severity 3).
  If you used 5.6 with shared files in Perforce and ever ran setup while Perforce was offline, run `p4 status` once in the project folder: AgentKit files it lists as changed but not opened ("reconcile to edit") are the ones 5.6 missed; open them with `p4 edit`. Running 5.7 does not find them for you.
- `MAINTAINING.md` told maintainers to run `validate_content.py` and fixture checks that were not in the archive: the whole test kit now ships in `tools/` (severity 3).
- Two `uak impact` runs at once in a project whose `AgentKit/.local/` folder did not exist yet (a fresh sync of shared files, for example) saved the impact cache without its lock, so one run's reads could be lost and were read again by the next run. The lock now makes the folder first. Came with 5.4 (severity 2).
- `uak doctor` and `uak start` could call an unreachable Perforce server an expired login when p4's answer to `p4 login -s` was over 200 characters: they matched only its first 200 characters. They now read all of it. Came with 5.0 or earlier (severity 2).
- `AgentKit/custom/README.md` sent anyone adding their own agent to "the generator's docs/ADAPTERS.md", which was never shipped, and its Windows command to re-run setup started with `../`, which Command Prompt cannot run. It now says where the built-in agent specs are and how to unpack them outside the project, and gives the commands to run from the project folder, with backslashes for Windows. New projects get it (severity 2).
  Existing projects keep their old copy, which holds no settings: to get the new one, delete `AgentKit/custom/README.md` (with shared files in Perforce, check it out first) and run setup again.
- `MAINTAINING.md` "Where the version lives" missed `content/graph_plugin/AgentKitGraph.uplugin` (severity 2).
- The header of `AgentKit/tools/uak.py` and comments in the setup program named `docs/CONVENTIONS.md` and `docs/ADAPTERS.md`, which were never shipped; they now point at files that exist (severity 1).

## 5.6

AgentKit's files can stay on each computer, at the owner's request.

### Added
- **Local or shared files** (setup choice `vcs_files`, flag `--vcs-files local|shared`, `--answers` key `"vcs_files"`). With Perforce, git or Plastic, setup asks: "Keep the AgentKit files on this computer only (recommended for teams: nothing to check out, submit or clash over), or share them through version control?". The local option adds that `AgentKit/custom/` notes and roles then stay on this computer too. Without version control it does not ask. A new setup defaults to local (also with `--yes`); a project set up before 5.6 keeps sharing, and its first 5.6 run prints one line saying the option exists. `AgentKit/project.json` records it in `"vcs": {"files": ...}`. The choice is for the whole team, made before anyone shares the files: with Perforce and Plastic, local and shared files cannot be mixed on one depot or repository; with git, a teammate's shared commit replaces local AgentKit files on the next pull without a warning, `AgentKit/custom/` included (the wizard says so).
- **Local mode** never adds, checks out, deletes, reverts or submits anything in version control, and never changes a file that is in it.
  - Setup asks the version control which files are in it, read-only: `git ls-files`, or one `p4 fstat` for the files it would write or remove and its own folders (in the depot, opened and how, synced here). The answer alone decides; a file's read-only bit is never used. A file in version control gets a `?` line and is left alone.
  - When the version control cannot be asked (Plastic always; Perforce offline, unreachable or not logged in; git without a `git` command) and the last setup here was local, AgentKit's own files (what it created, everything in the AgentKit folder and its plugin folders) count as local and every other existing file is left alone. Setup never reports files "still in version control" from such a guess.
  - Perforce: no `p4 add`/`edit`/`delete`/`revert`/`reopen`. Setup writes `.agentkit.p4ignore` at the workspace root, listing every AgentKit file, and prints the one command that makes `p4 reconcile` and P4V's Reconcile Offline Work skip them: `p4 set "P4IGNORE=.p4ignore;.agentkit.p4ignore"` (`:` on macOS and Linux). The whole assignment is quoted, so the `;` also works in PowerShell and Git Bash. The printed value keeps the entries your P4IGNORE already has, as written; when the P4CONFIG file or an environment variable sets P4IGNORE, setup and `uak doctor` say to change it there. Setup never runs the command (it says where to type it: a Command Prompt, any folder), and never touches a `.p4ignore` in the depot.
  - git: the list goes into the repository's own `.git/info/exclude` (never committed); `.gitignore` and `.gitattributes` are not written, so `git status` stays clean.
  - Plastic: a private `ignore.conf` at the workspace root lists them when there is none yet; an existing one is never changed (setup writes the lines to `AgentKit/.local/plastic-ignore-lines.txt` for you to add).
  - The ignore list also names the `ue_agentkit_setup.cmd` next to the `.uproject` (each person keeps their own copy there), so `git status`, `p4 reconcile` and Plastic's Pending Changes do not offer it either.
  - Shared project files stay as they are: AgentKitBridge and AgentKitGraph turn on through `"EnabledByDefault": true` in their own `.uplugin` (no `.uproject` entry), UE 5.8's Unreal MCP and toolsets through a small local plugin, `Plugins/AgentKitMCP/` (descriptor only, editor targets only), and the MCP port goes to `Config/UserEditorPerProjectUserSettings.ini` (the project's per-user ini layer) instead of `Config/DefaultEditorPerProjectUserSettings.ini`.
  - A team `AGENTS.md` in version control is left alone, and AgentKit's root guide goes to `AgentKit/AGENTS.local.md`. Claude Code gets it through `CLAUDE.md`, which imports it next to `AGENTS.md`, or, when `CLAUDE.md` is in version control too, through `.claude/rules/agentkit-guide.md`, a rule file Claude Code loads in every session. Copilot, OpenCode, Continue, Aider and JetBrains AI point at it from their own instruction files where AgentKit writes them. The session-start hook (Claude Code, Cursor, Copilot) and the compaction reminder name `AgentKit/AGENTS.local.md` and say to read it first, so Cursor gets it without help where its hooks are installed. Setup names the agents that read only the team's `AGENTS.md`, so you can tell them to read `AgentKit/AGENTS.local.md` first. The specialists' "Always on" line, the digest and the footer name it too.
  - A team `AGENTS.md` in `Source/`, `Config/` or a module folder in version control is left alone the same way: AgentKit's rules for that folder go to `AgentKit/folders/` (for example `AgentKit/folders/Source.AGENTS.md`), and the root guide, OpenCode's `instructions`, the pointer files and setup's notes name that file.
  - Claude Code's hooks and permission entries go to `.claude/settings.local.json` (personal; Claude Code reads it next to `settings.json`), and move between the two files when the mode changes. Another agent whose hook settings file is in version control gets no hooks: setup says "Tool hooks NOT installed for <agent>" instead of "installed", the generated `CLAUDE.md` names the file that holds Claude's hooks (or, when `.claude/settings.local.json` itself is in version control, says that AgentKit's deny list and hooks are not installed and agent-safety must be followed by hand), and `uak doctor` reads both Claude files and says why hooks are missing instead of "Re-run setup".
  - Agents are told in one line of the root guide (and in the digest, the specialists' footer and the version-control rule) that AgentKit's files stay local: never add or submit them, nor put them in the task changelist. The line names the AgentKit folder and the list that names the rest (`.agentkit.p4ignore`, `.git/info/exclude` or `ignore.conf`), never a whole `.claude/` or `.github/` folder: the team's own files there are project files as usual.
  - The hooks deny edits to `AgentKit/AGENTS.local.md` and `AgentKit/folders/` like AgentKit's other generated files (notes go in `AgentKit/custom/`).
  - The AgentKitBridge note says that with local files teammates get nothing from version control (each person who wants the plugin runs setup), instead of "an idle plugin".
- **Switching shared to local takes two runs.** While any of AgentKit's own files is still in version control (or opened in it), the first run changes nothing in the project: it saves the request in `AgentKit/.local/machine.json`, writes the file lists to `AgentKit/.local/` and prints the steps:
  - Perforce: `p4 -x <list> revert -k` for files an earlier setup only opened and never submitted; `p4 -x <list> sync` for AgentKit files not synced here or not at the latest revision (a teammate added or changed them), so the removal can be submitted and the copies kept are the team's latest; for files in the depot, `p4 -x <list> delete -k -c <number>` in a new, empty changelist that is submitted on its own (never the default changelist, which holds your other work). Setup says to delete the lines under Files: in `p4 change` (or tick no files in P4V), because otherwise the other files open in the default changelist move into the new one. Setup names the folder to run the p4 commands in (a command prompt there, or P4V's Open Command Window Here), so p4 uses this workspace's settings. git: pull first, then `git rm -r --cached --pathspec-from-file=<list>`, then commit and push. Plastic: `cm remove --nodisk ...`, then check in. All of them keep your copies.
  - which of AgentKit's entries to remove from team files in the same change (`.uproject` plugin entries, ini keys, its block in a team ignore file), and which team file an earlier setup left opened for edit. A file AgentKit created that the team added its own entries to (another MCP server in `.mcp.json`, permissions in `.claude/settings.json`) counts as a team file: it stays in version control, and only AgentKit's entries are removed. A team file AgentKit created that holds nothing else (5.5's `.p4ignore`) is deleted instead: with Perforce opened for delete in the same changelist (`p4 delete -c <number>`), not opened for edit;
  - that teammates' copies, `AgentKit/custom/` included, are deleted when they sync, so the team saves what it needs first; each teammate then copies `ue_agentkit_setup.cmd` next to the `.uproject` and runs it once (local is the default).

  When the setup file that is running is not the copy in `AgentKit/setup/` and that copy is another version (right after an upgrade: step 1 changes nothing, so the copy is still the old one), step 1 and the other runs that change nothing name the file that is running (for example "the setup file you just ran (ue_agentkit_setup.cmd next to MyGame.uproject)"), both for running setup again and for the copy to keep for teammates, instead of `AgentKit/agentkit.cmd`.

  While the request waits, `project.json` still says shared, so uak and the agents keep working with shared files. The next run (with `--vcs-files local`, or from the saved request) asks again; once none of AgentKit's files is in version control, it sets up local mode, saves "local" and clears the request. With Perforce it also clears the read-only bit on AgentKit's own files that Perforce reports out of the depot (`p4 delete -k` leaves the synced copies read-only), so agents can write `AgentKit/custom/`. AgentKit's old entries in team files are checked again: the ones still there are named once and no longer managed. If Perforce or git cannot be asked, setup changes nothing and says why. Plastic cannot be asked, so the second run asks "Did you check in the removal?" (default No); a run without questions needs `--vcs-files local --removal-checked-in` for that yes.
- **Mixed modes:** when the last setup here was local and AgentKit's files turn up in version control (a teammate's shared setup; Perforce and git, since setup cannot ask Plastic), setup changes nothing and says the team must agree on one mode: switch to shared here, or take the files out of version control. With git a pull replaces the local files without asking: the next setup run says so, and each local run keeps a copy of `AgentKit/custom/` in `AgentKit/.local/last-local/`. Files only opened here (a `p4 reconcile` before P4IGNORE named `.agentkit.p4ignore`) get the `p4 revert -k` command instead.
- **Switching local to shared:** setup asks the version control about the files the local setup wrote. Files already in the depot go through the normal `p4 edit`/`delete`; only files neither in the depot nor opened are opened for add, the files in `AgentKit/custom/` too (team notes, custom roles, rules and skills; also when a cancel of the switch to local files follows a submitted removal), and the note counts the files really opened and says to submit them. When Perforce is not reached, they are remembered and the next run that reaches it opens them. git and Plastic: you add them, as with any shared setup. Teammates first copy what they need from `AgentKit/custom/` (the shared files replace their local copies); with git they then pull and run setup once (setup run before the pull tells them to pull, never to add or commit their copies); with Perforce they run setup with `--vcs-files shared` and the `p4 -x <list> sync -f` line it prints, then setup again. That run removes what local mode had added on their computer only.
- **Uninstall** follows the mode of the last applied setup (`project.json`); a pending switch request is dropped. With local files it never deletes or changes a file in version control, its own state files included, and says which files it left and why.
- **`uak doctor`** shows where AgentKit's files live and, with Perforce and local files, whether P4IGNORE names `.agentkit.p4ignore`, with the quoted command or where to change it. **`uak cl`** lists AgentKit's local files apart (only files AgentKit created: an edited `.uproject` or ini file is never counted as AgentKit's), and `uak cl --reopen` refuses them.

- **A first setup with shared files** ends with a note on what gets them to teammates, since setup never submits or commits: with Perforce, submit the files it opened in your default changelist; with git, add and commit them; with Plastic, check them in.

### Changed
- QUICKSTART, README and `AgentKit/README.md` no longer tell you to commit AgentKit's files as a setup step: sharing them is an option, the whole team makes the same choice, and in large groups keeping them local avoids AgentKit checkout clashes. They also say what local files cost: `AgentKit/custom/` (team notes, custom roles, rules and skills) and your notes in `AGENTS.md` stay on your computer.
- `AgentKit/README.md` and the Kit Doctor have local-mode wording for offline runs (no `p4 reconcile` before P4IGNORE names `.agentkit.p4ignore`), damaged state files, bridge activation and hooks; the Kit Doctor treats unversioned AgentKit files as expected with local files.
- The per-agent "Keep files personal" question is not asked with local files (they all are).
- The hooks also protect `Plugins/AgentKitMCP/` like AgentKit's other plugins.
- Shared files, Perforce: the run after an offline one opens for edit only the depot files the offline run changed (`p4 add` only warns for a file in the depot, so 5.5 never opened them, and `uak doctor` kept warning); an unchanged, read-only one leaves the list without being opened, and what still cannot be opened stays listed for `uak doctor`.

## 5.5

Fill the impact map on demand, at the owner's request.

### Added
- **`uak impact --fill`** fills the impact map (`AgentKit/.local/impact-cache.json.gz`) ahead of time in one command, so lookups on a big project are complete and fast from the first question. It reads every package that is new or changed since the map last saw it, does no search, starts no editor and changes no project file. It stops itself after 8 minutes (`--max-seconds` to change), saves what it read every minute (so a run cut short keeps nearly all of it), and says either "impact map complete: ..." or "Run the same command again to continue." Progress lines start with `uak impact --fill:`. `--rebuild` reads every package again (only when you want to start over); `--under /Game/Folder` fills one folder; `--json` prints the same facts. Folders that cannot be listed only count against "complete" when they may hold packages.
- **`/uak-map` in the Claude Code app** (the new `uak-map` skill, for the Director): type `/uak-map`, or ask "build the impact map", and the agent runs the fill with the longest timeout, repeats it until the map is complete, and tells you the result. Other agents with skills find it in `.agents/skills/uak-map/`.

### Changed
- A save of the impact map also removes temporary files left by a run that was killed while saving.
- The `uak-impact` skill and `AgentKit/README.md` mention `--fill`.
- Version strings: setup header, `uak --version`, bridge plugin (`VersionName` 5.5, descriptor `Version` 8), graph plugin (`VersionName` 5.5, descriptor `Version` 5). Neither plugin's code changed: no rebuild is needed after this update.

## 5.4

The light project map and a way to send kit problems back, shipped together as one minor version.

### Added
- **`uak impact TARGET...`: what else does this touch.** Unreal links many things by name, and the file being changed does not show those links. `uak impact` searches the project's code, config, data files (DataTable CSV/JSON) and notes as text, and the names stored at the start of every `.uasset` and `.umap` (Blueprint calls into C++, variables, referenced asset paths, tags). A target can be a name, `Class::Member`, a gameplay tag (child tags included), a `/Game/...` (or plugin) asset path, the editor's Copy Reference text in double quotes, a Content file or a Source file; several targets share one pass. Per target, the answer lists where it is declared; code and config lines labelled by their shape (declaration, ini section, ini key, ini value, redirect line, tag definition, DOREPLIFETIME, test, note, other use; a line that looks like a redirect but does not count is a `redirect line (...)`, and the brackets say why, for example not from it, wrong section or C++ prefix); confirmed asset links (Blueprint children of a C++ class at any depth, found through the native parent each Blueprint records, map instances incl. World Partition external actors, assets reaching it through a leftover redirector); name matches that nothing confirms, as counts per folder; and a warning when assets use a reflected name or tag (or its child tags), or derive from a class that Source no longer declares, and no redirect line has it as the old name. When the answer may be missing something (packages not read, the time budget, a Blueprint whose parent could not be read), its first line starts with `incomplete:` and says what. It reads for at most 45 seconds (`--max-seconds`), prints progress every 10 seconds, starts no editor and changes no project file. `--under /Game/Folder` limits the asset search to one folder per run, `--all` prints full lists, `--json` prints JSON. Answers are by name: false positives are labelled, and "none found by name" never means "safe".
- **The impact cache.** What `uak impact` read from each asset file is kept in `AgentKit/.local/impact-cache.json.gz` (machine-local). Every run checks each file's size and time and reads again only new or changed files, so the cache keeps itself current with no background work. On a big project, filling it may take several runs, each answer saying `incomplete:`, until it holds every package. A damaged cache, or one made by a different package reader, is rebuilt and the answer says so. Agents may not edit or delete it.
- **Rules that use it.** An always-on line: before renaming, removing, retyping or changing a default that assets, data or config may use, run `uak impact`. A new `uak-impact` skill for every role (how to run and read it, what it cannot see, how to redirect each kind of rename). The Director runs it before briefing a change and puts the checked items in an "Affected (not changed, checked)" group of the touched-files list. At the gate, every renamed or removed reflected name or tag that assets use needs a redirect line in the same change, which `uak impact OLDNAME` (the old name in its most exact form) lists as a plain `redirect line` with no `warning:` (any `redirect line (...)` does not count; a renamed parent tag needs a line for each child tag that assets name; the code reviewer treats a missing one as a Blocker); then at most 25 affected Blueprints are compiled without saving. A link found the hard way goes under a new `## Linked to` heading in the area notes, which `uak impact` searches, so the next run finds it.
- **Kit problem reports (`uak report`).** Problems with the kit itself now flow back to whoever maintains it. uak records its own unexpected errors in `AgentKit/.local/uak-errors.jsonl` (a closed output pipe, as in `uak ... | head`, is not one), hook errors stay in `hooks.log` (now rolled over at 1 MB), and the Director files items with `uak report --add TITLE --kind bug|rule-gap|missed-link|request --text TEXT` (for example a link `uak impact` missed). `uak report` writes one short Markdown file to `AgentKit/.local/reports/`: the filed items word for word, the grouped errors, `uak doctor` results, the graph self-test record and a short asset scan probe (read rate, an estimate for the whole project, the impact cache state, and the first 512 bytes of up to 3 packages the reader did not recognise, with names masked). Project and home folders, other absolute paths, the user, computer, project and Perforce names and host:port values are replaced by placeholders; read the items before you hand the file over. `--show` prints it without writing. `uak start`, `uak doctor` and the end of a setup run print one reminder line while something is not yet reported. An uninstall moves the reports and filed items to `AgentKit/.backup/kit-reports-<time>/`. `MAINTAINING.md` has a new "Field reports" section on how the maintainer reads them.

### Changed
- The code reviewer checks that every item the plan linked to the change was changed, redirected or shown unaffected.
- The Kit Doctor hands its "report upstream" block to the Director, who files it with `uak report --add`.
- New area notes files get a `## Linked to` heading; existing ones are yours and are not changed (agents add the heading when they need it).
- The root `AGENTS.md` gains the impact line. In some setups, some rule summaries move under "More rules" (the rule stays listed there with when to read it) to keep the file within its budget.
- Agents without skill support (Aider, Continue, JetBrains AI) are sent to `.agents/skills/` by the root `AGENTS.md`; setup now always writes that folder for them (before, only when another agent used it).
- Version strings: setup header, `uak --version`, bridge plugin (`VersionName` 5.4, descriptor `Version` 7), graph plugin (`VersionName` 5.4, descriptor `Version` 4). Neither plugin's code changed: no rebuild is needed after this update.

## 5.3

Five quality-of-life features the owner picked, shipped together as one minor version.

### Added
- **One changelist per task (Perforce).** `uak cl "description"` creates a pending changelist for the current task and remembers it; agents check files out into it (`p4 edit -c <N>`, `p4 add -c <N>`), and the Director names it in every brief. `uak cl` shows it and, for every file the task edited, whether it sits in the task changelist, the default changelist, another changelist or none; files in the default changelist get the exact fix, `uak cl --reopen FILE` (depot paths work too), which moves only the files named. It also lists the other files in the default changelist, because saves through the editor link or `uak py` never reach the touched-files log: those may be this task's assets or your own work, so agents reopen only what the task changed. A task changelist you submitted or deleted is noticed and dropped. `uak start` removes the previous task's changelist when it is empty. The new changelist is made from `p4 change -o` without its file list, so your own default-changelist files are never pulled in. Submitting stays your call.
- **One start command.** `uak start "task name"` does the whole start of a task: marks it (timer and task name), checks the Perforce login and creates the task changelist (git: the branch; no version control: a reminder to take snapshots), says whether the editor is open, lists crashes nobody has looked at, shows the last handoff note with its open items, and flags a missing or stale graph plugin. It reports problems instead of failing on them. When continuing earlier work, agents read the handoff instead of starting a new task.
- **Handoff note between sessions.** `AgentKit/.local/handoff.md` is rewritten by the hooks at the end of every turn and session and before Claude Code compresses a chat (Claude Code `Stop`, `SessionEnd`, `PreCompact`; Copilot `agentStop`, `sessionEnd`; Cursor `stop`, `sessionEnd`; Gemini CLI `SessionEnd`). It holds the task, its time, changelist and specialist runs, the files touched, the last version-control commands and blocked calls, unseen crashes, and the open items agents record with `uak handoff --open "..."` (`--done N` removes one). The next session start names it in one line. These hooks only write the note; they never block a stop.
- **Rule reminder after the chat is compressed.** Setup writes `AgentKit/tools/digest.md`, a short list of this project's must-follow rules. When Claude Code restarts a session after compressing it, the hook answers with that list plus the current task, its changelist, unseen crashes and open items. Other hosts have no such event; their rules tell agents to re-read the digest and `AGENTS.md` when they notice the conversation was summarized.
- **Undo a whole task.** `uak backup --restore --task` puts every file snapshotted during the current task back to its earliest snapshot of the task, after snapshotting the current versions so the undo can itself be undone. It names the task and its start time first. It refuses a file the task changed before its first snapshot (that snapshot is not the file's state before the task; version control is), binary assets while the editor is open and read-only files, lists files the task changed without a snapshot, and `--dry-run` shows the plan. The hooks ask you before an agent runs it (not for the dry run). Snapshots of the current task are no longer pruned while it runs (two weeks at most).

### Changed
- Setup no longer rewrites a file whose content did not change. In Perforce, a re-run used to check out `AgentKit/project.json` and `manifest.json` every time.
- Perforce is recognised from the version control setup recorded in `AgentKit/project.json` (which also covers a workspace found through `p4 info`), not only from marker files, by `uak start`, `uak cl`, the hooks and `uak doctor`.
- `uak` no longer accepts abbreviated options (`--rest` for `--restore`): an abbreviation could have slipped past the hooks' ask rules.
- Copilot also rewrites the handoff note before it compacts a chat (`preCompact`).
- The root `AGENTS.md` tells agents to re-read `AgentKit/tools/digest.md` when their conversation was summarized; it persists on hosts with no compaction event.
- `uak touched --new-task` and `--clear` also drop the previous task's name and changelist.
- `uak info --json` includes the task name and changelist.
- New skill `uak-task` for the Director: start, changelist, handoff, undo and the reminder file.
- Version strings: setup header, `uak --version`, bridge plugin (`VersionName` 5.3, descriptor `Version` 6), graph plugin (`VersionName` 5.3, descriptor `Version` 3). The graph plugin's C++ did not change: no rebuild is needed after this update.

## 5.2

Six small features, shipped together as one minor version at the owner's request.

### Added
- **Graph screenshot**, so an agent can look at a graph it just laid out. The AgentKitGraph plugin gets `FocusGraph` (opens the Blueprint editor on a graph, optionally zoomed to fit) and `ScreenshotGraph` (captures the open graph panel to a PNG). The bridge gets `ue_graph_screenshot` {asset_path, graph, zoom_to_fit}: it focuses the graph, captures it a few frames later (the panel needs a frame to lay out) and returns the path under `AgentKit/.local/screenshots/` at once, with `ready: false`; the file appears within about a second, and a failed capture leaves an `.error.txt` beside it. Hosts that can read images (Claude Code's Read tool) open it; others pass the path to you. The formatting rule, the Blueprint engineer and the `uak-graph-text` skill make it the last look before handing back, where the bridge is the editor link. It needs the live editor; a headless run has no window to capture. Focusing brings the editor window to the front. Read-only roles do not get the tool.
- **`uak graph-selftest`**: proves the compiled AgentKitGraph plugin works on this engine. It creates a throwaway Actor Blueprint under `/Game/Developers/<you>/AgentKitSelfTest/` (shown in the Content Browser with Settings > Show Developers Content), checks that the compiled plugin is not older than these sources, then lists graphs and nodes, adds a comment, exports and re-imports node text, deletes nodes, puts a comment box around nodes, arranges the graph, moves a node, sets a custom event's net mode, adds and replicates a variable and compiles. Then it deletes the asset again (`--keep` saves it instead) and prints one line per step. `FocusGraph` and `ScreenshotGraph` are only checked to exist, because they need an editor window. Steps the engine cannot script are reported as skipped, never hidden. It runs headless with the editor closed (isolated Saved/ folder) or inside the open editor through the bridge link, and refuses during Play In Editor. Exit codes: 0 pass, 1 a step failed, 3 the plugin is missing, not compiled or older than its sources, 124 timed out. The plugin's library is found under every name the engine gives it (`lib` prefix on Linux, a `-Win64-DebugGame` style suffix for other build configurations). `uak doctor` remembers the last result per machine (a failed run replaces an old pass) and asks for a new run after a kit update, an engine change or a rebuild. It also warns when the compiled binary lacks functions its header declares, which is what a 5.1 build looks like after the 5.2 update.
- **Crash watcher.** New crash report folders (`Saved/Crashes/`, and the headless runs' isolated `Saved/Crashes/`) and fatal lines in the newest editor log (an editor that died without writing a report) are listed with their first error line by the session-start hook, `uak info` and `uak doctor` until someone runs `uak logs --crash`. That command shows the newest one in full (for a log-only crash, the log around the fatal line) and every other new one with its reason and the start of its call stack, then marks them seen. Ensure reports are not announced as crashes; hang, GPU crash and abnormal-shutdown reports are labelled as such. A compiler's "fatal error" that Live Coding copies into the editor log does not count. Logs are read from their last 256 KB, so a long session's log cannot stall a hook. The Director's first step after a crash is `uak logs --crash` and telling you. On hosts without hooks, the first `uak info` fixes the starting point, so a crash over a weekend is still listed on Monday.
- **Time and runs in the touched-files list.** `uak touched --new-task` marks the start of a task and keeps the log. `uak touched` now lists only the current task by default (`--all` for every task), and `uak touched --task --summary` prints one line: time since the task started, how many times each specialist ran, files edited, version-control commands and calls the hooks blocked or asked about. Runs come from new `subagent-start`/`subagent-stop` hook events (Claude Code `SubagentStart`/`SubagentStop`, Cursor and Copilot `subagentStart`/`subagentStop`). A start that two hosts both report (Copilot and Cursor also run Claude's hook file) is counted once, and the hosts' own unnamed helper agents are not counted. Gemini CLI has no such event and does not say who edited, so there the summary shows the time and "runs: none recorded". The list's header now ends with the time and the runs. These hooks only log; they never block a subagent from starting or stopping.
- **Per-area notes.** Setup seeds `AgentKit/custom/notes/<role>.md` for every specialist (created once, never overwritten, never removed by uninstall). Each specialist's agent file names its own file in its footer, and so does its playbook in `AgentKit/roles/<id>.md`, for agents that adopt roles from the playbook instead of running subagents. A specialist reads it before working and adds what the team should not relearn in that area; read-only specialists put their additions in their report and the Director writes them. Other files in `custom/notes/` reach the roles listed in their `roles:` frontmatter (or `all_roles: true`). Files without `roles:` are for the Director: the root `AGENTS.md` names up to three, and the Director's playbook lists all of them. The shared `custom/notes.md` stays for what everyone needs. A notes file with broken frontmatter, or a `roles:` that is not a list, is skipped with a warning.
- **`uak-graph-explain` skill**: a read-only, fixed-shape explanation of a Blueprint graph from its exported node text (purpose, entry points, flow, data, timing and cost, risks, unknowns), through the AgentKitGraph plugin, or from text the human pastes. The code reviewer explains a graph to itself before judging it, and the Director has unexplained graphs explained before planning changes to them.

### Fixed
- **Every `ue_graph_*` bridge tool failed in 5.1** with `NameError: name 'json' is not defined`: the bridge's `tools.py` never imported `json`. Fixed; `uak graph-selftest` would have caught it, which is why it exists now.
- The touched-files list's planned header said "planned work" for git and Plastic projects because of a template condition that could never be true; it now says "planned branch".

- **Copy and move into a folder slipped past the hooks** (since 4.3): `cp X.uasset Content/Maps/` and `mv Content/Maps/Main.umap /tmp/` were not seen as an asset write and an asset delete, because only a destination file name was checked. The hooks now check the file each source becomes inside a destination folder (`-t DIR` and `-rt DIR` too), look inside a copied folder for assets, and treat an asset (or a folder under `Content/`) moved away as deleted, so the binary-asset, delete and machine-state walls apply. Moving any project file out of the project still needs your yes; renaming a source or config file inside it with `mv` is not asked about as a delete.
- An agent running `uak touched --clear` (which deletes the hooks' record of what every agent changed) now needs your yes.
- An unknown hook event no longer exits with an error, which Claude Code could read as "keep the subagent running".

### Upgrading a 5.1 project
Re-run setup (Regenerate). If the project has the AgentKitGraph plugin, close the editor, run `uak build` (the plugin's C++ changed; Live Coding cannot add its new functions), run `uak graph-selftest` while the editor is still closed, then open the editor again; until the rebuild, `ue_graph_screenshot` and the self-test say the plugin predates screenshots. The host hook files gain the subagent events, and `AgentKit/custom/notes/<role>.md` files appear.

### Changed
- The Director's start-of-task step runs `uak info` (editor state and new crashes) on every project, not only where an editor link exists, and starts the task timer.
- `uak touched` without options lists the current task instead of the whole log (`--all` restores the old view).
- The root `AGENTS.md` stays within 12,000 characters, the limit of Devin and Windsurf rule files (the generator's budget is 11,700). The largest 5.1 setups went over it, more so when agents open a folder above the project. The command table is a short list, the "never edit" line moved into the always-on core rule it repeated, and the specialist lines are shorter. When a project still needs more room, setup shrinks the file step by step: specialists by name, the Director's notes as a count, a one-line command list, rule paths relative to the project folder, and last, always-on rules other than the core, safety and reporting rules become links, with a setup note saying which.
- Plugin projects: the root file describes `uak build` and `uak package` as BuildPlugin runs, not a game build and package.
- The Copilot, OpenCode and Kilo `uak-director` agent files list every Director notes file, like the Director playbook.
- Read-only roles get the editor link's graph reader tools (`ue_graph_list`, `ue_graph_nodes`, `ue_graph_export`) only where the AgentKitGraph plugin is installed, since they do nothing without it.
- A custom role, rule or skill whose list fields (`skills:`, `rules:`, `roles:`, `requires:`, `applies_to:`) hold a single value such as `true` gets a warning naming the file instead of stopping setup, `--doctor` or `--uninstall`. A frontmatter-only override with `skills: true` keeps the built-in list (use `skills+:` to add).
- A Blueprint-only project with the AgentKitGraph plugin is no longer told both that `uak build` compiles the plugin and that there is nothing to compile.
- In strict delegation the Director may also edit the area notes under `custom/notes/`.
- `AgentKit/.local/session.json` (task timer, crash watch, self-test result) is protected by the hooks like the touched log.
- Version strings: setup header, `uak --version`, bridge plugin (`VersionName` 5.2, descriptor `Version` 5), graph plugin (`VersionName` 5.2, descriptor `Version` 2).

## 5.1

### Added
- **Blueprint graph editing on engines without native MCP (UE 4.26 to 5.7), through the editor's own copy-paste text.** Every Blueprint graph can be exported to and imported from text with positions, pins, links and comment boxes intact; that is what Ctrl+C and Ctrl+V do. Two ways to use it:
  - **AgentKitGraph plugin** (`Plugins/AgentKitGraph/`, opt-in in setup, `--graph-plugin`): a small C++ editor module compiled by `uak build` that exposes `unreal.AgentKitGraphLibrary` to editor Python: list graphs and nodes (positions, pins, links as JSON), export and import graph text, move nodes, delete nodes, add comment boxes (around nodes, with a colour), a heuristic auto-arrange (execution left to right, data above its consumer), custom-event net mode (server, client, multicast, reliable), variable replication (replicated, RepNotify) and compile with the error list. The bridge gets matching MCP tools: `ue_graph_list`, `ue_graph_nodes`, `ue_graph_export`, `ue_graph_import`, `ue_graph_edit` (a batch in one undoable transaction) and `ue_graph_compile` (optionally saving). The read-only reviewer may use the three read tools. The plugin is shipped as source and compiled on your machine (`uak build`; the editor also offers to rebuild it); it is editor-only and adds nothing to packaged builds.
  - **Without the plugin:** agents write the finished graph as paste-able text into `AgentKit/.local/graphs/`, laid out and commented, for you to paste once with Ctrl+V, instead of numbered steps.
- **`uak-graph-text` skill**, routed to every role that touches Blueprints: the workflow for both ways (read first, export the closest real nodes as the template, compose, import, re-set RPC flags, arrange, comment, compile, save), the text format in brief, and the import pitfalls seen on real projects.
- `uak build` builds the engine's editor target for a Blueprint-only project that has code plugins, so the plugin compiles there too. `uak doctor` reports whether the plugin is present, enabled and compiled.

### Changed
- The Blueprint formatting rule, the editor-link rule and the Blueprint engineer now point at the plugin when it is installed and at the paste-able text file when it is not; "exact numbered steps for the human" is the fallback only when neither applies.
- The hooks protect `Plugins/AgentKitGraph/` like `Plugins/AgentKitBridge/` (generated by setup, never edited by agents).
- Version strings: setup header, `uak --version`, bridge plugin (`VersionName` 5.1, descriptor `Version` 4).

Not verified here: this environment has no Unreal Engine, so the plugin's C++ is written against the editor API as it has been from 4.26 through 5.x but has not been compiled. If `uak build` reports an error in it, give the error to the build-tools engineer; the plugin is small and self-contained.

## 5.0

A major bump, made at the owner's request. It carries the readability rules the owner asked for and the versioning rule for the kit itself.

### Added
- **Blueprint graph formatting rule** (`rules/ue-blueprint-format.md`, always on wherever a project has Blueprints, listed for every specialist). For every graph an agent creates or changes: execution left to right with one straight line per branch; no wire crossings when a reroute, a moved node, a straightened connection or an alignment fixes it without clutter (a short data wire may cross; execution wires almost never); crowded groups collapsed into functions, macros or collapsed graphs; and, as the last step before compile and save, a comment box on every significant group (more than about five nodes, or anything not obvious from the node names) saying what it does and why, in a fitting colour of the agent's choice, with the same colour for groups that belong together. Dead nodes are removed. Graphs the agent did not touch are left alone. Where the editor link cannot place nodes (editor Python on UE 5.7 and older), the layout, comment text and colours go into the steps written for the human and the report lists them; on UE 5.8 the toolset or `unreal.BlueprintGraphEditor` does it. The code reviewer reports avoidable crossings, missing boxes and dead nodes.
- **C++ readability** in `rules/ue-cpp.md`: the project's own conventions first, Epic's where it has none (braces on their own line, tabs, one class per header, public before protected before private, short single-purpose functions, early returns, named constants or `UPROPERTY` settings instead of magic numbers, names that say what and why, a comment on every class and non-trivial function, `//` only for the why). Agents format what they write or change and never reformat untouched files. The code reviewer checks these too.
- **Versioning rule for the kit** in `MAINTAINING.md` (also embedded in the setup file under `content/kit/`, never written into a project): minor bump per shipped change, major bumps only on the owner's word, enforced by `tools/bundle.py` against `tools/released.txt`.

### Changed
- `rules/ue-blueprint.md` said "comment boxes on non-obvious logic"; that was weaker than the new rule and now points at it.
- Blueprint engineer: formatting is an explicit step before compile; the hand-back lists boxes and layout left for the human. UI engineer: widget graphs follow the same rule.
- Version strings: setup header, `uak --version`, the bridge plugin (`VersionName` 5.0, descriptor `Version` 3) and `BRIDGE_VERSION`.

## 4.3

Fixes for the problems found while using 4.2 on a UE 5.7 project (see the notes that shipped with this version), plus the features those problems asked for. Everything below is in the single setup file; re-run it over a 4.2 project and your answers, custom files and manifest carry over.

### Fixed
- **Setup against an unreachable Perforce server.** Setup now goes offline after the first failed `p4` connection or login (one call, not one per file), writes the files anyway, names them, and says how to `p4 reconcile` later. New `--offline` flag and `UAK_OFFLINE=1` skip `p4` entirely (a registry-stored `P4CONFIG` no longer matters). `*.agentkit-new`, `AgentKit/.local/` and `AgentKit/.backup/` are never opened for add. `machine.json` records an offline setup and `uak doctor` reports it.
- **`uak test` while the editor is open.** It no longer starts a second, headless editor beside the open one (which rewrote `Saved/Config/<Platform>Editor/*.ini` on exit). With the AgentKitBridge link it runs the tests in the open editor and reads the results from the log; with the native link or no link it stops with exit code 2 and says what to do. `--headless` forces the old behaviour, and headless runs now get their own Saved/ folder (`-UserDir=AgentKit/.local/headless`) so the user's editor settings are never touched; `--shared-saved` opts out.
- **The Director doing everything itself.** New `delegation` setting: `flexible` (as before, but the Director must now say which steps it did itself) or `strict` (the Director never changes project files; every plan step names a specialist; a routing table in `roles/director.md`). With hooks on, a project file edited from the main session is denied in strict mode.
- **Role overrides replacing whole lists.** Frontmatter overrides can patch lists: `skills+: [x]`, `skills-: [y]`, same for `rules`, `requires`, `owns`, `applies_to`. Skills route themselves to specialists with `roles: [...]` or `all_roles: true` in their frontmatter.
- **Turning the bridge plugin on without a `.uproject` change.** New `bridge_activation` setting: `uproject` (editor-only entry, default) or `uplugin` (`EnabledByDefault` in the plugin's own descriptor, no `.uproject` edit, no `.agentkit-new` churn).
- **Perforce logins that expire mid-task.** Every role checks `p4 login -s` at task start; setup's doctor, `uak doctor` and the session-start hook report the login state.
- **Editor scripting traps** (Blueprint graph editing, error text lost from bool-plus-out-parameter functions, internal-only functions, generated "Parent" calls, re-imported RPC flags, unreadable properties, rotator order, loop pin names, pruned impure calls, scripted saves landing in the default changelist, throttled background PIE, empty untitled maps, undo-history ghosts) are now in `rules/ue-editor-link.md`, `rules/ue-testing.md`, `rules/ue-blueprint.md`, `rules/vcs-perforce.md` and the Blueprint and QA roles.
- Host practices: re-read the plan file before asking for approval; write long content to a file instead of a long inline shell command.

### Added
- **Tool hooks** (`hooks` setting, default on) for Claude Code (`.claude/settings.json`), Cursor (`.cursor/hooks.json`), Gemini CLI (`.gemini/settings.json`) and GitHub Copilot (`.github/hooks/uak-agentkit.json`). One policy engine, `uak hook`, denies edits to binary assets, build products, `Saved/`, engine files and AgentKit's generated files; asks before VCS submit/push/revert, recursive deletes and clearing the read-only bit; and records every edit and VCS command. Hooks fail open (a hook bug never locks an agent out) and never widen what an agent may do.
- **`uak touched`**: the hook-written log of touched files, grouped by file with who did it, plus the VCS commands and the calls the hooks blocked. The ground truth for the touched-files list.
- **Reporting rule and touched-files list** (`rules/reporting.md`, skill `touched-files-list`): the chat format and the per-task list of created/edited/deleted/touched files, drawn as the last step of a finished editing task, with who did each step and a mistake level. Built in and always on.
- **Kit Doctor** (`uak-kit-doctor`): a read-only specialist that diagnoses the kit itself from inside a session (rules ignored, specialists missing or over-reaching, hooks, editor link, version control, drift) and reports exact fixes in a shape the kit maintainers can act on.
- `uak doctor` now also reports delegation mode, hooks installed, the touched log, offline setups, `.agentkit-new` conflicts and the Perforce login.
- Setup flags: `--delegation`, `--hooks/--no-hooks`, `--bridge-activation`, `--offline`.

### Hardened after review
An adversarial review of this release (eight reviewers, every finding re-checked by two skeptics) led to these changes before shipping:
- Hook decisions: a deny always beats an ask, over every path and every chained command; shell writes (`>`, `cp`, `mv`, `sed -i`, `tee`, `rm`, PowerShell `Set-Content`) go through the same wall as the edit tools; strict delegation also covers shell writes and non-specialist subagents (only `uak-*` specialists may change project files); the policy's own configuration (`AgentKit/project.json`, `manifest.json`, the hook files, the touched log) cannot be edited by agents; the human-ok marker only counts at the start of a command; the decision is answered before the log is written, so a full disk cannot turn a deny into an allow; deleting assets or source files asks instead of silently failing; options with values before a VCS verb (`p4 -c ws submit`, `git -C dir push`), quoted or pathed binaries (`bash -c "git push"`, `"C:\...\p4.exe" submit`), `.exe` names and `rm -f -r` are recognised; `p4 reconcile -n` and `chmod` in git projects are not asked about.
- The POSIX launcher is made executable on every run (and `text+x` in Perforce), and every hook command runs it through `sh`, so a lost mode bit can neither disable the hooks nor lock a Copilot agent out. Gemini's command is left unquoted because Gemini quotes the path itself.
- Uninstall deletes `.claude/settings.json`, `.cursor/hooks.json` and `.gemini/settings.json` when AgentKit created them, instead of leaving `{"hooks": {}}` behind.
- Offline setups remember the files they could not open (`.local/machine.json`) and the next online run opens them; `--vcs` names the version control when it cannot be detected offline; a server that is unreachable is reported as such, not as an expired login.
- Custom role files with a body replace the built-in's fields as before; only lists patched with `+`/`-` start from the built-in. Malformed custom frontmatter is skipped with a warning instead of a traceback, `--doctor` shows roster warnings, and `delegation`, `bridge_activation` and `autonomy` values are validated.
- `uak test` in the open editor reads only its own run's log lines (the bridge now returns the log offset and serves `ue_log_tail` from an offset; log output keeps its newest lines), notices when the editor disappears mid-run, and on UE 5.8 runs the filter through Epic's automation toolset. `uak logs` and `uak logs --crash` also read the isolated Saved/ of headless runs. `uak py` refuses a headless run beside the open editor (`--force` overrides) and isolates Saved/ too. UE 4 gets `-ReportOutputPath`, UE 5 `-ReportExportPath`.
- Texts: the Director's routing table lists only roles on the roster and covers Blueprint-only gameplay; the report format no longer duplicates the touched-files list; no-VCS projects are not told to run git; Cursor and Gemini hosts are told the hooks cannot say who made an edit; the root `AGENTS.md` budget is 11.5 KiB, under the 12,000-character limit of Devin and Windsurf.

### Added after first use
- **`uak backup FILE` (`--list`, `--restore [--stamp]`).** Version control protects submitted work only; a checked-out file that was already modified locally has no copy anywhere, and working on such files is the normal state. The command snapshots files into `AgentKit/.local/backups/<time>/` (machine-local, ignored by version control, never under `Content/`), keeps the 40 newest snapshots, and restores on request; restoring a binary asset refuses while the editor is open and never clears a read-only bit. The hooks allow copies into that folder for every file type, assets included, and still refuse asset copies anywhere else (a copied package under `Content/` is a second asset). The always-on safety rule says when to snapshot (before changing an already-modified file, before a batch edit, before the editor link rewrites a dirty asset) and to ask the human to shelve or stash larger pieces; the hook's deny reason points to the command. A project without version control gets its own wording: snapshots are the only safety net there, agents snapshot before every change to an existing file, the undo path is `uak backup --restore`, and `uak doctor` warns that no version control was found. `--keep N` (or `UAK_BACKUPS_KEEP`) sets how many snapshot folders are kept (default 60). The Director's start-of-task and integrate steps, the reporting rule and the touched-files skill no longer tell such a project to run git.

### Changed
- The root `AGENTS.md` budget is 11.5 KiB (was 9.5) so the always-on rules (core, safety, reporting) leave room for the others while staying under the Devin/Windsurf limit.
- Claude Code `.claude/settings.json` also allows the two `mcp__visualize__*` tools the touched-files list draws with (desktop app only; harmless elsewhere).
- The AgentKitBridge plugin descriptor is version 2 (`VersionName` 4.3); the bridge and `uak` report 4.3.
