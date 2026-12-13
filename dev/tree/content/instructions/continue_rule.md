---
name: UE AgentKit
alwaysApply: true
---
{% if root_guide_local %}
This repository's AI agent instructions: AgentKit's guide `{{ root_guide }}` (UE AgentKit, {{ project.name }}, {{ engine.label }}{% if !root_guide_outside %}, on this computer only{% endif %}) and your team's `AGENTS.md` at the workspace root.

Read `{{ root_guide }}` first, then `AGENTS.md`, and follow them, including the folder-level `AGENTS.md` files{% if nested_local %} (AgentKit's part of the team's ones: `{{ paths.agentkit }}folders/`){% endif %} and the shared `uak` command line (`{{ paths.uak }}`, or `{{ paths.uak_cmd }}` in cmd/PowerShell).
{% else %}
This repository's AI agent instructions live in `AGENTS.md` at the workspace root (UE AgentKit, {{ project.name }}, {{ engine.label }}).

Read it first and follow it, including the folder-level `AGENTS.md` files and the shared `uak` command line (`{{ paths.uak }}`, or `{{ paths.uak_cmd }}` in cmd/PowerShell).
{% endif %}
