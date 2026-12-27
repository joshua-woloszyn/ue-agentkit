---
name: uak-game-features
description: "Use when building or auditing modular Game Feature plugins (Lyra pattern): GameFeaturePlugin layout and .uplugin metadata, UGameFeatureAction activation/deactivation symmetry, UGameFrameworkComponentManager receivers and IGameFrameworkInitStateInterface init-state chains, and enforcing one-way dependencies from Game Features to core modules."
requires: ["features:game_features"]
roles: [systems-engineer, gameplay-engineer]
---
# Game Features and Modular Gameplay (Lyra pattern)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Ensure both `GameFeatures` and `ModularGameplay` plugins are enabled in `{{ project.uproject }}`{% if cpp %} and add `"GameFeatures"` / `"ModularGameplay"` to `Build.cs` where needed{% endif %}.

## 1. Dependency direction (the non-negotiable invariant)
- **One-way only:** Game Feature plugins (`Plugins/GameFeatures/<FeatureName>/`) may depend on core game modules and engine plugins, **never the reverse**.
- Core game modules and core Blueprints MUST NOT hold hard C++ includes, `Build.cs` dependencies, or hard asset references pointing into `Plugins/GameFeatures/*`.
- Communicate across the boundary using `UGameFrameworkComponentManager`, Gameplay Tags, Gameplay Messages / Events, or core `UInterface`s.

## 2. Game Feature plugin layout & `.uplugin` metadata
Place each feature under `{{ paths.project }}Plugins/GameFeatures/<FeatureName>/`:
- `<FeatureName>.uplugin`: set `"ExplicitlyLoaded": true`, `"BuiltInInitialFeatureState": "Active"` (or `"Installed"` / `"Registered"` / `"Loaded"` when loaded dynamically per mode/experience), and list `"GameFeatures"` / `"ModularGameplay"` in `"Plugins"`.
- Root `UGameFeatureData` Primary Data Asset at `/<FeatureName>/<FeatureName>` (same name as the plugin folder!) holding its `Actions` array and `PrimaryAssetTypesToScan`.
- Register `GameFeatureData` scanning in `Config/DefaultGame.ini` (`[/Script/Engine.AssetManagerSettings]`) if not already present.

## 3. `UGameFeatureAction` symmetric lifecycle
Every `UGameFeatureAction` (built-in `AddComponents`, `AddInputMapping`, `AddWidgets`, `AddAbilities`, or a custom C++ subclass) MUST cleanly undo everything it registered when deactivated:
- Override `OnGameFeatureRegistering` / `OnGameFeatureUnregistering` for static setup and `OnGameFeatureActivating(FGameFeatureActivatingContext&)` / `OnGameFeatureDeactivating(FGameFeatureDeactivatingContext&)` for per-world / PIE-scoped state.
- Track active handles per `FGameFeatureStateChangeContext` / `UWorld` (never store global singleton pointers that leak across multiple PIE worlds or deactivation cycles!).
- Clear every extension handle, added component, input mapping, widget, and delegate inside `OnGameFeatureDeactivating`.

## 4. Receivers and `IGameFrameworkInitStateInterface` chains
- **Receivers:** actors that accept injected components (Characters, PlayerControllers, PlayerStates, GameStates) call `UGameFrameworkComponentManager::AddGameFrameworkComponentReceiver(this)` in `PreInitializeComponents()` and `RemoveGameFrameworkComponentReceiver(this)` in `EndPlay()`.
- **Init-state chains (Lyra pattern):** when components depend on Pawn, PlayerState, Input, and ASC being ready in an unpredictable multiplayer/streaming order, implement `IGameFrameworkInitStateInterface`:
  - Call `RegisterInitStateFeature()` in `OnRegister()` / `BeginPlay` and `UnregisterInitStateFeature()` in `EndPlay()`.
  - Progress deterministically through `InitState.Spawned -> InitState.DataAvailable -> InitState.DataInitialized -> InitState.GameplayReady` via `CheckDefaultInitialization()` / `CanChangeInitState` / `HandleChangeInitState` instead of fragile `BeginPlay` ordering or `Delay` hacks.

## 5. Verification
- Verify zero core-to-feature hard references via `{{ paths.uak }} check refs` (and `rg -n "<FeatureName>" {{ paths.project }}Source` for C++ includes).
- {% if cpp %}Build (`{{ paths.uak }} build`) and run an automation test that activates, exercises, deactivates, and re-activates the Game Feature plugin (verifying injected components/mappings appear cleanly and leave zero leaks on deactivation: `{{ paths.uak }} test`).{% else %}Compile touched assets and verify activating/deactivating the Game Feature plugin cleanly adds and removes its actions in PIE.{% endif %}
- Check `{{ paths.uak }} logs --errors` for `LogGameFeatures` or `LogModularGameplay` warnings.
