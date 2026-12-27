---
name: uak-cameras
description: "Use when building or debugging Unreal gameplay cameras: USpringArmComponent and first/third-person rigs, APlayerCameraManager view-target blends (SetViewTargetWithBlend), UCameraModifier stacks, UCameraShakeBase shakes, FOV and ultrawide aspect-ratio constraints, split-screen cameras, and UE5's Gameplay Cameras plugin."
requires: ["!plugin_project"]
roles: [gameplay-engineer, blueprint-engineer]
---
# Gameplay Cameras

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Spring Arm and first/third-person camera rigs
- **Third-person (`USpringArmComponent` + `UCameraComponent`):**
  - Attach `UCameraComponent` to `USpringArmComponent::SocketName` (`SpringArm->bUsePawnControlRotation = true`, `Camera->bUsePawnControlRotation = false`).
  - Configure `ProbeChannel` (default `ECC_Camera`; ensure thin foliage/triggers/projectiles ignore `ECC_Camera` so the boom does not snap forward!) and `ProbeSize` (`12.f` typical) to prevent wall clipping.
  - Use `bEnableCameraLag` / `bEnableCameraRotationLag` with explicit `CameraLagMaxDistance` caps so fast dashes/teleports never leave the camera stranded behind geometry.
- **First-person:** attach `UCameraComponent` to the capsule/head socket with `bUsePawnControlRotation = true`, keep pitch clamped on `APlayerCameraManager` (`ViewPitchMin` / `ViewPitchMax`, e.g. `-85` to `85` to avoid gimbal flip), and separate first-person weapon/arms meshes (`bOnlyOwnerSee` / `bOwnerNoSee`) cleanly.

## 2. `APlayerCameraManager`, View Targets, Modifiers and Shakes
- **Smooth camera transitions:** blend between character, vehicle, security cam, or cutscene actors using `PC->SetViewTargetWithBlend(NewTarget, BlendTime, VTBlend_Cubic, BlendExp, bLockOutgoing)` rather than teleporting or disabling camera components manually.
- **Additive camera effects (`UCameraModifier`):** implement ADS zoom/FOV shifts, hit tilt, lean, recoil punch, and death slow-roll as composable `UCameraModifier` subclasses (`PlayerCameraManager->AddNewCameraModifier(...)`, overriding `ModifyCamera`) so systems stack cleanly instead of overwriting each other's transforms/FOV.
- **Camera shakes:** use **`UCameraShakeBase`** with a shake pattern (`UPerlinNoiseCameraShakePattern` / `UWaveOscillatorCameraShakePattern`) triggered via `PC->ClientStartCameraShake(...)` (or `PlayerCameraManager->StartCameraShake(...)`). Do **not** use deprecated legacy `UMatineeCameraShake` (`uak-api-check`). Always expose a player accessibility scale multiplier (0..1) for motion sensitivity.

## 3. FOV, aspect ratios and split-screen
- Check `Config/DefaultEngine.ini` (`[/Script/Engine.LocalPlayer]`, `AspectRatioAxisConstraint`):
  - `AspectRatio_MaintainYFOV` (Hor+): recommended default for modern 16:9 and ultrawide monitors so ultrawide users do not get vertically cropped/zoomed.
  - `AspectRatio_MaintainXFOV` (Vert-): only when deliberate; verify ultrawide (21:9 / 32:9) does not clip UI or weapon models.
{% if local_coop %}
- **Local co-op / split-screen:** every `ULocalPlayer` has its own `APlayerController` and `APlayerCameraManager`. Never query camera location/FOV via player index 0; scale HUD/crosshair and aspect-ratio constraints for half-width or half-height viewports.
{% else %}
- Always read camera state from the owning `APlayerController->PlayerCameraManager` rather than hardcoded player index 0.
{% endif %}

{% if ue5 %}
## 4. UE5 Gameplay Cameras plugin (`GameplayCameras`)
- UE5's `GameplayCameras` plugin introduces data-driven `UCameraAsset`, `UCameraRigAsset`, blend stacks, and modular camera nodes (boom arm, smooth damp, framing, collision).
- **Check plugin maturity & version first (`uak-api-check`):** inspect `<EngineRoot>/Engine/Plugins/Cameras/GameplayCameras/GameplayCameras.uplugin` (`IsExperimentalVersion` / `IsBetaVersion`) and local headers before adopting it — node classes and C++ APIs changed significantly across UE 5.4–5.9. Only migrate an existing camera stack to `GameplayCameras` when the project already uses it or the human explicitly chooses it.
{% endif %}

## 5. Verification
- Live/PIE debug console: `showdebug camera` (shows active ViewTarget, POV location/rotation/FOV, active camera modifiers, and blend weights), `show Collision` (check `ECC_Camera` boom probe).
- {% if cpp %}Run `{{ paths.uak }} build` and automation tests covering view-target blends, pitch clamping, and modifier stacking/removal (`{{ paths.uak }} test`).{% else %}Compile touched Blueprints and run PIE / functional tests (`{{ paths.uak }} test`).{% endif %}
- Visually verify framing, wall-collision behavior, and ultrawide/aspect-ratio framing via `uak-visual-check`, and have the human playtest live camera feel and motion comfort.
