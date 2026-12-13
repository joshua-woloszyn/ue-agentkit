---
name: uak-replication-audit
description: "Use when reviewing C++ networking code for replication bugs or cheat vectors - before merging network changes, after adding Replicated properties or RPCs, or when clients desync. A step-by-step ripgrep audit for Replicated properties missing from GetLifetimeReplicatedProps, Server RPCs without validation or with trusting parameters, NetMulticast misuse, missing HasAuthority guards and push-model MARK_PROPERTY_DIRTY gaps, ending in a findings table."
requires: [multiplayer, cpp]
---
# Replication audit (static, read-only)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Report only; change nothing unless asked. Search roots, defined once:
- bash: `S="{{ paths.project }}Source {{ paths.project }}Plugins"` and use `$S` unquoted
- PowerShell: `$S = "{{ paths.project }}Source", "{{ paths.project }}Plugins"`

Without ripgrep use `grep -rnE --include=*.h --include=*.cpp` with the same patterns (`\w` -> `[A-Za-z0-9_]`). Grep only finds candidates: open every hit and confirm it before reporting. Blueprint replication is invisible to this audit; say so in the report.

## Step 1 - Replicated properties are registered
```
rg -n -A2 "UPROPERTY\([^)]*Replicated" $S -g "*.h"
rg -n "GetLifetimeReplicatedProps|DOREPLIFETIME\w*\(|DISABLE_REPLICATED_PROPERTY" $S -g "*.cpp"
```
For each class with Replicated/ReplicatedUsing members check that:
- every member appears in a `DOREPLIFETIME*(AClass, Member ...)` (or `DISABLE_REPLICATED_PROPERTY`) in that class's `GetLifetimeReplicatedProps`;
- the override calls `Super::GetLifetimeReplicatedProps(OutLifetimeProps)` and the .cpp includes `Net/UnrealNetwork.h`;
- `ReplicatedUsing=OnRep_X` has a matching `UFUNCTION() void OnRep_X(...)`;
- the actor sets `bReplicates = true` (components: `SetIsReplicatedByDefault(true)`).

UPROPERTY macros split over several lines escape the one-line pattern; `references/rep-props-check.md` has a script that cross-checks declarations and registrations automatically. Runtime evidence, if logs exist: `rg -n "not registered in GetLifetimeReplicatedProps" {{ paths.project }}Saved/Logs`.

## Step 2 - Server RPCs validate and don't trust the client
```
rg -n -A2 "UFUNCTION\([^)]*\bServer\b" $S -g "*.h"
rg -n -A3 "_Validate\(" $S -g "*.cpp"
rg -n -A2 "UFUNCTION\([^)]*\bServer\b" $S -g "*.h" | rg -i "damage|health|score|amount|gold|coin|currency|price|cost|ammo|xp|cooldown|bsuccess|bhit|FHitResult|FTransform|location|velocity|rotation|time"
```
Flag:
- no `WithValidation` although parameters need bounds (indices, amounts, targets);
- a `_Validate` that only does `return true;`;
- parameters that state an outcome instead of an intent (damage dealt, hit result, new position, item granted, success flag): the server must recompute or clamp (trace, range, cooldown, ownership, inventory);
- `Reliable` Server RPCs sent every frame (Tick, axis input): make them Unreliable or throttle them.

`_Validate` returning false disconnects the client: use it for impossible input and reject softer cases inside `_Implementation`.

## Step 3 - NetMulticast carries events, not state
```
rg -n -A2 "UFUNCTION\([^)]*NetMulticast" $S -g "*.h"
rg -n "\b<FunctionName>\(" $S -g "*.cpp"      # call sites of each multicast found above
```
Flag:
- persistent state sent by multicast (door open, score, equipped item): late joiners and newly relevant clients miss it -> replicated property + OnRep;
- `Reliable` multicasts at high frequency (per shot, per tick) -> Unreliable for cosmetics;
- call sites that may run on a client (there the multicast runs locally only);
- gameplay logic (damage, spawning, scoring) inside the `_Implementation`: it runs on every machine.

## Step 4 - Authority guards
```
rg -n "SpawnActor|Destroy\(|ApplyDamage|TakeDamage|SetLifeSpan|ServerTravel" $S -g "*.cpp"
rg -n "::BeginPlay\(|::Tick\(|BeginOverlap|NotifyHit|OnHit|SetTimer|::OnRep_" $S -g "*.cpp"
rg -n "\b<ReplicatedProp>\s*([-+*/]?=[^=]|\+\+|--)" $S -g "*.cpp"      # writes to each property from step 1
```
Code that runs on every machine (BeginPlay, Tick, overlap/hit events, timers, OnRep functions, multicast bodies) must not change replicated state, spawn replicated actors, destroy or apply damage without `HasAuthority()` / `GetLocalRole() == ROLE_Authority` (or an early `if (!HasAuthority()) return;`). Client-only branches use `IsLocallyControlled()` or `GetNetMode() == NM_Client`.

## Step 5 - Push-model dirty marking
{% if net.push_model %}
Push model is enabled in this project.
```
rg -n "bIsPushBased\s*=\s*true|DOREPLIFETIME_WITH_PARAMS" $S -g "*.cpp"
rg -n "MARK_PROPERTY_DIRTY" $S -g "*.cpp"
```
For every push-based property, each write (step 4 pattern) must be followed on the same code path by `MARK_PROPERTY_DIRTY_FROM_NAME(AClass, Prop, this)`; otherwise the change never replicates. Usual gaps: writes from other classes, array element edits (`Items[i].Count++`, `Items.Add`), helper functions, and BlueprintReadWrite access (prefer BlueprintReadOnly plus a C++ setter that marks dirty). FFastArraySerializer arrays use `MarkItemDirty`/`MarkArrayDirty`. The module needs `NetCore` and `#include "Net/Core/PushModel/PushModel.h"`.
{% else %}
Push model was not detected. If `rg -n "bIsPushBased" $S` finds hits anyway, audit them: every write to a push-based property needs `MARK_PROPERTY_DIRTY_FROM_NAME(AClass, Prop, this)`.
{% endif %}

## Output
```
| # | Severity | Check | Location | Finding | Suggested fix |
|---|---|---|---|---|---|
| 1 | High | RPC trust | Source/Game/Weapon.h:42 | ServerFire(FHitResult Hit) trusts the client's hit | Re-trace on the server; check range, cooldown, ammo |
| 2 | Medium | Registration | Source/Game/Door.h:18 | bIsOpen is Replicated but has no DOREPLIFETIME | Add DOREPLIFETIME(ADoor, bIsOpen) |
```
Severity: High = exploitable or permanent desync; Medium = breaks for late joiners, the listen host or under lag, or wastes bandwidth; Low = style or cleanup. End with counts per severity, the checks you ran, and what static analysis cannot see (Blueprints, relevancy, timing), pointing to the uak-mp-test skill for runtime confirmation.
