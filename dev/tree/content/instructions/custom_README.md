# AgentKit/custom: your extensions (never overwritten)

After changing anything here, re-run setup from the project folder: `AgentKit\agentkit.cmd` (macOS/Linux: `AgentKit/agentkit`). Add `--yes` to skip the menu.

## Who may change what here
- `notes.md` and `notes/`: agents add what they learned; you edit them freely.
- `rules/` and `skills/`: yours; an agent may draft a file there when you ask for one.
- `hooks.json`: **yours alone.** Your own rules for agents in this project: folders and files they never touch (`never_touch`) or ask about first (`ask_first`), commands they never run (`never_run`) or ask about first (`ask_before_run`). Fill it in the UE AgentKit app (pick the project, **More**, **Project rules**) or by hand; no setup run is needed, the hooks read it at every call. The app keeps its own copy of what you accepted, outside the project, and the hooks go by the stricter of the two: what you ADD by hand holds at once; what you take out or switch off by hand counts only after you accepted it (the page shows it with Accept and Undo; without the app, run `../tools/uak rules --accept` in your own terminal). `../tools/uak rules` shows what the hooks go by. The switches of AgentKit's own checks are in `hooks/<name>.json` here (`"on": true` or `false`; a check's name is its file's name). No agent can change either: that is the one check without a switch.
- `roles/`, `overrides/` and `adapters/`: **yours alone.** These three decide which roles may write, what the safety hooks run and which hook lines an agent gets. An AI agent does not create or change a file there, also not to get around something a rule or a hook refused: it reports the refusal to you instead. In agents with hooks, the hook asks you before an agent writes there.
- Setup names, on every run, each file here that replaces the kit's program, start file, launchers or overlay window (`overrides/runtime/`, `overrides/instructions/agentkit.*`), that makes the code reviewer or the Kit Doctor writable or changes a built-in role's tier or skills, or that stands in for one of the kit's own agents (`adapters/<id>.json` with a built-in id). A new or changed one of these must be accepted by a person: setup asks when you run it in a terminal, and a run without questions (`--yes`, or no terminal) stops and changes nothing until you run it with `--accept-overrides`. If setup names a file you did not put there, delete it and run setup again.

## notes.md
Project knowledge for every agent: design pillars, architecture, conventions, gotchas. Agents are told to read it before non-trivial work. Keep it short: what only one area needs goes into that area's file below. Where the current task stands is not project knowledge: that goes in the handoff note, `../.local/handoff.md` (machine-local, written by `../tools/uak handoff` and the hooks).

When the notes get long or say things twice: type `/uak-cleanup` in Claude Code (other agents: ask the Director to clean up the notes). You pick what to clean and how; the Housekeeper does only that and keeps a copy to undo. `../tools/uak tidy` only shows what there is.

Agents add hidden links they found the hard way under a `## Linked to` heading, one per line: `- <thing> -> <linked thing>: why`. `../tools/uak impact` searches every `.md` file here, so the next check finds them. Machine-local files stay in `../.local/`, never here: the impact cache (`../.local/impact-cache.json.gz`) and the kit problems files that `../tools/uak problems` writes to `../.local/problems/` for the kit maintainer.

## notes/<role-id>.md: per-area notes
- Setup seeds one file per active specialist (`notes/gameplay-engineer.md`, `notes/qa-engineer.md`, ...) with four sections: what the area owns, conventions here, gotchas here, and linked to (hidden links found the hard way). Created once, never overwritten, never removed.
- The specialist's agent file and its playbook (`../roles/<role-id>.md`, which hosts without subagents adopt) name its own file: it reads it before it works and adds what the team should not relearn in its area (read-only roles report additions for the Director to add).
- Any other `notes/*.md` file reaches the roles named in its frontmatter, `roles: [gameplay-engineer, qa-engineer]` (or `all_roles: true` for every role): those roles list it as a further notes file. A file without `roles:` is for the Director only: the root `AGENTS.md` names the first few, and the Director's playbook `../roles/director.md` (and its agent file, on tools that have one) lists them all.
- A file named after a disabled role is left alone until that role is active again. A file whose frontmatter does not parse, or whose `roles:` is not a list of role ids (`roles: true`), is skipped with a warning at setup.

## roles/<id>.md: add or override a specialist
Yours alone (see "Who may change what here"): agents do not write here.
```
---
id: save-system-engineer
name: Save System Engineer
tier: specialist
description: "Use for SaveGame classes, versioning and slot management."
requires: [cpp]            # optional; all must hold (see facts below)
readonly: false
skills: [uak-build, uak-test]
rules: [ue-cpp, ue-testing]  # rule files listed under "Rules for this role" (only active ones are kept)
---
## Mission
...
You are a specialist. Do not delegate to other agents; if work falls outside your scope, say so in your hand-back.
```
- Ids (and file names without `id`) use only lowercase letters, digits and dashes; files with other ids are skipped with a warning.
- A file whose id matches a built-in role replaces that role, fields included: restate `requires`, `readonly` and whatever else you need. Only a list you patch with `skills+:`, `rules-:` and friends starts from the built-in's list.
- A file with frontmatter only (no body) just changes those fields. For example, `requires: [features:ui, cpp]`.
- List fields can be patched instead of replaced: `skills+: [my-skill]` appends, `skills-: [uak-logs]` removes, and the same for `rules+`/`rules-`, `requires+`, `owns+`. A plain `skills: [...]` still replaces the whole list. A list field given something that is not a list (`skills: true`, `requires: 3`) is ignored with a warning at setup: a frontmatter-only override then keeps the built-in list, while a file with a body (which replaces the role) or a new item gets no such field, so a malformed `requires` makes it always active.
- To disable a built-in role, re-run setup and remove it under "Customize more", or add its id to `roles_disable` in `../project.json`.

