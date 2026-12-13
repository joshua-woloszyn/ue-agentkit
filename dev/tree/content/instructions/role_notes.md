{% if notes_file %}
## Area notes
- Read `{{ notes_file }}` before you work in this role{% if notes_more_label %}, and the further notes for this area: {{ notes_more_label }}{% endif %}.
- {% if readonly %}This role is read-only: put what the team should not relearn in this area in the role's hand-back, and the Director adds it to `{{ notes_file }}`.{% else %}Add what the team should not relearn in this area to `{{ notes_file }}`; what every agent needs goes in `{{ paths.agentkit }}custom/notes.md`.{% endif %}
{% elif director_notes_all %}
## Notes files for the Director
Routed to you from `{{ paths.agentkit }}custom/notes/` (no `roles:` line, or a `roles:` or `all_roles:` that includes the Director): {{ director_notes_all }}.
{% endif %}
