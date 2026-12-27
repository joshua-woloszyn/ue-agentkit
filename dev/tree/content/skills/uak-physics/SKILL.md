---
name: uak-physics
description: "Use when configuring Chaos Physics, collision channels and presets, line/sweep/overlap traces, Hit vs Overlap events, rigid bodies and constraints, or debugging collision mismatches with pxvis collision and show Collision."
roles: [gameplay-engineer, systems-engineer]
---
# Chaos Physics and collision

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Custom collision channels and presets (no ID drift)
- Project collision channels (`ECC_GameTraceChannel1`..`18`) and named presets (`CollisionProfileName`) live in `{{ paths.project }}Config/DefaultEngine.ini` under `[/Script/Engine.CollisionProfile]`.
- **Never reorder, delete, or renumber existing `DefaultChannelResponses` entries** in `DefaultEngine.ini`: saved Blueprints and Static Meshes serialize channel indices, so shifting an entry silently corrupts collision responses across the entire project! Always append new channels at the next unused `ECC_GameTraceChannelN`.
{% if cpp %}
- Define readable channel aliases once in a shared project header (e.g. `inline constexpr ECollisionChannel ECC_Interactable = ECC_GameTraceChannel1;`) and use named collision presets (`SetCollisionProfileName(TEXT("Projectile"))`) instead of scattering magic channel numbers.
{% endif %}

## 2. Traces, sweeps and overlap queries
{% if cpp %}
- Prefer specific channel/profile queries (`World->LineTraceSingleByChannel`, `SweepMultiByProfile`, `OverlapMultiByObjectType`) over expensive `GetAllActorsOfClass` or broad multi-sweeps.
- Configure `FCollisionQueryParams` explicitly:
  - Give every trace a descriptive `TraceTag` (`FCollisionQueryParams(SCENE_QUERY_STAT(WeaponFire), /*bTraceComplex=*/false, OwnerActor)`) so Unreal Insights and `pxvis` attribute trace cost accurately;
  - `Params.AddIgnoredActor(Instigator)` / `AddIgnoredActors(...)` to avoid self-hits;
  - Set `Params.bReturnPhysicalMaterial = true` ONLY when you actually read `Hit.PhysMaterial` (footsteps, impact VFX/SFX);
  - Keep `bTraceComplex = false` (simple collision) unless you specifically need per-poly triangle hits (e.g. decal/precision hitscan).
{% else %}
- Use **Line Trace By Channel** / **Sphere Trace By Profile** with `Actors to Ignore` populated (always include `Self` / owner) and `Trace Complex` off unless per-triangle precision is required.
{% endif %}

## 3. Hit vs. Overlap pitfalls (the #1 source of "events never fire")
Both interacting components must agree on **collision enabled**, **channel response**, and **event generation flags**:
- **Collision Enabled:** `QueryOnly` (traces/overlaps), `PhysicsOnly` (simulation), `QueryAndPhysics` (both). Never leave a trigger volume on `NoCollision` or `PhysicsOnly`.
- **OnComponentHit / NotifyHit fires ONLY when:**
  1. Both sides respond `Block` to each other's Object Type; AND
  2. Movement is a **sweeping** move (`bSweep = true` in `SetActorLocation`/`AddActorWorldOffset` or physics simulation); AND
  3. **Simulation Generates Hit Events** (`bNotifyRigidBodyCollision = true`) is enabled on the simulating/receiving component.
- **OnComponentBeginOverlap fires ONLY when:**
  1. Both sides respond `Overlap` to each other's Object Type (if either is `Ignore`, nothing fires; if both are `Block`, Hit fires instead); AND
  2. **Generate Overlap Events** (`bGenerateOverlapEvents = true`) is enabled on **BOTH** overlapping components!

## 4. Chaos rigid bodies, constraints and tunneling
- **Fast thin projectiles:** enable Continuous Collision Detection (`bUseCCD = true`) only on fast objects that tunnel through walls — never globally.
- **Sleeping & stability:** let idle physics bodies sleep (`WakeRigidBody` only when applying impulses/forces); check `MassInKg` / inertia tensor overrides rather than extreme impulse magnitudes.
- **Constraints (`UPhysicsConstraintComponent`):** lock unused angular/linear DOFs explicitly (`ACM_Locked` / `LCM_Locked`), disable collision between constrained parent/child bodies (`bDisableCollision = true`) when their meshes intersect, and tune projection tolerances instead of cranking substep counts indiscriminately.
- **Never** run physics queries or mutate `UPrimitiveComponent` collision settings off the Game Thread.

## 5. Verification and debugging
- Live/PIE debug console: `show Collision`, `pxvis collision` (draws exact Chaos shapes in world space), `p.Chaos.DebugDraw.Enabled 1`, `stat Chaos`, `stat Physics`.
- {% if cpp %}Run `{{ paths.uak }} build` and automation/functional tests asserting trace hits, overlap entry/exit, and custom channel isolation (`{{ paths.uak }} test`).{% else %}Compile touched Blueprints and run functional tests covering traces, overlaps, and blocking hits (`{{ paths.uak }} test`).{% endif %}
- Check `{{ paths.uak }} logs --errors` for missing collision profiles or invalid channel warnings.
