---
name: uak-niagara
description: "Use when authoring, wiring or optimizing Niagara VFX systems: duplicating working template emitters, User. namespace parameters, CPU vs GPU simulation targets and fixed GPU bounds, ENCPoolMethod component pooling, UNiagaraEffectType scalability, save-before-PIE crash prevention, and profiling with stat Niagara and fx.Niagara.DumpComponents."
requires: ["features:niagara"]
roles: [tech-artist]
---
# Niagara VFX authoring, pooling and profiling

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Add `"Niagara"` to `Build.cs` when spawning or configuring `UNiagaraComponent` / `UNiagaraFunctionLibrary` from C++.{% endif %}

## 1. Authoring discipline (prevent empty systems and live crashes)
- **Start from a working template:** duplicate an existing working project Niagara System (`NS_`) or Engine template emitter rather than assembling a blank system from scratch (blank systems routinely miss spawn/initialize/renderer modules and emit nothing).
- **Save before PIE (critical crash guard):** after creating or editing a `NS_` / `NE_` asset in the live editor, explicitly save it (`save_asset` / `save_assets`) **before** starting PIE. Live-compiling unsaved Niagara graphs during PIE is a frequent crash trigger.
- **Parameter contract (`User.` namespace):** expose every gameplay-driven input under the `User.` namespace (`User.Color`, `User.Radius`, `User.SpawnRate`) and pass exact matching names & types from code/BP (`SetVariableFloat(TEXT("User.Radius"), R)`, `SetVariableLinearColor`, `SetVariableVec3`). Never rely on direct emitter-internal parameter overrides from gameplay code.

## 2. CPU vs. GPU simulation & Fixed Bounds
| Choice | Use when | Mandatory rules |
|---|---|---|
| **CPU Sim** | Gameplay collisions, events/death callbacks, low particle counts (< ~500), ribbon/mesh trails needing exact CPU reads | Keep per-particle module stacks lean; avoid per-particle line traces at high counts |
| **GPU Sim** | High particle counts (sparks, rain, embers, crowds of sprites) | **ALWAYS enable Fixed Bounds** (`Calculate Bounds Mode = Fixed` with explicit min/max bounds)! Dynamic bounds cannot read back from GPU, so GPU systems with wrong bounds pop out and vanish whenever the emitter origin leaves the frustum. |

- Check Niagara platform/scalability compatibility if targeting mobile or older GPUs (GPU compute shader limits).

## 3. Pooling and `UNiagaraEffectType` scalability
- **Pool transient bursts (impacts, muzzle flashes, footsteps):** spawn with {% if cpp %}`UNiagaraFunctionLibrary::SpawnSystemAtLocation` / `SpawnSystemAttached` using `ENCPoolMethod::AutoRelease`{% else %}`Spawn System at Location` / `Spawn System Attached` with `Pooling Method = Auto Release`{% endif %} (set `bAutoDestroy = true` only when NOT pooling, or let `AutoRelease` return the component to the pool automatically — never manually `DestroyComponent` on an `AutoRelease` pooled component!).
- Assign a project **`UNiagaraEffectType`** to every gameplay Niagara System to enforce max concurrent instance limits, distance/visibility culling, and significance prioritization across scalability tiers.
- For looping persistent VFX (auras, torches), call `Deactivate()` (so particles finish naturally) instead of abrupt `DeactivateImmediate()` unless immediately tearing down.

## 4. Verification and profiling
- Live/PIE debug console:
  - `stat Niagara` (game thread & render thread cost per frame);
  - `fx.Niagara.DumpComponents` (verifies pooled/active components are not leaking over time);
  - `fx.Niagara.DebugDraw.Enabled 1` (visualizes system bounds and culling state).
- For automated offscreen GPU captures on machines with a GPU (editor closed), Unreal supports `-RenderOffscreen` (unlike `-nullrhi`, which skips GPU Niagara rendering).
- Inspect visual appearance, bounds clipping, and fade-out via `uak-visual-check` and check `{{ paths.uak }} logs --errors` for Niagara compile or missing `User.` parameter warnings.
