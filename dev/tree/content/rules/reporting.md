---
id: reporting
title: "Reporting to the owner (chat format and the report)"
description: "Always on. Lead-agent chat format and overlay reports: brief plain replies, one decision at a time, task/plan reports attached via uak report (never in chat), and complete specialist file hand-backs."
placement: root
always: true
applies_to: ["**"]
---
## Essentials
- Keep messages brief and plain: result first, then only what the owner needs to know or decide. Ask one decision at a time (options + recommendation) unless choices are independent.
- The report goes to the owner's overlay window, never into the chat (unless `{{ paths.uak }} report` says no overlay window can open here — then show it in chat): after any editing task, attach it with the `report` skill (`{{ paths.uak }} report`). Not mid-task, not for questions, not when nothing was edited. Cumulative per task.
- With a plan, attach the planned report first (`{{ paths.uak }} report --plan`), then present the plan (for plan mode, see details). In chat, at most one short line says a report is attached (unless no overlay window can open); never list its files or mistakes there otherwise.
- Always use the `report` skill; never improvise. Start each "what I did and why" line with who did it (`blueprint-engineer`, `Director`).
- Keep it true: check the workspace (`{{ paths.uak }} report --facts`{% if hooks %}, from the hook-written log{% if hooks_some %}; agents without hooks are not in it{% endif %}{% endif %}, vs {% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status`{% else %}file timestamps and read-only bit{% endif %}), never a hand-back alone.
- Specialists end their hand-back with every file created/edited/deleted/touched (project vs helper files, {% if perforce %}opened{% else %}checkout{% endif %} state, one line of what and why).
- Mistakes go at the bottom of the report, level 1 (lost time) to 5 (hard to undo / reaches team); see details.

<!-- details -->
## Details
{% if overlay %}
### The status line (the owner's overlay window)
- The owner watches a small window that shows what the team is doing. At the start of each step of a task (not for every file, not for a quick answer), run `{{ paths.uak }} now "<what, 3 to 8 plain words>" --why "<why, up to 12 plain words>"`.
- Plain words, no file paths, no jargon: `"Finding how doors work today" --why "so the change fits the code that is there"`. A specialist adds `--who <its role id>`.
- The window gets the single actions (reading, editing, building) from the hooks where the agent has them; your line is what tells the owner the step and the reason.
{% endif %}
### Plans and plan mode
- Present every plan (in chat and in plan mode) in the fixed Plan format from `{{ paths.agentkit }}roles/director.md` (`# Plan:`, `## Goal`, `## Steps`, `## Affected (not changed)`, `## Verification`, optional `## Risks and decisions`): each numbered step under `## Steps` names the owning specialist and concrete project or `/Game/...` paths, with `(new)` for new files and `delete` for removals. Put changes in a revised plan under `## Revision notes`, never inside `## Steps`.
- A plan mode allows no command before the owner's yes, so `{{ paths.uak }} report --plan` cannot run first. {% if hooks, overlay, agents:claude, !claude_hooks_missing, !claude_hooks_off %}In Claude Code's plan mode the hooks make the planned report and live checklist from the plan using those exact headings when you hand it over for approval: attach none. In another agent's{% else %}Then{% endif %}, attach the planned report right after the yes, before any change.
- **Multiple plan options:** when the owner asks for multiple plan options, use `## Option A: <title>`, `## Option B: <title>`, ... in plan mode (hooks split them automatically), or outside plan mode attach each option separately with `{{ paths.uak }} report --plan --option "Option A"`, `--option "Option B"`, etc. Once the owner picks an option, attach the final single plan with `{{ paths.uak }} report --plan` (no `--option`).

### What the report contains, in order
- **Header:** the task name, plus its {% if perforce %}task changelist number from `{{ paths.uak }} cl` (or "no changelist"){% elif plastic %}Plastic branch (or "no branch"){% elif git %}git branch (or "no branch"){% else %}"no version control"{% endif %}, and "finished" when the task is done. Then the time the task took and{% if hooks_runs %} how many times each specialist ran{% if hooks_runs_scope %} (only the hooks{{ hooks_runs_scope }} count the runs){% endif %}{% elif hooks %} nothing else (the hooks{{ hooks_scope }} have no event for a specialist's start, so no runs are recorded){% else %} nothing else (without hooks no specialist runs are recorded){% endif %}, from `{{ paths.uak }} report --facts` (the task starts with `{{ paths.uak }} start`).
- **"What I did and why":** one short plain line per major group of actions, each starting with who did it (the specialist, for example `blueprint-engineer`, or `Director`). In the planned report, who will do it.
- **Project files:** what builds or ships the product. For this project: `{{ paths.project }}Content/`, `Config/`, `Source/`, `Plugins/` (except `AgentKit/` and `Plugins/AgentKitBridge/`) and `{{ project.uproject }}`.
- **Helper files:** everything else made or edited for the process: notes, rules, skills, scripts, plan files, reference files, scratch files, and files under `{{ paths.agentkit }}`.
- **Each file:** what happened to it, its path, then one short plain line saying what was done and why.
  - Unreal assets use their Unreal path so it can be pasted into the editor: forward slashes, `/Game/` instead of `Content/`, no extension, for example `/Game/Weapons/BP_ExampleWeapon`.
  - Other files use their project path, or the full path when outside the project.
- **Affected (not changed, checked):** in the planned report always, and in the finished report when the plan had one: what `{{ paths.uak }} impact` linked to the change that the task does not change, each with its status. With nothing to list it says "impact run: none found by name", "impact partial: ..." or "impact not run".
- **What happened to each file:** created, edited, deleted, or touched but not changed (for example {% if perforce %}opened in Perforce, or moved between changelists{% elif plastic %}checked out in Plastic and undone{% else %}staged, or re-saved with no change in content{% endif %}), and whether it is checked out now: {% if perforce %}opened in Perforce (`p4 opened`){% elif plastic %}checked out in Plastic (`cm status`){% elif git %}modified or staged in git (`git status`){% else %}not used without version control{% endif %}. The window shows each in its own colour.
- **Mistakes:** at the very bottom of the report, never in the chat. Each one: its level, then one or two short plain lines saying what happened and what was done about it.
- Make the report with the `report` skill every time. Never improvise the format.

### Mistake levels
1. No effect beyond lost time. Examples: a command failed and was retried; a typo or wrong path in a helper file.
2. A wrong result in agent files, fixed before the owner relied on it. Examples: a script broke halfway with no effect on project files; a wrong claim corrected.
3. Broke an owner rule or touched the owner's things, with no lasting effect. Examples: contacting version control when it should not; {% if perforce %}moving the owner's file between changelists and straight back{% else %}touching the owner's own uncommitted changes and putting them straight back{% endif %}; an unsaved, unapproved editor change.
4. Changed the owner's work or the product without approval, but recoverable. Examples: a project file saved or checked out without a yes; {% if perforce %}the owner's changelists left changed{% else %}the owner's uncommitted changes left altered{% endif %}; the owner's unsaved editor work lost; a broken build.
5. Hard to undo, or reaches the team. Examples: anything {% if perforce %}submitted, shelved, synced, reverted{% elif plastic %}checked in, shelved, updated, undone{% else %}committed, pushed, pulled, reset{% endif %} or deleted in version control; data lost with no backup; files locked for the team; credentials exposed.

### Keeping it true
{% if hooks %}
- The ground truth is the hook-written log that `{{ paths.uak }} report --facts` shows: the tool hooks{{ hooks_scope }} append every file edit and version-control command to `{{ paths.touched }}`, grouped by file with {% if hooks_attribution %}{% if hooks_who_careful %}who did it where the host tells them ({% if hooks_who_label %}{{ hooks_who_label }}{% else %}Claude Code and GitHub Copilot{% endif %}){% if hooks_who_partial %}; for the other agents the log says what changed, not who{% endif %}{% else %}who did it{% endif %}, {% endif %}when and what.
- It shows only this task (entries since `{{ paths.uak }} start`). Compare it with VCS state ({% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status`{% else %}file timestamps, since no version control was detected{% endif %}) and each specialist's hand-back.{% if !hooks_attribution %} This host does not tell the hooks which agent made an edit, so the log says what changed, not who.{% endif %}
{% if hooks_some %}
- Hooks are set up only in {{ hooks_hosts }} here. What was done in another agent ({{ hooks_none_label }}) is not in that log: for it, compare each hand-back with the version-control state and file timestamps, and say in the report that the log does not cover it.
{% endif %}
{% else %}
- Compare each specialist's hand-back with what actually changed: file timestamps, the read-only bit and the version-control state ({% if perforce %}`p4 opened`{% elif plastic %}`cm status`{% elif git %}`git status`{% else %}none detected{% endif %}).
{% endif %}
- Files a specialist's hand-back left out still go in the report. "Touched" covers anything a tool did to a file even without a content change{% if perforce %}, such as a changelist move{% endif %}.
- A file changed by mistake is listed, with what happened and what was done about it.
- Specialists end their hand-back with every file they created, edited, deleted or touched, split into project and helper files, each with its {% if perforce %}opened{% else %}checkout{% endif %} state and one line of what and why. The Director checks that hand-back against the workspace before making the report.

### Why the report stays out of the chat
In the chat it buried the answers, and some hosts made agents send it twice. Attached to the task in the overlay window, once at the end of each editing task and once with each plan, it is the owner's way to check work and approve plans, one click away. Keep the policy here only: the skill holds the format and points back to this rule, so old copies do not drift.
