---
name: uak-task
description: "Use when you start a new task, continue earlier work, stop for the day or end a session, undo a whole task, need the task's Perforce changelist, or notice that the conversation was summarized: the exact uak start, uak cl, uak handoff and uak backup --restore --task commands, what each one does and what stays the human's decision."
---
# Start, hand off and undo a task

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments. Each one takes `--json` for the data.

## 1. Start a new task
`{{ paths.uak }} start "<task name>"`, once, when a new task begins (the Director runs it). In one step it:
- marks the new task: the task timer{% if hooks %}, `{{ paths.uak }} touched`{% endif %} and `{{ paths.uak }} touched --summary` count from here;
{% if perforce %}
- checks the Perforce login (`p4 login -s`) and creates the task changelist, with the task name as its description (`--no-cl` skips that). The previous task's changelist is removed when it is empty (it says so); one with files stays. If the login has expired it says so and makes no changelist: ask the human to run `p4 login` (agents cannot), then run `{{ paths.uak }} cl "<task name>"`;
{% endif %}
- says whether the editor is open;
- lists the crashes nobody has looked at yet, without marking them seen: run `{{ paths.uak }} logs --crash` and read them before you plan;
- shows the last handoff note's summary and its open items;
- at most once a week, a `Cleanup:` line when the notes or the memory got long or old scratch files piled up: tell the human once that they can type `/uak-cleanup` (the `uak-cleanup` skill); clean nothing unasked{% if graph_plugin %};
- says when the AgentKitGraph plugin's binary is stale or missing{% endif %}.

It reports problems and never fails, so read what it prints.{% if plastic %} It does not check Plastic: run `cm checkconnection` as well.{% elif git %} It does not look at git: `git status --short` shows what was already changed before the task.{% endif %}

Do not run it to continue earlier work: it starts a new task (the timer restarts{% if perforce %} and a new changelist is made{% endif %}). Read the handoff note instead (section {% if perforce %}3{% else %}2{% endif %}). Never use `{{ paths.uak }} touched --clear` to start a task: it deletes the log.

{% if perforce %}
## 2. The task changelist (Perforce)
- `{{ paths.uak }} cl` shows the task changelist (number and description){% if hooks %}, where each file this task edited (from the touched-files log) is open (the task changelist, the default changelist, another changelist, or not opened){% endif %}, and, under a heading of their own, the {% if hooks %}other {% endif %}files in the default changelist: editor-link or `{{ paths.uak }} py` saves of this task, or the human's own work.
  - A task changelist that was submitted or deleted: it says so and forgets it; `{{ paths.uak }} cl "<description>"` makes a new one.
- Check files out into it: `p4 edit -c <N> <file>` before you change a file, `p4 add -c <N> <file>` for a new one. The Director names `<N>` in every brief's Constraints line.
- Scripted editor saves (editor link, `{{ paths.uak }} py`) open files in the default changelist{% if hooks %} and never reach the touched-files log, new and existing assets alike{% endif %}, so `{{ paths.uak }} cl` lists them with the default changelist's other files.
  - `{{ paths.uak }} cl --reopen <file>...` moves the files you name into the task changelist (a depot path such as `//depot/...` works too){% if hooks %}; for task files in the default changelist `{{ paths.uak }} cl` prints the exact command{% endif %}. Name only files this task created, edited or saved, never the human's.
- `{{ paths.uak }} cl "<description>"` creates the task changelist when `{{ paths.uak }} start` could not. If the task already has one, it prints that one (`--new` makes another; rarely needed).
- `p4 reopen` of the task's files and `p4 change` for the task changelist need no yes. Before handing the changelist over, format its description as in `{{ paths.agentkit }}rules/vcs-perforce.md` ("Submission description": brief summary, `What:` bullets, `How verified:` bullets, plain `- ` dashes; never mention agents, AgentKit, roles or the user). Submitting it is the human's: never `p4 submit`{% if hooks %} (the hooks{{ hooks_scope }} ask){% endif %}.
- Not a Perforce workspace, offline (`UAK_OFFLINE=1`), no `p4`, or not logged in (an expired login too): every form of `{{ paths.uak }} cl` says so, changes nothing and exits with code 3.

