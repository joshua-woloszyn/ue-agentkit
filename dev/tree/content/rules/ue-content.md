---
id: ue-content
title: Content and asset conventions
description: "Read before creating, naming, moving or referencing assets: naming prefixes, folder layout, redirectors and why binary assets are editor-only."
placement: root
applies_to: ["Content/**", "Plugins/**/Content/**"]
---
## Essentials
- `.uasset`/`.umap` are binary: never edit, diff-patch, copy, move, rename or delete them via the file system or VCS. Use the editor (editor link or the human). A copied package under `Content/` is a second asset with the same internal name; the one sanctioned copy is a snapshot with `{{ paths.uak }} backup <file>` (into `{{ paths.agentkit }}.local/backups/`, for a checked-out asset not yet submitted).
- Name assets `Prefix_BaseName_Variant`: `BP_`, `WBP_`, `ABP_`, `BPI_`, `DA_`, `DT_`, `M_`, `MI_`, `MF_`, `T_`, `SM_`, `SK_`, `AM_`, `NS_`, `IA_`, `IMC_`, `L_`/`Map_` (full list in Details). Follow the project's existing variant if it differs.
- Follow the existing folder layout. New feature content goes in one feature folder; never ship content that references `/Game/Developers/`.
- Renames and moves leave redirectors: rename in the editor, then fix up redirectors on the folder and save referencers.
- Reference assets from code via soft references (`TSoftObjectPtr`, `TSoftClassPtr`) or Asset Manager primary assets; Blueprint classes are `/Game/Path/BP_X.BP_X_C`.
- No spaces or special characters in asset names; keep paths short (Windows path limits during cook).
{% if ue5 %}
- World Partition maps store actors in `__ExternalActors__`/`__ExternalObjects__` (one file per actor): never delete or hand-move them.
{% endif %}
- Report asset changes as `/Game/...` path plus what changed; reviewers cannot diff binaries.

<!-- details -->
## Details
### Prefixes
| Asset | Prefix | Asset | Prefix |
|---|---|---|---|
| Blueprint | `BP_` | Blueprint Interface | `BPI_` |
| Function Library | `BPFL_` | Widget Blueprint | `WBP_` |
| Animation Blueprint | `ABP_` | Anim Sequence / Montage | `AS_` / `AM_` |
| Blend Space | `BS_` | Skeleton / Physics Asset | `SKEL_` / `PHYS_` |
| Static / Skeletal Mesh | `SM_` / `SK_` | Material / Instance | `M_` / `MI_` |
| Material Function | `MF_` | Material Parameter Collection | `MPC_` |
| Texture | `T_` (suffix `_D`, `_N`, `_ORM`, `_M`) | Render Target | `RT_` |
| Niagara System / Emitter | `NS_` / `NE_` | Sound Wave / Cue | `SW_`(or `A_`) / `SC_` |
| MetaSound Source | `MS_` | Sound Attenuation | `ATT_` |
| Data Asset / Data Table | `DA_` / `DT_` | Curve / Curve Table | `Curve_` / `CT_` |
| Enum / Struct (user-defined) | `E_` / `F_` or `S_` | Level | `L_` or `Map_` |
| Input Action / Mapping Context | `IA_` / `IMC_` | Behavior Tree / Blackboard | `BT_` / `BB_` |
| EQS Query | `EQS_` | StateTree | `ST_` |
| Gameplay Ability / Effect / Cue | `GA_` / `GE_` / `GC_` | Control Rig / IK Rig | `CR_` / `IK_` |
| PCG Graph | `PCG_` | Level Sequence | `LS_` |

### Layout
- A top-level project folder (e.g. `/Game/{{ project.name }}/`) or feature folders (`/Game/Characters/`, `/Game/Weapons/`); follow what exists.
- Shared engine-agnostic content (materials library, UI kit) in its own folder; test maps and assets under `/Game/Tests/`.
- `/Game/Developers/<user>/` is personal scratch space: never referenced by shipping content.
- Marketplace/Fab packs stay in their own folders; migrate what you use instead of referencing deep into a pack.

### Redirectors
- A rename or move leaves an `ObjectRedirector` at the old path so unsaved referencers still resolve.
- Fix them with the Content Browser folder context menu (Fix Up Redirectors{% if ue5 %} / Update Redirector References{% endif %}) once referencers are saved{% if perforce %} and checked out{% endif %}. Leftover redirectors slow loading and confuse cooks.
{% if cpp %}
- Renamed C++ classes or properties referenced by assets need `[CoreRedirects]`; asset redirectors do not cover them.
{% endif %}

{% if native_mcp %}
### Asset operations (native editor link)
- EditorToolset's `AssetTools`: `move` (rename or move), `duplicate`, `exists`, `get_referencers`, `save_assets`; `{{ mcp_describe }}` first. Fix up redirectors afterwards as above.
- `AssetTools` `delete` only after human confirmation; check referencers first.
- Scripted batches run headless (`{{ paths.uak }} py FILE --headless`) with the editor closed (ask the human to save and close it){% if engine>=5.9 %}, or on UE 5.9 through `execute_python` when the editor lists `PythonScriptingTools`{% else %}: this kit knows no editor Python tool on the 5.8 native link{% endif %}, using the `unreal.EditorAssetLibrary` calls (`rename_asset`, `duplicate_asset`, `save_asset`).
{% elif bridge %}
### Scripting asset operations (editor link)
- `unreal.EditorAssetLibrary.rename_asset(src, dst)`, `duplicate_asset`, `does_asset_exist`, `find_package_referencers_for_asset`, `save_asset`.
- Delete only through the editor and only after human confirmation; check referencers first.
- Large batches: wrap in `unreal.ScopedSlowTask` and save once at the end.
{% else %}
### Scripting asset operations (no editor link)
- No editor link is configured: scripts run headless (`{{ paths.uak }} py FILE --headless`) with the editor closed (ask the human to save and close it), or write exact steps for the human.
- `unreal.EditorAssetLibrary.rename_asset(src, dst)`, `duplicate_asset`, `does_asset_exist`, `find_package_referencers_for_asset`, `save_asset`.
- Delete only after human confirmation; check referencers first.
- Large batches: wrap in `unreal.ScopedSlowTask` and save once at the end.
{% endif %}
