---
name: uak-impact
description: "Use before renaming/changing names or defaults to check asset/BP references, or when filling the impact map."
all_roles: true
---
# What else does this touch: `{{ paths.uak }} impact`

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Unreal links many things by name, and the file you change does not show those links. `{{ paths.uak }} impact` searches code, config, data and notes as text, and the names in every `.uasset` and `.umap` header.

## Links it looks for
Blueprint calls to C++ by name; renamed reflected names and the values saved under them; DataTable rows; gameplay tags; ini values; level instances that override a default; input actions; anim notifies; UMG `BindWidget` names; interfaces; replicated variables; soft paths in strings; Blueprint children of a C++ parent.

## Run it
`{{ paths.uak }} impact TARGET... [--under /Game/Folder] [--max-seconds N] [--all] [--json]`
- Give the most exact target: `Class::Member` for a function, property or enum value; the header or Source file for a class; the `/Game/...` path or the Content file (`.uasset`, `.umap`) for an asset; the tag itself (child tags are included); the editor's Copy Reference text works too, in double quotes. A bare common name (`Health`, `Fire`) gives many name-only hits.
- Put every target of one change in one call: they share one pass.
- It stops itself after 45 seconds (`--max-seconds N`): give the command a timeout of N seconds plus 2 minutes (3 minutes by default).
- `--under /Game/Folder`: one folder per run (a map folder includes its external actors); Blueprint children outside it count only when the cache holds them, else the answer says `incomplete:`. `--all`: full lists. `--json`: JSON; read its `incomplete` first, and without `--all` its lists stop at 200 entries (`not_listed` counts the rest).
- It starts no editor and changes no project file, so read-only roles may run it. It writes only its cache, `{{ paths.agentkit }}.local/impact-cache.json.gz`: never edit or delete it.

## Fill or rebuild the impact map (`--fill`)
On a large project, lookups say `incomplete:` until `{{ paths.agentkit }}.local/impact-cache.json.gz` (the impact map) is filled ahead of time:
1. Run `{{ paths.uak }} impact --fill` with the longest command timeout your tool allows{% if agents:claude %} (Claude Code: 600000 ms){% endif %}, or in the background. It stops itself after 8 minutes and saves progress every minute.
2. Read the line starting with `impact map` (`uak impact --fill:` lines are progress). While it ends with `Run the same command again to continue.`, run it again to resume.
3. Options: `--rebuild` re-reads every package (only when asked to start over; resume without `--rebuild`), `--under /Game/Folder` fills one folder. Safe while the editor is open; report total packages cached and any skipped/cloud-only warnings to the human.

## Read the answer
- A first line that starts with `incomplete:` means a partial answer, and so does any `--under` answer (it covers only its folder): its "none found by name" never means "no asset hit". For the time budget, do what the text answer's `not reached` or `not searched` line says; give targets it did not check in separate calls. Otherwise do what the line says, or report what was not read.
- `redirect line`: a redirect from the target (its old name) that UE reads and applies to it. Any `redirect line (...)` does not count; the brackets say why.
- `linked assets (confirmed)`, in full up to 200:
  - `inherits it`: a Blueprint child of the class, at any depth, that does not name the member; a change to the C++ default reaches it unless a parent Blueprint sets the value (the label says when one may).
  - `names <Member> (sets or uses it)`: a rename breaks it without a redirect; a default change does not reach a value it sets.
  - `instance of <Blueprint>`: a map (external actors grouped under it) places a confirmed child, and may override the default.
  - `redirector to it`, `via redirector at <old path>`: fix up redirectors first.
  - Other labels say the link in words.
- `name matches, not confirmed`: nothing confirms the name means this target. Check each one you act on, or dismiss it with a reason.
- `warning:` assets name a reflected name or tag (or its child tags) with no `redirect line` from it: renaming or removing it without one drops the values saved under it, silently.
- `check:` (tags, rows): values typed into Blueprint pins are not verified; confirm with the editor's Find in Blueprints.

Nothing found means "none found by name", never "safe".

## Ask the editor too
{% if bridge %}
With the editor link up, for an asset target also call `ue_asset_info` (`asset_path`): its `referencers` come from the editor's asset registry, which knows exact asset-to-asset references.
{% elif native_mcp %}
With the editor link up, for an asset target also call `AssetTools` `get_referencers` (check its arguments with `{{ mcp_describe }}`): the editor's asset registry knows exact asset-to-asset references.
{% else %}
This project has no editor link. When an asset hit matters, ask the human for that asset's Reference Viewer list.
{% endif %}

## Renames and removals
- Reflected C++ names (class, struct, enum, property, function): a `[CoreRedirects]` line in the same change, in the format of the `ue-config` rule{% if cpp %} and the `uak-new-class` skill{% endif %}.
- Gameplay tags: `+GameplayTagRedirects=(OldTagName="Old.Tag",NewTagName="New.Tag")` under `[/Script/GameplayTags.GameplayTagsSettings]` in `Config/DefaultGameplayTags.ini`; each child tag that assets name needs its own line (in the parent's answer: `redirect line (child tag: ...)`).
- DataTable rows have no redirect: every lookup by the old row name breaks. Before a row rename, ask the editor (Find in Blueprints) or the human.
- After you add a redirect, `{{ paths.uak }} impact OLDNAME` lists it as a plain `redirect line` and shows no `warning:`. OLDNAME is the old name in its most exact form: `Class::OldMember` (`EEnum::OldValue`), `/Script/<Module>.<OldName>` for a class or struct (prefix dropped, as in the redirect line), the old enum or tag. A bare member name proves nothing, nor does a target marked `assets: not checked` (run it alone). Asset hits from before the change still count.

## A link impact missed
Write it under `## Linked to` as `- <thing> -> <linked thing>: why` in your area notes, `{{ paths.agentkit }}custom/notes/<role>.md` (the Director: the owning area's, or `{{ paths.agentkit }}custom/notes.md` across areas; a read-only role only reports it), and name it in your hand-back. Impact searches these notes.