## rules/<id>.md: add or override a rule
```
---
id: our-naming
title: Studio naming conventions
description: "Read before naming assets or classes: this studio's naming conventions."
placement: root            # root | source | config | none
applies_to: ["Source/**"]  # globs for agents with native path rules
always: false              # true: essentials inlined into the root AGENTS.md (linked instead only when the file is out of room; setup says so)
all_roles: false           # true: listed for every specialist (like the game-type and version-control rules)
---
## Essentials
- short bullets (inlined into AGENTS.md)

<!-- details -->
## Details
longer text (only in AgentKit/rules/ and native rule files)
```
- Start `description` with when to read it ("Read before ..."): agents see that wording when the rule is only linked.

## skills/<name>/SKILL.md: add a skill (Agent Skills format)
- The folder name must equal `name`, and use only lowercase letters, digits and hyphens.
- It is copied to every skills folder your agents read.
- Route it to specialists with `roles: [gameplay-engineer, qa-engineer]` or `all_roles: true` in its frontmatter: those roles then list it in their `skills` (agents with a per-subagent skills field load it for them). Without this, a skill is only available where the agent loads skills on its own.
- Templates may use `{{ paths.uak }}` and the other facts.

## adapters/<id>.json: support another agent
Use the same schema as the built-in agents: their specs are the `BUILTIN` list in `src/agentkit/adapters.py`, inside the setup file. To read them, unpack the kit's source into a new folder outside the project, with this command run in the project folder: `AgentKit\setup\ue_agentkit_setup.cmd --extract C:\Temp\agentkit-source` (macOS/Linux: `python3 AgentKit/setup/ue_agentkit_setup.cmd --extract ~/agentkit-source`). Setup skips a spec that is not valid, with a warning. Minimal example:
```json
{
  "id": "myagent", "name": "My Agent", "tier": "custom",
  "detect": {"commands": ["myagent"], "paths": [".myagent"]},
  "nested_agents_md": true,
  "agents": {"dir": ".myagent/agents", "ext": ".md", "format": "md",
             "fields": {"name": "uak-{id}", "description": "{description}"}},
  "skills": {"dirs": [".agents/skills"]},
  "mcp": [{"path": ".myagent/mcp.json", "key": ["mcpServers"], "entry": {"url": "{url}"}}]
}
```
To tweak a built-in adapter, use `"extends": "cursor"` and override only the keys you need.

## overrides/: replace any built-in template
Yours alone (see "Who may change what here"): agents do not write here. A file under `overrides/runtime/` replaces the program the safety hooks run from, so setup names it on every run and wants your yes for a new or changed one.

Mirror the generator's content path. For example, `overrides/instructions/AGENTS.root.md` replaces the root AGENTS.md template, and `overrides/instructions/digest.md` replaces the rules reminder written to `../tools/digest.md`.

## Facts available in templates and `requires`
- Project: `project.name`, `engine.version`, `engine.major`, `engine.minor`.
- Language and game mode: `lang` (cpp/hybrid/bp), `game.mode`.
- Networking: `net.topology`, `net.backend`.
- Lists and settings: `features`, `vcs`, `editor.link`, `autonomy`, `delegation` (flexible/strict), `spawn_agents` (never/ask/always), `hooks`, `bridge_activation`, `platforms`.
- Condition words: `multiplayer`, `singleplayer`, `dedicated`, `cpp`, `blueprints`, `bp_only`, `native_mcp`, `bridge`, `editor_link`, `perforce`, `git`, `plugin_project`, `source_engine`, `installed_engine`, `client_targets`, `ue4`, `ue5`, `delegation_strict`, `spawn_agents_never`, `spawn_agents_ask`, `spawn_agents_always`, `hooks`.
- Paths: `paths.project`, `paths.agentkit`, `paths.uak`, `paths.uak_cmd`, `paths.touched` (the hooks' touched-files log).
- Hooks, per agent: your rules, roles and skills are read by every enabled agent, and only some agents have hooks. `hooks` is true when at least one enabled agent has them. In a sentence about hooks, write `{{ hooks_scope }}` right after the word "hooks": it is empty when every enabled agent has hooks, and " in <the agents' names>" otherwise ("the hooks in Claude Code and Cursor ask first"). `hooks_some` is true in that mixed case; `hooks_hosts` names the agents with hooks, `hooks_none_label` the ones without. Keep such sentences short in a rule's Essentials: they go into the root `AGENTS.md`, which has a size limit.
- Condition forms: `features:gas`, `engine>=5.4`, `net.backend=eos|steam`, `!multiplayer`.
