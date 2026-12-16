# UE AgentKit: open bugs

The bugs known to be in the kit as it is released, as a severity list, highest first. Each entry is one bug:

`[severity] short title - where - what goes wrong for the person using the kit`

The scale (1 cosmetic to 5 critical) and the rules for rating are in `MAINTAINING.md`, "Reporting bugs: severity
1-5". The rest of the handoff note (what changed, what was fixed, what is not tested) is in `MAINTAINING.md`,
"Current state".

Keeping this file up to date (in the tree: `tree/content/kit/OPEN_BUGS.md`):
- A new bug goes in its place by severity, with "(found in <version>)" or where it came from at its end when that
  helps.
- A fixed bug leaves this file and goes under "Fixed" in `MAINTAINING.md`, "Current state", with the version and
  the check that covers it.
- When nothing is open, the list is the two words "none known".

## Open bugs
- [3] the project's rules can still be changed by a program the hook cannot read - the hook (`named_decisions`),
  the app's folder (`rules/`) - a script file an agent wrote and then runs, or any program whose writes the hook
  cannot see, can write the app's accepted copy of the rules or AgentKit's own program, and so loosen the rules. Since 10.3
  nothing that changes only the project's files loosens them, every form of command the hook can read is refused,
  and a change shows in `uak doctor` and on the page; no hook can read every program (review of 10.2)
- [3] the overlay window was never seen on a real Windows or Mac screen - `overlay.py` - fonts, screen scaling and
  the frameless window can look or behave differently there; it was built and photographed on Linux with a virtual
  screen
- [3] "Fade under the cursor" was never run on Windows - `overlay.py` (`PassThrough`) - the clicks may not pass
  through the faded window there, or the top bar may not take its click; on Linux (X11) it was run with a
  simulated mouse, and on a Mac the window fades as a whole and takes every click
- [3] the overlay needs a Python with tkinter, and whether Unreal's own Python has it is not known -
  `overlay_python` - without one the window cannot open; `uak overlay --status`, `uak doctor` and the note say so,
  and `uak overlay --text` works everywhere
