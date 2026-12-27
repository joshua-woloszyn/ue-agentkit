---
name: uak-world
description: "Use when building, optimizing or auditing UE5 World Partition levels: runtime grid/cell streaming budgets, One File Per Actor (OFPA) VCS safety, UDataLayerManager (UE 5.3+), Level Instances and Packed Level Actors, HLOD building/validation, and Landscape with Runtime Virtual Textures (RVT)."
requires: ["features:world"]
roles: [world-builder]
---
# World Partition, OFPA, Data Layers, HLOD and Landscape

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. One File Per Actor (OFPA) & VCS safety
World Partition maps store individual actors as hashed `.uasset` files under `Content/__ExternalActors__/` and `Content/__ExternalObjects__/`:
- **Never** hand-move, copy, rename, or delete files inside `__ExternalActors__/` or `__ExternalObjects__/` via the filesystem or raw VCS commands — that silently corrupts level actor registries and orphans GUIDs.
- Always add, edit, move, or delete World Partition actors through the Unreal Editor (or editor link) with source control integration so Unreal tracks the exact external actor package.
{% if perforce %}
- In Perforce, verify edited external actors land in the task changelist (`{{ paths.uak }} cl`, then `{{ paths.uak }} cl --reopen <file>` for files this task changed).
{% endif %}

## 2. Runtime grids, streaming budgets and `IsSpatiallyLoaded`
- Keep `IsSpatiallyLoaded = true` on normal world props, lights, pickups, and NPCs so they stream in/out by cell. Reserve `IsSpatiallyLoaded = false` strictly for global world managers, sky/atmosphere, or persistent gameplay anchors — unbounded non-spatially-loaded actors bloat always-resident memory.
- Match Runtime Grid **Cell Size** and **Loading Range** to traversal speed and visual draw distance (e.g. tighter cell size & shorter range for dense interiors/props, larger cell size & longer range for landmarks/macro structures).
- Avoid hard actor-to-actor cross-cell references between actors in different streaming cells or Data Layers (causes unexpected cell pinning or null refs when one cell unloads); use soft references, Gameplay Tags, or subsystems instead.

## 3. Data Layers (`UDataLayerManager`, UE 5.3+)
- Use `UDataLayerAsset` assets assigned to World Partition actors to toggle world states (day/night, quest phases, interior streaming, destruction swaps).
- {% if engine>=5.3 %}At runtime (C++ / Blueprint), control Data Layers via **`UDataLayerManager`** (`World->GetDataLayerManager()` -> `SetDataLayerRuntimeState(DataLayerAsset, EDataLayerRuntimeState::Activated|Loaded|Unloaded)`). Do **not** use deprecated `UDataLayerSubsystem` runtime methods (UE 5.3+).{% else %}Verify whether `UDataLayerSubsystem` or `UDataLayerManager` is current in this engine version (`uak-api-check`).{% endif %}
- Verify server/client state synchronization if Data Layers affect replicated gameplay spaces.

## 4. Level Instances, HLODs and Landscape / RVT
- **Level Instances (`ALevelInstance`) & Packed Level Actors (`APackedLevelActor`):** use Level Instances for modular editable sub-prefabs (buildings, rooms) and Packed Level Actors to merge static kitbash assemblies into instanced static meshes for draw-call reduction.
- **HLODs:** assign explicit HLOD layers (`UHLODLayer` — Instancing, Merged Mesh, Simplified Mesh, or Approximate Mesh) to large worlds. Build HLODs headless via the `WorldPartitionHLODsBuilder` commandlet (`UnrealEditor-Cmd <Project>.uproject <MapPath> -run=WorldPartitionBuilderCommandlet -Builder=WorldPartitionHLODsBuilder`, editor closed!) or Build > Build HLODs in the editor.
- **Landscape & RVT:** keep Landscape component counts and section sizes balanced for streaming cells; use Runtime Virtual Textures (`URuntimeVirtualTexture` + `ARuntimeVirtualTextureVolume`) for blended terrain/decal/foliage ground shading and verify RVT streaming pool memory (`stat virtualtexturing`).

## 5. Verification
- Live/PIE debug console: `wp.Runtime.ToggleDrawRuntimeHash2D` (verify cells load/unload around the player), `stat streaming`, `stat memory`, `stat scenerendering`.
- Run `{{ paths.uak }} check assets` and `{{ paths.uak }} check refs` (editor closed) to catch broken external actor references or missing Data Layer assets.
- Visually verify streaming boundaries, HLOD transitions, and lighting via `uak-visual-check`, and check `{{ paths.uak }} logs --errors` for World Partition or streaming warnings.
