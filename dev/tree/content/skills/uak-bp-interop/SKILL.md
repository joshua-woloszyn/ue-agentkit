---
name: uak-bp-interop
description: "Use when designing clean C++/Blueprint boundaries or migrating heavy Blueprint logic into C++: choosing BlueprintNativeEvent vs BlueprintImplementableEvent, safe UInterface Execute_* calls, UBlueprintAsyncActionBase latent nodes, UFUNCTION/UPROPERTY metadata, and step-by-step Blueprint-to-C++ reparenting with CoreRedirects and compile verification."
requires: [cpp, blueprints]
roles: [gameplay-engineer, blueprint-engineer, systems-engineer]
---
# C++/Blueprint interop and Blueprint-to-C++ migration

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

High-level BP/C++ split rules live in `{{ paths.agentkit }}rules/ue-blueprint.md` and `{{ paths.agentkit }}rules/ue-cpp.md`; use this skill for concrete bridge design and safe migration. Copy-ready templates: `references/interop-patterns.md`.

## 1. Choose the right C++ -> Blueprint hook
| Need | Specifier / pattern | Pitfall to avoid |
|---|---|---|
| C++ default behavior that BP may extend/override | `BlueprintNativeEvent` (implement `Foo_Implementation` in C++) | Tell designers to keep the **Parent** call node if they want the C++ base logic |
| Pure cosmetic/presentation hook with no C++ body | `BlueprintImplementableEvent` | Never put authoritative gameplay rules inside a BP-only hook |
| Push event to multiple BP listeners | `DECLARE_DYNAMIC_MULTICAST_DELEGATE_*` + `UPROPERTY(BlueprintAssignable)` | Always `Unbind` / `RemoveDynamic` on `EndPlay` / `NativeDestruct` |
| Decoupled contract implemented by C++ OR pure Blueprints | `UINTERFACE(MinimalAPI, BlueprintType)` + `IFoo` | **Never** rely on `Cast<IFoo>(Obj)` alone — pure Blueprint implementers fail C++ `Cast<IFoo>`! Always check `Obj->Implements<UFoo>()` and call `IFoo::Execute_Func(Obj, ...)` |
| Multi-frame / async operation with BP exec output pins | Subclass `UBlueprintAsyncActionBase` (`Activate()`, `RegisterWithGameInstance()`, `SetReadyToDestroy()`) | Calling neither `SetReadyToDestroy()` nor binding `RegisterWithGameInstance()` leaks the action object forever |

## 2. High-value `UPROPERTY` and `UFUNCTION` metadata
- **Spawning & editing:** `meta=(ExposeOnSpawn="true")` (requires `BlueprintReadWrite` or `BlueprintReadOnly` + `EditAnywhere`/`ExposeOnSpawn`), `meta=(ClampMin="0", ClampMax="100", UIMin="0", UIMax="100")`, `meta=(EditCondition="bUseCustom", EditConditionHides)`.
- **Encapsulation:** `meta=(AllowPrivateAccess="true")` on private `UPROPERTY` fields exposed to Blueprints.
- **UMG binding:** `meta=(BindWidget)` (compile error if missing in WBP) and `meta=(BindWidgetOptional)` (nullable in WBP).
- **Clean BP nodes:** `meta=(DisplayName="...")`, `meta=(AutoCreateRefTerm="Tags")` (lets BP leave `const T&` pin unwired), `meta=(DefaultToSelf="WorldContextObject", HidePin="WorldContextObject")`, `meta=(DeterminesOutputType="ActorClass")` (auto-casts return pin to chosen `TSubclassOf`).
- **Deprecation before removal:** `meta=(DeprecatedFunction, DeprecationMessage="Use NewFunc instead")` for BP functions.

## 3. Safe Blueprint-to-C++ migration workflow
1. **Impact check first:** run `{{ paths.uak }} impact /Game/Path/BP_Target` (and check editor referencers via `uak-editor` or `{{ paths.uak }} check refs /Game/Path/BP_Target`) to find every child Blueprint, map actor, Data Asset, and caller referencing `BP_Target` or its variables/functions.
2. **Inspect the Blueprint:** read its parent class, variables, components, functions, and defaults (`uak-graph-explain` or live editor tools).
3. **Create the C++ base class (`uak-new-class`):**
   - Match existing variable names, types, categories, and default values carefully — or plan explicit `[CoreRedirects]` if renaming.
   - Keep `CreateDefaultSubobject` component names distinct from existing SCS Blueprint component names (name collisions corrupt serialized instances), or migrate one component at a time.
4. **Build with the editor closed:** structural header/UHT changes are never Live Coding safe. Ask the human to save and close the editor, then run `{{ paths.uak }} build`.
5. **Reparent the Blueprint:**
   - Open the editor (or use `unreal.BlueprintEditorLibrary.reparent_blueprint(bp, new_parent_class)`), reparent `BP_Target` to the new C++ base class, and save.
   - Remove the migrated duplicate Blueprint variables/functions **only after** wiring callers to the inherited C++ members (or after adding `[CoreRedirects]` in `{{ paths.project }}Config/DefaultEngine.ini` for `+ClassRedirects`, `+PropertyRedirects`, `+FunctionRedirects`).
6. **Compile & verify every dependent Blueprint:**
   - Compile `BP_Target` and every referencing Blueprint (or run `-run=CompileAllBlueprints` headless with the editor closed).
   - Run `{{ paths.uak }} logs --errors` (zero `LogBlueprint` errors/warnings, zero `Accessed None`).
   - Run `{{ paths.uak }} check assets` and `{{ paths.uak }} test` (confirm >0 tests ran and passed).
   - Keep `[CoreRedirects]` until all dependent assets have been resaved and verified.
