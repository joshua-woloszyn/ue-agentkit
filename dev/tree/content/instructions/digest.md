Rules reminder for {{ project.name }}, because the conversation was summarized: these rules still hold, and `{{ root_guide }}` has them in full.
- Never write `.uasset` or `.umap` files directly (file tools, shell commands, copies): only the editor changes assets{% if editor_link %} (also through the editor link){% endif %}.
{% if perforce %}
- Ask the human before `p4 submit`, `p4 shelve` or `p4 revert`, before deleting assets, maps or source files, and before `{{ paths.uak }} backup --restore --task`. A yes covers one action.
{% elif git %}
- Ask the human before `git push`, `git reset --hard`, or reverting or stashing work that is not yours, before deleting assets, maps or source files, and before `{{ paths.uak }} backup --restore --task`. A yes covers one action.
{% elif plastic %}
- Ask the human before `cm checkin`, shelving, or undoing work that is not yours, before deleting assets, maps or source files, and before `{{ paths.uak }} backup --restore --task`. A yes covers one action.
{% else %}
- Ask the human before deleting assets, maps or source files and before `{{ paths.uak }} backup --restore --task`. A yes covers one action.
- No version control: snapshot every existing file with `{{ paths.uak }} backup <file>` before you change it.
{% endif %}
- Specialists never delegate to other agents: work outside your brief goes in your hand-back. Only the Director briefs specialists.
{% if delegation_strict %}
- Delegation is strict: the Director never changes project files (`Content/`, `Config/`, `Source/`, `Plugins/` other than AgentKit's own, the `.uproject`){% if editor_link %}, by file edit or through the editor link{% endif %}; every change goes to a specialist named in the plan.
{% endif %}
{% if blueprints %}
- Unreal node graphs you create or change (`ue-graph-layout`): left-to-right flow, zero overlaps or wires behind nodes, dedicated Return per exit, zero dead nodes, and color-coded what-and-why comment boxes on groups over ~5 nodes.
{% endif %}
{% if cpp %}
- C++ is readable first: the project's conventions (else Epic's), short functions that do one thing, names that say what and why, a comment on every class and non-trivial function saying what it is for.
{% endif %}
{% if perforce %}
- Check files out into the task changelist, never the default one: `p4 edit -c <N>`, `p4 add -c <N>` (the brief names `<N>`; `{{ paths.uak }} cl` shows it). Format its hand-over description per `{{ paths.agentkit }}rules/vcs-perforce.md` (summary, `What:`, `How verified:`, plain `- ` dashes; never mention agents, AgentKit, roles or the user).
{% elif git %}
- Format commit messages and pull request descriptions per `{{ paths.agentkit }}rules/vcs-git.md` (summary, `What:`, `How verified:`, plain `- ` dashes; never mention agents, AgentKit, roles, the user or AI attribution footers).
{% elif plastic %}
- Format checkin comments and merge requests per `{{ paths.agentkit }}rules/vcs-plastic.md` (summary, `What:`, `How verified:`, plain `- ` dashes; never mention agents, AgentKit, roles or the user).
{% endif %}
{% if vcs_local %}
- AgentKit's own files ({{ kit_root_files }}`{{ paths.agentkit }}`, AgentKit's plugins, the agent files listed in {{ kit_list }}) stay on this computer: never add, check out, commit or submit them{% if perforce %}, and never put them in the task changelist{% endif %}. Other files in `.claude/`, `.github/`, `.vscode/` and such folders are project files as usual.
{% endif %}
{% if hooks %}
- A call the hooks{{ hooks_scope }} deny is a stop sign: do not work around it with another tool or command.
{% endif %}
- A finished editing task gets its report attached via `{{ paths.uak }} report` (`report` skill), never in the chat unless `{{ paths.uak }} report` says no overlay window can open here; a specialist's hand-back ends with every file it touched.
- Continuing the task: `{{ paths.uak }} handoff` shows where it stands and its open items. Do not run `{{ paths.uak }} start` again: it starts a new task.
- Anything unclear: re-read `{{ root_guide }}` and the rule file in `{{ paths.agentkit }}rules/` before you act.
