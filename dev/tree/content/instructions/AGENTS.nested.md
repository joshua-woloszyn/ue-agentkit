# {{ folder }}/: rules for agents working in this folder

These add to {% if root_guide_local %}`{{ root_guide }}`{% else %}the root `AGENTS.md`{% endif %}. Paths are relative to the workspace root.

{% for r in inline_rules %}
## {{ r.title }}
{{ r.essentials }}

Full text: `{{ paths.agentkit }}rules/{{ r.id }}.md`

{% endfor %}
{% if linked_rules %}
Also read when relevant:
{% for r in linked_rules %}
- **{{ r.title }}**: {{ r.description }} -> `{{ paths.agentkit }}rules/{{ r.id }}.md`
{% endfor %}
{% endif %}