- [3] Antigravity's specialists and folder rules were never tried there - `.agents/agents`, `.agents/rules` - a
  specialist may hang or be unable to edit. Every specialist has an explicit `tools` list of documented names
  (Google's three texts disagree on what an agent without one may do), and the folder rules are glob rule files;
  both rest on Google's documentation only. The README has the fallback (four tool names, a custom adapter). Was a
  4 while the specialists had no list
- [3] shared Claude hook lines need Git for Windows - `.claude/settings.json` - without it Claude Code blocks
  every edit of that teammate (as in 5.8). Claude Code's documentation gives no line that runs in `sh` and in
  PowerShell, and none could be proved without a Windows PC; setup, doctor and the docs say so, and local files
  avoid it
- [3] shared Gemini CLI and Antigravity hook lines do not run on Windows - their hook files - those teammates have
  no hooks (setup, doctor and the docs say so; local files get lines for those shells)
- [3] Claude Code started in another folder still has no hooks - Claude settings - only the text tells it to stop:
  below the project folder (in `Source/`, say) with shared files, above the workspace, or wherever the Unreal
  Assistant panel starts it (Epic does not say). Unsure between 2 and 3, rated 3: no wall if it does not
- [3] read-only roles of other agents may keep the editor's MCP tools - Cursor, OpenCode, Kilo, Augment, Junie
  files - nothing technical stands between a reviewer and an editor write there: their read-only switch is a flag,
  a denylist that names one server, or a tool list of which nobody knows whether it holds MCP tools back (not
  confirmed either way). Setup, `uak doctor` and the Kit Doctor say so where Epic's proxy is in such an agent's
  MCP file, and the role's own file tells it to change nothing through the editor
- [3] an allowed MCP server changed later to point at the editor is not caught at call time in GitHub Copilot and
  Gemini CLI - their read-only role files (`--readonly-mcp`) - no hook of theirs sees MCP calls, so until setup
  runs again the code reviewer and Kit Doctor there could reach the editor through it. It needs the owner's own
  change to an MCP file (where hooks are installed, they ask before an agent changes one); setup's note and the
  README say to run setup again after such a change, and `uak doctor` warns (line `read-only MCP`). Unsure between
  2 and 3, rated 3
- [3] the 7.1 fixes for Windows were not run on Windows - `overlay.py`, `uak.py` (`window_flags`) - that no
  terminal window flashes any more, that the Minimize button puts the window into the taskbar and brings it back,
  and the tooltips with "Fade under the cursor" rest on reasoning and on Linux runs (found in 7.1)
- [2] the Housekeeper's shell deletes skip the owner's lists - `_decide_housekeeper` - its `rm` of a file in its own
  area (a leftover `*.agentkit-new`, a scratch file) is allowed also where a never-touch entry names it; its edit
  tool is refused there (review of 10.2)
- [2] with the Project rules page open, the arrow keys and Enter act on the hidden list of projects - `app.py`
  (`ProjectList` keeps the keyboard) - another project gets picked or opened (review of 10.2)
- [2] every click on the Project rules page builds the page again - `RulesPage.fill` - text half typed in another
  line is lost and the keyboard leaves the line; slow with hundreds of entries (review of 10.2)
- [2] the Project rules page does not show what the hook leaves out of a hand-edited `hooks.json` - `hookrules.py`
  (`lists_of`) - an entry that is too long or no text is not shown and is dropped at the next Add; `uak doctor`
  names it (review of 10.2)
- [2] a project folder moved while its Project rules page is open - `hookrules._write` - Add makes the old folder
  again and says "Saved" (review of 10.2)
- [2] "Open a project's overlay by itself: off" does not hold for a project still on 10.1 - `app.py` (`_request`)
  - its hook sends a request the app cannot tell from the owner's own; the new-user help still says "opens by
  itself"; tabs from the last run open again at the app's start (review of 10.2)
- [2] on Linux and macOS a switch file in another letter case (`Binary-Assets.json`) is Off on the page and on for
  the hook - `hook_rule_states`, `read_switches` (review of 10.2)
- [2] some tests of 10.2 call the page's functions and not its buttons, and two only look at the source text -
  `test_90_app.py` P102-*, `test_60.py` H102-2 (review of 10.2)
- [2] an allowed MCP entry that reaches the editor through a name only the owner's network knows is not seen -
  `uak.py` `readonly_mcp_entry_problem` (`--readonly-mcp`) - a company DNS name or a router name that leads back
  to the PC passes as a remote server. In Claude Code the hook still denies the editor's own tool names on it; in
  Copilot and Gemini CLI nothing does. It needs the owner to name such an entry
- [2] a tool of an allowed server that reads by its name can still change something through its arguments - `uak
  hook` (`readonly_mcp_reads`, `--readonly-mcp`) - a `query` tool that takes any SQL passes for the code reviewer
  and the Kit Doctor without a question; the hook reads tool names, not what a server does with the arguments.
  Their text says read only, and the owner chose the server
- [2] file names from a pipe or from `find` are not judged - `uak hook` (`target_decisions`) - `ls
  .claude/agents/uak-*.md | xargs sed -i ...`, `find ... -exec sed -i ...`, a writer the hook does not know (`perl
  -pi`, `gsed -i`, `rsync`) or a relative wildcard after `cd` to a folder the hook cannot work out (`cd $(dirname
  x)`) can still change a generated role file unasked, and the strict Director's source files (a wildcard, a loop
  and a variable are judged now), and so can a loop over a search of the whole project (`for f in $(grep -rl Foo
  .); do sed -i ...`), which is everyday work and must pass. The hook still knows the read-only roles from
  `project.json` unless that file is changed the same way
- [2] a push, a submit or a delete that an agent hides on purpose is not asked about - `uak hook`
  (`vcs_ask_anywhere`) - a program name built from pieces or broken by a backslash (`g\it push`), escaped quotes
  outside quotes (`eval git -C \"my repo\" push`), a verb put together from variables, text decoded and piped into
  a shell. Nobody writes these by accident; the plain and the usual forms are asked about
- [2] a write behind a wrapper program the hook does not know is not judged - `uak hook` (`_WRAPPERS`) - `watch rm
  FILE`, `busybox sed -i ...`, `flock LOCK cp A B` (the read-only roles are asked about every unknown program, so
  this is about the Director and the specialists)