{% endif %}
## {% if perforce %}3{% else %}2{% endif %}. The handoff note between sessions
`{{ paths.agentkit }}.local/handoff.md` (this machine only, not in version control) tells the next session where the work stands: the task name, start and time spent{% if perforce %}, the task changelist{% endif %}{% if hooks %}, {% if hooks_runs %}specialist runs, {% endif %}the files touched this task, the last version-control commands, the last blocked or asked calls{% endif %}, unread crashes, and the open items.
{% if hooks_some %}
- Hooks are set up only in {{ hooks_hosts }} here: work done in another agent ({{ hooks_none_label }}) is not recorded, so name the files it changed in the open items.
{% endif %}
{% if !hooks %}
- Without hooks nothing records the files the task changed, so the note has no file list: before you stop, name the changed files in the open items, and when you continue, check {% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status --short`{% else %}file timestamps{% endif %} yourself.
{% endif %}
- `{{ paths.uak }} handoff` rewrites the note and prints it. When the human says to continue earlier work, read it first, instead of running `{{ paths.uak }} start`.
- {% if hooks %}The hooks{{ hooks_scope }} rewrite it by themselves when a turn or a session ends. {% endif %}Never edit the file{% if hooks %} (the hooks{{ hooks_scope }} deny it){% endif %}: use the commands below.
- Open items are written by you and stay until removed, also into the next task:
  - `{{ paths.uak }} handoff --open "<what is left, and the next step>"` adds one (name commands in words, such as a Perforce submit, not as command lines{% if hooks %}: the hooks{{ hooks_scope }} read the whole command line{% endif %});
  - `{{ paths.uak }} handoff --done N` removes item N (the number `{{ paths.uak }} handoff` shows);
  - `{{ paths.uak }} handoff --clear-open` removes them all.
- Before you stop for the day, or when the human ends the session, add an open item for each unfinished piece and remove the finished ones.

## {% if perforce %}4{% else %}3{% endif %}. Undo a whole task
`{{ paths.uak }} backup --restore --task` puts every file that has a snapshot from this task (taken since `{{ paths.uak }} start`) back to its earliest snapshot in the task. That is its state before the task only if the snapshot was taken before the task first changed the file.
{% if hooks %}
- A file the touched-files log shows changed before its first snapshot is refused, because that snapshot is not its state before the task{% if hooks_some %} (edits made in agents without hooks, {{ hooks_none_label }}, are not in that log){% endif %}: {% if !perforce, !git, !plastic %}without version control that state is gone, but{% else %}version control is the way back for it (the human's call), and{% endif %} the snapshot can still be restored by hand with `{{ paths.uak }} backup --restore <file> --stamp <stamp>` (the report gives the exact command).
{% else %}
- Without hooks there is no touched-files log, so it cannot tell when a file first changed (it says so): a file snapshotted only after the task first changed it goes back to that later state.
{% endif %}
- It throws away the task's work, so it is the human's decision. Run it with `--dry-run` first (that changes nothing and needs no yes), show the human that list (it starts with the task's name and start time: check it is the task they mean), and run it for real only after their yes{% if hooks %} (the hooks{{ hooks_scope }} ask them before the real run as well){% endif %}.
- It first snapshots the files as they are now and prints that snapshot folder, so the undo can be undone: `{{ paths.uak }} backup --restore <file> --stamp <the folder's name>`.
- The same safety as a single restore: a binary asset is refused while the editor has the project open (ask the human to save and close it; `--force` only on their word), and a read-only file is refused{% if perforce %} (`p4 edit -c <N>` it first){% endif %}.
- Files without a snapshot are left alone: files the task created, or changed without a snapshot. {% if hooks %}The report lists the ones the touched-files log shows{% if hooks_some %} (for unhooked agents, {{ hooks_none_label }}, check {% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status --short`{% else %}file timestamps{% endif %} yourself too){% endif %}; for those{% else %}Without hooks nothing records them, so the report cannot list them: check {% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status --short`{% else %}file timestamps{% endif %} yourself and show the human those files too; for them{% endif %}, version control is the way back{% if !perforce, !git, !plastic %} (this project has none, so they cannot be restored){% endif %}, and that is the human's call.
- Exit code 0: everything was restored; 1: something was refused (the report says what and why).

## {% if perforce %}5{% else %}4{% endif %}. After the conversation was summarized
When earlier messages were replaced by a summary, rules you read at the start may be gone from your context. Re-read `{{ root_guide }}` and `{{ paths.agentkit }}tools/digest.md` (the must-follow rules in a dozen lines) before you go on, then `{{ paths.uak }} handoff` for where the task stands.
