---
name: uak-cleanup
description: "Use when the human asks to clean up, tidy or shorten project notes, agent memory, scratch files, or setup's .agentkit-new copies (or types /uak-cleanup): surveys with uak tidy (including active custom rules and skills), asks the human what to clean or review for contradictions, briefs the Housekeeper, then tells the human what changed."
roles: [director]
---
# Clean up notes, memory and scratch files

The Director runs this, in the main session. Only the main session can ask the human questions, so you ask, and the Housekeeper (`housekeeper`) does the cleaning. Nothing is cleaned that the human did not choose.

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Look first
Run `{{ paths.uak }} tidy --json`. It changes nothing.
- Each group has a `key`, `title`, `files`, `bytes`, `oldest_days`, `findings`, `how`, and `who` (`housekeeper`, `uak`, or `human`).
- Fixed targets checked: notes ≤ 16 KB / 250 lines and zero repeats, `MEMORY.md` index ≤ 12 KB / 200 lines, topic memory files ≤ 14 KB / 250 lines, scratch ≤ 14 days / 25 MB, open hand-off items ≤ 15, zero `.agentkit-new` leftovers, plus any active `custom_rules` or `custom_skills`.

If every group is empty and has no findings, tell the human there is nothing to clean and stop.

## 2. Ask the human
Offer only the groups that have something in them. Say in one short line per group how big it is and what was found (for example "Project notes: 3 files, 22 KB, 4 lines said twice").
- **Custom rules and skills:** whenever `custom_rules` or `custom_skills` has files or switched-off hook checks, always list them briefly (noting any that override a built-in kit rule/skill) and offer a read-only contradiction check so the human can decide whether to amend or remove any.
{% if agents:claude %}
In Claude Code, ask with the AskUserQuestion tool, all questions in one call (at most 4 questions, 2 to 4 options each; it adds an "Other" answer by itself):
1. "What should be cleaned up or reviewed?" (`multiSelect: true`): the non-empty groups among `notes`, `memory`, `scratch`, `agentkit_new`, plus "Review custom rules & skills for contradictions (read-only)" when `custom_rules` or `custom_skills` is non-empty.
2. "How should the notes and memory be cleaned?" (only when notes or memory are offered): "Merge repeated lines only (Recommended)", "Merge repeats and list lines that may be out of date", "Merge repeats, then remove out-of-date lines after I see them", "Only report, change nothing".
3. "Which scratch files?" (only when there are scratch files): "Older than 14 days (Recommended)", "All of them", "Keep them".
4. "Also clear one of the kit's own records?" (`multiSelect: true`, only when one has something): "Overlay history older than 30 days", "The touched-files log", "Open items in the hand-off note that are done", "None (Recommended)".
{% endif %}
Agents without a question tool: write the same choices as a numbered list in the chat ("1. Project notes ... 2. Agent memory ..."), with the same "how" choices under each, and stop until the human answers.

For `.agentkit-new` copies, list each file and ask, per file: "keep my file" (the Housekeeper deletes the copy) or "take setup's copy" (the human merges or replaces it; it may hold their own lines). Never guess.

## 3. Brief the Housekeeper
Brief `housekeeper` with exactly what the human chose: the groups, the files, and the how in their words. Add: "Snapshot every notes and memory file with `{{ paths.uak }} backup` before you change it."
- "Remove out-of-date lines after I see them": brief it twice. First to merge repeats and list the lines that may be out of date (removing none). Show the human that list and ask which to remove. Then brief it again with only those lines.
- "Review custom rules & skills for contradictions": brief `housekeeper` to inspect them **read-only** against built-in `{{ paths.agentkit }}rules/`, built-in skills, notes, memory, and each other, and return a report of overrides and potential contradictions (the Housekeeper never edits or deletes custom rules, skills, or hook files).
- "Only report": brief it to list what it would change, and change nothing.
- If this project has no Housekeeper (it is not in the Specialists table, or this agent has no subagents), do the same work yourself, following its playbook `{{ paths.agentkit }}roles/housekeeper.md`.

## 4. The kit's own records
These are not the Housekeeper's: run the command yourself, only for what the human chose:
- overlay history: `{{ paths.uak }} overlay --clear-history 30d` (or the time the human gave){% if hooks %}; the hooks{{ hooks_scope }} ask the human once more{% endif %};
- touched-files log: `{{ paths.uak }} touched --clear` (the overlay's history keeps the earlier tasks){% if hooks %}; the hooks{{ hooks_scope }} ask the human once more{% endif %};
- hand-off note: `{{ paths.uak }} handoff --done N` for each item the human says is done.
Snapshots are never cleaned here: `{{ paths.uak }} backup` keeps the newest ones by itself, and deleting older ones is the human's own job.

## 5. Tell the human
In a few lines: what changed (files, lines merged or removed, files deleted), the snapshot stamp to undo it (`{{ paths.uak }} backup --restore <file> --stamp <stamp>`), the sizes before and after, and what is left for them:
- lines that may be out of date and were kept;
- custom rules and custom skills found, any built-in overrides or switched-off hook checks, and any potential contradictions (quoting file paths so they can decide whether to amend or remove any — remind them to re-run setup after changing `{{ paths.agentkit }}custom/rules/` or `{{ paths.agentkit }}custom/skills/`);
- `.agentkit-new` copies to merge, and notes files in version control to check in.
