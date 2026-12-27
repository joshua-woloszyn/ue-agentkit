---
name: uak-data-validation
description: "Use when validating project assets with Unreal's Data Validation commandlet, authoring custom UEditorValidatorBase asset validators, or auditing hard-reference chains and Size Map memory/cook bloat (such as Blueprint Cast To BP_* pulling gigabytes into memory). Read-only by default; never deletes or resaves assets without approval."
roles: [qa-engineer, blueprint-engineer, world-builder, tech-artist, build-tools-engineer]
---
# Data Validation, Size Map and hard-reference audit

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**Read-only by default.** Never delete, move, fix up redirectors, or resave assets until the human approves the exact batch. Ready-to-run hard-reference bloat scanner and `UEditorValidatorBase` C++ template: `references/hard-ref-audit.md`.

## 1. Run Unreal Data Validation
{% if !plugin_project %}
Preferred command (isolated `Saved/`, parses counts and failures, stores `{{ paths.agentkit }}.local/checks/last-assets.json`):
```
{{ paths.uak }} check assets
{{ paths.uak }} check --last assets         # re-read last result without re-running
{{ paths.uak }} check refs                  # broken redirectors and missing package references
```
- **Editor closed (headless):** `uak check assets` wraps `<EditorCmd> {{ paths.project }}{{ project.uproject }} -run=DataValidation -unattended -nopause -nosplash -nullrhi` (never start a headless editor while the interactive editor has this project open). Requires the `DataValidation` plugin enabled in `{{ project.uproject }}`.
{% else %}
- **Plugin projects:** standalone `.uplugin` folders cannot run `UnrealEditor-Cmd -run=DataValidation` directly. Enable the plugin and `DataValidation` in a host game `.uproject`, then run `<EditorCmd> <Host>.uproject -run=DataValidation -unattended -nopause -nosplash -nullrhi` with the interactive editor closed.
{% endif %}
- **Important coverage note:** by default, headless `-run=DataValidation` runs C++ `UEditorValidatorBase` subclasses; Blueprint/Python validators only run headless if the project configured them to load for the commandlet. Say so in your report if only C++ validators ran.
{% if editor_link %}
- **Editor open (live):** ask the human to run **Tools > Validate Data** (or right-click a Content Browser folder > **Asset Actions > Validate Assets in Folder**){% if bridge %}, or invoke `unreal.get_editor_subsystem(unreal.EditorValidatorSubsystem).validate_assets_with_settings(assets, settings)` on one folder at a time via `uak py --live`{% endif %}.
{% endif %}

## 2. Author project validators (`UEditorValidatorBase`)
Use validators to turn recurring content bugs into automated checks (bad naming, missing collision, oversized textures, disallowed hard references, empty Data Table rows):
{% if bp_only %}
- Create a Blueprint subclass of `EditorValidatorBase` (requires `DataValidation` plugin) under `/Game/Editor/Validators/` (never referenced by runtime assets).
- Override `Can Validate Asset` (return `true` only for the target asset class/folder) and `Validate Loaded Asset` (call `Asset Fails` with an actionable message or `Asset Passes`).
{% else %}
- Put C++ validators in an **Editor** or **UncookedOnly** module (never in a `Runtime` module), with `DataValidation` in `PrivateDependencyModuleNames`.
- Subclass `UEditorValidatorBase` (template in `references/hard-ref-audit.md`), override `CanValidateAsset_Implementation` and `ValidateLoadedAsset_Implementation`, report every violation via `AssetFails(InAsset, FText::FromString(...))`, and return `EDataValidationResult::Invalid` or `Valid`.
- Verify `{{ paths.uak }} build` (editor closed){% if !plugin_project %}, then `{{ paths.uak }} check assets` confirms the validator actually executes and flags a known bad test asset{% else %}, then run Data Validation in a host game project to confirm the validator executes{% endif %}.
{% endif %}

## 3. Audit hard-reference chains and Size Map bloat
`uak-asset-audit` checks naming, orphans, and redirectors; use this audit to find **memory and cook bloat** caused by transitive hard references (for example a HUD widget or Character Blueprint doing `Cast To BP_Boss` or holding hard references to every weapon mesh/sound):
1. Run the read-only Asset Registry hard-dependency closure script from `references/hard-ref-audit.md` (save to `{{ paths.agentkit }}.local/scratch/hard_ref_audit.py`; run {% if bridge %}`{{ paths.uak }} py ... --live` or `--headless`{% else %}`{{ paths.uak }} py ... --headless` with the editor closed{% endif %}).
2. Inspect the top assets by transitive hard-dependency count and total on-disk package size (`.uasset` bytes).
3. Trace the shortest hard-reference path from a gameplay root (Character, PlayerController, GameMode, HUD) to heavy assets (`Textures`, `StaticMesh`, `SkeletalMesh`, `SoundWave`, `NiagaraSystem`).

## 4. Recommended fixes (propose before editing)
| Bloat cause | Fix |
|---|---|
| `Cast To BP_<Other>` or `BP_`-typed variable | Replace with a C++ base class or `BPI_` / `UInterface` |
| Direct hard asset refs in tables/arrays (weapons, skins, items) | Switch to `TSoftObjectPtr` / `TSoftClassPtr` + async loading (`uak-data-assets`) |
| Monolithic `UDataTable` / `UDataAsset` referencing every asset | Split into `UPrimaryDataAsset` entries with Asset Bundles |
| Level/Blueprint referencing `/Game/Developers/` or unused test assets | Remove reference and verify {% if !plugin_project %}with `{{ paths.uak }} check refs`{% else %}in the host project's Reference Viewer{% endif %} |

## 5. Verification
- {% if !plugin_project %}Re-run `{{ paths.uak }} check assets` (confirm `0` errors / failed count) and `{{ paths.uak }} check refs`.{% else %}Run Data Validation (`-run=DataValidation`) in a host game project against the plugin's content.{% endif %}
- Re-run the hard-ref audit script and report before/after transitive hard-dependency counts and MB totals for each fixed root asset.
