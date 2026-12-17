---
name: uak-asset-audit
description: "Use when asked to audit Content assets - naming-convention violations (BP_, SM_, M_, MI_, T_ style prefixes), assets nothing references, or leftover redirectors - by querying the Asset Registry from editor Python (live over the AgentKitBridge link, or headless) or through the native editor toolsets. Read-only - never deletes, renames, moves or resaves assets without explicit human approval."
requires: [editor_link]
---
# Asset audit (report-only)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**This skill only reads.** Deleting, renaming, moving, fixing up redirectors or resaving happens only after the human has seen the audit's findings and approved that specific batch.

## 1. Scope and convention
- Scope: a folder such as `/Game/Characters` (default `/Game`). Skip `/Engine` and plugin content unless asked.
- Convention: the project's own if documented (`{{ paths.agentkit }}custom/notes.md`, `{{ paths.agentkit }}rules/ue-content.md`, a style guide). Otherwise use the defaults in the script below and say so in the report.
- Quick look first: {% if bridge %}`ue_find_assets` (`path`, `class_name`, `name_contains`, `limit`) and `ue_asset_info` (`asset_path`){% else %}`AssetTools` `find_assets` (`folder_path`, `name`, `asset_type`), `get_asset_class` and `get_referencers` (check names with `{{ mcp_describe }}`){% endif %}.

## 2. Run the audit script
{% if bridge %}
Save it as `{{ paths.agentkit }}.local/scratch/uak_asset_audit.py` (machine-local, never in version control{% if hooks %}; the hooks{{ hooks_scope }} keep agents out of `Saved/`{% endif %}), then run `{{ paths.uak }} py {{ paths.agentkit }}.local/scratch/uak_asset_audit.py --live --json` with the editor open, or with `--headless` when it is closed.
{% else %}
{% if engine>=5.9 %}On UE 5.9 the script can run in the open editor through `execute_python` (when the editor lists `PythonScriptingTools`); otherwise it runs headless{% else %}This kit knows no editor Python tool on the 5.8 native link, so the script runs headless{% endif %}: ask the human to save and close the editor, save it as `{{ paths.agentkit }}.local/scratch/uak_asset_audit.py` (machine-local, never in version control{% if hooks %}; the hooks{{ hooks_scope }} keep agents out of `Saved/`{% endif %}), then run `{{ paths.uak }} py {{ paths.agentkit }}.local/scratch/uak_asset_audit.py --headless --json`. If the editor must stay open, audit through the toolsets instead: `AssetTools` `find_assets` on one folder at a time, then `get_asset_class` and `get_referencers` per asset (the same checks as the script; redirectors are class `ObjectRedirector`).
{% endif %}
```python
import json
import unreal

ROOT = "/Game"
PREFIX = {
    "Blueprint": "BP_", "WidgetBlueprint": "WBP_", "AnimBlueprint": "ABP_",
    "StaticMesh": "SM_", "SkeletalMesh": "SK_", "Skeleton": "SKEL_", "PhysicsAsset": "PHYS_",
    "Material": "M_", "MaterialInstanceConstant": "MI_", "MaterialFunction": "MF_",
    "Texture2D": "T_", "TextureCube": "T_", "NiagaraSystem": "NS_", "NiagaraEmitter": "NE_",
    "SoundWave": "S_", "SoundCue": "SC_", "AnimSequence": "AS_", "AnimMontage": "AM_",
    "BlendSpace": "BS_", "DataTable": "DT_", "CurveFloat": "Curve_",
    "UserDefinedEnum": "E_", "UserDefinedStruct": "F_",
    "InputAction": "IA_", "InputMappingContext": "IMC_",
}
ENTRY_POINTS = ("World",)  # maps are loaded by name, never "unreferenced"

def class_name(a):
    path = getattr(a, "asset_class_path", None)  # UE 5.1+
    return str(path.asset_name) if path is not None else str(a.asset_class)

ar = unreal.AssetRegistryHelpers.get_asset_registry()
ar.search_all_assets(True)  # complete scan; matters for headless runs
rows = []
for a in ar.get_assets_by_path(ROOT, recursive=True):
    cls, name, pkg = class_name(a), str(a.asset_name), str(a.package_name)
    if cls == "ObjectRedirector":
        rows.append([pkg, cls, "redirector", "fix up redirectors"])
        continue
    want = PREFIX.get(cls)
    if want and not name.startswith(want):
        rows.append([pkg, cls, "naming", "rename to " + want + name])
    if cls not in ENTRY_POINTS:
        refs = unreal.EditorAssetLibrary.find_package_referencers_for_asset(pkg, False)
        if not refs:
            rows.append([pkg, cls, "unreferenced", "verify (section 3)"])
print(json.dumps(rows))
```
Adjust `ROOT` and `PREFIX` to the project. The script never loads or modifies assets. On big projects run it per top-level folder so each call stays under the link timeout.

