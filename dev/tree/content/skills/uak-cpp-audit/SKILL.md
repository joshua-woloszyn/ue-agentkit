---
name: uak-cpp-audit
description: "Use when auditing Unreal C++ code for GC crashes, dangling pointers, lifecycle bugs, or unnecessary tick cost - before merging C++ changes or when hunting access violations and ensure failures. Static read-only ripgrep audit covering raw UObject* members/containers missing UPROPERTY or TObjectPtr, unsafe lambda/timer captures, CreateDefaultSubobject misuse, unregistered runtime components, missing Super:: calls, IsValid() gaps, and avoidable Tick loops."
requires: [cpp]
roles: [gameplay-engineer, systems-engineer, code-reviewer]
---
# UE5 C++ UObject, GC and lifecycle audit (static, read-only)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**Report only; change nothing unless asked.** When invoked as `code-reviewer`, never edit files. Search roots, defined once:
- bash: `S="{{ paths.project }}Source {{ paths.project }}Plugins"` (use `$S` unquoted)
- PowerShell: `$S = "{{ paths.project }}Source", "{{ paths.project }}Plugins"`

Without ripgrep use `grep -rnE --include=*.h --include=*.cpp` with the same patterns. Grep only finds candidates: open every hit and confirm it before reporting. Helper script for multi-line UPROPERTY and `Super::` scanning: `references/cpp-audit-checks.md`.

## Step 1 - Raw UObject members and containers missing `UPROPERTY()`
```
rg -n "^\s*(?:const\s+)?(?:class\s+)?[UA][A-Z]\w*\s*\*|T(?:Array|Map|Set)<[^>]*(?:[UA][A-Z]\w*\*|TObjectPtr<)" $S -g "*.h"
```
Open each class/struct hit and flag:
- Any `UObject*`/`AActor*`/`UActorComponent*` member or `TArray`/`TMap`/`TSet` of UObjects on a `UCLASS` or `USTRUCT` without `UPROPERTY()` immediately above it (invisible to GC -> dangling pointer crash).
{% if ue5 %}
- Header member pointers on UE5 using raw `UFoo*` instead of `TObjectPtr<UFoo>` (flag Low unless `UPROPERTY()` is also missing, which is High).
{% endif %}
- Plain C++ (`F*` non-`USTRUCT`) classes holding raw `UObject*` without `TWeakObjectPtr`, `TStrongObjectPtr`, or `FGCObject::AddReferencedObjects`.
- `TSharedPtr`/`TUniquePtr` wrapping any `UObject`-derived type (High: double-free / GC corruption).

## Step 2 - Unsafe `this` or UObject captures in lambdas, delegates and timers
```
rg -n "(?:BindLambda|AddLambda|CreateLambda|SetTimer|AsyncTask|UE::Tasks::Launch)\s*\(" $S -g "*.cpp"
rg -n "\[\s*(?:this|=|&)\b" $S -g "*.cpp"
```
Flag:
- Any async callback, timer lambda, or persistent delegate capturing raw `[this]` or raw `UObject*` instead of `[WeakThis = TWeakObjectPtr<ThisClass>(this)]` (or `AddWeakLambda` / `CreateWeakLambda`) with an `if (!WeakThis.IsValid()) return;` guard.
- `AddDynamic` / `SetTimer` bindings in `BeginPlay` or `NativeConstruct` that are never unbound/cleared in `EndPlay` / `NativeDestruct`.

## Step 3 - `CreateDefaultSubobject` outside constructors & unregistered runtime components
```
rg -n "CreateDefaultSubobject\b" $S -g "*.cpp"
rg -n "NewObject\s*<[^>]*Component[^>]*>" $S -g "*.cpp"
```
Flag:
- `CreateDefaultSubobject` called anywhere outside a class constructor (`AMyActor::AMyActor(...)`) -> crashes or corrupts CDOs.
- Runtime `NewObject<U*Component>(Owner)` not followed by `RegisterComponent()` (and `AttachToComponent()` for `USceneComponent` subclasses).
- Raw `new U*` / `delete` on any `UObject` subclass.

## Step 4 - Missing `Super::` calls in lifecycle overrides
```
rg -n "::(BeginPlay|EndPlay|Tick|TickComponent|PostInitializeComponents|SetupPlayerInputComponent|GetLifetimeReplicatedProps|Initialize|Deinitialize)\s*\(" $S -g "*.cpp"
```
Open each definition and confirm it calls `Super::<Method>(...)` on all non-error paths (missing `Super::BeginPlay()` breaks Blueprint `ReceiveBeginPlay` and replication setup; missing `Super::EndPlay()` leaks timers/components; missing `Super::GetLifetimeReplicatedProps()` drops inherited replicated properties).

## Step 5 - `IsValid()` misuse on UObjects and Actors
```
rg -n "if\s*\(\s*!?\s*(?:GetOwner\(\)|GetInstigator\(\)|GetPawn\(\)|GetController\(\)|Target\w*|Owner\w*|Actor\w*)\s*(?:!= nullptr|== nullptr)?\s*\)" $S -g "*.cpp"
```
Flag raw truthiness checks (`if (TargetActor)`) on actors or UObjects that may have been destroyed or marked as garbage (`IsValid(TargetActor)` checks both null and pending-kill/garbage state). Raw null checks are fine on non-UObject structs/pointers and inside constructors.

## Step 6 - Avoidable `Tick` loops and per-frame scans
```
rg -n "bCanEverTick\s*=\s*true|GetAllActorsOfClass|LoadSynchronous\s*\(" $S -g "*.cpp"
```
Flag:
- `bCanEverTick = true` on actors/components whose `Tick` is empty, only polls state that an event/delegate/timer can drive, or never disables tick when idle.
- `UGameplayStatics::GetAllActorsOfClass` or `LoadSynchronous()` inside `Tick` or hot gameplay functions.

## Output and verification
Report a findings table (High = crash/UB/GC corruption; Medium = lifecycle bug, leak, or frame hitch; Low = UE5 convention cleanup):
```
| # | Severity | Check | Location | Finding | Suggested fix |
|---|---|---|---|---|---|
| 1 | High | GC member | Source/Game/Weapon.h:34 | CachedOwner is raw AActor* without UPROPERTY() | Add UPROPERTY() TObjectPtr<AActor> or TWeakObjectPtr<AActor> |
```
End with counts per severity and what static grep cannot verify (runtime ownership, Blueprint overrides). After applying any approved fixes, verify with {% if !plugin_project %}`{{ paths.uak }} check headers`, {% endif %}`{{ paths.uak }} build`, and `{{ paths.uak }} test`.
