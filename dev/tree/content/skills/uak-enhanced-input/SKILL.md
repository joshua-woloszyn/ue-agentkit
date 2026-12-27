---
name: uak-enhanced-input
description: "Use when implementing or debugging Unreal Enhanced Input: UInputAction, UInputMappingContext, Triggers and Modifiers, UEnhancedInputLocalPlayerSubsystem priority stacks, UE 5.3+ runtime key rebinding via UEnhancedInputUserSettings (avoiding deprecated UPlayerMappableInputConfig and UInputSettings), game-vs-UI input handoff, and local co-op device mapping."
requires: ["features:enhanced_input"]
roles: [gameplay-engineer, ui-engineer, blueprint-engineer]
---
# Enhanced Input and input routing

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Add `"EnhancedInput"` to `PublicDependencyModuleNames` or `PrivateDependencyModuleNames` in `<Module>.Build.cs` and ensure the `EnhancedInput` plugin is enabled in `{{ project.uproject }}`.{% endif %} Copy-ready C++ binding, UE 5.3+ rebinding snippets, and deprecation list: `references/input-rebinding.md`.

## 1. Actions, Mapping Contexts, Triggers and Modifiers
- **`UInputAction` (`IA_`):** pick the exact `ValueType` (`Digital (bool)`, `Axis1D (float)`, `Axis2D (FVector2D)`, `Axis3D (FVector)`). Set `bTriggerWhenPaused = true` ONLY on actions that must fire during `SetGamePaused` (pause/resume/menu back).
- **`UInputMappingContext` (`IMC_`):** split contexts by gameplay state (`IMC_Default`, `IMC_Vehicle`, `IMC_Swimming`, `IMC_Menu`) rather than cramming everything into one context.
- **Modifiers** transform raw values (`DeadZone`, `SwizzleAxis` for Y/X on W/S, `Negate`, `Scalar`, `Smooth`); **Triggers** decide when events fire (`Pressed`, `Released`, `Down`, `Hold`, `Tap`, `ChordedAction`, `Pulse`).
- **Avoid deprecated APIs:**
  - `UInputSettings` action/axis mappings (deprecated UE 5.1) — do not add new legacy bindings.
  - `UPlayerMappableInputConfig` (deprecated UE 5.3) — use `UEnhancedInputUserSettings` instead.

## 2. Mapping context priority management
1. Always look up the subsystem on the **owning local player** (never hardcoded player index 0):
   {% if cpp %}`ULocalPlayer::GetSubsystem<UEnhancedInputLocalPlayerSubsystem>(PC->GetLocalPlayer())`{% else %}`Get Local Player Subsystem (Enhanced Input Local Player Subsystem)` from the owning `PlayerController`{% endif %}.
2. Add contexts with explicit integer priorities (higher priority wins when keys collide and `bConsumeInput` is true): e.g. `0` = base locomotion, `10` = vehicle/ability override, `50` = modal UI/pause.
3. Always pair `AddMappingContext(IMC, Priority)` with `RemoveMappingContext(IMC)` on state exit, unpossess, or `EndPlay` so stale contexts never leak across respawns or level transitions.
4. {% if cpp %}Bind in `SetupPlayerInputComponent` (Pawn) or `SetupInputComponent` (PlayerController) by casting `InputComponent` to `UEnhancedInputComponent` and calling `BindAction(Action, ETriggerEvent::Triggered, this, &ThisClass::OnMove)`. Keep UI/pause/camera bindings on `PlayerController` if they must survive pawn death/unpossess.{% endif %}

## 3. Runtime key rebinding (UE 5.3+)
- Enable **User Settings** in Project Settings > Enhanced Input (`bEnableUserSettings = true` in `Config/DefaultInput.ini`).
- On each remappable key entry in `IMC_`, mark **Is Player Mappable** and assign a stable `Name` (`MappingName`, e.g. `MoveForward`) and `DisplayName` (`FText`).
- Register every player-mappable `IMC_` at startup via `UEnhancedInputUserSettings::RegisterInputMappingContext(IMC)` (otherwise `MapPlayerKey` silently fails to find the slot!).
- Rebind with `MapPlayerKey(FMapPlayerKeyArgs)`, reset with `UnMapPlayerKey` / `ResetKeyProfileToDefault`, and persist with `AsyncSaveSettings()` (or `SaveSettings()`).

## 4. Game vs. UI input handoff & local co-op
- **Standard UMG handoff:** when opening a modal menu, push `IMC_Menu` (or remove gameplay `IMC_`), switch via `SetInputMode(FInputModeUIOnly)` or `FInputModeGameAndUI`, set `bShowMouseCursor`, and focus the target widget; reverse cleanly on close.
{% if features:commonui %}
- **CommonUI project:** do NOT fight `UCommonUIActionRouterBase` with manual `SetInputMode` calls! Override `GetDesiredInputConfig()` on `UCommonActivatableWidget` (returning `FUIInputConfig(ECommonInputMode::Menu|All|Game, ...)`) and let CommonUI manage cursor, focus, and input routing automatically.
{% endif %}
- **Local co-op / split-screen:** every `ULocalPlayer` owns its own `UEnhancedInputLocalPlayerSubsystem`, `UEnhancedInputUserSettings`, and device mapping (`FPlatformUserId` / `FInputDeviceId` via `IPlatformInputDeviceMapper`). Never share one `APlayerController` lookup or assume gamepad 0 belongs to player 0.

## 5. Verification
- Live/PIE debug console: `showdebug enhancedinput` (verifies active IMCs, priorities, current trigger states, and raw vs. modified values).
- {% if cpp %}Run `{{ paths.uak }} build` and automation tests covering mapping priority conflicts and `UEnhancedInputUserSettings` rebind/save/reload round-trips (`{{ paths.uak }} test`).{% else %}Compile touched Blueprints and run PIE / functional tests verifying input priority, menu handoff, and rebinding (`{{ paths.uak }} test`).{% endif %}
- Check `{{ paths.uak }} logs --errors` for unbound/unregistered mapping warnings.
