---
id: ue-cpp
title: Unreal C++ conventions
description: "Read before writing C++ in Source/: Epic coding standard, reflection macros, object creation, headers and modules, delegates and asserts."
requires: [cpp]
placement: source
applies_to: ["Source/**", "Plugins/**/Source/**"]
---
## Essentials
- Prefixes `U` UObject, `A` Actor, `F` struct, `E` enum, `I` interface, `T` template, `S` Slate; `b` bools; PascalCase; tabs; `#pragma once`.
- Reflected types need `GENERATED_BODY()`; `#include "X.generated.h"` last; enums are `UENUM(BlueprintType) enum class EFoo : uint8`.
- UObject members: `UPROPERTY()`{% if ue5 %} with `TObjectPtr<T>`{% endif %}; always give exposed properties a `Category`. Raw pointers are fine for parameters and locals.
- Headers forward-declare; `.cpp` files include. New dependency -> add the module to `Build.cs` (Private unless a public header needs it).
- Constructors: `CreateDefaultSubobject` and defaults only. Runtime objects: `NewObject<T>(Outer)`; components created at runtime need `RegisterComponent()`.
- Dynamic delegates (`AddDynamic`) need `UFUNCTION()` handlers; native delegates use `AddUObject`/`AddWeakLambda`. Unbind in `EndPlay`/`Deinitialize`.
- `check()` vanishes in Shipping: no side effects inside; `ensure()` for recoverable bugs plus handling.
- Interfaces: `UINTERFACE` + `IFoo`; check `Obj->Implements<UFoo>()`; call Blueprint-implementable functions via `IFoo::Execute_Func(Obj)`.
- Export cross-module API with `MODULENAME_API`. Runtime modules never include editor headers outside `#if WITH_EDITOR`.
- Renaming reflected names used by assets: add `[CoreRedirects]` in `Config/DefaultEngine.ini`.
- Build with `{{ paths.uak }} build`; structural header changes need a full build with the editor closed.
- Readable first. The project's existing conventions win; where it has none, Epic's: braces on their own line, tabs, one class per header, `public` before `protected` before `private`, short functions that do one thing, early returns over nesting, named constants or `UPROPERTY` settings instead of magic numbers, names that say what and why (`bIsReloading`, `TimeUntilRespawn`), a comment on every class and non-trivial function saying what it is for, and `//` comments inside only for the why the code cannot say.
- Format the code you write or change; never reformat files you did not touch (a mass refactor under agent-safety, and noise in version control).

<!-- details -->
## Details
### Class skeleton
```cpp
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "MyPickup.generated.h"

class USphereComponent;

UCLASS()
class MYGAME_API AMyPickup : public AActor
{
	GENERATED_BODY()

public:
	AMyPickup();

protected:
	virtual void BeginPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;

	UPROPERTY(VisibleAnywhere, Category = "Pickup")
	{% if ue5 %}TObjectPtr<USphereComponent>{% else %}USphereComponent*{% endif %} Trigger;

	UPROPERTY(EditDefaultsOnly, Category = "Pickup", meta = (ClampMin = "0"))
	int32 Amount = 1;

	UFUNCTION()
	void HandleOverlap(UPrimitiveComponent* Comp, AActor* Other, UPrimitiveComponent* OtherComp,
		int32 BodyIndex, bool bFromSweep, const FHitResult& Sweep);
};
```

### Specifiers that matter
- Visibility: `EditAnywhere` (instances), `EditDefaultsOnly` (archetypes), `VisibleAnywhere` (components), `BlueprintReadOnly`/`BlueprintReadWrite`; `Transient` for runtime-only state; `meta=(EditCondition="bUseX")` for dependent settings.
- Functions: `BlueprintCallable`, `BlueprintPure` (cheap, no side effects), `BlueprintImplementableEvent`, `BlueprintNativeEvent` (implement `Func_Implementation`), `CallInEditor` for editor buttons.
- Config: `UCLASS(config=Game)` with `UPROPERTY(Config)`; prefer `UDeveloperSettings` subclasses for project settings pages.
- Deprecation: `UE_DEPRECATED(5.x, "Use Y instead.")` on C++ API; `meta=(DeprecatedFunction, DeprecationMessage="...")` for Blueprint-facing functions.

### Patterns
- Services and managers: subsystems (`UGameInstanceSubsystem`, `UWorldSubsystem`, `ULocalPlayerSubsystem`, `UEngineSubsystem`) instead of singletons or statics.
- Access subsystems with `GetGameInstance()->GetSubsystem<T>()` or `UWorld::GetSubsystem<T>()`; null-check the world (CDOs have none).
- Timers: `GetWorldTimerManager().SetTimer(Handle, this, &ThisClass::Fn, Rate, bLoop)`; clear in `EndPlay`.
- Async load: `UAssetManager::GetStreamableManager().RequestAsyncLoad(Path, FStreamableDelegate::CreateUObject(this, &ThisClass::OnLoaded))`.
- Containers: `TArray`, `TMap`, `TSet`; iterate with range-for; `FindByPredicate`, `RemoveAll`, `Reserve` before bulk adds.
- Strings: `FString::Printf(TEXT("%d"), N)`, `FText::Format(LOCTEXT("Key", "{0} items"), N)` for UI; `FName` comparisons are cheap, `FString` comparisons are not.
- Math: `FMath::Clamp`, `FMath::IsNearlyEqual`, `FMath::FInterpTo`; {% if ue5 %}`FVector`/`FRotator` are double precision.{% else %}`FVector`/`FRotator` are float.{% endif %}

### Readable code
- Order inside a class: `GENERATED_BODY()`, constructor, then overrides, then the class's own API, then properties; each `UPROPERTY`/`UFUNCTION` on the line above its member with a `Category` and, for exposed properties, a `ToolTip` or a comment the editor can show.
- Braces: Allman style (opening brace on its own line), braces on every `if`/`for`/`while` body even when one line, one statement per line.
- Functions: a name that says what happens (`ApplyFallDamage`, not `Process`), fewer than about 40 lines, parameters `const T&` for anything bigger than a pointer, `const` member functions where nothing changes, out-parameters named `Out...`.
- Nesting: return early on the error and the trivial case; a `check`/`ensure` with a message instead of a silent `return` on a programming error.
- Numbers and strings: named constants (`static constexpr float DefaultRespawnSeconds = 5.f;`), `UPROPERTY(EditDefaultsOnly)` for anything a designer might tune, `TEXT()` on every literal, `UE_LOG` with a module category and a message that names the object (`*GetNameSafe(Owner)`).
- Comments: a short block above each class and non-trivial function saying what it is for and any invariant; inside, only the why (an engine quirk, a design decision); no commented-out code, no `TODO` without an owner and a reason.
- Files: one class per header, the `.cpp` in the same order as the header, includes narrowest first with `.generated.h` last, no `using namespace` in headers.

### Includes and IWYU
- Include the narrowest header (`GameFramework/Actor.h`, not `Engine.h` or `EngineMinimal.h`).
- Never include `.cpp` files or `*.generated.h` from other headers.
- Keep public headers light: every change to them rebuilds all dependents.
