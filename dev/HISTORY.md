# UE AgentKit Maintainer History (6.0–10.3)

Archived maintainer handoff notes, per-release implementation notes, historical fixed-bug lists, and per-release test notes moved out of `dev/MAINTAINING.md` so the active maintainer guide stays concise.

For user-facing release notes, see `dev/CHANGELOG.md`. For current status and rules, see `dev/MAINTAINING.md` and `dev/OPEN_BUGS.md`.

## Archived release notes (10.3 down to 6.1)

- **What changed in 10.3:** the owner: "Do a adversarial code review, send me the bugs list before fixing anything",
  then "Fix 3 on up": the 15 findings rated 3 or more of two independent reviews of 10.2 (list: `CHANGELOG.md`).
  - **The accepted copy** (finding [5]: one line the hook could not read switched every check off). The app's folder
    holds `rules/<name>-<hash>.json` per project (`uak.py` `seal_path`, `read_seal`, `write_seal`;
    `hookrules.py` the same file: test H103-1 compares the names). `effective_rules(project)` is what the hook goes
    by: a check is off only when its file AND the copy say so, a list entry holds when EITHER has it; without a
    copy the files alone count (10.2). Who writes the copy: setup when it has just made all 16 files and the app's
    folder exists (`cli.py` `seal_new_rules`), the app when its page is opened the first time or a setup ends
    (`seal_missing`), every click on the page for that one thing (`seal_switch`, `seal_entry`), Accept
    (`hookrules.accept`), and `uak rules --accept` (`cmd_rules`), which the hook refuses to agents
    (`_RULES_ACCEPT_RX`). The app's folder is behind the wall (`rules_guard`, `is_rules_path`). This is not
    cryptography: a process of the same user can write that folder; what it buys is that nothing IN the project
    (a replace over all *.json, a branch switch, a script) loosens a rule, and that a change is seen
    (`note_rules_change` after each tool call, `uak doctor`, the page's Accept / Undo box).
  - **What a call names** (`HookPolicy.named_decisions`, `_named_line`, `_named_pipe`, `_named_paths`,
    `_reads_only`, `_named_verdict`): for each command of a shell line the protected places it names (words,
    option values, wildcards on disk, quoted texts inside code words, what $( ) hands on, names a lister pipes
    on) are refused or asked about unless the command only reads (`readonly_shell_verdict`, plus git add/commit,
    `uak backup`, packing an archive) or the write-target parser knows its operands (`_parser_reads_operands`).
    Known writers the read-only list answers "ask" for are in `_CHANGERS`. The same check covers what the hooks
    stand on (`hooks_stand_on`: `AgentKit/tools/`, `.local/python.txt` and the compiled program, the agents' hook
    settings in the project and in the home folder; a hole older than 10.2 that made the wall worth nothing: one
    `python -c` emptied `uak_main.py`). A word that is what RUNS is no operand (`runs` in `_named_paths`: the
    program, the script after `_SCRIPT_RUNNERS`, what `find -exec` runs), so `uak backup FILE` and `python3
    AgentKit/tools/uak.py ...` pass. Pattern options: a value that leaves out (`_EXCLUDE_OPTION_RX`, `-not`, `!`)
    names nothing; one that picks counts for the wall and the kit only. A place a variable of the line holds is
    carried to the commands after it (`_ASSIGN_SEGMENT_RX`); a line that makes a link (`_LINK_MAKERS`) and then
    changes files is asked about (the link is not there when the hook looks). `uak rules --accept` wants a
    terminal (`sys.stdin.isatty()`): an agent's shell has none. The same for editor calls
    (`named_editor_decisions`: content paths through `_content_path_file`, file paths, strings in a script).
  - **Lists**: `_rule_json` (UTF-16, comments, trailing commas, depth), `_custom_lists` (a name in any spelling,
    one line for a list), `custom_path_pattern` returns forms (leading /, /Game/, doubled /, ~; [ ] are letters:
    `_wild_rx`), `custom_path_holds` is True / False / None (the whole folder is read, HOLDS_BUDGET), and
    `custom_command_entry` / `custom_command_fits` read a never-run entry as program + words against
    `line_commands` (the 10.2 regex stays for a line that cannot be split). An unreadable hooks.json without a
    copy: `decide` asks for every call that may change something (`_may_change`).
  - **Switch holes**: `_classify_stock` asks for agent-program settings outside the project under "Agent hook
    settings" also for edit tools; `AgentKit/.local` as a whole is asked (Snapshots) or refused (Kit files);
    `shell_patch_targets` joins the folder of `cd`, `patch -d`, `git apply --directory`, `git -C`; the restore
    loop asks `owner_says` before it skips assets.
  - **App**: `RulesPage` (status line under the title, `_enforced_words` from `hookrules.hooks_state`, the
    changed-outside box, `names_nothing` notes, `set_switches` all-or-none), `hookrules._write` (`make_writable`:
    `p4 edit` in a Perforce project, never the read-only bit by hand there; retries; the temp file removed), the
    update's line per page (`_bar`, `_update_render`, `show_update`).
  - Not run on real Windows, with a real agent program, a real editor or a real Perforce server. Known limits (the
    findings rated 1 and 2 are open: `OPEN_BUGS.md`): the Housekeeper's shell deletes skip the lists; a content path
    a script builds at run time is not seen; another spelling of a never-run command hidden in text another
    program runs (ssh, eval) is not seen.
- **What changed in 10.2:** the owner: "is there a way to add customizability with hooks? like a way to set per
  project what directories it can never touch, or specific actions it can never do?", then "do 2" (a page in the
  app), "the option to turn on or off ALL hooks, with a brief description of what they enforce, and a warning if they
  are ones that should probably be kept on. take the name of the hook from its file name", "an option to set it to
  never auto open", "the check for updates on startup doesnt seem to work". Asked, the owner chose one switch per
  safety rule and one auto-open switch for all projects.
  - Two places in a project. `AgentKit/custom/hooks/<id>.json` ({"on": true, "enforces", "keep_on"}): one per stock rule,
    seed files (`generate.py`: created once, never rewritten, so an update keeps a switch; the texts in them are
    for a person reading the file, the app shows its own). They are in `custom/` because that folder is the
    owner's everywhere: an update, an uninstall and the local version-control mode already leave it alone. `AgentKit/custom/hooks.json`: `never_touch`, `ask_first`,
    `never_run`, `ask_before_run` (seed file with four empty lists).
  - `uak.py`: `HOOK_RULE_IDS` (15), `HOOK_RULES_KEEP`, `hook_rule_states` (off only for a readable "on": false),
    `custom_rules`, `custom_path_pattern` / `custom_path_fits` / `custom_path_holds`, `custom_command_rx`.
    `HookPolicy.on(rule)`: every stock rule's condition carries its switch (`classify_path` is now a wrapper round
    `_classify_stock`; `_decide` round `_decide_stock`). `rules_guard`: the wall WITHOUT a switch round
    `AgentKit/custom/hooks/` and `AgentKit/custom/hooks.json` (also in `_kit_files`, for targets a line does not name).
    The owner's lists hold for every caller (`_decide`), a deny of theirs ends it, a question of theirs stands
    unless a stock rule denies. `_doctor_rules`: "project rules" and "your own rules" lines.
    A new stock rule needs: its id in `HOOK_RULE_IDS` and `hookrules.RULES` (test H102-1 compares them), `self.on`
    in its condition, and a case in H102-2.
  - `src/agentkit/hookrules.py`: the table (`RULES`: id, what it enforces, why to keep it on), `LISTS`, and the
    file work of the page (`read_switches`, `set_switch`, `read_custom`, `clean_entry`, `add_custom`,
    `remove_custom`). `app.py`: `RulesPage` (More, Project rules; `do_rules`, `rules_done`), "All on" / "All off..."
    (asks first).
  - Auto-open: the app's `settings.json` "auto_open" (`toggle_auto_open`, the corner menu). `uak.py`
    `app_auto_open()` reads it at a session's start; the request carries "auto": true and the app drops it when
    the switch is off (`_request`). A project on a kit before 10.2 sends no "auto", so its session starts still
    open the tab until the project is updated.
  - Update check: `_auto_check` asks at every start (no `CHECK_EVERY` spacing any more; the constant is unused),
    retries a failed check twice (`AUTO_CHECK_RETRY_MS`), `update_checked` is stamped only when the page answered,
    and `update_news` puts a dot on the menu button and a first line in the menu (the news stood only on the home
    page, which is hidden behind a project's tab).
  - Not run on real Windows or with a real agent program. Known limits: a never-run entry is its words in their
    order, so other spellings of the same thing pass (`rm -fr` for `rm -rf`, an alias, a script that runs it);
    never-touch covers changes, not reading; a command that copies a folder over a never-touch folder's parent is
    not seen; agents without hooks (OpenCode, Kilo Code, Amp, Cline and others) are not held by any of it.
- **What changed in 10.1:** the owner: "is there a way to audit it before asking if its a patch whose target files
  the hook cannot read?" and, to the three ways offered, "yeah then push to git". `uak.py` only:
  - `patch_targets(text, strip)` reads the envelope form and diffs; `looks_like_patch`; `HookCall` uses it for the
    patch tools (any argument that looks like a patch) and, once the folder of a shell call is known,
    `shell_runs_patch` / `shell_patch_targets` for a line that applies a patch (`_SHELL_PATCH_RX`: a program at the
    start of a command; `_PATCH_ONLY_LOOKS_RX`: the options that only look). Every word of the line that is a file
    and looks like a patch is opened (`PATCH_FILE_MAX`). `shell_patch_verbs`: "rm" and "mv-from>" for deleted and
    renamed files, judged by `classify_path` as a shell delete or move is.
  - `HookPolicy._patch_unreadable`: deny with the how-to, counted per session in `.local/patch-bounces.json`; the
    third time in `PATCH_BOUNCE_WINDOW` it is "ask" (a host without ask: deny with the UAK_HUMAN_OK way, for a shell
    line). It applies to a patch tool of ANY agent (until 10.0 only Antigravity and the four agents of 9.9 were
    asked; the others' unreadable patches passed).
  - Known limits: a line that changes folder first (`cd sub && git apply x.patch`) is read from the call's own
    folder (the patch file is looked for there, and its names are taken from there); `git apply --directory=` is
    not followed; the overlay's "what changed" has no lines for a diff-form patch (`change_from_patch` reads the
    envelope form only).
- **What changed in 10.0 (experimental):** the owner: "a companion app that shows what the overlay shows ...
  Including the plans, it just needs to see connected sessions. For now this can just be an iOS app".
  - What it is: NOT a native app (no Mac, no Xcode here). The app serves a page on the local network; Safari's "Add
    to Home Screen" makes it an app of its own on the iPhone. A native app would use the same `/state` picture.
  - `src/agentkit/companion.py` (standard library only): `qr_matrix` (the QR code of the address: byte mode, level M,
    versions 1 to 9; checked against an independent reader, zxing, when written: P100-1 holds that code's hash and
    reads every size back by the code's own rules); `feed_doc` / `tab_doc` / `app_doc` (the picture, from the
    overlay's own model: `Board.front()`, `Feed.view`, `.plan`, `.steps`, `.files`, `.build`, `.tests`,
    `.list_body`; every other session of a tab that works or asks); `encode_doc` (cut down past `STATE_MAX`);
    `Hub` (a `ThreadingHTTPServer` on 0.0.0.0, GET only: `/` the page, `/state?k=<code>` the picture,
    the icon; nothing else); `PAGE` (one page, no outside file, text written with textContent only).
  - `app.py`: `companion_start`, `set_companion`, `companion_new_code`, `_companion` (called by `tick`; the picture
    is made in the window's thread and handed over as bytes: nothing of Tk is touched by the server's threads),
    `companion_window` / `_companion_fill` (its small window), the corner menu's entry. Settings: `companion`
    (on), `companion_token`, `companion_port` (the port it got, tried first next time: the phone's icon keeps its
    address).
  - Kept on purpose: off by default; the code is 16 random bytes; no request changes anything; plain HTTP, said
    in the window (TLS would need a certificate the phone trusts). A new thing to show goes into `feed_doc` and
    the page's `sessionCard`; never send a path outside what the overlay shows, and never write with innerHTML.
  - Away from home (the owner, the same day: "I want to get it running in not local WiFi"; a push of 10.0 that was
    asked for a moment before was taken back with it, and the first packaging run was stopped: 10.0 was built once,
    with this in it). The server does not change; the ADDRESS the phone gets does. Settings `companion_reach`
    ("home", "tailscale", "custom") and `companion_address`. `companion.ip_kind`, `tailscale_info` (asks
    `tailscale status --json`; `App.companion_look` runs it in a thread, `self.ts["new"]` makes the round refill the
    window), `normalize_base` / `base_private` (what the owner types; a path, a query or another scheme is refused),
    `Hub.url(ip=, base=)`, `App.companion_url` (the address or what is missing). `Hub.publish` marks the picture
    (`tag`, without its time); `/state?k=..&h=<tag>` answers `{"same": true}` while it is unchanged.
  - "Set up Tailscale on this PC" (the owner: "an auto install feature so I don't need to do anything on the pc"):
    `companion.TailscaleSetup` (a thread; `state`, `text`, `changed`, read by `App._companion`; started by
    `App.companion_setup_tailscale`). It runs `winget` with `WINGET_INSTALL` (Tailscale.Tailscale, machine scope:
    Windows asks for permission, which nothing can skip), waits for Tailscale's service, runs `tailscale up`, opens
    the sign-in address (status's `AuthURL`, else the line after "To authenticate, visit:"; https only) and waits for
    BackendState "Running". Without winget, or when it refuses, `TAILSCALE_DOWNLOAD` is opened and the text says
    what to do. tailscale.com and pkgs.tailscale.com are not reachable from the build environment: the facts are
    from microsoft/winget-pkgs (manifests/t/Tailscale/Tailscale) and tailscale/tailscale (cmd/tailscale/cli/up.go,
    ipn/ipnstate), read 2026-12. Unknown until tried on Windows: whether `tailscale up` from a program without
    Tailscale's own window keeps the connection (the setup starts `tailscale-ipn.exe` when it is there), and what
    winget prints when the owner says No to Windows' question.
  - Not built, and why: a hosted relay (no install on either side) needs a server someone runs and pays for, and the
    projects' activity would pass through it. If the owner asks for it: the PC would push `app_doc` to the relay and
    the page would read `/state` there; the pairing code would have to become a key the relay cannot read with.
  - Not tried: a real iPhone, Windows, the firewall's question, a real Tailscale network, a tunnel.
- **What changed in 9.91:** the owner: "When I had Claude make a plan and then revise it for me, a bunch of random
  directions got put in the plan that shouldn't have in the overlay". `uak.py` only:
  - `plan_steps` chooses the SECTION before the kind of list: sections named for the steps (`_PLAN_PREFER_RX`) with
    any list, then the other sections about the work, then sub-headings, and sections about the plan
    (`_PLAN_SKIP_RX`) only when nothing else has a list. Each section carries "it or a heading above it is about the
    plan"; the plan's title (its one first-level heading, when it is the first heading) is no section name.
    `_PLAN_SKIP_RX` gained what a revision adds: revision, feedback, addressed, changes from/since, what changed,
    decisions, requirements, constraints, instructions, directions, rules, "do not", "never" and the like. "Revised
    plan" and "Changes" stay step sections ("revised" is not "revision"; "changes" alone is not "changes from").
  - `_PLAN_HANDS_OFF_RX`: a line that says a file stays as it is puts that file under "Affected (not changed,
    checked)" in `plan_to_report`.
  - Not seen: the owner's own plan. A new shape that still goes wrong is added as a case to H991-2 first.
  - `AGENTS.root.md`: the `uak check` line is five characters shorter ("checks"). The version number is in the
    root text once, and "9.91" is one character longer than "9.9": that alone put the root text over `ROOT_BUDGET`
    for five agents of which one has no hooks (G-2: setup shrank the specialists to names). The root text has
    about five characters to spare there: any new word in it needs one taken out elsewhere.
  - Looked at and left: `_newest_plan_file` (the newest plan file of the last 15 minutes, for an ExitPlanMode call
    that carries neither text nor path) can be another session's plan when two agents plan at once on one computer.
    Claude Code hands the hooks the plan and its path, so the fallback is rare; it is the next suspect if "lines
    that are not this plan's" are reported again.
- **What changed in 9.9:** the owner, on a researched list of additions: "Do 1-4 then do a adversarial review and bug
  fix run of anything 2 and over before pausing". 1: hooks for more agents; 2: code checks without the editor; 3:
  asset checks, report only; 4: test results as a file.
  - Hooks (`adapters.py`, `uak.py`). Sources read: each agent's own hook documentation (Codex, Qwen Code, Factory
    Droid: Claude Code's payload and file shape; Goose: a project plugin, `{event, session_id, tool_name, tool_input,
    working_dir}` in, `{"decision": "block", "reason"}` or NOTHING out).
    - Codex: `.codex/hooks.json`; no project-folder variable and hooks run in the session's folder, so the `sh` line
      walks up to the folder that has `AgentKit/tools/uak` (`inner_quote`: the line is inside `sh -c '...'`);
      `commandWindows` is a relative `AgentKit\tools\uak.cmd` line (works from the project folder only). Only "deny"
      works there (`native_ask` False): `_resolve_ask` turns an ask into a deny that names `HUMAN_OK_MARKER`. Its
      edit tool is `apply_patch` with the patch text in `tool_input.command` (`HookCall.patch_text`,
      `change_from_patch`).
    - Qwen Code (new agent id `qwen`): `.qwen/settings.json` (`hooks`, `context.fileName`, `mcpServers`), Python
      started directly with `${QWEN_PROJECT_DIR}`. A subagent's calls carry only `agent_id`; its name comes once, at
      SubagentStart: `name_subagent` keeps id -> name in the session (`subagent_names`, the last 50) and sets the
      call's role; an id it never saw sets `subagent_unknown`, and strict delegation then does not take the call for
      the Director's.
    - Factory Droid: `.factory/hooks.json`, `${FACTORY_PROJECT_DIR}`. Goose: `.agents/plugins/ue-agentkit/`
      (`plugin.json`, `hooks/hooks.json`, both whole files), `${PLUGIN_ROOT}/../../../`; no ask, no session-start text.
    - Not built: OpenCode, Kilo Code, Amp, Cline (plugins; their documentation was not reachable, so the plugin
      folders are unconfirmed). Not tried inside any of the four agents.
  - `uak check` (`cmd_check`; `CHECK_KINDS`): `_check_code` (headers: `Engine.ubt_tool()` + `-Mode=UnrealHeaderTool`,
    the target, platform, configuration and `-Project="..."` in ONE argument as Epic's "Unreal Header Tool" page
    gives it, UE 5.1+; includes: `-DisableUnity -NoPCH -NoSharedPCH -NoLink`; analyze: `-StaticAnalyzer=...
    -DisableUnity -NoLink`; the two builds refuse while the editor is open), `parse_build_issues` (MSVC/UHT, Clang
    and file-less lines), `_check_assets` (`-run=DataValidation`, `parse_validation_log`: the validation's own log
    categories are findings, other categories' errors are kept apart), `_check_refs` (`refs_script`: editor Python
    that only reads the asset registry and writes a JSON file; live over the bridge link, else `_py_headless_run`).
    Results: `_check_keep` -> `AgentKit/.local/checks/last-<kind>.json`, `_check_prune` (12 run folders),
    `_check_last`. `check` is in `_UAK_READ` (read-only roles may run it). `-NoLink` is from memory of
    UnrealBuildTool's TargetRules, not from a page: `_check_code` names a refused option in plain words.
  - Test file: `last_test_doc` / `keep_test_result` (called by `cmd_test`, `_test_in_editor`,
    `_test_in_editor_native` before `note_result`), `_test_last` (`uak test --last`), `changes_after` (the kept
    changes newer than the run). Unreal's own JSON report of a headless run was already read
    (`parse_automation_report`); new is the one file for every kind of run.
  - Texts: `AGENTS.root.md` gets ONE line of 27 characters (`uak check`: more checks): with five agents of which
    one has no hooks, the root text was within 36 characters of `ROOT_BUDGET` (a longer line made setup shrink the
    specialists to names, G-2); what the checks are and `uak test --last` is in the `uak-test`, `uak-build` and
    `uak-asset-audit` skills, `qa-engineer.md`, `code-reviewer.md`; `AgentKit_README.md` and `kit-doctor.md` name
    the nine agents with hooks.
  - Two adversarial reviews (one of the hooks against the saved documentation, one of `uak check` and the test
    file) found 36 problems rated 2 or higher; all are fixed, each with a check (H99-36 to H99-60). What they
    changed in the design, for whoever works on this next:
    - A result is never trusted by being there. `mark_test_started` / `_check_started` write "started, did not
      finish" BEFORE a run (after the refusals that are a usage error), `cmd_test` / `cmd_check` write the error of a
      run that broke over it, and `read_last_test` / `read_check` accept only a file with this kit's fields.
      `last_test_doc`: "ok" is True only for a run known to have passed (no row in a failed state; "in process"
      and "not run" fail a headless run; the native link's unreadable counts give None, "unknown").
    - Staleness is read from the files' own times (`files_changed_after`: Source/, Plugins/, Config/, Content/,
      build products left out, `STALE_SCAN_MAX` files), not from the kept changes (those see only hooked agents'
      edit tools). `uak test --last --fresh` makes it an exit code.
    - `uak check analyze`: UnrealBuildTool does not compile a file again that only had warnings, so a second run
      prints nothing for it. `_carried_findings` / `_keep_analyze_state` keep the project's findings in
      `checks/analyze-findings.json` (keyed by target, platform, configuration, analyzer, modules) until the file's
      time changes or a "[n/m] Compile <file>" line of the run names it.
    - `_check_prune` never removes a run folder younger than `CHECK_RUN_MIN_AGE` (a check may be running in it); a
      log that cannot be read is a failed check. `parse_build_issues` takes `bases` (Engine/Source: the tools name
      files from there) and compares real paths. An error line fails a check whatever the exit code.
    - `-Module=` for the project's modules on a source-built engine (`project_modules`); `-WaitMutex` for the header
      tool; `_CHECK_OPTIONS` refuses an option of another check; PVS-Studio is not offered (its findings go to a
      `.pvslog`, which this check does not read).
    - `check assets`: `-stdout -FullStdOutLogOutput`, the run's own log file is read as well, and the closing lines
      are read without a verbosity word ("Files Checked: N, Passed: N, Failed: N"). `check refs`: zero assets is a
      failure; one asset's lookup goes to `last-refs-asset.json`.
    - Hooks: `_PATCH_OP_RX` takes spaces in front; a patch tool with no readable file sets `path_unknown`, and
      `"ask_unknown_path"` (the four new agents) turns that into an ask; `shell_patch_paths` for `apply_patch` in a
      shell line. `mcp_tool_parts` reads goose's `<extension>__<tool>`. `name_subagent` now keeps Qwen Code's names
      in `AgentKit/.local/subagent-names.jsonl` (lines are only added: runs that start together lose none), and a
      known name that is no `uak-*` stays the caller's name, so strict delegation refuses it; only a never-seen id
      is `subagent_unknown`. `HOOK_CONFIG_FILES`, `_AGENT_CLIS`, `START_FOLDER_HOSTS`, `hooks_switched_off` (Qwen),
      `goose_plugin_off` cover the four. In `adapters.py` every new `sh` line ends with 0 when the launcher is
      missing (sh's own 2 would block every call), Qwen's exec form does the same through `runpy`, Factory and
      Goose have `project_copy`, Goose `no_session_line` (facts `hooks_no_line_label`, `hooks_line`: the texts do
      not tell a Goose session that no hooks ran), Codex's SessionEnd timeout is 3 (Codex's own cap).
      `generate._new_host_hook_notes` says what the human must do, only when the hooks are written.
    - Open, rated 1: the script of `check refs` stays in `.local/tmp/`; "N error line(s)" counts lines.
    - Not verified anywhere: `-NoLink` and whether it leaves `Binaries/*.modules` alone (the skill tells the agent
      what to do if the editor complains); the real log lines of the Data Validation commandlet; Factory Droid's
      ApplyPatch argument name; Codex's `commandWindows` on Windows.
  - Checked: `tools/test_60.py` H99-1 to H99-35 with a stand-in engine (`engine_99`: scripts that log their arguments
    and print what the test gives them) and a stand-in `unreal` module for the references script. Nothing ran against
    a real engine or a real agent program.
- **What changed in 9.8:** the owner: "when you hover over files in the overview window, you can click to see exactly
  what changed in each file along with the description of why it was changed (the same what and why)".
  - `uak.py`: `note_activity` gives an edit's line its time and calls `note_changes` (not for a refused edit, not
    without an overlay): `change_records` reads the tool's input (`_CHANGE_PAIRS` old/new texts, lists under "edits" /
    "changes" / "ReplacementChunks", `_CHANGE_WHOLE` a whole file), `change_hunk` (line numbers from the file as it
    is, the shared ends cut, three lines around), `change_whole` (difflib; no compare past 4000 lines);
    `changes_path`, rotation at CHANGES_ROTATE_BYTES to changes.1.jsonl; `clear_changes` (with `clear_history` and
    `--delete-task`). An agent whose edit tool names its texts otherwise gets no record: add its names there.
  - `overlay.py`: `read_changes`, `change_blocks` (the edit step of the same time gives who, what, why; else the last
    step before it gives the why), `change_line`; the Files box adds a zone "file:<path>" for a changed file,
    `_release` opens `open_changes` (a Toplevel with a Text; `close_changes`; `changes_of`); `file_tip` and
    HELP["files"] say it. The app's `Tab.close` closes the window.
  - Checked: `tools/test_60.py` H98-1 to H98-6 (the real hook with an Edit and a Write call in Claude Code's form),
    and by eye in the app on Xvfb.
- **What changed in 9.7:** the owner: "Do this all yourself, and do B": the maintainer's session may not make GitHub
  release pages, so a version is published as files in the repository (main, `releases/`), and the app reads those.
  - `updates.py`: `API_LATEST` is `releases/latest.json` on raw.githubusercontent.com, `DOWNLOADS` that folder,
    `parse_release` reads {"version", "file", "sha256", "size"} (the installer's name is fixed by the version).
  - **Releasing** (after package.sh), in a clone of https://github.com/joshua-woloszyn/ue-agentkit (10.4: no dash
    at the end any more): put
    `UE_AgentKit_Setup_<version>.exe` and `ue_agentkit_setup.cmd` in `releases/`, remove the installer of the version
    before, write `releases/latest.json` ({"version", "file", "sha256", "size"} of the installer), bring the README's
    version and link up to date, commit ("UE AgentKit <version>", no attribution lines) and push main. Never put
    the zip there. Since 10.3 the repository's `dev/` folder holds the tree, `tools/` and the docs (the tests
    hold made-up names now): bring it up to date with the release. The app sees it within minutes (GitHub
    keeps the raw file for about five).
  - This replaces 9.6's "Releasing" note below (release pages, `gh release`).
- **What changed in 9.6:** the owner: "versions are automatically updated online so I can have it check for
  updates", "Leave the "update agentkit to..." as the users option to update", the releases at
  https://github.com/joshua-woloszyn/ue-agentkit- (public; the name until 10.3, see "What changed in 10.4").
  - `updates.py`: `version_key` / `newer` (the kit's decimal versions), `parse_release`, `check` (GitHub's
    releases/latest; UAK_UPDATE_API stands in for it), `download` (release files of that repository only, SHA-256
    from the asset's `digest` or a "<sha256>  <file>" line of the notes), `run_installer` (/S, detached), `Worker`
    (a thread; results taken in the app's round).
  - `app.py`: `update_bar` on the home page (`_update_say`), `check_updates`, `_auto_check` (5 s after the start,
    once a day: settings "update_checked"; "update_check" false switches it off; UAK_NO_UPDATE_CHECK for the
    tests), `_update_results` (in `tick`), `update_now`, `can_install` (the installed Windows app only).
  - `installer.nsi`: after a silent install the app is started (IfSilent).
  - **Releasing** (after package.sh): create the release with tag `v<version>` on the repository and upload
    `UE_AgentKit_Setup_<version>.exe` and `ue_agentkit_setup.cmd` (`gh api` / `gh release upload`); put
    "<sha256>  UE_AgentKit_Setup_<version>.exe" in the notes. Never upload the zip: its tools/ holds the tests,
    which name the owner's Perforce user. The app sees a release as soon as it is published (not a draft).
  - Checked: P96-1 to P96-5. "Update now" ran nowhere from end to end.
- **What changed in 9.5:** the owner: "make it so the open overlay is the blue button ... make that lower button be
  all under "more" rather than having the rerun agent kit setup be a separate button". `app.py`: `_side_buttons(kind)`
  packs and paints the side panel's buttons (`paint_button`): up to date: Open overlay (blue), More; an update
  waiting: Open overlay (blue), Update (not blue), More; not set up: Set up AgentKit (blue), Open overlay, More.
  More's "Change settings" is "Run setup again (change the setup answers)". Checked: P95-1.
- **What changed in 9.4:** the owner: "It has a big problem with crashing, especially on first open" ("it just
  disappears and this has been since v9"); the fixes were reviewed adversarially and the review reported before more
  was done; then: "Do everything recommended above, then do a full app code review ... Some features are missing like
  the option to make the app opaque when the mouse gets near ... remove bar only view and make it only be full window
  view and small window view".
  - The crash: `installer.nsi`'s CloseApp wrote requests/0-installer-quit.json and left it when no app ran; the next
    app quit in its first round. CloseApp deletes it after its Sleep; `projects.take_requests(home, started)` drops a
    quit older than `App.started`. The first diagnosis (a TaskbarButton per tab) was wrong: an embedded Overlay
    returns before `_button_start` (H94-1 says so).
  - `app.py`: `start_log` (app.log; sys.stderr/stdout to it without a console; ucrtbase `_wfreopen` of the C stderr on
    Windows; faulthandler, this thread only), `log`, `log_error` (the same error counted), `log_exception`,
    `report_startup` (MessageBoxW in front, before the lock is released); `tick` goes on after an error;
    `_requests` / `_request` one by one; `open_tab` closes a tab whose `open` raised; `quit` goes through its steps;
    `root.report_callback_exception` logs.
  - Views: `VIEW_LABELS` full and small; `short()` ("faded", "small" or None), `short_h`, `_fit_view`; `collapsed()`
    now means "only the top row" (the page faded away); `corner_keys` is the same in every state. Fade: `fade`
    (settings "fade"), `set_fade`, `pin` (strip, corner, the overlay's top bar and menu through `Tab.pin`),
    `fade_wanted`, `_unfaded_box`, `_fade_poll` (every FADE_MS; the pointer is asked for), `Tab.body_hidden`.
  - `overlay.py`: in a tab `next_view` is full <-> small, the menu offers the two views and "Fade when the mouse is
    near" (the host's), the top bar's press pins (`host.pin`), `_draw_all` leaves the body out while
    `host.body_hidden()`; `ButtonWin32._HOOKED`, `GC_OFF` (gc.disable in `preview_start`, gc.collect in
    `TaskbarButton.round` every COLLECT_EVERY seconds), `TaskbarButton.forget_window` before `overrideredirect`
    changes (`_minimize_71`, `restore` with `framed_for_min`, the app's `_minimize_framed` / `_unframe`).
  - `projects.py`: `replace_file` (os.replace tried again on PermissionError).
  - Checked: `tools/test_90_app.py` P94-1 to P94-6 and the views' checks on Xvfb; `tools/test_60.py` H94-1 to H94-5.
    Windows itself ran nowhere; Wine crashes in this container.
- **What changed in 9.3:** the owner: "The top of the window still doesn't look like it works with the rest of the
  app, if anything the minimize, exit app, etc. should be on the same row as the rest of it instead of being a
  jarring extra row that doesn't match color".
  - `app.py`: `frameless` (Windows, or UAK_APP_FRAMELESS=1; =0 keeps the frame): `overrideredirect` at the start.
    The row's right end is `corner_keys` / `corner_width` / `draw_corner` (menu, then min, max, close; the collapsed
    bar min and close, the corner is placed in it too), clicks in `_corner_press` (the menu) and `_corner_release`
    (the window buttons, let go on the same one). `edge`: a canvas under the page (`_pads`, `_apply_pads`,
    `draw_edge`: the row's gradient beside the row, a hairline round it), `_edge_zone` / `_edge_press` /
    `_edge_move` resize. `move_start` / `move_to` / `move_end` (the strip's empty part, the overlay's top bar through
    `Tab.move_*`), `toggle_max` / `_maximize` (Overlay.screen_box's work area; `normal_geo`, settings "maximized"),
    `minimize` (TaskbarButton.minimize, a posted message; `_minimize_check`; `_minimize_framed` / `_mapped` /
    `_unframe` as the overlay window's 7.1 way), `is_minimized` asks the button too. `ButtonHost.minimized` is a
    property: ensure runs for the frameless window (not while it has a frame for being minimized).
  - `overlay.py`: in a tab `_top_buttons` leaves `host.corner_width(collapsed)`; a press on its top bar's empty part
    asks `host.move_start` (`host_moving`, `_move`, `_release`); its double-click there is `host.toggle_max` in the
    full view of a frameless app.
  - Checked: `tools/test_90_app.py` P93-1 to P93-6 on Xvfb with UAK_APP_FRAMELESS=1 (the row's buttons, moving by the
    tab's top bar, maximize and back, the edge, the collapsed bar, minimize both ways with a made-up button, kept
    maximized). Windows itself ran nowhere.
- **What changed in 9.2:** the owner: "after 9,1, for 9.2 add back in the "new user hints mode", and make the home
  screen more aesthetically pleasing, right now the scroll and project window are contrasting the rest of the apps
  design. if theres any way to add in the "what and why" when hovering over the icon in the task bar, add that".
  - `app.py`: `Hints` (the app's tooltip, the overlay's look) with `APP_HELP` for the house icon, the tabs, a tab's
    close, the corner's menu, the project list, the details, the buttons and the list of folders; `help_on`
    (settings "help", on unless switched off), `set_help` for the window and every tab (`Tab.set_help`,
    `ov.help_on`), "New user help" in `window_menu`. `ProjectList` replaces the ttk Treeview: cards drawn on a
    canvas (`draw`, `index_at`, `see`, `move`, `pick`), the arrow keys and Enter; `_pick_index` replaces `_picked`.
    `make_button`'s other buttons are `CARD_HI`. `OutputRun` scrolls with `gui.ThinBar`.
  - `gui.py`: `ThinBar`, a canvas scroll bar with Tk's scroll bar's `command` and `set` (a thin rounded handle,
    lighter under the pointer, nothing while everything fits); the setup window's log and long option lists use it.
  - `overlay.py`: HELP "view_tab" and "timer" (a tab's view button and timer); `toggle_help` in a tab goes to
    `host.set_help`. The taskbar preview: `preview_words`, `wrap_words`, `preview_layout`, `preview_rows`,
    `preview_pixels` (pure, tested), `ButtonWin32.preview_start` / `preview_changed` / `preview_stop` /
    `preview_bitmap` (DWM's iconic thumbnail: DWMWA 7, 10 and 11, the window's procedure wrapped to answer
    WM_DWMSENDICONICTHUMBNAIL with DwmSetIconicThumbnail, GDI text on a DIB whose alpha is set solid afterwards,
    private WinDLL instances so the argument types never touch the other calls'), `TaskbarButton._preview_start`
    and `_paint`; `release` puts the window's own procedure back. Nothing of Tk runs in the window procedure (8.3's
    rule) and the cycle collector is off while it draws.
  - Checked: `tools/test_90_app.py` P92-1 to P92-3 on Xvfb (the cards, the arrow keys, the thin bar, a hint after
    the pointer rests, New user help off and on for every tab, the setup page's bar); `tools/test_60.py` H92-1 to
    H92-7 (the preview's words, lines, ground, the button's calls with a made-up Windows, the window procedure's
    source). The Windows calls themselves ran nowhere.
- **What changed in 9.1:** the owner: "is there any way to make the top bar collapse to be a part of the tabs bar? and
  the tabs switch to not be there in collapsed view and instead its just the what and why, with no ability to switch
  tabs? make sure the color scheme matches so it looks better, also remove the extra minimize and exit window
  buttons since the buttons are already there. make keep on top the default with the ability to turn it off next to
  the see through options and such, remove the corner snapping feature all together, and remove the option to
  "close ue agentkit" from the options in the corner", and: "theres also no text scale or "forced text fit" options
  in the corner options, add those". Asked: one collapsed bar, no small view.
  - `app.py`: the strip of tabs (`strip`) and the corner's menu (`corner`) are canvases laid over the page with
    `place` (`_layout`): over the left part and the right end of a project tab's top bar in the full view (the strip
    `tabs_width()` wide, as tall as `Overlay.head_h`: `row_h`), over the top of the home and setup pages (each page
    starts with a spacer that tall: `new_page`), nowhere in the collapsed view. `_ground` paints the overlay's top
    bar's gradient and hairlines; a canvas's own `lift` raises its items, so they are raised with Tk's `raise`.
    `use_palette` sets the overlay's colours in app.py and gui.py; the menus get them through the option database.
    Views: "full" and "bar" (9.0's "small" reads as "bar"); `_fit_view` makes the window as tall as the bar. Keep on
    top is on unless switched off. `set_zoom` (Text size) and `set_fit` (Fit the text) are every tab's.
    `window_menu`: view, Text size, Fit the text, See-through, Keep on top. Snapping (`snap_to`, `_snap_place`,
    `work_area`, `frame_margins`) and "Close UE AgentKit" are gone.
  - `overlay.py`: `_top_buttons` and `_draw_top_buttons` (the view, minimize, close; in a tab only the view, left of
    the app's corner in the full view, at the right end in the bar) used by the top bar, the bar view and `_zone`.
    In a tab the full view's top bar leaves `host.tabs_width()` for the tabs (no dot, no name); `next_view` goes
    full <-> bar in a tab; the menu offers the two views and no Minimize there; `toggle_fit` goes to `host.set_fit`.
    Snapping is gone everywhere: SNAPS, SNAP_GAP, SNAP_PULL, `near_corner`, `snap_to`, `_snap_place`, the menu's
    "Snap to a corner", snapping when let go; overlay.json's "snap" is dropped. `corner_xy` stays (the first place).
  - Checked: `tools/test_90_app.py` P91-1 to P91-3 on Xvfb (the merged row, the corner's menu, Text size and Fit
    for every tab, the collapsed view), test_60's snapping checks rewritten (H793-2 to -5, -15, H83-1).
- **What changed in 9.0:** the owner: "can we rework this project to make it into an actual application where it
  detects your unreal projects (or you can set an additional directory for it to check) you can select your unreal
  project and it gives the option to do the agentkit setup (or update, check up, etc.) or to open the agentkit
  overlay manually (which would be another tab of this application) where a home icon would be in the top left
  corner to take you back to the "project select" area. if the user happes to have multiple projects open at once it
  adds another tab to this application rather than adding a new window for the agentkit overlay. for this advance
  it to v9." Asked: a normal window with "Keep on top" (the small view and snapping stay); a real Windows .exe
  installer; an agent that starts working opens or brings forward its project's tab; and "Check up", "Change
  settings", "Clean up" and "Open in Unreal / folder" behind one "More..." button ("you can add all those actions
  behind a single button option").
  - `app.py`, `projects.py` (above); `cli.py`: `--app`, `--open`, and the hidden `--launcher` and `--pipe-ui`.
  - `gui.py`: `SetupWindow(parent=, on_close=, close_words=)` builds in a frame of the app and ends with
    `finish()`; `run_pipe` (`--pipe-ui`): `PipePrompter` and `PipeLines` send {"t": "line"|"ask"|"done"} JSON
    lines on a duplicate of the output and read {"answer"}/{"cancel"} lines from a duplicate of the input; the
    program's own input and output go to nothing, so nothing setup starts reads an answer or writes into the
    protocol.
  - `overlay.py`: `Overlay(host=, tools_dir=)`. A tab draws on one canvas in `host.frame` (as --framed) and sizes
    with it (`_embed_resized`); `place`, `_apply_window`, `hover` do nothing; minimize, close, show, set_view,
    set_scale, set_alpha, toggle_top, snap_to and the window's name go to the host; no grip, no "move" zone, no fade,
    no taskbar button of its own; `_save_state` keeps the project window's place and size (only the parts, folds,
    fit and help). `tick` asks `host.tab_shown` instead of looking for a minimized window. `uak_command(here=)`:
    the project's own uak. Class defaults (`host`, `embedded`, ...) for windows made without __init__ (the tests).
    `ButtonWin32.app_id(pinnable=)`: the installed app's window may be pinned.
  - `uak.py`: `app_home`, `app_command` (app.json's command when its program, and its setup file, are there; not
    with UAK_NO_APP), `app_open` (a request; the app started with `--open` when not running), `overlay_launch` asks
    the app first (not for --demo), `uak overlay --status` says which. `overlay_running` is `_lock_held`. The
    session start asks the app every time (`app_open(p, focus=True)`: the tab opens, or comes to the front with the
    window), and starts the project's own window only without the app.
  - The installer (`tools/build_installer.sh`, `tools/installer/`): per user, `%LOCALAPPDATA%\Programs\UE
    AgentKit`, Start menu and desktop shortcuts, Settings > Apps entry; a running app is asked to quit (a "quit"
    request) before files are replaced or removed; uninstall removes app.json (the projects' own windows again)
    and the app's copy of the overlay, and keeps the settings. Unsigned (SmartScreen: More info, Run anyway).
  - Checked: `tools/test_90_app.py` (P90-1 to P90-19, the real window on Xvfb), the overlay groups of test_60,
    the installer built with the real Python parts and listed with 7z. Wine does not start in this container.
- **What changed in 8.3:** the owner: "the snap to the corners leaves a gap between the edge of the window and the
  edge of the screen, fix that", and: "minimizing it causes it to close, fix that one and skip the full build test
  again" (so 8.3 was packaged with the steps of `package.sh` after its test run, by hand; the overlay's test groups
  "overlay t_79 t_8" and test56 ran).
  - The close: 8.2's "–" called ShowWindow(SW_MINIMIZE) through ctypes. Windows runs Tk's window procedure inside
    that call; Tk's ConfigureTopLevel unmaps the window and runs its `<Unmap>` binding (8.2's `_unmapped`), a
    Python function, while ctypes has released the GIL without `_tkinter` knowing (its `tcl_tstate` is NULL inside a
    Python callback): "Fatal Python error: PyEval_RestoreThread", the process ends (pythonw shows nothing). H83-6
    shows it on Linux with Tcl_Eval through ctypes standing in for Windows. The rule now (ButtonWin32's docstring,
    H83-3): no direct ShowWindow, SetWindowPos, MoveWindow, DestroyWindow and the like; post a message
    (`ButtonWin32.minimize`: PostMessageW WM_SYSCOMMAND SC_MINIMIZE, handled by Tk's loop as a click on the button)
    or ask Tk (`Overlay.reshow` for a button AddTab did not make; `ensure` returns "reshow").
  - `Overlay.minimize` posts and looks again after `MIN_WAIT` (`_minimize_check`): minimized (or its `<Unmap>`
    came, which clears `min_asked`): nothing; else the 7.1 way (`_minimize_71`). `_back_if_shown` waits for a posted
    minimize meanwhile.
  - `SNAP_GAP` is 0 (7.93 to 8.2: 8 pixels at 100 percent, scaled by `dpi`): `_snap_place` puts a snapped window
    against its corner's two edges of `screen_box` (on Windows the work area, so against the taskbar where it is).
    The geometry is exact: `place` gives the top bar and the body together `geo`'s height, so the body's lower edge
    is on the screen's.
  - A new window's first place (`corner`, not snapped) keeps its gap, now its own `FIRST_GAP` (16 at 100 percent).
  - Checked: H83-1 (the four corners on Windows-like work areas, the taskbar at the bottom, top or left, a second
    screen, at 150 percent; fails on 8.2), H83-2 (the first place unchanged), H793-15 (the real windows on a virtual
    screen: the top bar's right edge and the body's lower edge on the screen's edges, the top left at 0, 0).
  - `tools/test_60.py`: the group `t_83_snap_flush`; H793-2, H793-4, H793-5 and H793-15 follow.
- **What changed in 8.2:** the owner: "Okay now completely remove the previous earlier taskbar icon dot by the clock
  (the 9.93 one) and make it so that the overlay always has the new taskbar icon present (make it so that that's its
  taskbar icon itself if possible rather than the current python icon) with the updates you put in it before. Remove
  the options to show or hide either of these since that will be its dock icon by default" (9.93: 7.93's icon).
  - 7.93's icon by the clock is gone: `TrayIcon` (Shell_NotifyIconW), `tray_tip`, `_tray_start`, `toggle_tray`,
    `toggle_notify`, `hide_to_tray`, `_tray_round`, `notify_on`, its notifications and its menu entries. What it
    shared stays under names of its own: `tray_state` is `status_state`, `TRAY_COLORS` is `STATE_COLORS`,
    `tray_pixels` is `dot_pixels` (the badge).
  - The taskbar button is always there on Windows (not in a demo or a still window): no switch (`button_wanted`,
    `toggle_button` and the menu entry are gone); the menu shows a greyed line only when Windows refused it
    (`button_why`, `why_hidden`). overlay.json drops "tray", "notify", "tray_only", "button" and "strip".
  - The window's taskbar icon is its own, not Python's: `main` calls SetCurrentProcessExplicitAppUserModelID
    (`APP_ID`) before Tk makes a window (8.1 kept Python's id for the icon by the clock's notifications), and
    `ButtonWin32.window_icon` sends WM_SETICON (big and small, `app_icon_pixels`) to each new frame before its button
    is made. The per-window id and PreventPinning (8.1) stay.
  - A click on the button minimizes the window as any program's: `ButtonWin32.ensure` adds WS_MINIMIZEBOX (Windows
    minimizes a window on a click on its button only with one). Windows minimizing the top bar (a click, Windows+M)
    is caught by `_unmapped` and every round (`_away_if_minimized`): the body goes too and the window counts as
    minimized; the next click brings both back (`_mapped`, `restore`).
  - "–" on Windows: `TaskbarButton.minimize` (ShowWindow SW_MINIMIZE on the frameless window, only once it has its
    button: `has_button`; True only when IsIconic): no frame put on and taken off, so Tk keeps the same frame and the
    button stays. Elsewhere, or when that cannot be done, the 7.1 way.
  - Checked: a made-up Windows in memory (H81-6: the styles, WM_SETICON, ShowWindow, IsIconic), `main` with a
    made-up Windows and Tk (H82-2: the order DPI, program id, Tk); a real window on X11 starts as before.
  - `tools/test_60.py`: the group `t_82_one_taskbar_button` (H82-1 to H82-7; on 8.1, H82-1 to H82-4 fail and the group stops at H82-5: no `_unmapped`);
    `t_793_scale_snap_taskbar` and `t_81_taskbar_button` follow the removal.
- **What changed in 8.1:** the owner: "it looks like the taskbar strip was done in a jank way, i want it done in the
  official way so it integrates seamlessly. scrubbing in the replay doesnt work, right now it just drags the window,
  fix it".
  - The replay's bar: `_press` on the zone `rp:seek` starts a scrub (`_scrub_start`: the step under the pointer, the
    replay holds still), `_move` scrubs instead of moving the window (`_scrub`, at most every `SCRUB_EVERY` seconds;
    `_replay_tick` shows a quick scrub's last place), `_release` ends it there (`final`: a playing replay plays on).
    Until 8.0 a drag there fell through to moving the window.
  - The taskbar strip is gone. Windows lets no program write text into the taskbar: Widgets feed announcements
    (FeedManager.TryShowAnnouncement) are the one way, a preview for packaged (MSIX) feed providers in the European
    Economic Area, shown when Windows' policies say so. Asked, the owner chose the window's own taskbar button, the
    documented way for a program's state ("Overlay icons show change of status on the program's taskbar button
    icon"). `TaskbarButton` (logic) and `ButtonWin32` (ctypes): ITaskbarList3 by its table of methods
    (shobjidl_core.h: HrInit 3, AddTab 4, DeleteTab 5, SetProgressValue 9, SetProgressState 10, SetOverlayIcon 18,
    SetThumbnailTooltip 19), WS_EX_APPWINDOW on Tk's frame of the top bar (`button_hwnd`: `wm frame`; Tk makes it anew
    when the window is minimized and shown again), the window's own PKEY_AppUserModel_ID (and PreventPinning, first)
    through its property store, not the process's (SetCurrentProcessExplicitAppUserModelID could take the taskbar
    icon's notifications with it), FlashWindowEx. Everything is told again 0.6 and 2.5 seconds after a new button
    (a new frame, shown again, a new Explorer). Off by default; `button_wanted`: on when switched on, or when 7.991's
    "strip" was on. The window's name is `button_title` while the button is on (`_name_window`).
  - The window's own icon, `app_icon_pixels` as PNG (`png_argb`) through `iconphoto` at 16 to 256 pixels
    (`_set_icon`), on every system.
  - `make_hicon`: `TrayIcon._icon`'s icon maker, shared with the badge: the same picture (H81-7).
  - Checked: the ctypes calls against a made-up ITaskbarList3 and IPropertyStore in memory (H81-6, H81-6b); the
    mingw-w64 headers for the tables, GUIDs, flags and property keys. Wine does not start in this container.
  - `tools/test_60.py`: the groups `t_81_replay_scrub` (H81-1, H81-2; both fail on 8.0) and `t_81_taskbar_button`
    (H81-3 to H81-9); `t_7991_taskbar_strip` and `t_80_strip_dot` check the strip is replaced.
- **What changed in 8.0:** the owner: "Make the taskbar strip's dot look exactly like the earlier taskbar icon dot by
  the clock (the 7.93 one): same colours, the thin white rim, the soft highlight and the smooth edge. Right now the
  strip draws a plain flat circle. Reuse the same picture the clock-area icon is made from (tray_pixels with
  TRAY_COLORS), drawn at the strip's size, so both always match." And: "this can be version 8".
  - `TaskbarStrip.dot`: the dot is a Tk picture made from `tray_rows`, which is `tray_pixels` (the clock-area icon's
    own picture, `TrayIcon._icon`) mixed over the strip's background by each pixel's see-through part, as Windows lays
    the icon on the taskbar; one per state, size and background, kept in `dots`. Its size is the clock-area icon's
    (`StripWin32.icon_size`: SM_CXSMICON, 16, 24, 32 pixels at 100, 150, 200 percent; `strip_dot_size` falls back to a
    third of the taskbar's height), and it is put on whole pixels, so it is as sharp as the icon. `bg_rgb` is the
    taskbar colour the strip sampled. Until 7.991 a flat circle (`_oval`) a quarter of the taskbar high.
  - Checked: the picture read back from a real Tk window equals `tray_rows` for every state at 16, 24 and 32 pixels on
    a dark and a light taskbar.
  - `tools/test_60.py`: the group `t_80_strip_dot` (H80-1, H80-2; both fail on 7.991).
- **What changed in 7.991:** the owner, with a photo of Windows' own taskbar item (an icon and two lines, "Market
  updates / Dow jones adva..."): "When on windows, and any other os that's compatible with this idea, can you make
  there be a taskbar indicator option to have the basic information displayed like this". That spot belongs to
  Windows' Widgets and Windows 11 has no taskbar toolbars (deskbands) any more, so no program can write into the
  taskbar itself: the strip is a small borderless window of its own laid on it (`overlay.py`, "the taskbar strip"):
  - `TaskbarStrip`: a dot in the state's colour (`TRAY_COLORS`, `tray_state`) and two lines (`strip_lines`: who and
    what, then why; a question, a safety stop, the end of a task first), placed left of the clock area and as tall
    as the taskbar (`strip_box`; width `WIDTH` taskbar heights), in the colour of the taskbar's pixel next to it
    (`strip_colors`: light or dark words). It is put above the taskbar again every `TOP_EVERY` second (a click on the
    taskbar puts the taskbar on top), looks at the taskbar's place every `PLACE_EVERY`, its colour every
    `COLOR_EVERY`, and steps aside for a taskbar that hides itself, one at the side of the screen and a full-screen
    program or presentation. A click shows the window (`show_from_strip`); a right-click: show, hide the window,
    switch the strip off. Every Windows call goes through `StripWin32` (ctypes: SHAppBarMessage, FindWindow
    Shell_TrayWnd/TrayNotifyWnd, SHQueryUserNotificationState, GetPixel, SetWindowPos), which a test replaces.
  - The window: "Taskbar strip (status on the taskbar): on/off" in the right-click menu on Windows, with the reason
    when it stepped aside; kept in overlay.json (`strip`); off by default. `hide_to_tray` works with the strip alone;
    switching the strip off while the window is hidden with no taskbar icon brings the window back first.
  - Other systems: a Mac's menu bar can show words next to the clock (an NSStatusItem, through the Objective-C runtime
    with ctypes) and some Linux panels have their own text applets; neither is done (no way to try them here). The
    minimized window's name (7.93) is what those systems show.
  - `tools/test_60.py`: the group `t_7991_taskbar_strip` (H7991-1 to H7991-4); the fake window of 7.1 got a Canvas.
- **What changed in 7.99:** the owner: "the plan still doesn't seem to show in the overlay sometimes, take a look at
  that and fix it. also add the ability to right click and delete specific tasks from the history viewer." Built on
  7.98's source as rebuilt from its release (`ue_agentkit_setup.cmd --extract`; the build from it was byte-identical):
  the work folder of 7.98 was lost with its cloud container. Causes of the empty PLAN box, each fixed:
  - Claude Code's step-list tools (TaskCreate, TaskUpdate) are off by default on newer models (docs,
    tools-reference: "available by default only on Opus 4.7, Sonnet 4.6, Haiku 4.5, and earlier models"), so the
    agent made no list. Setup writes `env.CLAUDE_CODE_ENABLE_TODO_TOOLS = "1"` into Claude Code's settings with the
    overlay on (`adapters.py`: a "json" output with `"needs": "overlay"`; `adapter_outputs` honours "needs" and
    "project_copy" for it now; in local mode it goes to settings.local.json like the hooks).
  - The approval that clears the context starts a new session (the docs do not say which lines come then; `/clear`
    does start one), and the plan stayed with the old session. The session-start hook writes a "session" line
    (`source`); `Board._adopt` gives a new session the plan's steps, step words, unfinished list and planned report of
    the session in front when it began with "clear" while a plan waited or had just been approved, or when its first
    line comes within five minutes of an approval after which the old session did nothing more.
  - ExitPlanMode's PreToolUse input: Claude Code injects the plan and its path under undocumented names
    (`plan_text`: `_PLAN_TEXT_KEYS`, `_PLAN_PATH_KEYS`). Its PostToolUse answer carries the approved plan
    (`tool_response.plan`, documented): the hook matcher is `TaskCreate|ExitPlanMode` and `plan_approved` writes an
    "approved" line with the steps and attaches the planned report when this plan's is not attached yet.
  - A planned report's steps never reached the PLAN box: `attach_report` adds `steps` (`report_steps`) to the line,
    and `Feed._report_steps` fills an empty box (or one with borrowed steps) with them (`src: report`; `BORROWED`,
    `Feed._borrowed`: the agent's own list takes their place, a helper's never does).
  - The log moves into the history past 1 MB at a new request (`rotate_activity`), the window starts afresh on the
    new log, and Claude Code only sends changes to its list after that: the box showed "Step 2" or nothing.
    `carry_lines` reads the old log first and `append_activity` writes one "carry" line per session at the top of the
    new one (the list, the step words, a plan's steps that wait for "go ahead", a planned report not yet followed by
    the report; a helper's own steps left out); `Feed._carry` keeps the list aside before a new request (6.8's rule)
    or shows it at once after a move in the middle of a task. `_new_task` keeps a list put aside while no newer one
    came.
  - Deleting one task: `uak overlay --delete-task SESSION --from T0 --until T1 [--yes]` (`delete_task`,
    `_without_task`): the lines of that session from T0 to before T1, from the history's files and the log of now,
    plus lines without a session in that time when no other session wrote in it; refused while the task runs; the
    hooks ask before an agent runs it (`_CLEAR_HISTORY_RX`). The window: right-click a task on the page of tasks, or
    while an earlier task is on view, "Delete this task..." (`task_under`, `task_bounds`: to the start of that
    session's next task, `delete_task`; `ONE_TASK` while it runs). `uak overlay --text` names "session" lines.
  - `tools/test_60.py`: the group `t_799_plan_sessions_delete` (H799-1 to H799-7); W-1 and A71-9 follow.
- **What changed in 7.98:** the owner: "the plan dropdown doesnt always show the plan, also make the replay an icon
  you can click up by where the report also is, add up to a 20x speed". The PLAN box came up empty, partial or wrong
  in these ways (each fixed):
  - The plan's steps (`uak.py` `plan_steps`, `_plan_clean`, `_PLAN_*` patterns): only plain numbered lines (else
    first-level bullets) counted, so a plan with numbered headings ("### 1. DoorActor.cpp: ...") gave no steps or
    the numbered list of its Verification section, and "## Step 1: ..." headings gave their detail bullets. Now read
    by section: numbered headings (two or more, not under a Verification-type heading), else the numbered items
    ("1.", "**1.**", "Step 1:"), check boxes, first-level bullets, sub-headings, of the sections about the work;
    sections about the plan (context, verification, testing, risks, files, not changed: `_PLAN_SKIP_RX`) only when
    nothing else has steps; sections named for the steps (`_PLAN_PREFER_RX`) first.
  - `plan_text`: an ExitPlanMode call with neither `plan` nor `planFilePath` takes the newest plan file written in the
    last 15 minutes (`_newest_plan_file`; ~/.claude/plans/ and CLAUDE_CONFIG_DIR/plans/).
  - A word from the human in the middle of the work: 6.8's rule (the owner's: the plan belongs to the request it was
    made in) cleared the list, and Claude Code's TaskCreate list sends only changes after that, so the box showed the
    one step the agent touched (Z-6f even checked that). Now `_new_task` keeps the unfinished list aside
    (`plan_prev`) and `_plan_step` brings the whole list back when the agent goes on with one of its steps; the next
    request still starts without it (W-6b, Z-6f kept, Z-6f's last part changed).
  - "go ahead" after a plan: the plan's own steps (`src: plan`) go on with its planned report (`keep`), as the work
    is the same task (7.6).
  - A helper's own TodoWrite replaced the Director's list (`Feed._todos`: a specialist's list only when the
    Director has none or it was that specialist's; a specialist's TaskCreate never wipes the plan's steps).
  - A crowded window (a replay strip, a waiting question) dropped the whole box when no row fitted: the heading stays
    ("3 of 7 done"), and with steps not on view the whole list is a tooltip (`planall`) on the heading or the rows.
  - The other agents' step lists (`_TODO_TOOLS`, `_todo_text`, `_todo_status`): Gemini CLI's `write_todos`,
    Copilot's `manage_todo_list`, Cursor's `todo_write` (with `merge`: only the named steps change), Codex's
    `update_plan`; states mapped to pending, in_progress, completed (cancelled counts as completed). Task lines now
    carry `who`.
  - The replay: `RP_SPEEDS` (1, 2, 5, 10, 20; until 7.97 1, 2, 4), "Replay speed" in the menu while one runs
    (`replay_button("speed=N")`), `tick` every 33 ms while a replay plays; an icon in the top bar left of the
    report's (`_replay_icon`, `replay_zone`, zone `rptop`: starts the replay of the task on view, closes a running
    one); the earlier task's strip lost its "Replay" button. The replay buttons' triangles go through `_poly`
    (A74-1: no raw canvas shapes).
  - `tools/test_60.py`: the group `t_798_plan_and_replay` (H798-1 to H798-7); A71-9 counts the window's third
    program (7.97's `uak tidy`), H791-10 and H791-11 the new speeds and the icon, Z-6f the whole list coming back.
- **What changed in 7.97:** the owner, after the 7.96 suggestions: "Add your suggestions". Both are in; neither
  cleans anything (the human still chooses with `/uak-cleanup`):
  - A reminder (`uak.py` `cleanup_findings`, `cleanup_words`, `cleanup_reminder`). It looks only at what costs every
    task: a notes file over 16 KB, 3 or more lines said twice in the notes, Claude Code's MEMORY.md over 12 KB, and
    10 or more scratch files older than 14 days; it never walks the project. `uak start` adds a `Cleanup:` line at
    most once a week (`AgentKit/.local/tidy-reminder.json`, `TIDY_REMIND_EVERY`) and `data["cleanup"]` with
    `--json`; `uak status` (attention list) and `uak doctor` (an info line) say it every time. The Director's
    playbook and the `uak-task` skill: tell the human once, clean nothing unasked.
  - The overlay's right-click menu has "Clean up notes and memory..." after History (`overlay.py` `show_cleanup`,
    `tidy_summary`, `TIDY_TITLES`, `CLEANUP_HOW`): it runs `uak tidy --json` beside the window (`uak_command`, no
    console window) and shows, through `tick` and `_tell`, one line per group that has something (snapshots left
    out) and how to start `/uak-cleanup`. The made-up demo task runs nothing.
  - `tools/test_60.py`: the group `t_797_cleanup_reminders` (H797-1 to H797-5; all fail on 7.96).
- **What changed in 7.96:** the owner: "Can you add in a sub agent that can get called by the user to specifically
  clean up notes, memory, etc. it can ask for user input on how or what to cleanup giving them options. If you have
  any other suggestions, then let me know. For example, just wrapping this into the kit doctor?" A subagent cannot
  ask the human: Claude Code filters its question tool (AskUserQuestion) from every subagent. So the asking and the
  cleaning are split:
  - `uak tidy` (`uak.py` `tidy_survey`, `cmd_tidy`; `--json`): only reads. Lists the project notes
    (`custom/notes.md`, `custom/notes/<role>.md`: lines said twice, a file over 16 KB), the agents' memory (Claude
    Code's auto memory for this project, `claude_memory_dirs`: `~/.claude/projects/<path with every non-letter, non-digit
    as ->/memory/`, also below CLAUDE_CONFIG_DIR and an autoMemoryDirectory in the project's settings; and
    `.claude/agent-memory/`; a MEMORY.md over 12 KB), the scratch folder (files older than 14 days), setup's
    `.agentkit-new` copies, and the kit's own records (snapshots, the overlay's history, the touched log, the hand-off
    note's open items) with who cleans each. In `_UAK_READ`, so every role may run it.
  - The `uak-cleanup` skill (`content/skills/uak-cleanup/SKILL.md`, Director only; `/uak-cleanup` in Claude Code):
    the main session runs `uak tidy --json`, asks the human (AskUserQuestion with `multiSelect` in Claude Code, a
    numbered list elsewhere), briefs the Housekeeper with exactly what was chosen, runs the kit-record commands itself,
    and tells the human what changed and how to undo it.
  - The Housekeeper (`content/roles/housekeeper.md`, `uak-housekeeper`, a writer specialist). Its playbook: `uak tidy`
    first; only what its brief says; without choices it changes nothing and hands back the options; `uak backup`
    before it changes notes or memory; merges repeats; lines that may be out of date are listed and removed only when
    the human agreed; never deletes a whole notes file; never the editor. Called directly (`@agent-uak-housekeeper`)
    without choices, it only surveys.
  - Its hook wall (`HookPolicy._decide_housekeeper`, `in_housekeeping`; `HOUSEKEEPER_ROLE_ID`), whatever its agent
    file or `custom/` says: file tools write only the notes, `.local/scratch/`, `*.agentkit-new`,
    `.claude/agent-memory/` and the agent's own data folders (`own_data_dirs`: its auto memory); its shell runs
    read-only commands (`readonly_shell_verdict`), deletes files of that area by name (no wildcard, variable, search,
    recursive delete or whole notes file) and snapshots them with `uak backup FILE` (no `--restore`, `--task`,
    `--keep`); a delete that passes is allowed without a second question (`_decide_other` asks before any delete under
    `Config/`, `.agentkit-new` copies included). Denied: every MCP tool, `uak touched --clear`,
    `uak overlay --clear-history`, `uak handoff --done/--clear-open` (the Director's, after the human's yes).
  - The Kit Doctor stays read-only (its value is finding what is wrong without the power to change it): one line
    points it to the skill, and `uak tidy` joins its list of commands. The Director gets a routing row, an "Always"
    line and the skill.
  - `tools/test_60.py`: the group `t_796_housekeeper` (H796-1 to H796-4; H796-1 to H796-3 fail on 7.95).
- **What changed in 7.95:** the owner: "For some reason in the overlay, some of these sub-agents sometimes lose their
  labels. It might have to do with minimizing the window, but there might be another cause." Two causes, neither
  minimizing itself:
  - The team box (`overlay.py` `_team`). Rows of names were 26 pixels apart (at 100 percent) where a badge and its
    name need about 30: from a third row on (more than ten in the team; helpers the hooks saw, such as Claude Code's
    own subagents, join it for the task they worked on) the last row's names fell below the box and were cut off, and
    names ran into the next row's badges; above about fifteen the box showed dots without any names. Now the rows are
    as tall as a badge and its name need, in the usual size or a smaller one (the `layouts` list: badge radius, font,
    cell width, row height); the rows that still do not fit end with a "+N more" place (whoever works or worked
    first, then the team's order) whose tooltip names the rest; dots without names only when the box cannot hold a
    single row of names. Every badge has a tooltip: its name and "working now", "worked on this task" or "not in
    this task yet".
  - The full view's height (`set_view`, `full_h`). The arrows next to "-" go full, small, bar, full; the full view
    came back at its first height (`BASE_H`), so a window made taller for the names lost them again. It now comes
    back at its own height (at 100 percent: `full_h`, kept in overlay.json; also when the corner was pulled up into
    the bar).
  - `tools/test_60.py`: the group `t_795_team_names` (H795-1 to H795-3; all fail on 7.94).
- **What changed in 7.94:** the owner sent a session's own report: 45 questions from the hooks in one session, no
  block, about six hours of waiting while the owner was away; 36 for scratch scripts Claude Code wrote with its file
  tools into its session scratchpad (in the temp folder), 8 for read-only commands of the code reviewer (`timeout` in
  front five times, Python through a pipe, command substitution, awk), 1 for a review helper's scratch script. The
  owner asked whether the findings are right and whether a rule or a scratch folder in the project should stop this
  with the hooks intact. Checked against the code: right, with two corrections (Claude Code's auto memory was
  already allowed, `own_data_dirs`; the "memory notes" asked about were most likely ~/.claude/CLAUDE.md, every
  project's instructions, which stays asked about; and Python through a pipe is asked about only when the hook cannot
  read the code, `echo ... | python -`). How it is built:
  - `uak.py`: `claude_temp_dirs` (Claude Code's own temp folder: `claude-*` and `claude` in CLAUDE_CODE_TMPDIR or
    the system's temp folder, and /tmp on macOS; code.claude.com/docs/en/env-vars) joins `own_data_dirs` for Claude
    Code, so its scratchpad is the agent's notebook like its plans and memory. Not the rest of the temp folder, and
    not when the project itself lies in that folder (`_in_pattern`). A shell write there passed already; now the file
    tools do too.
  - The rule (`agent-safety.md`): the always-on line names `AgentKit/.local/scratch/` for scratch files (inside the
    project, in the kit's ignore block, never asked about); the details explain it, say that elsewhere outside the
    workspace waits for the human, that Claude Code's scratchpad is fine, and that read-only roles write nothing.
    Setup makes no folder: the agent's file tool makes it.
  - Read-only commands (`readonly_shell_verdict`, `_readonly_segment`): `_split_substitutions` and `_closing_paren`
    judge the commands inside $( ), backquotes and <( ) like any other (the line around them gets the word
    UAKSUBST); >( ) and PowerShell's @( ) are still asked about. GNU `timeout` judges the command after its time
    limit; Windows' `timeout /t 5` only waits. `_awk_writes`: a > is a write only in a print or printf statement and
    outside parentheses; a single | is a pipe, || is "or". Writes inside a substitution stay refused (the write
    targets are read from the whole line before, `nested_commands`).
  - Considered and not done: CLAUDE_CODE_TMPDIR in the project's settings (Claude Code ignores it in project and
    local settings); allow rules or `additionalDirectories` (a hook's "ask" prompts whatever they say); the whole
    temp folder (more than needed).
  - `tools/test_60.py`: the group `t_794_fewer_questions` (H794-1 to H794-4; H794-1, -3, -4 fail on 7.93). The tests
    run with TMPDIR set to a folder of their own (their work folder can itself lie in Claude Code's temp folder).
    `tools/test_hooks58.py`: `echo $(ls Source)` moved from READONLY_ASK to READONLY_PASS; `echo $(npm install)`
    is asked.
- **What changed in 7.93:** the owner, after 7.92: "The window size comes in 1/2 as big as it should by default,
  could it also have snapping options for each corner? Maybe when you right click it it gives you options for each
  one. When it detects windows (or any other comparable system) make it so there's a task bar display that shows the
  same thing as the small overlay, that way there's an option if you don't have any overlay up but still want
  updates" How it is built:
  - Size (`overlay.py`: `screen_scale`, `Overlay.dpi`, `_zc`; `gui.py`: `screen_scale`, `SetupWindow.k`). Both
    windows ask Windows for sharp text (SetProcessDpiAwareness), and Windows then gives them the screen's real
    pixels: on a screen at 200 percent everything laid out in 96 dpi pixels was half the size of other windows (the
    overlay draws in pixels, its fonts too). `screen_scale` is Windows' scaling (GetDpiForSystem, else Tk's pixels
    per inch / 96; in quarters, 1 to 3; 1 on a Mac and on X11; `UAK_SCREEN_SCALE` stands in for it in the tests). The
    overlay's zoom is still in pixels, now 62 to 240 percent of the scaling (`_zc`), a new window starts at the
    scaling, the Size menu's 100% is the scaling, overlay.json saves `dpi`, and a zoom saved with another `dpi`
    follows the new one (`grow`). A window saved by 7.92 or before at zoom 1.0 (never changed) grows by the scaling
    once, its lower right corner where it was; another zoom was the owner's choice and stays. The setup window
    multiplies its pixel sizes (geometry, wraplength, the scrolling box) by the same factor; its fonts are in points
    and Tk scales those itself.
  - Corners (`SNAPS`, `corner_xy`, `near_corner`, `Overlay.snap`, `_snap_place`, `snap_to`; all but `corner_xy`
    gone in 9.1, the owner: "remove the corner snapping feature all together"). The right-click menu's
    "Snap to a corner" (four corners and None). A snapped window sits `SNAP_GAP` (8) pixels times the scaling from
    the edges of the work area of its screen (`screen_box`: on Windows the screen without the taskbar), and stays in
    that corner after `set_view`, `set_scale` and a pull on its own corner. Let go within `SNAP_PULL` (48) pixels of a
    corner it snaps there (`_release`); let go anywhere else it is unsnapped. overlay.json "snap". The old menu item
    "Move to the corner of the main screen" is gone (`to_corner` stays for `uak overlay --reset`).
  - The taskbar display (`TrayIcon`, `tray_tip`, `tray_state`, `tray_pixels`, `Overlay._tray_round`,
    `hide_to_tray`, `toggle_tray`, `toggle_notify`, `_name_window`). Windows: an icon in the notification area,
    made with plain Win32 calls through ctypes (a hidden window whose messages come through Tk's own loop,
    Shell_NotifyIconW, CreateIconIndirect with a picture made in Python, the right-click menu with TrackPopupMenu).
    Its colour is the state (working blue, waiting amber, stopped red, finished green, nothing grey), its tooltip
    the small view's lines (the project and the state, what, the question's subject or why; 127 characters at
    most), a click shows or hides the window, the right-click menu shows, hides, switches notifications and
    closes. With the window off the screen (hidden or minimized) a notification comes when an agent starts waiting
    for the human's yes, is stopped by a safety rule, or a task is finished. "Hide the window" withdraws both parts
    and keeps the icon; overlay.json "tray_only" makes the next start hidden too (only with the icon there). What
    the icon is asked is queued (`TrayIcon.events`) and done by the window's next round, never inside the message.
    overlay.json "tray" (the menu's "Taskbar icon") and "notify". Every system: a minimized window's name (the
    taskbar's or dock's text for it) says what is being done; a question still says "Waiting for your yes" first.
    A Mac's menu bar and Linux's tray need packages the kit does not install, so they have no icon.
  - `tools/test_60.py`: the group `t_793_scale_snap_taskbar` (H793-1 to H793-16; the real windows on a virtual
    screen at a pretended 200 percent with `UAK_SCREEN_SCALE=2`).
- **What changed in 7.92:** the owner, after 7.91: "even though during setup it says that local is recommended rather
  than shared agentkit files, the default is still on shared, can you fix that? it also has delegation by default set
  to flexible rather than strict, it should always default to strict. when setting up with perforce on windows i got
  this: Setup could not check whether AgentKit's files are in Perforce (`p4 fstat` failed: ... - must create client
  'DevPC' to access local files ...) ... one last thing is maybe we can make a actual setup window rather than
  having the setup run in a command window?" How it is built:
  - Suggested answers (`wizard.ask_vcs_files`, `ask_advanced`). The owner's project had been set up with shared files
    and flexible delegation, and until 7.91 a question suggested the project's own answer. Now a question a person
    answers suggests local and strict (Enter takes them), and says "(This project shares them now.)" or "(This
    project is flexible now.)". A run without questions (`--yes`, no terminal) keeps the project's own answers: an
    update never changes them behind the owner's back. Delegation is asked under "Customize more" (first setup) and
    "Change project settings" (re-run).
  - Perforce (`vcs.py`: `p4_workspace_for`, `p4_no_client`, `p4_ensure_client`, `no_client_why`; `cli.Session.vcs`,
    `vcs_notes`). With no P4CLIENT or P4CONFIG, p4 uses the computer's name as the workspace; the server had none by
    that name ("must create client 'DevPC'"). Setup now asks p4 (read-only: `p4 -ztag info`, `p4 -ztag clients -u
    <user>`) for the user's workspace whose Root or AltRoots holds the project folder (on this computer's host, the
    deepest root), sets P4CLIENT in its own environment for the run and says so in the notes with the command that
    makes it last (`p4 set P4CLIENT=<name>`). Two workspaces at the same depth: no guess, plain words what to do.
    `p4_ensure_client` runs before the Perforce helper opens anything (not when P4CLIENT is set or the P4CONFIG file
    names a workspace: `_config_names_client`, read without p4); `p4_states` retries once after the error. The one
    new p4 call (`p4 -ztag info`, read-only) is listed in `PREV_P4_NEW` in `tools/test56_local.py`.
  - The setup window (`gui.py`, above; `cli.main`, flags `--gui` and `--console`). Plain tkinter in the dark colours
    of the overlay: the question at the top (option buttons, tick boxes in a scrolling box when there are more than
    8, Yes/No, a text box with Browse for folders), "What setup does" below (setup's own output, each answer in
    words, headings bold, warnings marked), at the end "Setup is finished" with the agent's folder, Close and (on
    Windows) Open the folder. "Setup is finished" only when setup's last part is "Done" (`SetupWindow.done` reads the
    headings): a run that ends with steps for the person (step 1 of the switch to local files, a workspace conflict)
    says "Setup needs you to do something", names that part and scrolls the text to its start. On Windows the console window is hidden while the window is open, only when setup
    opened that console itself (double-click, `UAK_PAUSE`), never a terminal the person had open; no "Press Enter"
    pause after the window. It needs a Python with tkinter (python.org's has it; whether Unreal's own Python has it
    was not checked): without, setup says so in one line and asks in the console.
  - `tools/test_60.py`: the group `t_792_defaults_p4_window` (H792-1 to H792-15; H792-1/2/3/6/8/9/10 fail on 7.91;
    a fake p4 with the owner's case; the real window on a virtual screen when Xvfb, xdotool and a Python with
    tkinter are there).
- **What changed in 7.91:** the owner, after 7.9 (and then two more requests, below): "Sometimes it doesn't catch a approval needed stop, and when it
  minimizes to the bar and you expand it again the width of the window changes when I have it longer for the bar
  only view, it should stay consistent. It would be cool if there was a way to get a better description of what it
  was doing instead of working in the unreal editor that's too vague. And can we add a replay mode that takes the
  user through a summary of what all the agent did every step and why while showing the agent visual and what files
  were touched when they were touched and why as well?" How it is built:
  - Questions (`uak.py`, `overlay.py`). Three causes found: (1) the question's line (PermissionRequest) and the line
    of the very call it asks about (PreToolUse) are both written by background hooks, in no set order (docs: hooks,
    async), so the call's line often came second and replaced the question; (2) `note_activity` wrote nothing for a
    question about a call `describe_call` has no words for (a `uak now`, a skipped tool); (3) a helper's work
    meanwhile replaced it too. Now every activity line carries its `tool`; a question about any call is a wait line;
    Claude Code's Notification hook (new hook line, async, "permission_prompt" and the elicitation dialogs; it also
    comes where PermissionRequest does not run, a sandboxed command's network request, about six seconds after the
    question appeared) writes a wait line once (`notice_line`: not when the log's last line is a wait of this
    session from the last 30 seconds). The window keeps the question as the headline (`Feed.waiting`,
    `_keep_waiting`): a line of the same tool by the same agent within `WAIT_GRACE` (3 s) is the same call; another
    agent's line goes into the actions; the asking agent doing anything else, an "after" line, a stop, an idle or a
    request end it. No hook tells when the human answers (docs: no event for a decision), hence these rules.
  - One width (`overlay.py`): the size of the text is `zoom` (overlay.json "zoom"), used by `scale()` in the full
    and small views; the bar's is still its height (and sets `zoom`, `_sync_zoom`). `set_view` keeps the width,
    the top and right edges and the zoom; a full or small view is at least `_full_min_w` (400 times the zoom) wide,
    and a bar that was shorter comes back at its own length (`narrow_bar`). The corner of the full and small view
    changes their size, not the text (until 7.9 the width was the size of the text: width / BASE_W); the menu's
    Size sets the zoom and scales the window with it, the zoom smaller when the screen is too small. A window saved
    by 7.9 or before gets the zoom its geometry gave; 7.9's `bar_len` is dropped.
  - Editor actions (`uak.py`, `describe_editor`): AgentKitBridge's ue_* tools by name (`_EDITOR_BRIDGE_WORDS`),
    Epic's toolsets (call_tool's toolset_name and tool_name, or <Toolset>.<Tool>) by the verb and noun of the tool's
    name (`_EDITOR_VERBS`, `_EDITOR_NOUNS`), the target from the arguments (`_EDITOR_TARGET_KEYS`, `_editor_name`:
    an asset's or actor's short name, an object inside a level by its own name). "what" is the action and its
    target; "detail" is "In the Unreal editor: <toolset>.<tool>". `uak py` shows the script's name.
  - The replay (`overlay.py`): `replay_start` reads the task's lines (`replay_lines`: the made-up task's under
    --demo, else the history file it was picked from (`sel_src`) and the log), keeps its session's, feeds the lines
    before the task into a Board of its own (`base`, without its history so copies stay small), and keeps the
    task's lines (`body`) and the index of each action (`stops`). `_replay_goto` reads the lines up to a step and the
    lines after it up to the next action (answers, results, the report), copying `base` again only to go back.
    `viewed()` returns the replay's feed; `_replay_now` is the step's time plus half a second, so the step's files
    are lit as fresh in the files box; `_replay_tick` plays (RP_STEP, 2.6 s at 1x; `RP_SPEEDS`). `_replay_strip`
    (in place of the earlier-task strip): REPLAY, the step and how far into the task, the buttons drawn as lines
    (`_rp_icon`), a bar of the whole task with a mark for each change (a click goes there, `click_x`), the step's
    files with what happened and the headline's why. The menu's "Replay this task, step by step" / "Close the
    replay"; "▶ Replay" on the earlier task's strip (zone "replay" before "now"). It opens the full view and gives
    back the view it found.
  - New user help (`overlay.py`; then the owner: "add a new user mode that's on by default that tells you what
    anything you're hovering your mouse over does/displays and why it's there"): `HELP` holds what each part shows
    and why it is there; the drawing marks each part with `_help(x0, y0, x1, y1, key)` (list `helps`, rebuilt each
    drawing like `tips`); `tip_at` puts the help after the part's own tooltip, or alone; `help_on` (overlay.json
    "help", on unless false; the menu's item, `toggle_help`).
  - See-through (then: "make it so that the see through options make more sense"): the menu says how see-through
    (`SEE_THROUGH`: 0, 5, 15, 30, 50 percent; alpha = 1 - p/100), the nearest to the alpha in use ticked; a new
    window's alpha is 0.95 (it was 0.94).
  - Tests: `t_791_waits_width_editor_replay` (H791-1 to H791-14; they fail on 7.9); E79-7, E79-9 and E79-11 follow
    the shared width and the zoom; W-6c the made-up task's new editor words. The real window was run on a virtual screen: the views with one width, a wide
    and a narrow full view, the replay of the made-up task and of a project's own log.
- **What changed in 7.9:** the owner, after 7.8: "make it so that rather than needing to right click to get to small
  (bar only) view, it cycles through to it when you click on the down arrows icon next to the minimize icon again, i
  also want to be able to resize it when in the bar only view"; then "it would be nice to have the option to make the
  text size so it fits all the text instead of cutting it off with a ... also make sure you have the option to just
  grab the resize corner and drag it all the way up to make it be the bar only view"; and "there also seems to be
  something wrong with the plan showing correctly in the overlay, and the report for the plan didnt show in the
  overlay until the job already started". How it is built (the window in `overlay.py`, the plan in `uak.py`):
  - The arrows (`toggle_view`, `Overlay.NEXT_VIEW`) go to the next view at each click: full, small, bar, full. A
    double click on the window does the same (`_double` calls `toggle_view`). They point up in the full and the small
    view (the next view is smaller) and down in the bar; their tooltip names the next view. 7.8's `bar_back` is gone
    (`_save_state` drops it from overlay.json).
  - `set_view` keeps the top edge and, new, the right edge, so the arrows stay under the pointer for the next click;
    when the width changes (to or from the bar) the window is kept on its screen (`fit_place`). `_mouse_follow`
    moves the remembered pointer with the window (else the tooltip of the button that had been under it, "Minimize",
    came up), and `_hover_check` runs after the redraw.
  - In the bar view the height is the size: `scale()` comes from the height (`BAR_H` = 26 at 100 percent), the width
    is only the length. `_bar_h` keeps the height between 62 and 240 percent, `_bar_min_w` the length long enough for
    the buttons and the name. The grip is the bar's right end, right of "x" (`_zone`: the last 8 pixels times the
    size; `_bar_view` draws three dots with `_grip(..., canvas, dots=2, lit=...)`, lights them, and gives them a
    tooltip); the lower right corner of the other views would sit on "x". `_move` resizes, `_release` keeps the bar.
  - The size goes along between views: from the bar, the full or small view is `BASE_W` times the bar's size wide
    (the same size of text); the bar's length at 100 percent is `bar_len` (overlay.json), so the bar comes back as
    long as it was. `set_scale` (the menu's Size) in the bar sets the height and keeps the length for that size.
    Startup (`__init__`), `_framed_moved`, `--view` and `--size` keep a bar's height within `_bar_h`. A bar saved by
    7.8 (its height then came from its width) opens at the same size.
  - The pointer turns into the resize arrow over a grip, in every view (`_cursor_check`; `size_nw_se` on Windows,
    `bottom_right_corner` elsewhere; nothing when Tk lacks it).
  - The corner pulled all the way up (`_move`, zone "size" from the full or small view, `drag_view`): higher than
    two top bars at the size its width gives, the window is the bar during the drag; down again, the small view. The
    body's window is not taken away during the drag (the mouse button went down on it: X and Windows end the drag
    when that window goes), but set to one pixel under the bar's grip (`_body_aside`); `_release` takes it away.
  - "Fit the text" (`fit_all`, overlay.json "fit_text", off at first; the menu's item, `toggle_fit`): `_fit_k` finds
    the largest smaller size (down to `FIT_LEAST`, 55 percent, never under 7 pixels) at which the texts of what and
    why fit side by side, the same for both; the bar (`_bar_view`), the rows of the Actions box (`row` in the body's
    drawing) and the headline (its two lines, the line under it, the why) use it. Past that they are cut as before.
  - Plan mode (`uak.py`): Claude Code hands the hooks the plan when the agent asks for the yes (ExitPlanMode's
    `plan` and `planFilePath`, injected by Claude Code; docs: hooks, ExitPlanMode). `activity_event` calls
    `plan_report` before the waiting line: `plan_to_report` makes the planned report in the skill's plain words
    (title from the plan's first heading; `plan_steps`; every path `plan_paths` finds, its STATE guessed by
    `_plan_state`, its line as the why; the paths under a heading like "Not changed" under Affected) and
    `attach_report` attaches it. The waiting line carries the steps (`todos`, `from_plan`); the window marks them
    (`src` "plan") and `_plan_step` drops them when the agent's own list comes. `describe_call` calls a write to an
    agent's own plan file (`is_agent_plan_file`: ~/.claude/plans/, below CLAUDE_CONFIG_DIR, Gemini CLI's
    ~/.gemini/tmp/.../plans/) "Writing the plan", with no file (it counted as a changed project file, so the planning
    was work and `_plan_done` never split it). `_plan_done` keeps the Director's questions right after the planned
    report ("Waiting for you to approve the plan") in the plan's group. The reporting rule and the `report` skill:
    the planned report first, then the plan; in a plan mode, the plan names every file, and only the Claude Code
    hooks make the planned report (another agent attaches it right after the yes). Replayed: a plan-mode session sent
    through a project's real hook lines with the real window on a virtual screen, before and after the fix.
  - Tests: `t_79_cycle_and_bar_size` (E79-1 to E79-22; they fail on 7.8); D78-9 and D78-10 follow (the bar's "x"
    closes it, its arrows lead to the full view). The real window was run on a virtual screen and driven with the
    mouse (xdotool): three clicks on the arrows, a drag of the bar's end, closing and opening it again.
- **What changed in 7.8:** the owner, after 7.7: "Change the report (or touched files list) so it's only attached
  to the task in the overlay and not sent through chat, this means we can remove or rework any references to the
  touched files list / report or tools/skills/hooks they may use. Also make sure you officially change these and any
  others to be report only"; "an even smaller option for the overlay that's literally just the bar (and doesn't ever
  have the see through when the mouse gets near), showing what the agent is working on and what they're doing and
  why"; "change the history icon to just be a full clock with no break in its circle". How it is built:
  - The report: `uak report` (`cmd_report`, `attach_report`) reads it from stdin (bytes; UTF-8, a BOM or UTF-16 as
    PowerShell may send) or `--file`, refuses one that is empty, over `REPORT_MAX` or not starting with `Task:`
    (`_REPORT_HEAD_RX`), keeps it in `.local/report.json` (`--plan`: `planned-report.json`; both in
    `KIT_LOCAL_FILES`) and writes a `report` line that carries it up to `REPORT_INLINE`. `--facts` (`report_facts`)
    prints the task, `cmd_touched`'s summary and file list and the version-control command; `--show` the last one.
    The read-only check lets `report --show` and `report --facts` through (`_readonly_uak`). Gone: the hook's copy of
    a visual (`touched_list_widget`, `planned_list_widget`) and of the last message's text (`touched_list_text`,
    `note_final_message`); "reply" is a hook event that does nothing (old hook lines); Cursor's `afterAgentResponse`
    line and Claude Code's `permissions.allow` entries for the visual tools are no longer written (setup removes
    them); 7.7's `uak touched --for` is gone (the report line is the mark).
  - The report's format is plain words (`content/skills/report/SKILL.md`, the skill renamed from
    `touched-files-list`; `roster.SKILL_RENAMES` maps the old name in overrides): "Task: ... | ...", headings, `STATE |
    PATH | WHY` lines, `level N | ...`. No emoji: Windows PowerShell 5.1 pipes text to a program as ASCII. The window
    reads it with `parse_report_text` into the blocks of 7.7's parsers (`parse_list` picks by "format": "report",
    "html", "text"; Markdown with `**` stays `parse_list_text`), adding the colours' key after the last file group.
    The made-up task attaches `DEMO_REPORT` and `DEMO_PLANNED_REPORT`; `DEMO_LIST`/`DEMO_PLANNED` stay for the HTML of
    old history.
  - One name: `uak problems` is 7.7's `uak report` (kit problems; `.local/problems/kit-problems-<date>.md`, state in
    `kit-problems.json` with `kit-report.json` read as before; uninstall keeps `problems/` and old `reports/` in
    `.backup/kit-problems-<time>/`). A specialist's reply is its "hand-back" in the footer, the roles, the rules and the
    skills, so "report" means only the task's report; the brief template's field is "Hand back:", the Director's last
    part "Tell the human (the final message)". The hooks' edit log keeps its name (`uak touched`, `touched.jsonl`):
    it is the log, not the report.
  - The bar view (`overlay.py`): `view` "bar" (with `bar_back`, the view it came from, in overlay.json; gone in 7.9),
    `set_view`, `toggle_view` (from the bar: back; 7.9: the next view), `_show_body` (the body's window away), `_bar_view` (the top bar's place: the
    state's dot, the kind's sign, the agent, what and why as an Actions row, the timer, the three buttons; a tooltip
    with the whole line). No resize corner (`_zone`; 7.9: a grip at its right end), no fading (`hover`, `tips_allowed`), the menu's three view
    items, `--view bar`, `set_scale` keeps the top bar's height.
  - The history icon (`_hist_icon`): a full circle and two hands.
  - Fixed: `_work_starts` splits a request's own plan from its work also when the request came after an open
    question (`provisional`; 7.7 only ran `_work_begins` then).
  - Tests: `t_78_report_and_bar` (D78-1 to D78-12; they fail on 7.7); the copied-report checks of 6.6 to 7.7 (X-1,
    X-2, A75-7, Y-1, Z-5j, C77-11, C77-12) check that nothing is copied any more and that `uak report` is the way;
    texts (G-2, F-18, F-19, F-44, F-45, F-61, F-67, A71-11, A75-10, B76-12, C77-13), the made-up task's groups (Y-3a,
    Y-3c, X-4a, X-5) and the kit problems (test54_*, test_hooks58) follow the new names. The real window was run on a
    virtual screen (the bar view, the report window, the clock) and looked at.
- **What changed in 7.7:** the owner, after 7.6: "Try to get this new task grouping to work on more providers";
  "rather than repeating the why in the agent task report, if it's the same as the previous add a ▼ symbol
  indicating it's the same as the previous". How it is built:
  - Until 7.6 only Claude Code told the log the human's request (UserPromptSubmit) and handed the report to the
    hook; the other agents' groups were one per turn (`Feed._next_turn`). Now three signals, from the most agents to
    the fewest:
    - Every agent: the report skill runs `uak touched --summary --for report` (`--for plan` for the planned report)
      when it gathers its facts. `cmd_touched` then writes a `list` line with `"mark": true` (no report in it) while
      the overlay is on. The window counts it as the report being sent (`Feed.add`, kind "list": a mark after a
      report that came with its words does not hide that report).
    - Cursor, Copilot and Gemini CLI, overlay-only hook lines (`"needs": "overlay"`, now honored for every hook file
      format in `adapters.hook_outputs`, not only Claude's): the human's request as event "prompt" (Cursor
      beforeSubmitPrompt, Copilot userPromptSubmitted, Gemini CLI BeforeAgent; `prompt_line`, shared with Claude
      Code's UserPromptSubmit), and the final text as event "reply" (Cursor afterAgentResponse `text`) or "stop"
      (Gemini CLI AfterAgent `prompt_response`; `_final_message`, `note_final_message`). `_plain_answer`: Cursor's
      beforeSubmitPrompt gets `{"continue": true}`, Gemini CLI `{}`, Copilot nothing; never a decision. Antigravity
      documents no request event, so it gets none. The field names come from the research notes of 5.8 (vendor
      examples and docs snippets for Cursor, the saved Copilot and Gemini CLI references); cursor.com and
      antigravity.google could not be reached from the build machine to read them again.
    - The window (`overlay.py`): work in a group that made a plan and did no work yet ends the plan's group
      (`_work_starts`, `_plan_done`: the work goes on as a group by the plan's name, with the rows after the plan and
      the planned report), also with no request between. For an agent that tells the window no requests
      (`prompts_seen` false), a new turn goes on in the same group while the group waits for a word (a plan without
      work, a `uak start` with nothing done) or its work has no report yet (`_goes_on`), else it begins the next
      group as before; questions answered in turns stay a group each. `uak start` after words said during the work
      splits the work also in a work group that began after a plan (`cont` without `asked`). `REPORTING_AGENTS`
      (both files) holds every agent with hook lines; a log without an agent's name counts once a report was seen
      in it. The history's notes are version 3 (`INDEX_VERSION`): they are read again once.
  - `uak hook` keeps such a group in one history file (`_group_open`, `_task_begins`) for those agents too.
  - The ▼: in the box of actions a row whose why is the same as the one of the row under it (the action before,
    on the screen) shows `SAME_WHY` instead of the words; the earliest row of a run keeps them, and the tooltip of
    each row still shows the whole why. A row whose row under it is out of view keeps its words.
  - Tests (`tools/test_60.py`): `t_77_more_agents` (C77-1 to C77-15; they fail on 7.6). Changed: B76-4, B76-5 (a plan
    followed by work in one turn is two groups now), B76-8 (the notes' version), B76-16 (every agent with hook lines
    sends reports; a line without an agent's name stands for one without), G-4 (Gemini CLI's two overlay lines). The
    real window was run on a virtual screen over a made-up Claude Code log and a made-up Antigravity log and looked
    at.
- **What changed in 7.6:** the owner, after 7.5: "from a task start, to the final plan being made (including any
  revisions and feedback on the plan) to be a single group in the overlays history (with the final plan being the
  one that's shown when you open the planned touched files list)"; "the entirety of the work is a single group in
  the overlays history (until it sends the touched files list, and any revisions are a separate group)"; "call it
  the report instead of touched files list"; "some lag when scrolling to see the agents task history for the
  current task". How it is built:
  - The groups (`overlay.py`, `Feed`): a group is no longer one request. `Feed.add` for a `prompt`: a request that
    came right after an open group (no work, no report: `_open_before`) is `provisional`; when a new plan comes in
    it (a `list` line with `"planned": true`), or when the next request comes, it joins the group before
    (`_join_back`: its words become a "You" row, the group keeps its name and start, the newest plan becomes the
    group's planned report) if that group made a plan (`planning()`) or was begun by `uak start` (`own_start`). A
    question answered before any task (no plan, no `uak start`) stays a group of its own. A request while the
    work goes on (a file changed, a build or a test, and no report yet: `has_work()`, `reported()`) is a "You" row
    of the work, as long as the agent sends reports (`reports_seen`: its lines name an agent of `REPORTING_AGENTS`,
    Claude Code, the only one whose hooks see the report, or a report line was seen; any other agent keeps one group
    per request, as before) and the work is younger than `WORK_GAP` (3 hours). The first work after a planning
    group (`_work_begins`) gives the work group the plan's name and makes the human's words ("go ahead") its first
    row. When the agent runs `uak start` with words that went on with the work (`cont`), the work group ends
    before them (`_split_at`). The report ends the work: what comes after it is a new group. `_new_task` passes a
    plan's preview on only from a group that did no work. `YOU` rows use the plain text colour (`role_color`).
    `facts()` carries `"ph"` ("plan", "work" or ""), and the page of tasks says "Plan" or "Work" before a group's
    time. The history's notes (`index.json.gz`) are version 2: notes of 7.5 or before grouped every request on its
    own, so the files are read again (`Archive._read_index`). The history's files are read back through the same
    `Feed`, so they group the same way.
  - `uak hook` (`uak.py`): `_group_open` (the end of the log: a plan without a report after it, or work without
    a report by an agent of `REPORTING_AGENTS`; for the others the log would never move again) keeps a request, and
    the `uak start` after it, from moving the log into the history (`_task_begins`), so a group stays in one file.
  - "The report": every word the human reads says "report" / "planned report" (the window's list icon, its
    tooltips and list window title, the PLAN heading's link, `uak overlay --text`, the activity rows "Drawing the
    report", the skill, the reporting rule, the Director, the digest, the kit README, the wizard). The skill names
    the visuals `report_<task>` and `planned_report_<task>`; `touched_list_widget` and `planned_list_widget` know
    those and the old names. The rule's always-on line kept its length (the root AGENTS.md budget, see 7.5). The
    skill's folder and file names stay `touched-files-list` (setups and overrides name them).
  - Smoother scrolling: a turn of the wheel used to draw the whole window at once, each turn on its own (27 ms a
    drawing at 150% with a long task, so a quick turn fell behind). Now `scroll_by` and the bar's drag call
    `redraw_soon` (one drawing once the turns that came in together are counted: `after_idle`). `_Widths` wraps
    each font and keeps the widths it measured (a drawing measured the same words thousands of times while cutting
    long lines to fit). `Smooth.finish` lays in only the part of the still picture that changed (`_changed_box`:
    the ops that stay keep their order, the change is under 60% of the picture; `_cut_op` cuts each op to that
    box). Measured on a virtual screen (the made-up task at 150%, 60 turns): a drawing 26.9 ms -> 12.6 ms (median);
    60 turns in 0.3 s were all drawn 1.6 s after the first turn in 7.5, 0.32 s in 7.6 (20 drawings instead of 62).
  - Tests (`tools/test_60.py`): `t_76_overlay_groups` (B76-1 to B76-17; they fail on 7.5). Changed: X-1, Z-5j,
    A75-8 to A75-10 (the new words); Y-6a (a turn draws through `redraw_soon`); A75-9's last case now has the agent
    start the next task (a request during the work is more of the work). The real window was run on a virtual screen
    over a made-up log (a planning group with two plans, its work, a revision) and looked at.
- **What changed in 7.5:** the owner, after 7.4, with a bug report (the touched-files list was sent twice: as the
  visual, then again as text after the host said "Your previous response had no visible output. Please continue"):
  fix that; "the preview of what will change in the plan list doesn't show in the overlay, and it should"; "the
  bottom right corner resize icon should be flipped so it fits the corner"; "the agentkits initials shouldn't be
  shown in their bubbles in the visualizer"; "the dropdown function for each window segment doesn't function, fix
  that". How it is built:
  - The list sent once: `content/skills/touched-files-list/SKILL.md` section 3 says that once the tool said the
    visual was drawn, the list is on the screen whatever the host says next; a "no visible output, please continue"
    or a request for a final answer after it gets one short line ("The touched-files list is shown above.") and
    never the list again; section 7 (the text fallback) is only for no visual tool or a visual whose call returned
    an error. `content/rules/reporting.md` has the same in a few words, within its old line: the root AGENTS.md block
    was then within about 70 bytes of `ROOT_BUDGET` for five agents (G-2 failed with one more line: setup shrank the
    specialist list). (Some hosts do not count a visual as output; the agent read the host's follow-up as a failed
    visual and reached for the fallback.)
  - The plan's preview: `uak hook` keeps the planned list (`planned_list_widget`: a visual titled
    `planned_files_...` or the skill's template with "What I will do and why"; `planned_list_text`: the text form)
    in `AgentKit/.local/planned-list.json` (`PLANNED_LIST_NAME`, in `KIT_LOCAL_FILES`: agents cannot write it) and
    writes a `list` line with `"planned": true`; the finished list's file stays the finished list
    (`note_touched_list(..., planned=True)`). The window (`overlay.py`): `Feed.list_planned`; a plan's preview goes
    on to the next request once (`list_passed`: the human's "go ahead" is a request of its own, and the work it
    starts is what the preview is about), and that task's own list replaces it. `list_shown` shows the top bar's
    list icon for a preview at once, also while the work goes on; `list_words` ("Planned files"), `planned_count`
    (its project and helper files, not the "Affected" group); the PLAN heading says "N files planned" with a small
    sheet, and a click there (zone `plist`) opens the list; the PLAN heading also stands alone when there is a
    preview but no step list. The made-up task sends one at 2 s (`DEMO_PLANNED`). `uak overlay --text` says "Sent the
    list of planned files".
  - The boxes fold: `_section(..., key=...)`: a click on a box's heading (zone `fold:<key>`, lit under the pointer,
    with a tooltip) folds it to its heading and the next opens it (`toggle_fold`, `Overlay.folded`, kept in
    overlay.json as "fold"; `FOLDS` = plan, steps, team, files; `--fold` for the demo). The triangle points right
    while folded. A folded PLAN keeps its count, bar and preview link; a folded ACTIONS keeps its count and gives its
    room to the boxes below; a folded TEAM or FILES (the files' box folds with its build and test results) is a strip
    at the very bottom (`_folded_strip`) with the words its heading carries (who is at work; files changed, the
    build and tests), and the other box takes the whole width. The list of tasks' heading folds nothing, so it has a
    short bar instead of a triangle.
  - `_grip`: the dots' triangle has its square corner in the window's corner (it pointed the other way). `_team`:
    no initials in the bubbles, the Director's "D" neither (the names stand under them).
  - Tests (`tools/test_60.py`): `t_75_overlay_folds` (A75-1 to A75-6, A75-8 to A75-10; they fail on 7.4) and A75-7
    in `t_66_overlay_list`. X-1 and X-2 now expect the planned list's `list` line (until 7.4 the planned list was not
    kept at all: that was the rule the owner changed); X-5 knows the made-up task's preview at 2 s. The real window
    was run on a virtual screen with each box folded and with the preview's list open, and looked at.
- **What changed in 7.4:** the overlay window's own shapes are smooth, and the last build's and tests' chips sit side
  by side. The owner, after 7.3: "Make the "build ok" and "tests not run" side by side like the editor running and
  link connected indicators. Some of the other drawn elements still look choppy, make them match the smoothness of
  the icons (ex: the top bar elements, the team visualizer parts, or the files boxes)". Only
  `content/runtime/overlay.py` and the version places changed (the pictures in `content/runtime/art/` did not).
  How it is built (`overlay.py`, the block "7.4: smooth shapes"):
  - Every circle, line, curve, polygon, arc and rounded box the window draws goes through `_oval`, `_line`, `_poly`,
    `_arc` and `rrect` (the 150 `c.create_oval`/`create_line`/`create_polygon`/`create_arc` calls were replaced
    one for one). Where pictures can be shown, each shape becomes a small PNG made with the standard library
    (`_png`) whose edge pixels are partly see-through: `_cover_fill` works out exactly how much of each pixel a
    filled shape covers (the signed area under each edge, summed along the row; a hole is a polygon wound the
    other way), `_cover_stroke` does lines from each pixel's distance to the nearest piece of the line (round joins,
    round or flat ends). Circles and rounded boxes are fine polygons (`_ellipse_points`, `_box_points`);
    `smooth=True` follows Tk's own parabolas (`_tk_curve`); `_arc_points` follows Tk's arc. An outline lies inside
    the box with the fill under it; a still box sits on whole pixels so its straight edges stay sharp; a straight
    line across or down is a rectangle plus a smooth dot for each round end (a bar that grows makes no picture).
    Where pictures cannot be shown (the tests' stand-in Tk, a Tk that cannot read a PNG), the canvas draws its
    own shapes as before, and the trouble is told once (`smooth_shapes`).
  - `Smooth` keeps what it made: a shape's covered shares (`masks`, so another colour costs no working out), its
    picture (`still`, `moving`), and a still shape by the very numbers it was asked with (`asked`). Positions are
    kept to a quarter of a pixel (`SMOOTH_STEP`), a moving part's to half a pixel and its colour to steps of 8
    (`SMOOTH_STEP_MOVING`, `SMOOTH_SHADE`), so the frames of a moving part come back to the same pictures. `tidy`
    lets old ones go only while none is on a canvas.
  - Cost, and how it was brought down (each step measured): drawn one by one as see-through pictures the window
    cost 21% to 26% of one core while agents work (7.3: 14.6%), because Tk shows such a picture by reading back the
    screen under it and mixing, every time that part is drawn again, and the moving parts make Tk draw most of the
    window again 30 times a second. So (1) the still part of a full drawing (the window's colour, the boxes, the top
    bar, the small signs and every still shape) is laid by Tk, in drawing order, into one picture per canvas
    (`Smooth.begin`, `finish`, `paste`, `fill`; `_rect` and `_image` route the rectangles and still pictures there),
    which the canvas shows with no see-through pixel; the words stay canvas items on top. Two Tk facts matter: Tk
    looks a whole picture over for see-through pixels after every change unless its first pixel is one (so the
    picture has a hidden first row whose first pixel is half see-through while the drawing goes on), and a plain
    colour `put` does not make Tk look again, a copy from a picture with see-through information does (so `finish`
    ends with such a copy; without it the picture stayed marked see-through and cost as much as before).
    (2) What goes into the picture is noted first and laid in only when it differs from what it already holds
    (most drawings change only words). (3) A frame's moving parts are noted too (`frame_start`, `frame_op`,
    `frame_end`), grouped where they touch (`_groups`, on an 8-pixel grid so spare pictures fit the next frame,
    `take`) and laid by Tk on a copy of the still picture under them: solid pictures, put just above the still
    picture and under the words. Measured on the Linux test computer (virtual screen, demo at 150%, 30 seconds a
    run, alternating): while agents work 15.6% of one core for the window and the screen server together (7.3:
    14.3%), memory 93 to 98 MB (7.3: 87 MB); idle 0.4% (7.3: 0.5%) and 67 MB (7.3: 60 MB). Not measured on Windows,
    where Tk mixes see-through pictures in the window's own process instead of the screen server.
  - The build and tests chips (`_files`, `_results`, `_chip_w`, `_badge` returns its right edge): side by side; in a
    box too narrow for both the tests' chip says it shorter ("12 passed", "2 failed", "Not tested"; the build's
    "Build failed", "No build") with the whole words in a tooltip; only when even those do not fit, one under the
    other. The failed tests' names follow under them.
  - Tests (`tools/test_60.py`): `t_74_overlay_smooth` (A74-1 to A74-10; they fail on 7.3). In `t_73_overlay_pictures`
    the stand-in PNG reader also takes bytes, and A73-8 also reads the signs, bands and window colour from what was
    laid into the body's still picture. The real window was run on a virtual screen at 100%, 150% and 200% and
    without its picture files, and looked at.
- **What changed in 7.3:** the overlay window's pictures are made ahead of time and played back, in the style of an
  example sheet the owner sent; the rest of the window has soft gradients; the version-control picture is a row of
  commits. The owner, after 7.2: "Rework the icons and style again ... don't draw it in real time and instead
  generate icons with animations in this style, make the rest of the color in the ui slightly gradient as well. Also
  make sure the animations are smooth. I also don't like the current vcs design and animation", then "I want the
  icons to look exactly like the references that I sent you", "Reduce the glow slightly and keep a slightly harsher
  drop shadow on the elements on top of the main shape, also use a centered version of the previous option B for
  version control", "Lighten the darker tones in the icons" (the dark insides; the owner's sheet leaves most shapes
  see-through), and asked what it costs before "Go ahead and integrate". Only `content/runtime/overlay.py`, the
  new `content/runtime/art/`, three lines of `src/agentkit/generate.py` (setup writes the art files), the tools
  (`tools/art/`, `package.sh` copies it) and the version places changed; nothing the hooks, setup's questions or
  `uak` do. How it is built:
  - The pictures are drawn by `tools/art/` with skia-python, numpy and Pillow (a maintainer's machine only; the
    kit's users never need them): `style.py` (the palette per kind read from the owner's sheet, the dark glass
    tile, its thin glowing edge, `GLOW` (0.72: "reduce the glow slightly"), the crisp `SHADOW` under everything on
    the tile, `neon`, `glass`), `icons.py` (one `draw_<kind>(ctx, t)` per kind, `t` the phase of its loop, with
    `@loop(seconds)`), `minis.py` (the small signs), `build_art.py` (renders 30 frames a second at the tile sizes
    64, 96 and 128 and the small signs at 10 to 30 pixels, writes `content/runtime/art/`; `--check` tells whether
    the files still match the source: the output is the same bytes every time). Every loop was checked frame by
    frame for jumps (no frame differs from the one before by much more than the motion does, and the last frame
    leads smoothly into the first). To change a picture: edit `icons.py`, run `python3 tools/art/build_art.py tree`,
    run the tests.
  - The files: each is text (the setup file can only carry text): a first line, then per picture a line
    `@name frames size` and one line of base64. An animation is its frames side by side, laid on `BG_TOP` (`GROUND`
    in `build_art.py`; the window is that colour behind its headline) and stored as a zlib-compressed binary PPM:
    Tk reads that about two and a half times faster than a PNG (0.03 s for a kind instead of 0.07 s), and a picture
    without see-through pixels is cheaper to show. A small sign keeps its see-through edge (it sits on the boxes'
    gradient): a PNG with alpha. About 15.4 MB together (64: 2.4 MB, 96: 4.8 MB, 128: 8.0 MB, small: 0.2 MB), which
    makes the setup file about 18.4 MB and the zip about 12 MB.
  - The window (`overlay.py`, the block "7.3: pictures"): `Art` reads a kind's strip when it is first shown (about
    0.03 s on the test computer; with `put`, not `data=`, because Tk keeps an image's `-data` and the strip would
    be held twice) and keeps the last `ART_KEEP` (4) kinds; `Art.show` copies a
    frame out of the strip into the one picture on the canvas. `Overlay._art_tile` puts the headline's animation
    in the tile box (size from `art_size`: the nearest of `ART_SIZES` at most a tenth bigger than the box; a box
    too small for any shows the small sign) and registers it as a moving part (`moving`) that copies the frame of
    `int(seconds * ART_FPS)`; idle, done and quiet windows show one still frame, as 7.2 kept them still.
    `_small_sign` puts the small signs in the action rows. `picture` keeps made pictures (the last 48) by key;
    `gradient_image` (one column widened by Tk) makes the top bar's gradient, `box_image` the boxes (`_card`), whose
    round corners are painted with the window's colour under them (`ground`) and smoothed. The window itself is
    plain rectangles (`draw`): `BG_TOP` down to `GROUND_FLAT` (200 times the scale: the headline's picture always
    sits on it), then `GROUND_BANDS` (24) bands to `BG_BOTTOM`, each one shade from the next at most. (A picture
    of the whole window cost about one percent of a core more while agents work: measured, and dropped.)
  - Where the files are missing or damaged, or Tk cannot show pictures (no `PhotoImage`, no PNG or binary PPM data:
    Tk before 8.6),
    every part falls back to 7.2's drawing (`_icon_72`, `mini_icon`, flat `rrect` boxes and the flat top bar):
    the window never depends on the pictures. `pictures_ok` turns pictures off for good after one failure.
  - Colours: a slate blue (`BG_TOP`/`BG_BOTTOM`, `PANEL_TOP`/`PANEL_BOTTOM`, `CARD_TOP`/`CARD_BOTTOM`; `BG`, `PANEL`
    and `CARD` are their middles, for everything mixed with them and for the fallback).
  - Measured on the Linux test computer (a virtual screen, the demo at 150%, which changes kind about every two
    seconds; 45 seconds a run, three runs each, alternating with 7.2; the window and the screen server together):
    while agents work 15.7% of one core (7.2: 14.8%) and 89 MB (7.2: 43 MB); idle 0.4% (the same) and 60 MB. On
    the way there: PNG strips cost about 2% more (Tk reads them more slowly, and see-through pictures cost more to
    show), and a picture of the whole window's gradient about 1% more. Tools: a script that starts Xvfb, runs
    `overlay.py --demo --scale 150` and reads the CPU time of both processes from /proc (not shipped; easy to
    rebuild from this note).
  - Tests (`tools/test_60.py`): `t_73_overlay_pictures` (A73-1 to A73-14; they fail on 7.2). A72-4 accepts the new
    background colour; A71-14 reads the frame from outlined rectangles only (the background's bands have none). The real window was also run on a virtual screen (`--demo --at 17 --scale 150` and 100) and
    looked at.
- **What changed in 7.2:** a new look for the overlay window; the owner asked for it after 7.1, with a picture of a
  dark design tool as the model: "Rework the ui and its animations (keep the idea of the icons but redesign them), I
  want them top notch ... when hovering over the agents actions remove the pop up and just list the "why" right after
  the action that's already next to the agent instead." Only `content/runtime/overlay.py` changed (and the version
  places); nothing the hooks, setup or `uak` do. How it is built:
  - Colours: `BG`, `PANEL`, `CARD`, `CARD_HI`, `LINE`, `TEXT`, `DIM`, `FAINT`, `ACCENT` and new `KIND_COLORS` and
    `ROLE_COLORS` (graphite with vivid accents). Tk's canvas has no transparency: every tint, glow and fade is a
    colour mixed towards the background (`mix`). Rounded shapes are smooth polygons (`rrect`, `rrect_points`,
    `pill`); `ease` and `wave` shape the motion.
  - The pictures (`icon_*`, `ICONS`): every kind keeps its idea and is drawn anew on a tinted tile (the headline).
    The gears still mesh (`gear_points`, `gear_pair`, `GEAR_SHAPE`, `GEAR_TEETH` are unchanged; check of the mesh in
    `tools/test_60.py`). `glyph` draws each kind's small sign (rows, the status chip in the top bar);
    `mini_icon` puts it on a small tile.
  - The motion (`_Moving`, `Overlay.moving`, `Overlay.animate`, `FPS_MOVING`): a part that moves registers a
    function; `draw` draws it once, and `tick` then draws only the shapes tagged "moving" again, 30 times a second,
    while the rest of the window stands; the whole window is drawn twice a second while an agent works (it was 15
    times a second), once a second while the news is fresh, and every 10 seconds when the news is more than two
    minutes old (at once on news, a new size or a new editor state). Idle and finished windows register nothing
    that moves. Measured on the Linux test computer with the demo: busy 8.9% of one core (7.1: 13.6%), idle 0.3%
    (7.1: 1.0%).
  - Under the pointer: `Overlay.hover_rects` (buttons, rows, strips), `_hover_check` (sets `hot` and draws again),
    `lit`, `_button_bg`. Only on a window that is fully shown (`tips_allowed`).
  - The body: `_section` (the headings), `_chip` (chips and badges), `_toast` (the strips for another session's
    question and for an earlier task), cards behind the plan, the actions, the team and the files. The rows of
    actions (`row` inside `_draw_body`) write the why right after the action (`ifont`, slanted); a row without a
    why shows the action alone (the human's request stays in the headline's "for:" line).
  - Tests (`tools/test_60.py`): `t_72_overlay_look` (A72-1 to A72-5; all fail on 7.1). A71-1 (as many squares as
    fit), A71-3 and A71-4 (the why in the row, no tooltip), A71-6 (the tooltip's course on a file's square), A71-14
    (the glowing frame) and Y9-20 (the idle window's drawing) follow the new look.
- **What changed in 7.1:** the owner's answer to the bug check of 7.0 (83 findings: one 5, five 4s, 25 3s, 35 2s,
  17 1s): "Fix all the level 3, 4, and 5 issues. Also do suggestions 1-5. Do quality of life 1, 2, and 8. Double
  check the whole process of checking startup detections for the agent kit. Add a preview for the file names when
  hovering your cursor over the file squares in the overlay (make sure it's only when the window is fully shown
  when using "fade under the cursor". Make the "why" for each task show when you hover over the action/actions
  that it relates to. I also see a few command/terminal windows popping up very often ... make sure that the
  overlay minimize option works to minimize the actual window, with a separate option for changing the window
  information display amount ... the read only agents keep asking for permission to use python to read and check
  work, this is overly cautious and needs to be cut down by default so it doesn't ask unless actually needed or
  changing game files." Every 3, 4 and 5 is fixed; the 2s and 1s are in `OPEN_BUGS.md`. Suggestion 5 (try the kit
  once on a real Windows PC) could not be done: no computer was connected to the session. How it is built:
  - The hook asks unless it knows better (`uak.py`). Version control: `_vcs_at` finds the verb (also behind an
    option whose quoted value lost its quotes) and `_git_asks`, `_p4_asks`, `_cm_asks`, `_gh_asks` answer "ask"
    for every verb that is not on a list of harmless ones (`_GIT_SAFE`, `_P4_SAFE`, `_CM_SAFE`, `_GH_SAFE_VERBS`)
    or of known askers (`_GIT_ASK` ...); a preview with `-n` passes; `_git_checkout_discards` reads every form of
    `git checkout`. Tools of other programs: `HookCall` takes an MCP tool for one that may change files unless
    its own name reads (`readonly_mcp_reads`), collects every argument whose name holds file, path, dest, target,
    source, uri, from, to, src or dst, and keeps a verb per path (`path_verbs`: `rm`, `mv-from>DEST`);
    `_PATCH_OP_RX` reads `*** Delete File`. The shell: `_copy_move_parts` skips Windows switches and takes
    robocopy's and xcopy's second name as the destination; `bulk_delete` asks for `robocopy /MIR`, `/PURGE`,
    `/MOVE` and `rsync --delete`; `shell_write_targets` keeps the folders a write may happen in (`also`, `dirs`:
    a subshell, `popd`, `cd -`, a `cd` not followed by `&&`), and `_ps_slashes` reads a PowerShell path with
    backslashes on Mac and Linux. `target_decisions` keeps the files a loop, a variable or a wildcard names
    (`_named`) and `_decide_other` hands them and the restore targets to `_strict`. `restore_targets` was
    rewritten (quotes, backslashes, an earlier `cd`).
  - The way an agent could switch every hook off, closed in three places. `classify_path`: a change in
    `AgentKit/custom/overrides/`, `custom/roles/` or `custom/adapters/` is "ask" (and a shell line whose target
    is `AgentKit/custom` itself). Setup (`cli.py`: `Session.safety_overrides`,
    `check_safety_overrides`, `ACCEPT_OPTION`): files there that replace what the hooks run from, or that loosen
    a read-only role, are named on every run; a new or changed one is used only after a person accepted it (the
    answer in a terminal, or `--accept-overrides`), which `project.json` keeps (`state.accepted_overrides`);
    without a terminal setup stops with exit code 3 before it changes anything. `setup_run_words`: a setup run
    with that option is asked about, like every run that changes a setting.
  - Snapshots: deleting or moving one, the index, or `uak backup --keep` is "ask"; a write into an existing stamp
    folder (`_STAMP_DIR_RX`) is denied.
  - Read-only roles and Python: `python_code_effect` walks the code's syntax tree (open modes, `os`, `shutil`,
    `subprocess` with fixed words judged by the read-only list, risky imports, `eval`/`exec`, method names that
    write); `_readonly_python` reads `-c`, a here-document and a script file (a local import is "ask");
    `readonly_shell_verdict` uses it, and `_decide_readonly` sets `call.approved`, for which `_hook_answer` prints
    the one explicit "allow" of the kit (Claude Code's format), so Claude Code's own permission question does not
    come either. See the rule under "Rules that must not break".
  - `uak test` in the open editor: the bridge's `tool_log_tail` with an offset gives the lines that follow it,
    oldest first (`read_lines_from`), with `next_offset` at the end of what it gave, `in_order=1` and `more=1`
    while lines remain. `_test_in_editor` reads on without waiting while `more`, and for a bridge without
    `in_order` counts the bytes it did not get (`lost`): such a run ends "NOT a pass" (`log_skipped_bytes`).
  - `uak`: `_new_run_dir` and `_new_log_path` (a report folder and a log of its own per run, made in one step);
    `_touched_cut` keeps the task of now when the touched-files log is trimmed (up to `TOUCHED_TASK_MAX_LINES`;
    beyond it a `trimmed` line counts what went, and `uak touched` and the task undo say so); `_cut_index` and
    `_log_at_rest` count a specialist's line as news of its session and give a waiting question
    `QUESTION_OPEN_SECONDS`; `note_result` writes `AgentKit/.local/results.json` (also with the overlay off);
    `cmd_status`/`status_data`/`waiting_questions` are `uak status`; `graph_plugin_source_newer` (doctor);
    `window_flags`/`_quiet` (no terminal window for helper programs when `uak` has none itself); a 401 from the
    bridge is a `McpUnreachable` with a hint; the bridge's port message names `--editor-port`; the session start
    text names an unreadable `project.json`.
  - The window (`overlay.py`). Tooltips: `Overlay.tips` holds zones (`_zone`), `tips_allowed` is the fade rule
    (never while faded or fading; with the fade on only after the click that brings the body back), `file_tip`
    makes the words (7.2: the rows of actions have no tooltip; `action_tip` is gone). `Feed.steps` are 5-tuples with the why (`Feed.whys`, `why_for`), rebuilt
    from the log and kept for tasks read from the history. `minimize`/`_mapped`/`restore`: the frame goes on,
    the window is iconified, and on return the frame goes off again; `AgentKit/.local/overlay.show` (written by
    `uak overlay` while a window is open) brings it back, next to `overlay.stop`. The view has its own button.
    `uak_command`/`console_python` are the one place the window starts `uak` (python.exe beside pythonw.exe,
    `CREATE_NO_WINDOW`). `Board.waiting`/`_wait_strip`: another session's question. `stamp` shows the year;
    `fit_size`/`fit_place`/`screen_box` keep every size on the screen.
  - Setup (`src/agentkit`). `util.write_bytes` writes a file with more than one name in place
    (`has_hard_links`). `writer.py`: an entry of a hook list is AgentKit's when its command runs this project's
    `uak ... hook <event>` (`hook_runs`, `hook_calls`); an edited one is matched (`_match_edited_hooks`), kept
    with a note, and removed with the rest on uninstall (`_remove_list_items`, `cli.leftover_hook_files`).
    `templating.TemplateError` carries file and line, `roster.ContentError` and `no_director_why` name what is
    wrong, and `cli.content_problem`/`build_for` turn them into a stop with exit code 3; uninstall falls back
    to the kit's own texts, then to facts only. `wizard.Prompter.number` and `state.valid_port` check a port;
    `Prompter.terminal` and `cli.dispatch` say so when there is no terminal (`NO_TERMINAL`,
    `NO_TERMINAL_UNINSTALL`). `cli.find_guide_outside`: a root `AGENTS.md` linked outside the project sends the
    guide to `AgentKit/AGENTS.local.md` in every mode (`uak.py` `root_guide` follows the manifest).
    `vcs.Perforce.deleting` and `Writer._apply_order`, `cli.mark_started`/`after_stopped_run` (the stopped
    run's answers under `run_started` in `machine.json`) are the Perforce repairs. `--editor-port`
    (`port_number`). Detection (`detect.py`, `cli.py`): two project files stop a run without questions, odd
    descriptor values are refused in words, a path in `EngineAssociation` is followed, a wrong `--engine` on a
    re-run is ignored with a warning, Subversion gets a note.
  - Texts: read-only roles are told which Python runs without a question (`agent_footer.md`, `readonly_shell`).
    Setup's texts: `skills/uak-editor` (save by name, never a folder or the open level), the native link that is
    not enabled yet (`native_pending`, `native_unsupported`, `native_step` in `profile.py` and
    `editorlink.native_step`; four texts use it), Gemini CLI with a team settings file (`localmode.gemini_note`,
    `GEMINI_POINTER`), `custom_README.md` ("Who may change what here").
  - Tests (`tools/test_60.py`): `t_71_hooks` (H71-1 to 8), `t_71_readonly_python` (R71-1 to 4), `t_71_uak`
    (U71-1 to 13), `t_71_overlay_hover` and `t_71_overlay_window` (A71-1 to 17), `t_71_setup_*` (B71-...). All
    but the "still denied" ones fail on 7.0. F-21, H-6 and the uninstall calls of `test54_r2a.py` and
    `test54_r3rt.py` follow the new rules. `PREV_CHANGED` holds the hunks against 7.0.
- **What changed in 7.0:** first shipped as 6.10. The owner then said: "make it 6.91, make it a rule to never
  version with numbers like "6.10" since it's the same as "6.1"", and after 6.91 was shipped: "Just make it 7.0".
  The version is 7.0 everywhere, and the rule is
  under "Versioning", in `tools/bundle.py` (`version_problem`, `next_version`, `RENAMED`) and in
  `tools/package.sh`; check M-3 (`tools/test_60.py`) and the package refusals (`tools/test57_handoff.py`) cover it.
  The rest is what 6.10 held: the owner asked for the open bugs to have a file of their own ("move the open bugs
  into a separate file to have separation from the maintaining file ... just a pointer to the file"). The list
  moved word for word from "Current state" into `content/kit/OPEN_BUGS.md`, which ships next to `MAINTAINING.md`
  (`tools/package.sh` copies it) and is carried in the setup file like every file under `content/`. "Open bugs"
  here is a pointer now; "Reporting bugs" (pinned in `tools/test57_handoff.py`) and the handoff note say where the
  open bugs go. `test57_handoff.py` checks the list in `OPEN_BUGS.md` (a severity list, highest first, or "none
  known") and that the note points to it.
  Also fixed while it was made: the task undo's clock. `_start_task_clock` sets `task_started` and
  `task_started_ts` (seconds since 1970, to the millisecond); `cmd_backup`, the undo's safety snapshots and
  `append_touched` write `ts` next to `t`. `_backup_restore_task` takes a line as the task's by `ts` where both
  have one (`in_task`) and orders a change and a snapshot the same way (`before`); lines without `ts` (written
  before 7.0) go by the second as before. Check Y70-1 (`t_70_task_clock`). Other readers of the task's lines
  (`uak touched`, the summaries) still go by the second.
- **What changed in 6.9:** the fixes of the bug check of 6.8 (60 findings: one 4, sixteen 3s, 28 2s, 15 1s). The
  owner's answer to the report's recommendation ("fix the 4, all the 3s and the problems new in 6.8"): "Do your
  recommendation". Every 3 and the 4 is fixed, and the five 2s that were new in 6.8; the other 2s and 1s are in
  `OPEN_BUGS.md`. How it is built:
  - Snapshots (`uak.py`). `_backup_rel` names a file outside the project `_outside_/<8 hex of its whole path>/<name>`;
    `_snapshot_of` finds an index line by place, or for an outside file by its `source` (lines of 6.8 name it by
    its name only). `_new_stamp` adds `-2`, `-3` ... to a stamp folder that exists. Each index line holds the
    copy's `sha256`; `_snapshot_problem` refuses a copy that is not under `backups_root` or whose checksum
    changed (both restores, the task undo too). The hook (`classify_path`) refuses an agent's write to an
    existing snapshot and to `index.jsonl` (a new copy into the folder still passes: agents keep assets there), and
    `restore_targets` hands each file of a `uak backup --restore FILE` to `classify_path`, so the restore gets
    FILE's answer; an asset is left out (restoring it is what the command is for).
  - Setup. `util.write_bytes` writes `<name>.agentkit-tmp-<pid>` beside the file and `os.replace`s it (a link is
    followed, the mode kept, leftovers of a stopped run removed; where the replace fails, as on Windows with the
    file open, it writes in place as before). `util.decode` tries cp1252 before Latin-1; `util.encode` falls
    back to UTF-8 when the file's own format cannot hold the text and notes the file in `ENCODING_CHANGED`,
    which `finish` names. `Session.restart_overlay`: when `tools/overlay.py` changed and the window holds its
    lock, setup writes `overlay.stop`, waits up to 4 seconds, and starts it again (`overlay_launch`). `state.
    _cmd_safe_path`: on Windows a Python path with letters outside ASCII goes into `python.txt` in its 8.3 form.
    `uak.cmd`: a path from `py -3` or `python` that names no file in cmd's code page makes it run `py -3` or
    `python` itself (`UAK_RUN`).
  - The hook. `HookPolicy.decide` wraps `_decide`: with `project.json` present and unreadable (`config_error`), an
    allowed edit, shell or MCP call becomes "ask". `HookCall`: for an MCP edit tool every short text argument
    whose name holds file, path, dest, target or source is a path; a tool named delete/remove/unlink/trash is
    judged as `rm`, move/rename as `mv-from` (`path_verb`); a tool named patch is read for its `*** Update File:`
    lines (`_PATCH_FILE_RX`); Copilot's `str_replace_editor` with `command: view` is a read. `_guess_tool_kind`
    takes move, rename, copy, delete and remove as edits, unless the tool's own name begins with list, get, read,
    view, search, find, show, describe, count, query or stat; a copy tool's source argument is not judged (a copy
    only reads it). Four more `_VCS_ASK_RULES`.
  - The history. `_line_fields` reads each line's session, time, kind and whether a specialist wrote it (a line
    without a session counts for the latest session, as the window puts it in front). `_task_starts` follows
    the window: also the first work of a session that no line announced, and a slash command during an open
    request when its last news is over 60 seconds old. `_cut_index` is where a log may be cut: at the first task
    that began at the point, moved back past any task of another session that goes on after it; with
    `keep_running` (the log of now) the open tasks with fresh news stay. `_read_history_file` raises
    `ValueError` for a damaged file; `history_usage` and `clear_history` list such files (`unreadable`).
  - The window. `HISTORY_MAX` is 20000 (a guard; it was 200 and cut the list). `QUIET_AFTER_WAIT` (4 hours): a
    question to the human turns quiet too, and `Board.add` puts in front only sessions with news within
    `QUIET_AFTER_LONG`. `Feed.add` sets `task_started` at the first work no line announced. `tick` draws once
    a second when idle (`0.24` while something blinks; at once on news: `_news_since_draw`). The menu's delete
    reads the command's output and shows a failure or a damaged file (`clear_note`, shown by `tick`).
  - Texts: the skills `uak-asset-audit` and `uak-replication-audit` name `AgentKit/.local/`. The graph plugin
    checks the RepNotify name before `Modify()`.
  - Tests: `t_69_snapshots`, `t_69_hooks`, `t_69_setup_safety`, `t_69_history` (23 checks; all but Y9-8b fail on
    6.8). Z-5a, Z-6d, Y-4, S-3 and R-13 follow the new rules. Beside the tests: kit and window task starts compared on about 9000 made-up
    logs (they agree on all but two, both a line without a session racing a second session), idle CPU of the
    window with two months of history measured (about 4% of a core before, 1% after), the window restart tried
    with a real window on a virtual screen and with a stand-in that holds the lock.
- **What changed in 6.8:** the owner's answer to the bug test of 6.7 (nine problems and two notes): "fix them
  all and double check that the hook optimization is valid and causes no other issues, then implement it, and
  clear the plan after each new request, also make the history save indefinitely, with an option to display how
  much storage it's taken up by the history and an option to clear it to a certain point in settings". The
  window has no settings page (the owner's earlier decision), so both options are in its right-click menu
  (**History**) and in `uak overlay`. How it is built:
  - The fast start. Setup writes `content/runtime/uak.py` as `AgentKit/tools/uak_main.py` and
    `content/runtime/uak_start.py` as `AgentKit/tools/uak.py` (`generate.py`). No hook line, launcher or settings
    file changed, and the names the hook's own rules know a `uak` call by (`uak`, `uak.cmd`, `uak.py`) stayed.
    `uak_start.py`: `_load` reads `AgentKit/.local/uak-code-<cache tag>.bin` (a mark, three lengths, a checksum,
    then the key, a copy of the program's bytes and the marshalled code) and gives the code only when the key
    (`_key`: Python's magic number, its version text and number, the optimize flag, the program's place as the
    system compares file names) and the copy both match; `_keep` writes it through a file of its own name and
    one rename, only when `.local` exists, and keeps at most three files of other Pythons; `_start` runs the
    code as `__main__` with `__file__` set to the program and `__uak_entry__` to the start file. In the program,
    `entry_script()` is the file to start for another `uak` (the job runner), and `uak_main.py` started by
    itself is refused (exit 2). Why it is valid: the copy of the program is compared byte for byte, so a kept
    form of other bytes cannot run; the checksum and the lengths catch a damaged file; everything else falls
    back to `compile`, as before. It is the same trust Python puts in `__pycache__`, and stricter (Python
    compares a time and a size). Whoever can write `AgentKit/.local/` could plant code there, as they could in
    `uak_main.py` itself; the hooks refuse an agent's write to both (`classify_path`: `KIT_CODE_PREFIX`).
    `setup` loads the project's program for its reminder from `uak_main.py` (`_project_uak_call`; `uak.py` in a
    project of 6.7 or older). Measured on Linux, Python 3.13: 235 to 265 ms per hook call before, 63 to 77 after.
  - Lazy helpers in `uak.py`: `_Later` (a module loaded at its first use: `urllib.request`, `urllib.error`) and
    `_rx` (a pattern compiled at its first use; every module-level pattern is one). A new module-level pattern
    should be `_rx(...)` too; check Z-3 compiles them all, so a broken one cannot hide until it is used.
  - The history on the disk. `append_activity` never cuts the log. When it is longer than
    `ACTIVITY_ROTATE_BYTES` and `_task_begins` says the line starts a task, `rotate_activity` renames the whole
    log into `AgentKit/.local/history/` (named by its first line's time and a number) and compresses it; at
    `ACTIVITY_FORCE_BYTES` it moves whatever the line is. `_task_begins` asks `_log_at_rest`: the end of the
    log (`ACTIVITY_TAIL_BYTES`) must show no request that is still open (a request without the end of its
    turn and with news in the last `ACTIVITY_OPEN_SECONDS`), so a task is not cut in two by a `uak start`
    inside it or by a second session's request. `_task_starts` gives the lines that begin a task, the way the
    window counts tasks; `history_usage`, `_lines_from` and `clear_history` use it. `clear_history` deletes
    whole tasks: a file whose tasks all began before the point goes, a file that straddles it is written again
    from its first later task on and renamed to that line's time, and the log of now keeps the running task.
    `history_when` reads the point (`all`, `30d`, `2w`, `6m`, `1y`, a date). `cmd_overlay`: `--history`,
    `--clear-history WHEN`, `--yes` (`_overlay_history`). `KIT_HISTORY_DIR` is refused to agents in
    `classify_path`; `_CLEAR_HISTORY_RX` makes the hook ask about the command and refuse it for a read-only
    role. Size: about 45 KB for each 1000 KB of log (40 made-up days, 400 tasks, 30,000 actions: 500 KB).
  - Requests. `program_notice` tells the agent program's own notices (its bracket lines, its tags, a text that
    is one tag from start to end) from the human's words; every other text is a request. A request that starts
    with "/" gets `"soft": true`: `Feed` makes it a task at the first work that follows (`pending`,
    `_next_turn`), so `/clear` makes none. Why not more hook lines: Claude Code runs no hook when the human
    interrupts it, and `StopFailure` and `Notification` lines could make an older Claude Code refuse the whole
    settings file; the window reads silence instead.
  - Sessions. Every hook line carries `session`; `session_env` (the session-start hook, overlay on) adds
    `export UAK_SESSION=<id>` to the file Claude Code names in `CLAUDE_ENV_FILE`, which it runs before each
    shell command of that session, and `append_activity` puts that name on a `uak` command's line. In the
    window `Board` holds one `Feed` per session and stands in for the one in front (`__getattr__`): of the
    sessions at work the one whose task began last, else the one with the latest news. A line without a
    session goes to the session in front, a specialist's line to the session that started it. `Board.history`
    is every task but the one in front, the other sessions' running tasks among them.
  - "No news". `Feed.quiet`, `until`, `working`; `view()` gives kind `quiet`. `QUIET_AFTER`,
    `QUIET_AFTER_LONG`, `LONG_KINDS`. The team and the lines "at work now" show nobody while it lasts.
  - An agent's own words: a `say` line is a row of `Feed.steps` (kind `say`, `icon_say`) and the headline when
    there is no action.
  - The plan: `_new_task` empties `Feed.plan`; `plan_names` remembers the steps' words by number, so a state
    for a step of the old list brings that step back.
  - The history in the window. `Archive` lists the files of `history/` in a thread of its own, keeps what
    each holds in `history/index.json.gz` (per file: its size and each task's `Feed.facts()`), and reads a file
    again only when one of its tasks is picked (`task`; the last three files stay in memory). The page of
    tasks is the tasks of the log, then `Archive.rows`. `Overlay.sel` is a task's key (`Feed.key()`: session
    and start) and `sel_feed` holds a picked task of the files. When the log starts anew (`Tail.cut`), the
    feeds are built again and the files are looked at again. The menu's **History**: `history_words`,
    `HISTORY_CUTS`, `clear_history` (asks with `_ask`, then runs `uak overlay --clear-history <n>d --yes` beside
    the window, so one place knows how to delete).
  - The window's loop: `tick` catches whatever a round raises, notes it once (`_trouble`, to its error output)
    and comes again; `_feed` adds each line on its own. `redraw` draws at once after a click, a turn of the
    wheel or a switch of the view. `_double` switches the view only when both clicks were on the window itself
    (`click_zone`); on the bar of a box the second click is a grab.
  - Tests: `t_68_fast_start`, `t_68_history_kept`, `t_68_overlay_fixes` (37 checks); V-5, V-7b, W-6b, Y-2,
    Y-3a, Y-4 and Y-6 follow the new rules. Beside the tests: 21 commands compared with and without the kept
    form, two Pythons taking turns, a copy of the project in another folder; 60,000 odd lines through `Feed`
    and `Board` and about 3,300 drawings of wild sessions without an error (they found one, a negative time in
    `view()`); the menu, the question, a real deletion and a log that moved while the window was open, driven
    with a simulated mouse; pictures of every fixed state made with real hook input.
- **What changed in 6.7:** a history in the overlay; the owner asked for it ("a history for each tasks actions ...
  in a scrollable box instead of only holding a small amount at a time", "a history of previous tasks (with their
  previous touched files visual ...)"). The owner's rule, asked back and confirmed: keep tasks separate. The box
  of the task of now shows only that task's actions; earlier tasks are in the history and nowhere else. Do not
  mix them again (no "older list" icon, no carried-over actions). How it is built:
  - A task is one request. `Feed.add`: every `prompt` starts a task (also while the last one runs), `start`
    starts one unless it comes inside a request (`asked`); an agent that sends no `prompt` lines (`prompts_seen`
    is false) gets a new task with the first work after an end of a turn (`_next_turn`). `_new_task` puts the
    task that ends into `Feed.history` as `snapshot()`: a `Feed` with `frozen` set and copies of `PER_TASK`.
    `view()` of a frozen feed says how the task ended. `title()`: the request, else the agent's first `say`,
    else the first action.
  - The log is the history. Nothing else is stored: the window reads `activity.jsonl` from its start and builds
    the tasks again. In 6.7 the log was long (3 MB) and `append_activity` cut it at a line that starts a task;
    since 6.8 it is never cut and moves into `history/` (see 6.8). `note_touched_list` puts the list itself into the
    `list` line. `touched-list.json` is still written: it is the list when the line could not carry it.
  - `Overlay`: `self.df` is the task on view and all drawing reads it (`viewed()`: `self.sel` is the key of
    the earlier task that was picked, its start time until 6.7, None for now); `self.feed` stays the task of now (the top bar's dot,
    the frame, the roles' colours). `self.page` is the page of tasks (`_tasks_page`). `self.zones` is what the
    body drew as something to click or drag, in whole-window coordinates (`_zone` reads it); `scrolled`,
    `scroll_by`, `_bar`, `_drag_bar`, `_wheel` are the boxes' scrolling (rows counted from the newest).
    `sync_list` takes the list of the task on view and closes the list's window when that task has none.
    `_feed` puts the history away on a new task and on a question that came after it was opened (`hist_mark`).
  - `NEW_HEIGHT`, `OLD_HEIGHTS`, `taller`: the first height is 460; `overlay.json` keeps `base`, so a window
    saved at an older base grows once.
  - Tests: `t_67_overlay_history` (10 checks); V-5, W-6f and X-5 follow the new rules. Looked at in pictures;
    driven with a simulated mouse (the clock icon, a row, an earlier task's list, "Back to now", the wheel with
    and without fade) and with real hook inputs for four requests (the fourth while the third still ran).
- **What changed in 6.6:** the touched-files list in the overlay; the owner asked for it ("when a task is complete
  let there be a clickable icon in the top bar that shows the same touched files visual that's sent at the end of a
  message"). How it is built:
  - `uak.py`, after `overlay_state`: `touched_list_widget` (the visual: the visualize server's `show_widget` with a
    `touched_files` title or the skill's template in its code; never the planned list), `touched_list_text` (the
    text form at the end of the last message), `note_touched_list` (writes `AgentKit/.local/touched-list.json`:
    `ts`, `format` "html" or "text", `title`, `body`; and a `list` line with the same `ts`). `cmd_hook` calls them:
    pre-tool after its answer went out, when the call passes; `stop` before its own line, from
    `last_assistant_message`. Only with the overlay on, never for a specialist. No new hook line: Claude Code's
    MCP line and Stop line were there. `touched-list.json` is in `KIT_LOCAL_FILES`.
  - `overlay.py`, the block "the touched-files list" before `Feed`: `_ListHTML` and `parse_list_html` (the skill's
    template by its class names: `meta`, `f`, `nm` with `c`/`e`/`x`/`t`, `dot`, `p`, `d`, `none`, `lg`, `m`, `mh`,
    `md`), `parse_list_text` (the fallback's circles, bold names and backticks), `parse_list`. If the skill's
    template changes, change these with it: check X-4 in `t_66_overlay_list` reads the skill's own example and
    fails when they drift apart. `Feed.list_ts`; `Overlay.sync_list` (the file, looked at when a `list` line came
    and every two seconds), `list_shown` (work ended and a list is there), `list_fresh`, `_list_icon`, the zone
    "list" in `_zone`, `toggle_list`, `open_list` (a normal `Toplevel` with a `Text` widget: tags per part,
    1-pixel frames as the lines between entries), `fill_list`, `_list_path` (a click on a path selects and copies
    it; the selection is set after the widget's own handling of the click, which would drop it).
  - The list's window is a normal window, not part of the overlay: it does not fade and takes every click.
  - Tests: `t_66_overlay_list` (7 checks). The drawing was looked at in pictures and driven with a simulated
    mouse (the icon's click, a second click, a double click, a click on a path).
- **What changed in 6.5:** more in the overlay window, and its parts can be switched off. The owner picked these
  from six suggestions (all but one, see the decisions below). How it is built:
  - The checklist (Claude Code only). `describe_call` adds TodoWrite's whole list to the plan line (`todos`).
    `activity_event` writes a new kind of line, `task`: `op` "add" for TaskCreate, from the one new hook line
    (`adapters.py`: PostToolUse, matcher `TaskCreate`, background), because the step's number is only in the
    tool's answer (`_task_id`: `{"task": {"id": ..}}` or the text "Task #3 created"); `op` "set" for TaskUpdate
    (PreToolUse). `Feed._plan_step` keeps the list; a state for a number it never saw goes to the first step
    without a number, else it becomes "Step N". `_new_task` clears a finished list and keeps an open one.
  - Several specialists at once: `Feed.now_by` (the latest line per specialist), `others_at_work`.
  - The status row: `uak overlay --state` (hidden option; `overlay_state`: the editor from `editor_state`, the
    link from one `McpClient` call with 2 seconds, only while the editor runs, new crashes from `new_crashes`,
    which marks nothing as seen). The window starts it in a thread (`ask_status`: every 12 seconds while agents
    work, 45 otherwise, never while the part is off), so the screen never waits.
  - Timers: `Feed.task_started`, `clock`; the step's time turns amber after `STUCK_AFTER`.
  - Failed tests: `note_result(..., names=...)` from `cmd_test` and `_test_in_editor` (six at most).
  - The parts: `SECTIONS`, `Overlay.hidden` (kept as `hide` in `overlay.json`), the menu's **Show**;
    `_draw_body` gives the room of a part that is off to the others.
  - A lost window: `on_screen` (Windows: `MonitorFromRect`; elsewhere the desktop's bounds), `to_corner`, the
    menu line, and `uak overlay --reset` (an open window reads the word `reset` from `overlay.stop`).
  - The first height is 424 (was 348). `taller` lets a window saved by 6.3 or 6.4 at 348 grow once (no `hide`
    key in its `overlay.json` means it was saved before 6.5).
  - Tests: `t_65_overlay_more` (12 checks). The drawing was looked at in pictures (every state, six mixes of
    parts, a narrow window, 150 percent).
- **What changed in 6.4:** a new setup starts with strict delegation; the owner asked for it. `profile.
  DEFAULT_DELEGATION` is the one place (`default_answers`, the fallback in `facts`, the wizard and the summary use
  it). A project keeps the delegation it has saved: nothing flips on an update. `cli.delegation_note` gives one
  note when strict came from the default (a new setup, or a project from before 4.3 with no saved delegation) and
  one, once, when a project whose manifest is older than 6.4 keeps its saved flexible. `uak.py` still reads a
  missing `delegation` as flexible: a `project.json` without it was written before the setting existed, and that
  project behaves as it did until setup runs on it. The tests written before 6.4 name flexible in their own setups
  (`pin_delegation` in `tools/test_60.py`, `test_hooks58.py`, `test56_local.py`; `--delegation flexible` in
  `tools/integration_test.sh`), because their subject is the flexible Director; `t_64_strict_default` tests the
  default. The stray `VERSION` line in `overlay.py` (a version place nobody listed) is gone.
- **The owner's decisions on the overlay** (do not ask them again): the words come from the hooks plus the agents'
  own line, not from a separate narrator model; a real desktop window; the rich view. Of the options offered later
  the owner took two, Size and "Fade under the cursor" (in place of a window that jumps away from the cursor), and
  said to leave the rest: no auto-hide, no sounds, no privacy mode, no theme, no settings panel. A hotkey to lock
  the fade was talked about (the owner's first idea: Ctrl+L, changeable) and not built: the click on the top bar
  does that job, a hotkey that works while another program has the keyboard exists on Windows only, and Ctrl+L is
  taken in terminals and browsers. Build it only if the owner asks again. A copy of the chat in the window was
  planned and then dropped by the owner ("ignore that idea"). For 6.5 the owner took five of six suggestions
  (checklist, several specialists at once, editor status, timers, which tests failed) plus a switch for every part
  of the window, and turned one down: file names when the cursor rests on a file's square, because the window
  fades under the cursor. After 6.5 four more were offered and all turned down ("don't do any"): a closing result
  line, counts of what was refused or asked while the owner looked away, a note on uncommitted files, a notice when
  the agent's memory was shortened. The owner asked for the touched-files icon instead (6.6), then for the
  history (6.7). Asked what "never include any previous task information" meant, the owner chose "keep tasks
  separate" out of three readings; not chosen then: hiding the history from the agents, and keeping it for ever.
  For 6.8 the owner asked for exactly that ("make the history save indefinitely"), with its size shown and a way
  to "clear it to a certain point", and for the plan to be cleared with each new request. The owner did not
  ask to change the red "Stopped by a safety rule" under strict delegation (the bug test's other note): it
  stays.
- **What changed in 6.3 (shipped as `UE_AgentKit_v6.3`; built on a branch named `6.3a` and shown to the owner as
  two preview builds first):** the overlay window, the owner's idea. How it is built:
  - `content/runtime/overlay.py` (new; setup writes it to `AgentKit/tools/overlay.py`, always): the window, tkinter
    only. `Feed` turns activity lines into what is shown (`view()`: the headline block); `Tail` reads new whole
    lines; `Overlay` draws everything on one canvas, 15 times a second while something happens, 4 when idle; the
    `icon_*` functions are the moving pictures (the two gears of "building" really mesh: `gear_pair` and
    `gear_points`, with the rule in the comment above them; the first pair did not, and the owner saw it. The
    look is the owner's choice: 8 and 6 broad, low teeth, as at first. A pair with 12 and 8 finer teeth was shown
    and turned down: keep the shape, change only what the fit needs); the window is two Tk windows glued
    together, the top bar (`root`, canvas `c`) and the body (`body`, canvas `bc`), because a Tk window is
    see-through as a whole or not at all: `hover` fades the body under the pointer and `PassThrough` lets clicks
    through it (Windows: `WS_EX_TRANSPARENT` on the top-level window, `GetAncestor`; X11: an empty input shape on
    the outer window Tk wraps every window in, found with `XQueryTree`; its own error handler, because Xlib ends
    the program on an error otherwise). The pointer is asked for (`winfo_pointerxy`), since a window that lets
    clicks through gets no mouse news. `geo` is the whole window's place; `place()` sets both parts. With the
    system's frame (macOS, `--framed`) it is one window that fades as a whole. `_team` lays out any number of
    specialists (rows with names, then
    dots only, then "+N more"; `--demo --team N` shows it); `demo_events()` is the made-up task of `--demo`. Its own state is
    `AgentKit/.local/overlay.json`; `overlay.lock` makes it one window per project; `overlay.stop` asks it to close.
    It was chosen over a browser page (cannot stay on top) and over a packaged app (a second program to build, sign
    and install, and it could not be tried here): tkinter needs nothing installed where Python has it, and it could
    be run and photographed here on a virtual screen (Xvfb with the system Python 3.12 and python3-tk).
  - `uak.py`, the block "the overlay (6.3)" before `cmd_hook`: `append_activity` (the log, cut back at
    `ACTIVITY_MAX_BYTES`), `describe_call` and `describe_shell` (a tool call in plain words), `note_activity` (the
    line for a call the hook saw: the call, "wait" for an ask, "blocked" for a deny), `activity_event` (the
    background hook event `activity`), `note_result` (build and test results), `overlay_python` (a Python with
    tkinter; the answer is kept in `overlay-python.txt`), `overlay_launch`, `overlay_running`, `cmd_now`,
    `cmd_overlay`, `_doctor_overlay`. `cmd_hook` calls them: the session-start hook opens the window, pre-tool
    writes the call's line after its answer went out, post-tool writes "after" when the last line was a question,
    the subagent events and Stop write theirs. All of it only when `overlay_on` (project.json `overlay` is true),
    all of it best effort: no line is worth a failed hook. `now` is on the read-only roles' command list.
  - Setup: the answer `overlay` (default true; `--overlay`, `--no-overlay`, a question under "Customize more"),
    `facts["overlay"]`; `adapters.py`: three Claude Code hook events with `"needs": "overlay"` and `"async": True`
    (the writer copies `async` into the handler); `generate.overlay_note`; the status-line text in
    `rules/reporting.md` (its details), `roles/director.md`, `instructions/agent_footer.md` (`status_who`: a
    specialist's `--who uak-<id>`) and `_session_context` in `uak.py`. Not in the reporting rule's essentials: the
    root guide inlines those and is within a few hundred bytes of `ROOT_BUDGET`; the line made setup shorten the
    command list of the guide in some projects.
  - One call is one line: in Claude Code the background `activity` line leaves the tools of the blocking line's
    matcher and every MCP tool to the blocking hook (`_CLAUDE_SYNC_TOOLS`).
  - Tests: `t_63_overlay` in `tools/test_60.py` (18 checks). The window's drawing has no test: it was looked at
    (pictures of every state and of a simulated session through the real hooks).
- **What changed in 6.2:** a check of 6.1 (first setup, upgrades from 5.8 and 6.0, `--readonly-mcp`, the hooks on
  everyday commands, the `uak` commands; no full suite run, it had passed on that build) found five bugs rated 3 or
  more. All five are fixed; the only generated file that changes is `uak.py`. In `uak.py`: `python.txt` is in
  `KIT_LOCAL_FILES` with a reason of its own in `classify_path`; `setup_run_words` names what a setup run in a shell
  line does ("" for none or one that writes nothing, `SETUP_RERUN` for `--yes` with the saved answers, else the
  options), `_decide_other` asks about everything but the plain re-run and the read-only roles' branch denies every
  writing run; `outside_guarded` names the places outside the project where a shell write is asked about (the agent
  programs' folders in the home folder, shell and git start files, PowerShell profile files, `/etc`), and
  `_expand_home` reads `~`, `$HOME` and `%USERPROFILE%` at the start of a shell target as the home folder (before,
  such a target counted as a path in the project); `_doctor_readonly_mcp` gives the own-copy advice only when the
  `.agentkit-new` file is there and says "run setup again" otherwise. In setup: `state.answers_file_problem` and
  `ANSWERS_FILE_CHOICES` (an `--answers` file only; a saved `project.json` is checked as before, so no old project is
  refused), `answers_file_unknown` for the warning. README has "Answers file". Tests: `t_62_check_fixes` in
  `tools/test_60.py` (17 checks, 10 fail on 6.1).
- **What changed in 6.1:** the owner's answer "yes" to Question 1 of the 6.0 report. The read-only roles (code
  reviewer, Kit Doctor) may use MCP servers the owner names, to read: `--readonly-mcp NAME[,NAME]` and
  `--no-readonly-mcp`, the answer `readonly_mcp` in `project.json` (saved only when it is not empty, so a project
  without it is byte for byte the 6.0 project apart from version strings and `uak.py`), `--answers`, and a question
  when the project's MCP files hold servers other than the editor's (`wizard.ask_readonly_mcp`). Per agent, from its
  documentation (`READONLY_MCP_FORMS` in `adapters.py` and `uak.py`): Claude Code `mcp__<server>__*` in `tools`,
  `mcp__*` out of `disallowedTools` and the editor's names in it (`editorlink.readonly_mcp_plan`, `claude_deny`);
  GitHub Copilot `<server>/*`; Gemini CLI `mcp_<server>_*` (no `_` in the name). Antigravity, Devin and Kiro give
  none. The editor is never given: setup judges each entry with `uak.py`'s own functions (`editorlink.kit_uak`:
  `readonly_mcp_review`, `readonly_mcp_entry_problem`, `readonly_mcp_name_problem`), and `uak hook` checks again at
  every call (`HookPolicy.readonly_mcp_grant`: exact names as each agent compares them, Claude Code's
  `mcp_server.source` must be `project`, an entry that now reaches the editor is denied, a tool whose name sends or
  runs something is asked about). Second round, from the two checkers, before shipping: an address filled in later
  from a variable (`${UE_PORT:-8613}`, `$UE_PORT`, `${input:port}`, `%UE_PORT%`) or whose host may be this computer
  (a name without a dot, `host.docker.internal`, `localtest.me`, a bare `127.0.0.1:8613` in a gateway's arguments) is
  the editor's as far as these roles go (it was offered and granted, rated 4); on an allowed server only a tool whose
  name reads as a read passes (43 of 77 change-named tools passed, 3), the editor's own tools (`call_tool` with any
  arguments, `list_toolsets`, `describe_*`, `execute_*`, toolset tools) and edit-named tools are denied, the rest
  asked about, and the reasons name the role plainly; an `.mcp.json` entry without `type` (Claude Code skips it) is
  not granted and said (3); a role file setup kept as the owner's is not reported as granted, and `uak doctor` warns
  per file (3); Kiro and Devin are said to be unread, not to lack a way (3); a same-named server in `~/.claude.json`
  is said by setup and `uak doctor`, and the hook asks (or denies when it reaches the editor); one note per point,
  how to drop a refused name; the Kit Doctor's "is a finding". Texts: one footer line in the granted roles' files
  (`readonly_mcp_list`), one sentence in the Kit Doctor's wall check (`readonly_mcp_kd`, `readonly_mcp_claude`),
  setup's notes per agent, the `uak doctor` line `read-only MCP`. Tests: `t_readonly_mcp` and `t_readonly_mcp_round2`
  in `tools/test_60.py`; four 6.1 doc checks in `tools/test57_handoff.py`, whose 6.0 doc checks now read the 6.0
  entry by its heading and run in every release.
  Tried with the real Claude Code 2.1.327 (`claude -p --agent <role file>`, no model reached): the 6.1 role file
  gets the allowed server's tools and no other MCP tool, the 6.0 file none; `mcp__docs__*` alone gives neither
  `docs__internal` nor `docs_`, and `mcp__Docs__*` gives nothing.
- **The owner's answers to the 6.0 report** ("1 yes 5 no, ignore the rest"): Question 1 (an option per MCP server for
  the read-only roles): yes, done in 6.1. Question 5 (take back the question before Claude Code writes its own plan
  and memory files): no, Claude Code keeps writing them without a question, nothing changed. Questions 2, 3, 4 and 6
  (try Antigravity once; try the Unreal 5.9 Unreal Assistant panel; stop writing `.agentkit-new` when the kit's text
  did not change; does anyone use JetBrains Junie with MCP): the owner chose to leave them. Do not ask them again;
  their items stay in `OPEN_BUGS.md` and under Not tested as they are.
- **Fixed:**
  - [5] an agent could switch every hook off - `classify_path`, setup (`check_safety_overrides`) - its own copy
    of the kit's program in `AgentKit/custom/overrides/runtime/` (or a role file with `readonly: false`), then
    `AgentKit/agentkit --yes`; every step was allowed (7.1, checks H71-1, B71-30 to B71-37)
  - [4] `uak test` in the open editor said "all tests passed" though a test failed - bridge `tool_log_tail`,
    `_test_in_editor` - a burst of log lines between two reads was skipped (7.1, checks U71-1, U71-2)
  - [4] an MCP tool's kind was guessed from words anywhere in its name - `HookCall` - `insert_after_symbol`,
    `update_file` and the like passed unchecked (7.1, check H71-7)
  - [4] version control commands that publish or throw work away were not asked about - `_vcs_at` and its
    lists - `p4 populate`, `p4 unsubmit`, `cm merge`, the cm deletes, `git svn dcommit`, `git subtree push`
    (7.1, check H71-2)
  - [4] forms of `git checkout` that throw changes away were not asked about - `_git_checkout_discards` -
    `HEAD .`, `@ Source`, `-q .`, `--ours .`, `HEAD~1 FILE` (7.1, check H71-3)
  - [4] Windows copy commands with their switches last were never judged - `_copy_move_parts` (7.1, check
    H71-4)
  - [4] two files of the same name outside the project shared one snapshot - `_backup_rel` - restoring one put
    the other's content into it and said "restored" (6.9, check Y9-1)
  - [3] the hook's folder tracking never went back - `shell_write_targets` - a write after a subshell, `popd`,
    `cd -` or a failed `cd` was judged in the wrong folder (7.1, check H71-5)
  - [3] the strict Director could change source through a loop or a variable, and `uak backup --restore FILE`
    had gaps - `_strict`, `restore_targets` (7.1, check H71-6)
  - [3] an option value in quotes hid a version control command - `_vcs_at` (7.1, check H71-3)
  - [3] deleting with another program's tool was not asked about, and a move onto an asset was not denied -
    `HookCall` (`path_verbs`, `_PATCH_OP_RX`) (7.1, check H71-7)
  - [3] snapshots could be deleted without a question - `classify_path`, `_BACKUP_KEEP_RX` (7.1, check H71-8)
  - [3] two `uak test` runs in one second shared a report folder - `_new_run_dir` (7.1, check U71-3)
  - [3] a long task lost the first lines of its touched-files log - `_touched_cut` (7.1, checks U71-4, U71-5)
  - [3] "delete all" deleted the running task - `_cut_index` - with specialists at work or a question waiting
    for more than 20 minutes (7.1, check U71-6)
  - [3] a question of another session was not shown - `overlay.py` (`Board.waiting`, `_wait_strip`) (7.1,
    checks A71-14, A71-14b)
  - [3] doctor called a graph plugin "compiled" that was older than its source, and the README said no rebuild
    is needed - `graph_plugin_source_newer` (7.1, check U71-12)
  - [3] `UAK_BRIDGE_TOKEN` cut the agents off with no steps and no hint - README, `McpClient.initialize` (7.1,
    check U71-13; an agent program's own link still needs the header added by hand, see `OPEN_BUGS.md`)
  - [3] the advice for a port in use was undone by the next setup run - bridge `describe_bind_error`,
    `--editor-port` (7.1, checks U71-13, B71-19)
  - [3] the list of version places missed two sentences - "Where the version lives" (7.1)
  - [3] a `CLAUDE.md` hard-linked to `AGENTS.md` was split from it - `util.write_bytes` (7.1, checks B71-1,
    B71-2)
  - [3] an edited AgentKit hook entry was added again on every run and left by uninstall - `writer.py` (7.1,
    checks B71-3 to B71-7)
  - [3] a typo in `custom/` or no Director ended in a Python error listing, uninstall included - `templating`,
    `roster`, `cli.content_problem` (7.1, checks B71-10 to B71-14, B71-43, B71-44)
  - [3] the port prompt crashed on a typo and took 0 and 99999 - `Prompter.number` (7.1, checks B71-15, B71-16)
  - [3] a root `AGENTS.md` linked outside the project left every agent without the guide - `find_guide_outside`
    (7.1, check B71-21)
  - [3] answers without a terminal were ignored without a word - `cli.dispatch` - "n" piped into `--uninstall`
    removed everything (7.1, checks B71-17, B71-18)
  - [3] a shared-Perforce uninstall reported a `p4 delete` failure that was none, and a stopped first run was not
    repaired by a re-run - `vcs.Perforce.deleting`, `after_stopped_run` (7.1, checks B71-26 to B71-28b)
  - [3] the `uak-editor` skill told agents to save whole folders and levels - skill text (7.1, check B71-23)
  - [3] the texts described a native link that was not enabled - `native_pending` (7.1, checks B71-24, B71-25)
  - [3] Gemini CLI with a team settings file in version control got no guide - `localmode.gemini_note` (7.1,
    check B71-22)
  - [3] setup wrote files in place - `util.write_bytes` - stopped half-way, it left `.claude/settings.json` or
    `AGENTS.md` empty and the next run lost the owner's lines (6.9, check Y9-11)
  - [3] a `project.json` nobody can read was ignored without a word - `HookPolicy.decide` - the hooks ran on their
    defaults, strict delegation and read-only roles off; now every change is asked about (6.9, check Y9-9)
  - [3] a snapshot could be edited and put back - `classify_path`, `_snapshot_problem`, `restore_targets` - a
    way round every rule on that file, strict delegation included (6.9, checks Y9-3, Y9-4)
  - [3] two snapshots of one file in the same second shared a folder - `cmd_backup` (`_new_stamp`) - the first
    was lost and a task undo brought back the wrong version (6.9, check Y9-2)
  - [3] an old unanswered question took the overlay over - `Board.add`, `Feed.quiet` - a session closed while it
    asked jumped in front each time another ended a turn, "Waiting" for good (6.9, check Y9-19)
  - [3] the overlay's list of tasks held at most 200 tasks per file - `HISTORY_MAX` - older tasks of the log and
    of each history file never showed (6.9, check Y9-18)
  - [3] one damaged history file stopped `uak overlay --history` and every delete - `_read_history_file` - a
    Python error listing; the window's delete failed without a word (6.9, checks Y9-17, Y9-17b, Y9-20)
  - [3] an open overlay window kept the old version after an update - `Session.restart_overlay` - nothing said to
    close it (6.9, check Y9-14)
  - [3] setup stopped on a file in an old text format that cannot hold the kit's lines - `util.encode` - a
    `UnicodeEncodeError` listing (6.9, check Y9-10)
  - [3] `uak.cmd` found no Python under a folder name with accented letters - `uak.cmd` - every `uak` call
    failed from cmd and PowerShell, Copilot's hook too; also `state._cmd_safe_path`; from reading only (6.9, check
    Y9-12)
  - [3] file tools of other MCP servers skipped the rules - `HookCall` - Serena's `relative_path`, JetBrains'
    `pathInProject` and the like were not read; deletes and moves now ask as in a shell (6.9, check Y9-5)
  - [3] version control commands that publish or throw work away ran unasked - `_VCS_ASK_RULES` - `git
    checkout -f`, `gh pr merge`, `p4 clean`, `cm partial checkin` and others (6.9, check Y9-6)
  - [3] Copilot's `apply_patch` skipped the rules - `HookCall` - it could write assets and AgentKit's files
    (6.9, check Y9-7)
  - [3] Copilot's `str_replace_editor` view was judged as an edit - `HookCall` - refused for the strict Director
    (6.9, check Y9-7)
  - [3] the asset-audit skill wrote into `Saved/` - `uak-asset-audit`, `uak-replication-audit` - the hooks refuse
    that, so the audit could not be done as written (6.9, checks Y9-8, Y9-8b)
  - [3] a failed `SetVariableReplication` still removed replication - graph plugin - repnotify without a function
    name; from reading only (6.9, check Y9-13)
  - [3] a request that begins with "[", "/" or "<" started no task in the overlay - `activity_event` - its
    actions went to the task before it (a pasted log line, a slash command); only the agent program's own
    notices are left out now (6.8, checks Z-5g, Z-5h, Z-6a)
  - [3] the overlay never noticed an interrupt or an error of the agent - `Feed.view` - the last action stayed
    and the task's timer counted on for hours; silence now shows as "No news since ..." and the timers stand
    (6.8, check Z-6d)
  - [3] two sessions in one project were mixed in the overlay - `Feed` - one session's actions stood under the
    other's request; each session has its own tasks now (6.8, `Board`, checks Z-6b, Z-5i)
  - [3] an agent without hook lines showed "No agent is working" in the overlay - `Feed.view` - its own status
    lines were not the headline and the Actions box stayed empty (6.8, check Z-6e)
  - [2] a second session's request cut in two a task whose question waited over 20 minutes - `_log_at_rest`
    (7.1, check U71-6b)
  - [2] a folder copy onto an existing snapshot folder was allowed - `classify_path` (`_STAMP_DIR_RX`) (7.1,
    check H71-8)
  - [2] a size of 200% ran off a small screen, and dates showed no year - `fit_size`, `stamp` (7.1, checks
    A71-15, A71-16)
  - [2] `--list-agents` failed outside a project - `cli.py` (7.1, check B71-20)
  - [2] an uninstall before the first Perforce submit printed a `p4 delete` failure - `vcs.py` (7.1, check
    B71-26)
  - [2] startup detection: two project files with `--yes`, odd descriptor content, a path as
    `EngineAssociation`, a typo in `--engine` on a re-run, Subversion - `detect.py`, `cli.py` (7.1, checks
    B71-50 to B71-54)
  - [2] with two sessions "delete all of it" deleted the other session's running task - `_cut_index` - and a cut
    could split a task (6.9, check Y9-16)
  - [2] the command line and the window counted tasks differently - `_task_starts` - a date could delete a newer
    task or split one (6.9, check Y9-15)
  - [2] the README said agents are told to leave the history alone - README - no agent text says it; the hooks
    keep them out (6.9)
  - [2] an idle overlay drew four times a second - `Overlay.tick` - about 4% of a core with two months of history,
    more with a larger one; now once a second (6.9, check Y9-20)
  - [2] a delete from the overlay's menu that failed said nothing - `Overlay.clear_history` - the human did not
    know it had failed (6.9, check Y9-20)
  - [2] a task undo could put back the previous task's snapshot - `_backup_restore_task` - one taken in the second
    the task began, before it, counted as the task's; the times are compared to the millisecond now (7.0, check
    Y70-1)
  - [2] a task undo could put back an earlier undo's safety snapshot - `_backup_restore_task` - one taken in the
    second the task began counted as the file's first snapshot; integration check "task undo refuses a file
    changed before its first snapshot" failed now and then (6.9, check Y9-3b)
  - [2] one line of the log that could not be read stopped the overlay - `Overlay.tick`, `Feed.add` - the window
    did not open or froze; a round that goes wrong is noted and the next comes (6.8, checks Z-6g, Z-8d)
  - [2] a double click on a task's row, "Back to now" or an icon switched the view - `Overlay._double` - the
    overlay shrank to its small view (6.8, check Z-8c)
  - [2] an idle overlay showed a click a quarter of a second late - `Overlay.tick` - it drew four times a
    second; a click and the wheel draw at once now (6.8, checks Y-6a, Z-8d)
  - [2] the plan of the last request stood under the next request in the overlay - `Feed._new_task` - an
    unfinished list went on; the owner asked for it to be cleared (6.8, checks W-6b, Z-6f)
  - [2] a request made while the last one still ran took over its actions in the overlay - `Feed.add` - they
    went on under the new request's name; every request is a task of its own now (6.7, check Y-4)
  - [1] `uak overlay --text` printed bare "list" and "task" rows - `activity_text` - wording only (6.8, check
    Z-5j). No other bug of a shipped release was fixed since 6.2.
- **Open bugs:** kept in their own file, `OPEN_BUGS.md` next to this one (in the tree:
  `tree/content/kit/OPEN_BUGS.md`), as a severity list. A bug that is fixed moves from there to "Fixed" above.
- **Questions for the owner:** none open (the owner answered or left every question of the 6.0 report: see
  above).
- **Not tested:** everything under "Known limits". 9.4: the crash fixes on a real Windows PC (the crash was not
  reproduced; app.log should say what happens next time). 9.3: the frameless window on a real Windows 10 and 11 (its
  taskbar button and Alt+Tab, minimizing and bringing it back, keyboard focus in setup's questions, the edge at 150 and
  200 percent). 9.2: the taskbar preview on a real Windows 10 and 11 (DWM asking
  for the picture, the wrapped window procedure, GDI's text, the picture's size at 150 and 200 percent) and the
  hints on a real Windows screen. 9.1: the merged row and the collapsed view on a real Windows
  screen (the strip laid over the overlay's top bar, at 150 and 200 percent). 9.0: the installer and the app on a real Windows 10 and 11
  (install, the shortcuts, uninstall, SmartScreen, UE AgentKit.exe starting runtime\pythonw.exe, the app's window,
  its taskbar button, pinning, the shortcuts' program id, `frame_margins` and snapping with a frame, the tab opening
  from a real agent's session start, setup's page with real questions on Windows); Unreal's settings files on a
  real Mac (their place is from the engine's source; one forum post shows a Mac folder too, which is read); a
  project of a source-built engine (its EditorSettings.ini under the engine is not read). 8.3: "–" and the taskbar button on a real Windows PC after the
  fix (the posted SC_MINIMIZE, Tk's loop handling it); a snapped window against the edges of a real Windows screen
  and taskbar (whether Windows 11 rounds this frameless window's corners was not looked at). 8.2: on a real Windows 10 and 11: the window's own icon on its
  taskbar button (the process's program id before Tk, WM_SETICON), a click on the button minimizing and bringing back
  the frameless window (WS_MINIMIZEBOX), "–" minimizing it with ShowWindow and Tk following (the window is never
  minimized without its button), Windows+M and Windows+D. 8.1: the taskbar button on a real Windows 10 and 11 (the badge, the bar, the flash, AddTab on a frameless window, the per-window program id and its group, a minimized window's button and the button after restoring, Explorer restarting, the taskbar's small-icon mode, where Windows ignores badges), the replay's scrubbing on a real Windows screen (tested with a real drag on X11). 8.0: the strip's dot on a real Windows taskbar next to the real clock-area icon (the pictures used a stand-in taskbar; the picture read back from Tk is identical to the icon's). 7.991: the strip on a real Windows 10 and 11 taskbar (its place left of the clock area, TrayNotifyWnd on Windows 11, staying above the taskbar, DPI, several screens: it goes on the main taskbar only); the pictures were made with a stand-in taskbar. 7.99: a real Claude Code session on a newer model with the step tools turned on by the setting; which lines Claude Code sends when an approval clears the context (the docs do not say; both ways are handled); deleting a task while the window is open on Windows (the log is rewritten in one step, as by "Delete history"). 7.98: the hook inputs of Gemini CLI's `write_todos`, Copilot's `manage_todo_list` and Cursor's `todo_write` with real agents (shapes from their documentation; Cursor's hooks may not see that tool at all); the plan formats of real Claude Code plans beyond the ones tested; the replay at 20x on a slow Windows PC. 7.97: the "Clean up" box in a real Windows window (the message box's width for long lines); whether a Director passes the weekly `Cleanup:` line on to the human. 7.96: a real Claude Code session running `/uak-cleanup` (the question form, the brief, the Housekeeper's merging of real notes); Claude Code's memory folder name on a real Windows PC (the path with every non-letter, non-digit as `-`, from Claude Code's docs and observed folder names); the Housekeeper in agents whose hooks do not name the subagent (there only its playbook holds it). 7.95: the team box with a real agent's many helpers on a real Windows
  screen (the tests and the virtual screen used made-up teams of 9 to 29). 7.94: Claude Code's scratchpad path on a real Windows PC (the
  docs say `<temp>\claude\`; both claude and claude-* are allowed); whether agents follow the new scratch-folder
  line instead of Claude Code's own instruction to use its scratchpad (both are fine now). 7.93: the taskbar icon on a real Windows PC (the Win32 calls
  through ctypes, its menu, the notifications, Explorer restarting, how Windows 11 puts a new icon in the hidden
  part of the notification area first); the size at 150 and 200 percent on a real Windows screen and on two screens
  with different scaling (the scaling is the main screen's); the minimized window's name in a Mac's dock. 7.92: the setup window on a real Windows PC (the console window
  hidden and shown again, high-DPI screens, Windows Terminal as the default terminal, where the console may stay
  visible behind the window) and on macOS; whether Unreal's bundled Python has tkinter (without it the console asks,
  as before); the workspace search with a real Perforce server (the fake p4 prints the fields of p4's documentation;
  a workspace with a Host field of another computer is skipped). 7.91: the Notification hook and the question rules with a real Claude Code (the hook fields come from the documentation); the editor descriptions with Epic's real toolsets (their tool names and argument names vary between engine versions; an unknown tool says "Using the editor tool <name>"); the replay of a long real task on Windows. 7.9: the bar's grip, the resize arrow, the corner pulled up and the three-step arrows on a real Windows or Mac screen (a virtual Linux screen was used); how the narrow grip feels with a real mouse; plan mode in a real Claude Code (the hook calls were made from the documentation's fields); Gemini CLI's plan mode gets "Writing the plan" but no planned report from the hooks. 7.8: a real agent writing the report through `uak report` (Claude Code, Cursor, Copilot, Gemini CLI, any other); the PowerShell way of handing it over on a real Windows PC; the bar view on a real Windows or Mac screen. 7.7: the new hook lines in a real Cursor, Copilot or Gemini CLI (their field names come from the documentation and vendor examples); that agents run `uak touched --summary --for report` as the skill asks. 7.6: the groups with a real agent's log on Windows (the made-up logs of the tests and the virtual screen were used); how the wheel feels on a real Windows mouse. 7.5: that a real Claude Code desktop app, after the visual, now gets
  one short line and no second list (the skill's words were changed; the agent was not run against the real host);
  folding and the preview on a real Windows or Mac screen. 7.4: the smooth shapes, the still picture and the solid
  pictures of the moving parts on a real Windows or Mac screen, and the CPU and memory there (Linux only; the Tk
  calls used are the same on every system). 7.3: the pictures on a real Windows or Mac screen (Tk blends a
  picture's see-through glow with the window itself; checked on Linux only), and the CPU and memory there. 7.2: the new look on a real Windows or Mac screen (Tk draws the
  canvas without smoothing on Windows and X11, so round shapes and diagonal lines have hard edges there; on a Mac
  they are smooth); the slanted font of the why on Windows (`ifont` falls back to the plain one where Tk has none).
  7.1: nothing on Windows or a Mac. That is: that no command
  window opens any more (`window_flags`, the window's `console_python`: built from how Windows starts console
  programs, checked with made-up paths), the minimize button (tried on Linux under a small stand-in window
  manager without frames; on Windows a short flash of a framed bar is expected), the tooltips with "Fade under
  the cursor" on Windows (`PassThrough`), `screen_box` (the monitor's work area through ctypes), the hard-link
  count for `mklink /H`, the Windows hook-line forms. Real Perforce (a stand-in only), real agent programs
  (that Claude Code takes the hook's "allow" for a read-only role's Python without its own question rests on its
  documentation), a real Gemini CLI, a real editor (the bridge's new log reading was run against a made-up log
  file, `uak test` against a stand-in editor). That Unreal reads a path in `EngineAssociation` relative to the
  project file is from memory of its source. The owner's suggestion 5 (try the kit once on a real Windows PC)
  is open: no computer was connected. 6.9: `uak.cmd` and the short path on Windows (read and
  reasoned only); the graph plugin's change in a real editor; Copilot's real `apply_patch` input (both shapes
  its documentation allows are judged); the real argument names of Serena's, JetBrains' and other file servers'
  tools in a live session (taken from their documentation; any name holding file, path, source, target or
  destination is read); the window restart on Windows or a Mac. 6.8: the fast start, the History menu and the question before
  deleting on Windows or a Mac; the kept file beside an antivirus program that holds new files for a moment; that
  Claude Code runs the lines of the file it names in `CLAUDE_ENV_FILE` before each shell command of the session
  (from its documentation; here the hook only wrote the line); two real sessions at once (the hook inputs were
  Claude Code's shapes with two session ids); what Claude Code hands the request hook for one of its built-in
  slash commands (its documentation says a custom command arrives as typed and says nothing of the built-in
  ones; if they never arrive, nothing shows for them, which is right). 6.3: the overlay window on a real Windows or Mac screen; the
  Windows way of letting clicks through the faded window (`PassThrough`, `ctypes`; the X11 way was run with a
  simulated mouse); whether Unreal's own Python has tkinter; Claude Code's background hook lines in a real session;
  the overlay with any real agent program (the hook inputs were Claude Code's shapes, fed by the tests). 6.1: that a Claude Code subagent the Director starts gets
  only the allowed servers' tools (tried only as the main agent with `--agent`, no model reached), and whether its
  ToolSearch can load a tool outside the role's `tools` list; Copilot's and Gemini CLI's `<server>/*` and
  `mcp_<server>_*` entries in a live session (from their documentation and Gemini CLI's source), and whether a user-level
  or extension server of the same name replaces the project's there; Kiro's and Devin's documentation (refused);
  VS Code's `${input:..}` syntax (its documentation was refused; taken from the checkers' reports).
  From 6.0: The last round's setup side (setup's notes, `setup --doctor`,
  `uak doctor`, the texts) was checked a second time only for Claude Code's hooks switch. The hook's
  12-second limit uses a timer on Windows; it was not tried there. The texts part of the second build was checked by generating
  projects for every agent and reading the files, not in the agent programs themselves. Nothing of 6.0 ran on real Windows, in a real Antigravity (App,
  IDE or agy), in a real Gemini CLI, in a real Unreal Editor (5.8 or 5.9), in the Unreal Assistant panel or against
  Epic's real MCP proxy, and no model was called. The re-check ran the hook lines of all five agents from 46 odd folder names the way each agent
  runs them, and about 31,000 hook inputs through the old and the new hook (the answers that changed are the fixes).
  Tried with the real Claude Code 2.1.323 and 2.1.325 on Linux only (started
  with `claude -p`, no model reached): the agent files with the `tools` line load; the session-start hook runs in
  the workspace and next to the `.uproject`, and not in `Source/` with shared files; the local-files line finds the
  launcher from `Source/`; `"${CLAUDE_PROJECT_DIR}"` in a hook line is expanded by `sh`, not pasted as text. Not
  confirmed: the JSON Epic's proxy installer writes (read loosely); that a `tools` list keeps a subagent from MCP
  tools in a live session, and that single MCP tool names work in it (if not, the role gets no editor tool, the
  safe side); what `execute_tool_script` can do on stock 5.8; the 5.9 tools' argument names and toolset names;
  everything about Antigravity's hooks that "Known limits" lists; the Windows hook lines of Gemini CLI and
  Antigravity (read as text only); that Claude Code writes its plan and memory files where its documentation says
  (no live Plan Mode was watched); the PowerShell readings of the hook (`Start-Process`, the call operator), which
  read the command text only. Hook answers for MCP calls exist on Claude Code and Antigravity only: Copilot's,
  Cursor's and Gemini CLI's hook lines do not send MCP calls, so strict delegation on the editor link holds on
  Claude Code alone.
