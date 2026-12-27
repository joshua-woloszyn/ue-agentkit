---
name: uak-pcg
description: "Use when building, extending or debugging UE5 Procedural Content Generation (PCG) graphs: deterministic seeds, exclusion volumes, World Partitioned PCG grids, custom C++ UPCGSettings/IPCGElement or Blueprint PCG nodes, runtime vs editor generation, and profiling point density and instanced mesh cost."
requires: ["features:pcg"]
roles: [world-builder]
---
# Procedural Content Generation (PCG)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Ensure the `PCG` plugin is enabled in `{{ project.uproject }}`{% if cpp %} and `"PCG"` is listed in `Build.cs` when authoring custom C++ PCG nodes{% endif %}.

## 1. Graph hygiene and deterministic generation
- **Deterministic seeds:** always set an explicit `Seed` on `UPCGComponent` / graph nodes (and avoid non-deterministic wall-clock or unordered-map iteration in custom nodes) so regenerating on another teammate's machine or build farm yields identical transforms and instance counts.
- **Exclusion volumes and tags:** exclude roads, buildings, gameplay arenas, and spline corridors using `Get Actor Data` (by Actor Tag or Landscape Spline) -> `Difference` (Binary or Density mode) / `Bounds Modifier` early in the graph before spawning expensive meshes.
- **Keep density & bounds explicit:** prune points (`Density Filter`, `Self Pruning` with accurate mesh bounds) before `Static Mesh Spawner` so overlapping instances do not explode overdraw or collision cost.

## 2. World Partitioned PCG & generation triggers
- For large World Partition maps, enable `bIsPartitioned = true` on `UPCGComponent` and align the PCG grid size (`APCGWorldActor` / `UPCGComponent` grid sizes) with World Partition runtime streaming cells.
- **Never hand-edit generated `APCGPartitionActor`s** or their generated `InstancedStaticMeshComponent`s — treat them as derived outputs regenerated from the `UPCGGraph` + inputs.
- Pick the right `GenerationTrigger`:
  - `GenerateOnLoad` / `GenerateOnDemand`: bake in editor for static scenery (zero runtime CPU cost).
  - `GenerateAtRuntime` (Hierarchical Generation): only when worlds are dynamic or too huge to store baked instances; tightly cap runtime generation budgets (`pcg.RuntimeGeneration.*` CVars) to avoid frame hitches.

## 3. Custom PCG nodes (C++ vs. Blueprint)
{% if cpp %}
- **C++ nodes (preferred for heavy point loops):** subclass `UPCGSettings` (defines input/output pins and `UPROPERTY` parameters; mark `PCG_Overridable` on properties that accept attribute overrides) and `IPCGElement` (implements `ExecuteInternal(FPCGContext* Context) const`).
  - **Thread safety:** PCG runs `ExecuteInternal` on worker threads by default! Override `CanExecuteOnlyOnMainThread(const FPCGContext* Context) const` to return `true` if the node touches `UWorld`, spawns actors, or calls non-thread-safe UObject APIs — otherwise keep it pure data manipulation on `UPCGPointData` / `FPCGPoint` arrays.
  - Verify exact `UPCGSettings` / `IPCGElement` / `FPCGPoint` APIs against `<EngineRoot>/Engine/Plugins/PCG/Source/PCG/Public` via `uak-api-check` (PCG evolved rapidly across UE 5.2–5.9).
{% endif %}
- **Blueprint nodes (`UPCGBlueprintElement`):** good for small prototyping or lightweight metadata transforms; avoid per-point Blueprint loops on tens of thousands of points (move hot loops to C++ or built-in PCG attribute/math nodes).

## 4. Verification and profiling
- **Profile graph cost:** enable PCG profiling in editor or console (`pcg.Graph.Profile`) and inspect node timings + point counts before/after edits; check resulting draw calls and instance counts with `stat scenerendering` and `stat memory`.
- **Determinism check:** clear and regenerate the `UPCGComponent` twice and confirm identical point/instance counts and zero `LogPCG` errors (`{{ paths.uak }} logs --errors`).
- {% if cpp %}Run `{{ paths.uak }} build`, `{{ paths.uak }} check assets`, and `{{ paths.uak }} test`.{% else %}Run `{{ paths.uak }} check assets` and visually verify exclusions, culling, and placement with `uak-visual-check`.{% endif %}
