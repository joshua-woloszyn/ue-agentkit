# Module `{{ module.name }}` ({{ module.type }})

- Build rules: `{{ module.name }}.Build.cs`.{% if deps %} Current dependencies: {{ deps }}.{% endif %}

- Export macro for public classes and functions: `{{ module_api }}`.
- If you add a dependency on another module, add it to the Build.cs (Public only if it appears in public headers), then run `{{ paths.uak }} build`.
{% if local_file %}
- Module invariants, owners and gotchas go in `{{ paths.agentkit }}custom/notes.md` (setup regenerates this file).
{% else %}
- Module invariants, owners and gotchas go below this block; they are preserved when setup re-runs.
{% endif %}
