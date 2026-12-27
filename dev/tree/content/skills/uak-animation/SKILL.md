---
name: uak-animation
description: "Use when building or debugging UE5 animation and character movement systems: UAnimInstance and multi-threaded NativeThreadSafeUpdateAnimation, FAnimInstanceProxy, Montages and preview-safe AnimNotifies, Root Motion, PoseSearch Motion Matching, Choosers, Control Rig, and UCharacterMovementComponent custom movement modes and network prediction."
requires: ["features:animation"]
roles: [gameplay-engineer, tech-artist]
---
# Animation, Motion Matching and Character Movement

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Thread-safe `UAnimInstance` / `FAnimInstanceProxy` and preview-safe `UAnimNotify` snippets: `references/anim-patterns.md`.

## 1. Multi-threaded `UAnimInstance` rules (UE5 critical)
UE5 evaluates Anim Graphs on worker threads (`NativeThreadSafeUpdateAnimation` and Blueprint Property Access fast-path). Breaking thread safety causes intermittent crashes or GC corruption:
- **NEVER access off the Game Thread** (inside `NativeThreadSafeUpdateAnimation`, `FAnimInstanceProxy::Update`, or Thread-Safe Blueprint Functions): `UWorld`, `AActor`, `UActorComponent` methods not explicitly marked `BlueprintThreadSafe`, `GetWorld()`, spawning/destroying objects, line traces, or mutating gameplay state.
- **Correct split:**
  1. Gather plain POD/struct inputs on the Game Thread in `NativeUpdateAnimation(float DeltaSeconds)` or `FAnimInstanceProxy::PreUpdate(UAnimInstance*)` (velocity, acceleration, ground speed, locomotion flags, gameplay tags copied to plain bools/enums).
  2. Compute derived animation floats, blend angles, and state booleans on the worker thread inside `NativeThreadSafeUpdateAnimation(float DeltaSeconds)` (or `FAnimInstanceProxy::Update`) using ONLY those cached plain fields.
- Keep `BlueprintUpdateAnimation` graphs empty or minimal when a C++ `UAnimInstance` handles data gathering so the Anim Graph stays on the fast path (verify zero "Not using Fast Path" compiler notes!).

## 2. Montages, AnimNotifies and Root Motion
- **Montages:** play via `AnimInstance->Montage_Play(Montage, PlayRate)`{% if features:gas %} (or `UAbilityTask_PlayMontageAndWait` inside GAS abilities){% endif %}; bind `FOnMontageBlendingOutStarted` / `FOnMontageEnded` to clean up state on both normal finish and interruption.
- **AnimNotifies (`UAnimNotify` / `UAnimNotifyState`):** notifies execute inside Persona / Animation Editor preview worlds where `GetOwner()` may be `nullptr` or a preview actor without GameMode/PlayerController/GAS! Always guard `if (!MeshComp || !IsValid(MeshComp->GetOwner())) return;` and check `World->IsGameWorld()` before triggering gameplay logic.
- **Root Motion:** set `ERootMotionMode` deliberately (`RootMotionFromMontagesOnly` for action/combat games, `RootMotionFromEverything` only when locomotion itself is root-motion driven).{% if multiplayer %} In multiplayer, use `FRootMotionSource` (`ApplyRootMotionSource`) or replicated montages so `UCharacterMovementComponent` predicts and corrects cleanly across server and client.{% endif %}

{% if engine>=5.4 %}
## 3. Motion Matching (PoseSearch), Choosers and Control Rig
- **PoseSearch / Motion Matching:** pair a `UPoseSearchSchema` (matching skeleton channels + trajectory history/prediction) with `UPoseSearchDatabase` assets and a Character Trajectory component (`UCharacterTrajectoryComponent` or `PoseSearchTrajectoryLibrary`). Keep database clip counts budgeted and verify database indexing builds cleanly (`PoseSearch` plugin enabled).
- **Choosers (`UChooserTable`):** use Chooser tables to map gameplay context (stance, direction, weapon tag) to `UPoseSearchDatabase` or `UAnimMontage` selections instead of deeply nested AnimBP state machines.
- **Control Rig (`UControlRig`):** prefer Control Rig for procedural foot IK, look-at, and weapon aim offsets; keep per-tick solves lean and LOD-gated (`LODThreshold`).
{% endif %}

## 4. `UCharacterMovementComponent` custom movement modes
- Add custom movement states (climbing, mantling, grappling, sliding) via `EMovementMode::MOVE_Custom` + a project `ECustomMovementMode` uint8 enum, overriding `PhysCustom(float deltaTime, int32 Iterations)` and `OnMovementModeChanged`.
- Validate floor/surface transitions with `FindFloor` / `CurrentFloor`, and never teleport/set actor location directly inside `PhysCustom` when `SafeMoveUpdatedComponent` + `SlideAlongSurface` should handle sweeps and collisions.
{% if multiplayer %}
- **Multiplayer prediction:** custom movement inputs/flags MUST be packed into a custom `FSavedMove_Character` (`GetCompressedFlags`, `CanCombineWith`, `SetMoveFor`, `PrepMoveFor`) and `FNetworkPredictionData_Client_Character` (or `UCharacterMovementComponent` move response) so clients do not rubber-band on server corrections.
{% endif %}

## 5. Verification
- Console checks in PIE: `stat anim` (confirm Anim Graph runs on worker thread and stays within ms budget), `a.AnimNode.PoseSearch.Debug 1` (for Motion Matching), `p.NetShowCorrections 1` (for multiplayer movement corrections).
- {% if cpp %}Build (`{{ paths.uak }} build`), compile touched `ABP_` assets (verify zero fast-path warnings and zero `LogBlueprint` errors), and run movement/animation tests (`{{ paths.uak }} test`).{% else %}Compile touched `ABP_` assets and run functional tests (`{{ paths.uak }} test`).{% endif %}
- Check `{{ paths.uak }} logs --errors` and verify visual locomotion/blending via `uak-visual-check` (and human playtest for feel).