- [2] a read-only role can run a program through a variable in front of a read command - `uak hook`
  (`_readonly_segment`) - `GIT_EXTERNAL_DIFF=x git diff`, `PAGER=x git log` pass as reads; `python3 -m json.tool
  IN OUT`, `date -s` and `hostname x` pass too (as in 5.8)
- [2] PowerShell text behind a block comment or inside `@{ }` is not read - `uak hook` (`shell_segments`) -
  `Get-Date <# c #>; Set-Content Content/X.uasset 1` passes for the main agent, and a read-only role can hide a
  command the same way (as in 5.8; only an agent that does it on purpose)
- [2] Claude Code runs every hook line twice with local files and the game in a subfolder - Claude settings -
  started in the game's folder inside a git repository, Claude Code 2.1.325 loads the repository root's
  `.claude/settings.local.json` and the game folder's copy, so each call is checked twice (twice the wait; the
  answers are the same, and the touched-files log keeps one entry). With shared files it loads one. A fix needs
  another way to give the game folder its hooks; not tried
- [2] a hook switch outside the project is seen for Claude Code's user file only - `generate.py`, `uak.py` -
  Gemini CLI's own `~/.gemini/settings.json`, a managed policy or `--settings` of Claude Code, and the Hooks
  switch in the Antigravity App can switch the hooks off while setup and `uak doctor` say "installed"