{% if !plugin_project %}
### Two checks that need no script
```
{{ paths.uak }} check assets                       # the Data Validation commandlet on every asset (editor closed)
{{ paths.uak }} check refs                         # redirectors (broken, still in use) and references to packages that are not there
{{ paths.uak }} check refs --path /Game/Characters # one folder
{{ paths.uak }} check refs /Game/Characters/BP_Hero # one asset: what uses it, what it uses
```
- Neither saves, moves, renames, deletes or fixes an asset. Results go to `{{ paths.agentkit }}.local/checks/last-assets.json` and `last-refs.json` (`{{ paths.uak }} check --last` prints them again, `--json` for the file); a look at one asset goes to `last-refs-asset.json` and does not replace the project's result.
- `check assets` starts a headless editor, so the editor must be closed (the same check in the open editor: Tools > Validate Data). It loads every asset and runs the project's validators, as the editor does. By default only validators written in C++ run (Epic's documentation); Blueprint and Python validators run only where the project has set that up, so "no error" does not cover them otherwise.
- `check refs` runs {% if bridge %}in the open editor through the link (the editor does not respond while it runs; on a big project use `--path` for one folder, or run it with the editor closed), or headless when it is closed{% else %}headless, with the editor closed{% endif %}. A folder with no asset in it fails the check (a mistyped `--path` is not "all fine"). It never fixes a redirector: fixing rewrites and checks out assets, so a human does it (section 5).

{% endif %}
## 3. Verify "unreferenced" before reporting it
The registry sees asset-to-asset references only. An asset can still be in use when it is:
- listed in `{{ paths.project }}Config/DefaultGame.ini` (MapsToCook, DirectoriesToAlwaysCook, Asset Manager primary asset types or labels);
- loaded by path from {% if !cpp, !modules, !targets %}config: `rg -n "<AssetName>" {{ paths.project }}Config`{% else %}C++ or config: `rg -n "<AssetName>" {{ paths.project }}Source {{ paths.project }}Config`{% endif %};
- named in code, config, data, notes or another asset's saved values: `{{ paths.uak }} impact /Game/Path/Asset` checks all of these at once (`uak-impact` skill);
- referenced only by other unreferenced assets (report the chain as one group);
- a template, test or work-in-progress asset kept on purpose (`/Game/Developers`, test maps).

Mark each row `unreferenced (verified)` or `unreferenced (unsure: <why>)`.

## 4. Report
```
| # | Asset | Class | Issue | Evidence | Proposed action |
|---|---|---|---|---|---|
| 1 | /Game/Props/Chair | StaticMesh | naming | prefix missing | rename to SM_Chair |
| 2 | /Game/Old/T_Rock_D | Texture2D | unreferenced (verified) | no referencers, no path in Source/Config | delete after approval |
```
Add counts per issue type. Over ~50 rows: write the full table to `{{ paths.agentkit }}.local/AssetAudit.md` and summarize. Then STOP and ask which actions, if any, to take.

## 5. Only after explicit approval
- Rename or move: {% if native_mcp %}`AssetTools` `move` (`path`, `new_path`){% else %}`unreal.EditorAssetLibrary.rename_asset(old_path, new_path)`{% endif %} (leaves a redirector), then fix up redirectors (Content Browser > right-click the folder > Fix Up Redirectors) and save.
- Delete: prefer the human using the editor's Delete dialog, which shows remaining references. Never delete files from disk.
{% if perforce %}
- Perforce: renames and deletes must go through the editor's source control integration so the changelist stays consistent.
{% endif %}
- Re-run the audit afterwards and report what changed.

## Triage
| Symptom | Fix |
|---|---|
| Empty result | Wrong `ROOT` (use `/Game/...`, not a disk path) or the registry is still scanning: keep `search_all_assets(True)` |
| Call times out | Narrow `ROOT`{% if native_mcp %} (or the toolset folder){% endif %}, or run `--headless` with the editor closed |
| `AttributeError` on asset data | Engine API difference; print `dir(a)` and adapt `class_name()` |
| Many false "unreferenced" | Assets loaded by path or via the Asset Manager: apply section 3 before reporting |
