---
name: uak-data-assets
description: "Use when designing data-driven content pipelines, choosing between UPrimaryDataAsset, UDataTable/UCurveTable and FInstancedStruct, implementing async asset loading with TSoftObjectPtr/TSoftClassPtr and FStreamableManager, configuring UAssetManager scan directories and Asset Bundles in DefaultGame.ini, or verifying cook inclusion."
roles: [gameplay-engineer, systems-engineer, blueprint-engineer]
---
# Data Assets, Asset Manager and async loading

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Copy-ready `UPrimaryDataAsset`, `FStreamableManager` async load, and `DefaultGame.ini` Asset Manager config snippets: `references/asset-manager-config.md`.

## 1. Choose the right data container
| Structure | Best for | Watch out for |
|---|---|---|
| `UPrimaryDataAsset` (`DA_`) | Items, weapons, characters, quests, levels needing per-asset VCS files, Asset Bundles, async loading, and cook rules | Requires `PrimaryAssetTypesToScan` in `DefaultGame.ini` so the Asset Manager discovers and cooks them |
| `UDataAsset` (`DA_`) | Small shared tuning configs (movement params, audio settings) loaded directly by one system | Not discovered automatically by Asset Manager |
| `UDataTable` (`DT_`) / `UCurveTable` (`CT_`) | Large homogeneous spreadsheets (loot rows, stat curves, CSV/JSON import) | One binary asset = team merge bottleneck; hard refs inside any row load for **every** row when the table loads -> use soft refs in row structs! |
{% if ue5 %}
| `FInstancedStruct` / `TInstancedStruct<T>` (`StructUtils`) | Polymorphic per-item fragments or event payloads without spawning `UObject` subobjects | Verify `StructUtils` module/header path in your engine version (`uak-api-check`: moved into `CoreUObject` in UE 5.5+) |
{% endif %}

## 2. Soft references and async loading (never block the game thread)
- Store heavy assets (meshes, textures, audio, Niagara, Blueprint classes) as {% if bp_only %}**Soft Object Reference** / **Soft Class Reference** variables{% else %}`TSoftObjectPtr<T>` / `TSoftClassPtr<T>`{% endif %} rather than hard references.
- **Ban gameplay-thread synchronous loads:** never call {% if bp_only %}`Load Asset Blocking` / `Load Class Asset Blocking`{% else %}`LoadSynchronous()`, `LoadObject<>()`, or `StaticLoadObject()`{% endif %} on hot gameplay paths, ticks, or UI opens (causes frame hitches).
{% if cpp %}
- Load on demand with `UAssetManager::GetStreamableManager().RequestAsyncLoad(...)`, passing `FStreamableDelegate::CreateWeakLambda(this, ...)` (or `CreateUObject`) and holding the returned `TSharedPtr<FStreamableHandle>` while the loaded assets must remain pinned in memory; call `ReleaseHandle()` when done.
{% else %}
- Load on demand with **Async Load Asset** / **Async Load Class Asset** (or **Async Load Primary Asset** / **Async Load Primary Asset List**), check `Is Valid` on completion, and keep the loaded object reference only while needed.
{% endif %}

## 3. Configure `UAssetManager` and Asset Bundles
1. {% if cpp %}Override `GetPrimaryAssetId()` on each `UPrimaryDataAsset` subclass (returning a stable `FPrimaryAssetType` + `GetFName()`). Tag soft properties with `UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, meta = (AssetBundles = "UI"))` or `"Equipped"` so icons load in menus without loading 3D meshes.{% else %}Create a Primary Data Asset Blueprint subclass (`DA_Item_*`) and group soft references into Asset Bundles (e.g. `UI` vs `Gameplay`) in Class Defaults / variable metadata.{% endif %}
2. Register the scan rule in `{{ paths.project }}Config/DefaultGame.ini` under `[/Script/Engine.AssetManagerSettings]` (`+PrimaryAssetTypesToScan=(PrimaryAssetType="Item",AssetBaseClass=...,bHasBlueprintClasses=...,Directories=((Path="/Game/Data/Items")),Rules=(CookRule=AlwaysCook))`).
3. Never edit `DefaultGame.ini` without confirmation under `ask` autonomy (check `agent-safety.md`).
4. Load by bundle via {% if cpp %}`UAssetManager::Get().LoadPrimaryAsset(Id, { FName("UI") }, Delegate)` or `ChangeBundleStateForPrimaryAssets`{% else %}`Async Load Primary Asset` with the desired `Load Bundles` array{% endif %}.

## 4. Verify cook inclusion and runtime loading
Assets referenced only by soft path or Primary Asset ID will be **missing in packaged builds** if not covered by a Primary Asset Rule or `DirectoriesToAlwaysCook` / `MapsToCook` in `DefaultGame.ini`!
1. Check `DefaultGame.ini` has either `PrimaryAssetTypesToScan` with `CookRule=AlwaysCook` (or explicit chunk/label references) or `+DirectoriesToAlwaysCook=(Path="/Game/Data/...")`.
2. {% if cpp %}Build (`{{ paths.uak }} build`) and run an automation test verifying `UAssetManager::Get().GetPrimaryAssetIdList(...)` returns expected IDs and async load resolves cleanly (`{{ paths.uak }} test`).{% else %}Compile touched Blueprints and run a functional test verifying async load resolves (`{{ paths.uak }} test`).{% endif %}
3. {% if !plugin_project %}Run `{{ paths.uak }} check assets` (or a cook smoke test via `{{ paths.uak }} package`){% else %}Run a plugin build/package check (`{{ paths.uak }} package`) and validate in a host game project{% endif %} and inspect `{{ paths.uak }} logs --errors` for missing-package or Asset Manager scan warnings.