- [2] `--timeout` is not kept when the editor's answer comes in small pieces - `uak.py` `McpClient` - `uak py
  --live`, `uak console`, `uak test` and `uak doctor` wait as long as single bytes keep coming (a silent editor
  and a keep-alive stream do end at `--timeout`). Whether a real editor answers like this is not known
- [2] another program on the editor's port that answers 404 or 500 gives an unclear message - `uak.py` `McpClient`
  - "no JSON-RPC response ... (HTTP 404)" with no hint; a JSON answer whose result or error is plain text ends in
  a Python error listing and a false kit problem (a web page with 200, an empty answer and bad JSON are handled)
- [2] a settings file the system will not let setup write stops the run half-way - `cli.py`, `writer.py` - on a
  first run Claude Code's hook lines are then written before `AgentKit/tools/uak`, so Claude Code blocks every
  call until the file is fixed and setup runs again (a file with the read-only bit is fine; this needs a file
  owned by someone else or locked by a program). The message names the file, not in plain words
- [2] Cursor's own plan files may be denied - `uak hook` - a write to `~/.cursor/plans/` is outside the project;
  not known whether Cursor writes its plans through a tool the hook sees (Claude Code's, Gemini CLI's and
  Antigravity's own folders pass now)
- [2] Claude Code's plan and memory files are still asked about when their folders are links - `uak hook`
  (`own_data_dirs`) - with `~/.claude/plans`, `~/.claude/projects` or `~/.claude/jobs` as a link to another disk,
  or `plansDirectory` set to another place, every plan and memory write asks; `~/.claude` itself as a link works
- [2] switching an MCP plugin back on in the `.uproject` is not always asked about - `uak hook`
  (`uproject_mcp_edit`) - an Edit whose text is only `"Enabled": false` to `"Enabled": true` does not hold the
  plugin's name, so the hook cannot tell which plugin it is
- [2] every tool call in Antigravity waits for the hook - `.agents/hooks.json` - before and after each call, reads
  included; since 6.8 about 70 ms each on Linux (it was a quarter of a second)
- [2] every MCP call in Claude Code waits for the hook - `.claude/settings.json` (`mcp__.*`) - a call to any MCP
  server takes that much longer (6.8: about 70 ms), the price of a wall that does not depend on the server's name
- [2] large mixed setups lose the specialists' one-line descriptions - root `AGENTS.md` size limit - with six
  agents, or strict delegation on top, the list falls back to names (Claude alone and the usual sets keep them)
- [2] Antigravity does not load a module's own `AGENTS.md` - `Source/<Module>/AGENTS.md` - the agent must read it
  itself, as the root `AGENTS.md` tells it; the folder rules have rule files now, the module files have none
- [2] `.agentkit-new` is written when the kit's text did not change - `writer.py` - every generated file the owner
  edited gets that copy on every run, also when AgentKit's own text for it is the same as before, and `uak doctor`
  lists it (its line no longer says "newer"). Not changed: it touches the rule that user edits are kept (from 5.0
  or earlier)
- [2] a few harmless commands are asked about - `uak hook` - a read-only role gets a needless question for `$u =
  "...uak.cmd"; & $u doctor`, `awk 'NR>=10 && NR<=20'`, `diff <(...)` or a read behind `timeout`; since 7.1 also
  any version control command the kit does not know to be harmless (that is the rule now: tell the maintainer
  which one, and it goes on the list)
- [2] a shell write elsewhere outside the project is not asked about - `uak hook` (`classify_path`, `shell=True`)
  - another folder of the home folder, another drive, PowerShell's `$PROFILE` variable: agents keep scratch files
  outside the project, and the hook cannot tell the two apart (6.2 asks for the places `outside_guarded` names)
- [2] `all` at the read-only MCP question is saved as a server named "all" - `wizard.ask_readonly_mcp` - the note
  then says the name is in no MCP file
- [2] one setup question says "committed for the whole team" without version control - `wizard.py` - wording of
  the editor-plugin question in a project with no version control
- [2] Ctrl-C in the middle of setup can leave hook lines without the tools they call - `writer.py` - the message
  is only "Cancelled"; running setup again repairs it, and nothing says so
- [2] the hook asks about a few harmless git commands - `_VCS_ASK_RULES` - `git clean -n`, `git restore --staged`,
  `git rm --cached` of a log file
- [2] a `.vscode/mcp.json` with comments is skipped with only a "?" line - setup's Changes list - no note, and the
  doctor's hint says to re-run setup, which skips it again (seen in the 6.1 check, not tried again)
- [2] as root with shared Perforce files a read-only file is rewritten without `p4 edit` - `util.make_writable`
  (`os.access`) - seen in the 6.1 check with the fake `p4`, not tried again
- [2] Claude Code's background hook lines were not tried in a real session - `adapters.py` (`"async": True`) -
  they rest on its documentation; a Claude Code that does not know the field runs them as blocking lines (about a
  third of a second per action)
- [2] a question can stay on the overlay while the allowed action runs - `note_activity`, `Feed.add` ("after") -
  the hook learns of the yes only when the action has ended
- [2] in Cursor, Copilot, Gemini CLI and Antigravity the overlay shows no reads and searches - their hook lines -
  only edits, commands and editor calls reach `uak hook` there
- [2] the overlay's checklist needs Claude Code - `activity_event` - no other agent passes its step list to a
  hook, so the part is not drawn there; and the shape of TaskCreate's answer was not seen in a real session (if
  the number is not found, states go to the steps from the top down)
- [2] the overlay's touched-files icon needs Claude Code and was not tried in a real session -
  `touched_list_widget`, `touched_list_text` - that the desktop app's visual tool passes the PreToolUse line with
  its `widget_code`, and that `last_assistant_message` holds the whole last message, rest on the documentation; if
  either is not so, no icon appears and nothing else changes
- [2] the overlay's history was not run on Windows or a Mac - `overlay.py` (`_wheel`, `_drag_bar`) - Tk reports
  the mouse wheel differently there (`<MouseWheel>` with a delta; the code reads it and the X11 buttons 4 and 5);
  only the X11 form was run, with a simulated mouse. The same holds for the History menu and the question before
  deleting (6.8)
- [2] the fast start was not run on Windows or a Mac - `uak_start.py` - on Windows a kept file that another `uak`
  reads at that moment may not be replaceable, and a log that another program holds open may not move into the
  history; both are caught (the start compiles as before, the log moves at the next task), neither was tried
- [2] the overlay's "No news" is a guess from silence - `Feed.quiet` - an agent that thinks for more than five
  minutes without a tool call gets it too, until its next action; no agent program tells the kit when the human
  interrupts it
- [2] a `uak` command's line can go to the wrong session in the overlay - `session_env` - in a session that was
  open before the update to 6.8, or in an agent program that gives the hook no file for its session's settings,
  `uak now`, `uak build` and `uak test` write lines without a session, and those go to the session in front; with
  one session at a time nothing shows
- [2] the overlay's 6.5 parts were not run on Windows or a Mac - `overlay.py` (`on_screen`, `ask_status`) - the
  check for a place that is on no screen, and the background check for the editor's state (started so that no
  command window should flash up on Windows), were run on Linux only
- [2] `make >& file` is not seen as a write - `uak hook` (shell parser) - into an asset or `python.txt` (bug check
  of 6.8)
- [2] `cd "$CLAUDE_PROJECT_DIR/Source"` and then a write passes for the strict Director - `uak hook` (folder
  tracking) - a `cd` to a folder named through a variable the line does not set is not followed (bug check of 6.8;
  the other half, plain file names after `cd AgentKit/tools`, is fixed in 7.1)
- [2] agents may overwrite the setup launchers `AgentKit/agentkit` and `agentkit.cmd` - `classify_path` (bug check
  of 6.8)
- [2] harmless commands refused - `uak hook` - the code reviewer's `git branch --contains`, `git config user.name`
  and `uak overlay --text`; a specialist's `rm -rf Intermediate/Build`, a `.dll` under
  `Plugins/<Name>/.../ThirdParty/`, a source file in a folder named `Saved` inside `Source/` (bug checks of 6.8
  and 7.0)
- [2] many `uak handoff --open` at once lose items (9 of 30 kept), `uak problems --add` (`uak report --add` until 7.7) gives duplicate numbers - no
  lock around the files (bug check of 6.8)
- [2] moving or renaming the project loses every snapshot - `uak backup` (index lines hold full paths) (bug check
  of 6.8)
- [2] restoring a deleted script drops its "can run" bit - `uak backup` (`copyfile`) (bug check of 6.8)
- [2] uninstall does not put files back byte for byte - setup - a line break at the end, blank lines dropped, JSON
  reformatted, Cursor's `"version"` line can go (bug check of 6.8)
- [2] `--overwrite` leaves an old `.agentkit-new` copy - setup - doctor keeps warning, uninstall leaves it (bug
  check of 6.8)
- [2] an edited `uak_main.py` (`uak.py` before 6.8) is kept on update - setup - the project runs the old program
  while setup reports the new version (bug check of 6.8)
- [2] `AgentKit` as a link to a folder outside the project - setup - "Done" with 44 files refused, and the hook
  lines point at a missing program (bug check of 6.8)
- [2] a typo in `--agents` (`cusor`) only warns - setup - it goes on without that agent (bug check of 6.8)
- [2] `--json` output is not JSON for many commands - `uak` - `build` (also `--background`), `report`, `start`
  without a name, `gen-project-files`, `clangdb`, `package`, `server`, `editor`, `clients`, `touched --new-task`
  and `--clear`, and the engine commands with `--dry-run` (bug checks of 6.8 and 7.0)
- [2] with `AgentKit/.local` not writable several commands end in a Python error listing; `uak start` says nothing
  while the task is not started - `uak` (bug check of 6.8)
- [2] a background job whose runner was killed shows "running" for ever - `uak jobs` (bug check of 6.8)
- [2] `--dry-run` messages say the work was done ("cleared", "Filed item 1") - `uak` (bug check of 6.8)
- [2] the editor bridge gives no answer or a wrong error for some malformed requests - bridge plugin; from reading
  and a stand-in only (bug check of 6.8)
- [2] graph edits can be partly applied while the answer is only an error, and a function's entry node can be
  deleted - graph plugin, bridge; from reading only (bug check of 6.8)
- [2] two projects' overlay windows open in the same spot, one hiding the other - `overlay.py` (bug check of 6.8)
- [2] QUICKSTART and setup's last lines name `AgentKit/agentkit.cmd` where macOS and Linux need
  `AgentKit/agentkit` - docs, setup - "Preview first with `AgentKit/agentkit.cmd --dry-run`", the "Re-run" line
  and the note on Windows commands (bug checks of 6.8 and 7.0)
- [2] QUICKSTART says uninstall keeps "backups", but `uak backup` snapshots go with `AgentKit/.local/` - docs (bug
  check of 6.8)
- [2] four test checks fail on Python 3.8 - `tools/` - two expect a crash 3.8 handles, one compares bytes too
  strictly, one is a one-second timing edge; a maintainer on 3.8 cannot ship (bug check of 6.8)
- [2] a custom rule with the id of a built-in one replaces its text, and setup does not name it - setup -
  `AgentKit/custom/rules/agent-safety.md` changes what the agents read; the hooks stay as they are (found in 7.1)
- [2] `AgentKit/custom/README.md` is written once - setup - a project set up before 7.1 keeps the old text,
  without "Who may change what here" (found in 7.1)
- [2] a custom adapter with a new id that writes into a built-in agent's hook file is not named by setup - setup
  (`replaced_builtins`) - the hook asks before an agent writes any adapter, so only a person can put one there
  (found in 7.1)
- [2] Gemini CLI whose shared settings file has comments or broken JSON gets no guide line - setup - only the hint
  to add it by hand (found in 7.1)
- [2] a `CLAUDE.md` that is a link to a file outside the project gets only a "NOT written" note - setup - no
  fallback as for `AGENTS.md` (found in 7.1)
- [2] a damaged `AgentKit/manifest.json` stops an uninstall - setup - the message says to restore or delete the
  file; after deleting it the uninstall works (found in 7.1)
- [2] a few commands that look like reads can write - `uak hook` - a read-only role's `sort -o FILE`, `uniq IN
  OUT` and `xxd -r - FILE` pass; for the main agent `p4 print -o`, `git show --output`, `xxd -r` and `sort -o`
  into an asset are not judged (bug check of 7.0)
- [2] engine files are not protected from shell writes on a computer that never ran setup - `uak hook` (the
  engine's place is in `machine.json`) - shared files, a teammate who only synced (bug check of 7.0)
- [2] the task undo can take the wrong first snapshot in the hour the clocks go back - `_backup_restore_task` (it
  sorts by the local time first) (new in 7.0)
- [2] a snapshot just taken can be deleted by the tidy-up it starts - `_new_stamp`, `_prune_backups` - a stamp
  used a second time (`-2`) sorts as text before older ones (bug check of 7.0)
- [2] a damaged `machine.json` reads as "engine missing" with a hint that does not help - `uak` (bug check of 7.0)
- [2] `uak touched --since` takes any text and compares it as text - `uak touched` (bug check of 7.0)
- [2] `uak backup --restore FILE` on a full disk leaves the file half written and ends in a Python error listing -
  `uak backup` (bug check of 7.0)
- [2] `uak backup A B` with B missing snapshots A, ends with exit code 2 and does not say that A was saved - `uak
  backup` (bug check of 7.0)
- [2] nothing cleans `AgentKit/.local/test-reports`, `logs`, `tmp` and `jobs` - `uak` - they grow for as long as
  the project lives (since 7.1 every test run has a folder of its own there) (bug check of 7.0)
- [2] a `project.json` without its answers removes every agent on the next run, and its values are not checked -
  setup (bug check of 7.0)
- [2] `--overwrite` replaces a value the owner set in a shared JSON file without a backup, and the note says it
  was kept - setup (bug check of 7.0)
- [2] a delete of history that fails half-way says it worked - `clear_history` - exit code 0, and tasks can then
  be there twice (bug check of 7.0)
- [2] a project folder moved while the overlay window is open leaves a stuck window that `uak overlay --stop`
  cannot close - `overlay.py` (bug check of 7.0)
- [2] a log line with an unreadable time stops `uak overlay --text` with a Python error and blanks the window -
  `overlay.py`, `uak overlay --text` (bug check of 7.0)
- [2] the overlay window uses about 13% of a core while a question waits - `overlay.py` (it blinks, for up to four
  hours) (bug check of 7.0)
- [2] pasting graph text runs the after-paste step twice - graph plugin (`ImportGraphText`) - from reading only
  (bug check of 7.0)
- [2] a pin's text default is left out of a graph export - graph plugin (`PinToJson`) - from reading only (bug
  check of 7.0)
- [2] the bridge's log tool asks the editor to write out its log from the network thread - bridge
  (`tool_log_tail`) - Unreal calls belong on the game thread; not seen to fail (bug check of 7.0)
- [2] the question for the bridge and the graph plugin reads garbled - setup's wizard - "No = ... and also install
  AgentKitGraph" (bug check of 7.0)
- [2] `uak test --help` gives 3600 s as the time limit; in the open editor a run stops at 1800 - `uak test` (bug
  check of 7.0)
- [2] the replication audit's script step cannot be done by the code reviewer - skill `uak-replication-audit` - it
  has no tool to write the script (bug check of 7.0)
- [2] with the game in a subfolder, concrete paths in the texts lose the project folder after the first list item
  - generated texts (bug check of 7.0)
- [2] with the bridge on UE 5.8 and newer, `AGENTS.md` says editor Python cannot place nodes while other texts
  name Epic's own graph tools - generated texts (bug check of 7.0)
- [2] the reporting rule takes only `Plugins/AgentKitBridge/` for AgentKit's plugin - `reporting.md` (bug check of
  7.0)
- [2] the ignore files hide `Saved/Crashes` and `Saved/Profiling`, which the texts tell agents to read - generated
  ignore files (bug check of 7.0)
- [2] the way out when an Antigravity specialist hangs is only in the kit's README, not in the project - generated
  texts (bug check of 7.0)
- [2] with `UAK_BRIDGE_TOKEN` set, an agent program's own link to the editor does not send the secret - generated
  MCP files - only `uak` commands reach the editor then; the README has the steps for adding the header by hand
  (bug check of 7.0; the missing steps and the doctor's hint are fixed in 7.1)
- [2] `uak test` in an editor that was not restarted since the update to 7.1 can end as "NOT a pass" for a run
  that did pass - `_test_in_editor` - the old bridge skips log lines in a burst, and the kit then cannot tell;
  restart the editor once (found in 7.1)
- [2] a Windows path with backslashes inside `cmd /c "..."` run from a bash tool on Mac or Linux is judged as one
  odd file name - `uak hook` - a PowerShell call is judged right since 7.1 (found in 7.1)
- [1] entries that mean "every file" are taken on the Project rules page - `hookrules.clean_entry` - `?*`, `*/*`
  (only `.`, `*`, `**`, `/`, `*.*` are refused) (review of 10.2)
- [1] older texts in the docs - `QUICKSTART.md`, README "New in 9.6" - "the five agents that have hook lines", "at
  most once a day", the More menu's old entries; a project that was updated keeps its old
  `AgentKit/custom/README.md` (review of 10.2)
- [1] with "Role limits" off the Housekeeper's delete of a leftover setup file is asked about - `_decide_stock`
  (review of 10.2)
- [1] touched-files lists sent before 6.7 are not in the overlay's history - `note_touched_list` - the log carries
  a task's list from 6.7 on; of the older ones only the newest is kept, in `touched-list.json`
- [1] a turn that never ends can be cut in two in the overlay's history - `append_activity`
  (`ACTIVITY_FORCE_BYTES`) - a log that passes 4000 KB moves into the history whatever the line is, so the task on
  hand shows as two tasks
- [1] uninstall removes the overlay's history without a word of its own - `cli.py` (uninstall) - it goes with the
  rest of `AgentKit/.local/`; README says to copy `AgentKit/.local/history/` first
- [1] in agents that report no requests an overlay task is a turn or a session, not a request - `Feed._next_turn`
  - Cursor, Copilot, Gemini CLI and Antigravity send no line when the human asks
- [1] a touched-files list drawn far from the skill's template may lose parts in the overlay's list window -
  `overlay.py` (`parse_list_html`, `parse_list_text`) - text outside the template's parts is shown as plain lines,
  and a part with other class names is not recognised
- [1] `uak doctor` does not read the settings copy in the project folder - `uak.py` `_hook_settings_files` - with
  the game in a subfolder, a copy there that is switched off or has no hook lines is named by setup and `setup
  --doctor` only
- [1] small wording slips - setup's Changes list, `uak touched --summary`, Kit Doctor, version notes - "new
  generated version for review" for an `.agentkit-new` copy; "runs from none recorded"; "(its hooks are not
  installed in this project)" also when they are switched off; the Unreal 5.9 version notes of a Codex-only
  project speak of a hooks line; `uak doctor` names the agent by its id ("claude has NO hooks"); a Gemini CLI
  `"disabled"` list that holds only AgentKit's session-end hook is reported as "switched OFF" (the other hooks
  still run); with Claude Code's pre-tool lines taken out, `uak doctor` says "[ok] hooks installed" next to two
  warnings that name an older setup as the cause; with Epic's proxy as the one connection `AGENTS.md` still says
  `unreal-mcp`
- [1] three `Write(...)` deny lines do nothing - `.claude/settings.json` - Claude Code writes a warning for each
  to its debug log; the `Edit(...)` lines next to them do the work
- [1] `mcpServers` moves to the end of `.gemini/settings.json` - setup - version control shows a change after the
  editor link was switched off and on again; the content is the same
- [1] a `*` in the name of the home folder is read as a wildcard - `uak hook` (`in_own_dirs`) - with a home folder
  named `a*b`, the plans folder of a home named `aXb` would pass too
- [1] a hook input that is no JSON at all is let through - `uak hook` - the call is not judged; no agent sends
  such input, and an integration check pins the behaviour
- [1] a `--readonly-mcp` name that can never be given stays saved - `cli.py` (answers `readonly_mcp`) - `*`,
  `unreal-mcp` or `-docs` stay in `project.json`, and each run repeats its note (which now says how to drop it)
- [1] `uak overlay --status` and doctor say "no Python with tkinter" after one was installed, until `uak overlay`
  runs once - `overlay_python` (cached answer) (bug check of 6.8)
- [1] the delete question says "(0 bytes)" when only part of a file goes - `_overlay_history` (bug check of 6.8)
- [1] a kit problems file says "about None s" - `uak problems` (`uak report` until 7.7) (bug check of 6.8)
- [1] the session-start line says "task: unnamed" while the handoff note names the task - `uak hook session-start`
  (bug check of 6.8)
- [1] an interrupted earlier task's time counts up to the next request - `Feed` (bug check of 6.8)
- [1] in a task of more than 4000 actions the first ones are dropped - `STEPS_MAX` (bug check of 6.8)
- [1] files with odd names in the history folder survive "delete all of it" - `history_files` (bug check of 6.8)
- [1] the README says old projects get flexible delegation on update; they get strict, with a note - README (bug
  check of 6.8)
- [1] the read-only roles' Perforce text tells them to `p4 edit`, which they may not do - role texts (bug check of
  6.8)
- [1] `p4 move` is asked about with a message about submit and delete - `_VCS_ASK_RULES` (bug check of 6.8)
- [1] two different Editor Preferences paths are given for the MCP settings - texts (bug check of 6.8)
- [1] an older README section gives an outdated menu label, and one still says hooks take a quarter second -
  README (bug check of 6.8)
- [1] an agent text says the safety rules live in `tools/uak.py` (since 6.8 in `uak_main.py`) - texts (bug check
  of 6.8)
- [1] no Python version check in `uak.cmd`, and a double-clicked setup with a too old Python closes at once -
  `uak.cmd`, setup's cmd part (bug check of 6.8)
- [1] reaching the project through a folder link loses the fast start - `uak_start.py` (`_key` compares the
  program's place) (bug check of 6.8)
- [1] switching from the small to the full view near the bottom of the screen can push the window below the edge -
  `overlay.py` (as in 7.0)
- [1] a P4CONFIG name set only in the Windows registry with a file name of its own is found only through P4CLIENT,
  P4PORT or `p4 info` - `detect.py` (found in 7.1)
- [1] `uak cl` ends with "check the default changelist list above" when none was printed - `uak cl` (bug check of
  7.0)
- [1] `uak info` lists client and server targets that do not exist - `uak info` (bug check of 7.0)
- [1] wording slips in setup - an uninstall of a project that was never set up, the note for no overlay, a "²" in
  the port listing (bug check of 7.0)
- [1] a deleted task stays on view in the window until another is picked - `overlay.py` (bug check of 7.0)
- [1] the kit and the window still count tasks differently for a few orders of lines - `_task_starts`, `Feed` (bug
  check of 7.0)
- [1] a search action's detail shows the start of the full path - `overlay.py` (bug check of 7.0)
- [1] read-only roles are told to write files or to run `uak now` where they have no tool for it, and the asset
  audit names hooks in projects without them - generated texts (bug check of 7.0)
- [1] roles that were switched off are still named in some texts - generated texts (bug check of 7.0)
- [1] agents without subagents are told the specialists are subagents - generated texts (bug check of 7.0)
- [1] the editor link rule for the bridge says two things about a graph plugin - `ue-editor-link.md` (bug check of
  7.0)
- [1] small slips in the docs - where the custom README says a file goes and what `applies_to` takes; "commit" in
  a Perforce text; setup's `--help` does not list `--extract` (bug check of 7.0)
