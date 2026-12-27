---
name: uak-ui
description: "Use when building or debugging UMG widgets, Slate widgets, CommonUI menus/layer stacks, or MVVM ViewModels: CreateWidget owning-player context, BindWidget/BindWidgetOptional, NativeConstruct/NativeDestruct delegate cleanup, InvalidationBox/RetainerBox, virtualized ListView/TileView, CommonUI gamepad focus routing, and MVVM bindings over Tick."
requires: ["features:ui"]
roles: [ui-engineer, blueprint-engineer]
---
# UMG, Slate, CommonUI and MVVM ViewModels

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Add `"UMG"`, `"Slate"`, `"SlateCore"`{% if features:commonui %}, `"CommonUI"`, `"CommonInput"`{% endif %} to `Build.cs` as needed. Copy-ready `UUserWidget`, `UCommonActivatableWidget`, and `UMVVMViewModelBase` snippets: `references/ui-patterns.md`.{% endif %}

## 1. Widget creation, binding and lifetime hygiene
- **Owning player:** always pass the specific owning `APlayerController` to {% if cpp %}`CreateWidget<UMyWidget>(OwningPC, WidgetClass)`{% else %}`Create Widget` (`Owning Player` pin){% endif %}. Never pass `nullptr`, `GetWorld()` alone, or hardcoded player index 0 when creating player HUD/menus (breaks split-screen and input routing).
- **Removal:** always call `RemoveFromParent()` (never `RemoveFromViewport()`, deprecated in UE 5.1).
{% if cpp %}
- **Widget references:** bind designer-placed sub-widgets with `UPROPERTY(meta = (BindWidget))` (enforces exact name & type at WBP compile time) or `meta = (BindWidgetOptional)` (always null-check!).
- **Lifecycle cleanup (prevents zombie UI & duplicate callbacks):**
  - `NativeOnInitialized()`: runs **once** per widget instance — safe for one-time internal button bindings (`OnClicked.AddDynamic`) that never depend on external actors.
  - `NativeConstruct()` / `NativeDestruct()`: runs **every time** the widget is added to or removed from a viewport/parent! Every external delegate, subsystem, ASC, or ViewModel listener bound in `NativeConstruct()` MUST be unbound in `NativeDestruct()`.
{% else %}
- Bind button clicks and external events cleanly: unbind external actor/component dispatchers in `Event Destruct` so removed widgets never stay alive or fire twice when re-added.
{% endif %}

## 2. Performance: event-driven updates, invalidation and virtualization
- **Never bind widget properties to per-frame Blueprint functions or `Event Tick`:** push updates from delegates, events, or MVVM ViewModels.
- **Static or infrequent subtrees:** wrap HUD panels that rarely change in `InvalidationBox` (caches Slate paint geometry; call `InvalidateLayoutAndVolatility` only when data changes). Use `RetainerBox` only when you need post-process shader effects or explicit render-rate throttling (costs a render target!).
- **Large scrolling lists (inventory, quest log, scoreboard):** use virtualized `ListView` / `TileView` (`IUserObjectListEntry` + `NativeOnListItemObjectSet` / `Event On List Item Object Set`) instead of spawning hundreds of widgets inside a `ScrollBox`. Reset entry visual state cleanly on reuse because list entries are pooled!

{% if cpp %}
## 3. Slate basics (`SWidget`)
- Use Slate directly (`SCompoundWidget`, `SNew`, `SAssignNew`, `SLATE_BEGIN_ARGS` / `SLATE_END_ARGS`) for editor tools, high-frequency custom drawing (`OnPaint`), or reusable low-level primitives wrapped by a `UWidget`.
- Never hold raw `UObject*` inside a Slate widget without `TWeakObjectPtr` or `FGCObject` (Slate widgets are `TSharedPtr`-managed, invisible to Unreal GC!).
{% endif %}

{% if features:commonui %}
## 4. CommonUI layer stacks and gamepad navigation
- Organize root HUD, menus, modals, and prompts into `UCommonActivatableWidgetStack` layers (e.g. `UI.Layer.Game`, `UI.Layer.GameMenu`, `UI.Layer.Menu`, `UI.Layer.Modal`) inside a `PrimaryGameLayout` rather than ad-hoc `AddToViewport(ZOrder)`.
- Push screens via `AddWidget` / `PushWidget` on the target layer stack; close via `DeactivateWidget()`.
- **Gamepad focus:** override `NativeGetDesiredFocusTarget()` (BP: `BP_GetDesiredFocusTarget`) on every `UCommonActivatableWidget` to return the default focusable button/list, and override `GetDesiredInputConfig()` to control Game vs Menu input routing through `UCommonUIActionRouterBase`.
{% endif %}

{% if engine>=5.1 %}
## {% if features:commonui %}5{% else %}4{% endif %}. MVVM ViewModels (`ModelViewViewModel` plugin)
- Prefer `UMVVMViewModelBase` over per-frame property bindings when wiring complex state (health, inventory, settings) to UMG.
{% if cpp %}
- Mark observable fields `UPROPERTY(BlueprintReadWrite, FieldNotify, Setter, Getter)` and update them through `UE_MVVM_SET_PROPERTY_VALUE(Member, NewValue)` (or `UE_MVVM_BROADCAST_FIELD_VALUE_CHANGED(GetComputedValue)` for derived getters).
{% else %}
- Enable the `ModelViewViewModel` plugin, create a `MVVMViewModelBase` Blueprint, bind widget properties in the View Bindings panel (`One Way to Widget` / `Two Way`), and trigger Field Notify updates only when values change.
{% endif %}
{% endif %}

## Verification
- {% if cpp %}Build (`{{ paths.uak }} build`), compile all touched `WBP_` Blueprints, and run UI/ViewModel automation tests (`{{ paths.uak }} test`).{% else %}Compile all touched `WBP_` Blueprints and run functional tests (`{{ paths.uak }} test`).{% endif %}
- Visually verify layout, anchoring, DPI scaling, and focus highlight with `uak-visual-check` (if editor link is active) and check `{{ paths.uak }} logs --errors` for `Accessed None`, missing `BindWidget`, or Slate warnings.
- Ask the human to verify live gamepad/mouse focus switching and feel in PIE.
