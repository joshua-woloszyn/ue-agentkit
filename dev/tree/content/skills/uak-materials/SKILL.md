---
name: uak-materials
description: "Use when building or optimizing Unreal materials and UE5 rendering features: Material Instances and Dynamic Material Instances (MID caching), Material Parameter Collections, Render Targets, Nanite/Lumen/Substrate/MegaLights constraints, shader permutation budgets, and shader complexity verification."
requires: ["features:tech_art"]
roles: [tech-artist]
---
# Materials and UE5 rendering constraints

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Material hierarchy, MIDs, MPCs and Render Targets
- **Master Materials (`M_`) -> Material Instances (`MI_`):** drive visual variants through `MI_` scalar/vector/texture parameters rather than duplicating master materials.
- **Shader permutation discipline:** every `StaticSwitchParameter` doubles shader permutations. Keep static switches rare and deliberate; use runtime scalar lerp/branching only when the saved shader compile cost beats pixel ALU cost.
- **Dynamic Material Instances (MID):** create a `UMaterialInstanceDynamic` once (in `BeginPlay` / `OnConstruction` / widget init) and store it in a `UPROPERTY()` field; update parameters via `SetScalarParameterValue` / `SetVectorParameterValue`. Never call `CreateDynamicMaterialInstance` inside `Tick` or per-hit loops!
- **Material Parameter Collections (`MPC_`):** use `UMaterialParameterCollection` + `GetMaterialParameterCollectionInstance()` for global world-wide parameters (weather, wetness, player position, global wind) instead of looping over every mesh MID each frame.
- **Render Targets (`RT_`):** size explicitly (avoid default oversized textures), clear deliberately (`UKismetRenderingLibrary::ClearRenderTarget2D`), disable unnecessary mip generation/HDR if unused, and release transient runtime targets (`ReleaseRenderTarget2D`) so VRAM does not leak.

## 2. UE5 rendering traps (Lumen, Nanite, Substrate, MegaLights)
- **Nanite:** use for dense opaque/masked static geometry; check `{{ engine.version }}` support before enabling Nanite on skeletal/deformable meshes or splines (`uak-api-check`). Always set **World Position Offset Disable Distance** on foliage/wind materials so distant Nanite clusters stop running WPO.
- **Lumen GI & Reflections:**
  - Avoid relying on small bright emissive meshes as primary light sources — Lumen samples small emissives noisily; use real rect/point/spot lights for stable key lighting.
  - Translucent surfaces cannot write to Lumen surface cache and expensive translucent reflections (`Surface ForwardShading`) spike GPU cost; keep glass/water reflection budgets explicit.
  - Respect mobility and Lumen Scene distance fields (ensure meshes have valid distance fields and reasonable scale).
{% if engine>=5.3 %}
- **Substrate:** check `Config/DefaultEngine.ini` (`r.Substrate=1`) before authoring Substrate slab graphs — never introduce Substrate-only nodes into a legacy PBR project unless the project already opted in.
{% endif %}
{% if engine>=5.5 %}
- **MegaLights:** check `Config/DefaultEngine.ini` (`r.MegaLights.Enable`) before assuming dozens of shadowing dynamic lights are free.
{% endif %}
- Keep material edits out of PIE (`uak-editor` crash guards): stop PIE before modifying or recompiling material assets.

## 3. Verification
- Live/PIE debug console: `stat gpu`, `stat scenerendering`, `viewmode shadercomplexity`, `viewmode quadoverdraw`, `r.Lumen.Visualize.CardPlacement 1` (Lumen surface cache), `viewmode nanitemask` (Nanite coverage).
- Check `{{ paths.uak }} logs --errors` for shader compile failures, missing material parameters, or texture streaming pool overflows (`r.Streaming.PoolSize`).
- Visually inspect the result with `uak-visual-check` (check for grey WorldGridMaterial fallbacks, blown exposure, or translucent sorting bugs) and hand off subjective look-dev review to the human.
