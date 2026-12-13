---
id: ue-gas
title: Gameplay Ability System
description: "Read before touching abilities, gameplay effects, attribute sets, gameplay tags, cues or ASC setup."
requires: ["features:gas"]
placement: root
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/DefaultGameplayTags.ini", "Config/Tags/**"]
---
## Essentials
{% if bp_only %}
- Plugin `GameplayAbilities` enabled. Blueprint-only: add the `Ability System Component` in Blueprint to the pawn or character (it initialises with that actor as owner and avatar).
- C++ only, so only with the human's approval{% if !modules, !targets, !plugin_project %} (it converts the project){% endif %}: new attribute sets, an ASC on the PlayerState, a replication mode other than `Full`, `IAbilitySystemInterface`.
- Grant abilities only with authority{% if engine>=5.5 %} (`Give Ability`){% endif %}; `Commit Ability` before applying effects; every path ends in `End Ability`{% if engine>=5.5 %}; `Instanced Per Actor` (NonInstanced is deprecated){% endif %}.
- Attributes come from an existing (plugin) attribute set granted through the component's `Default Starting Data`: Blueprint-made sets are skipped by the GE attribute picker and have no clamp or replication hooks.
{% else %}
- Plugin `GameplayAbilities` enabled; Build.cs depends on `GameplayAbilities`, `GameplayTags`, `GameplayTasks`.
{% if multiplayer %}
- Players: ASC on `APlayerState` (survives respawn); `InitAbilityActorInfo(PlayerState, Pawn)` in `PossessedBy` (server) and `OnRep_PlayerState` (client). AI: ASC on the pawn. Replication mode `Mixed` for players, `Minimal` for AI.
{% else %}
- ASC on the pawn by default; on `APlayerState` only if abilities and attributes must outlive the pawn. Call `InitAbilityActorInfo(Owner, Avatar)` after possession.
{% endif %}
- Owner and avatar implement `IAbilitySystemInterface`.
- Grant abilities only with authority: `GiveAbility(FGameplayAbilitySpec(Class, Level, InputId, Source))`.
- Abilities: `CommitAbility()` before applying effects; every path ends in `EndAbility()`{% if engine>=5.5 %}; `InstancedPerActor` (NonInstanced is deprecated){% endif %}.
- Attribute sets: `FGameplayAttributeData` + accessor macros; clamp in `PreAttributeChange` and `PostGameplayEffectExecute`; meta attributes (damage) resolved in `PostGameplayEffectExecute`.
{% endif %}
- Effects are data: tune magnitudes, durations and stacking in GE assets and curve tables, not in code.
- Tags are the contract: define {% if bp_only %}them in Project Settings > Gameplay Tags (`Config/DefaultGameplayTags.ini`){% else %}natively (`UE_DECLARE_GAMEPLAY_TAG_EXTERN`/`UE_DEFINE_GAMEPLAY_TAG`) or in `Config/DefaultGameplayTags.ini`{% endif %}; no scattered string literals.
- Gameplay cues are cosmetic only; never put gameplay logic in them.
- Debug with `showdebug abilitysystem`.

<!-- details -->
## Details
{% if cpp %}
### Attribute replication
```cpp
UPROPERTY(BlueprintReadOnly, ReplicatedUsing = OnRep_Health, Category = "Attributes")
FGameplayAttributeData Health;
UFUNCTION() void OnRep_Health(const FGameplayAttributeData& OldHealth)
{ GAMEPLAYATTRIBUTE_REPNOTIFY(UMyAttributeSet, Health, OldHealth); }
// GetLifetimeReplicatedProps:
DOREPLIFETIME_CONDITION_NOTIFY(UMyAttributeSet, Health, COND_None, REPNOTIFY_Always);
```
- Create attribute sets as default subobjects of the ASC owner (or grant them through the ASC on the server).
- Clamp `CurrentValue` in `PreAttributeChange`; clamp base values and apply meta attributes in `PostGameplayEffectExecute`, then reset the meta attribute to 0.

{% endif %}
### Gameplay effects
{% if engine>=5.3 %}
- 5.3+: configure tags, immunity, chance to apply, granted abilities and additional effects with GE components (`UTargetTagsGameplayEffectComponent`, `UAssetTagsGameplayEffectComponent`, `UAdditionalEffectsGameplayEffectComponent`, ...). Read tags with `GetAssetTags()`/`GetGrantedTags()`.
{% endif %}
- Duration: Instant (changes base value), HasDuration/Infinite (modify current value while active), periodic effects execute like instants each period.
- Stacking: `AggregateBySource` vs `AggregateByTarget`, `StackLimitCount`, `StackDurationRefreshPolicy`, `StackPeriodResetPolicy`, `StackExpirationPolicy`. Decide them per effect and document why.
{% if bp_only %}
- Complex math: Blueprint MMCs (parent `GameplayModMagnitudeCalculation`, `Calculate Base Magnitude`; predictable for modifiers). Execution calculations are practical only in C++ (the human's approval{% if !modules, !targets, !plugin_project %}: it converts the project{% endif %}).
- Apply with `Apply Gameplay Effect Spec to Self/Target` using `Make Outgoing Spec` + `Assign Tag Set By Caller Magnitude` for runtime values.
{% else %}
- Complex math: `UGameplayEffectExecutionCalculation` (server only, not predicted) or `UGameplayModMagnitudeCalculation` (MMC, predictable for modifiers).
- Apply with `ApplyGameplayEffectSpecToSelf/Target` using `MakeOutgoingSpec` + `SetByCaller` magnitudes for runtime values.
{% endif %}

### Prediction
- `NetExecutionPolicy = LocalPredicted` predicts activation, GE application to self, tag changes, montages and cues within the prediction key's window; the server confirms or rolls back.
- Not predicted: effect removal, periodic effect ticks, execution calculations, effects on other actors. Do not predict damage to others.
- `ServerOnly`/`ServerInitiated` for authority-only abilities; `LocalOnly` for purely cosmetic or local logic.
{% if multiplayer, cpp %}
- PlayerState hosting an ASC needs a higher net update frequency{% if engine>=5.5 %} (`SetNetUpdateFrequency`){% endif %} so attributes and tags arrive promptly.
{% endif %}

### Tags
- Hierarchical (`Ability.Skill.Fireball`, `State.Debuff.Stun`, `GameplayCue.Hit.Fire`); match with `HasTag`/`HasTagExact`/`HasAny`/`HasAll` or `FGameplayTagQuery`.
- Use ability tag relationships (activation required/blocked, cancel abilities with tag, block abilities with tag) instead of manual checks.
{% if cpp %}
- `UE_DEFINE_GAMEPLAY_TAG` only in a `.cpp`; share via `UE_DECLARE_GAMEPLAY_TAG_EXTERN` in a header.
{% endif %}

### Common mistakes
- Granting abilities on clients{% if cpp %}, or calling `InitAbilityActorInfo` only on one side{% endif %}.
- Forgetting `EndAbility` on cancel or task failure (ability stays active forever).
- Gameplay logic in cues, or cues expected on dedicated servers.
{% if engine<5.3 %}
{% if bp_only %}
- Target data or cues misbehaving on this older engine: it may need `InitGlobalData()` once at startup, which only C++ can call (report it; the human's approval).
{% else %}
- Missing `UAbilitySystemGlobals::Get().InitGlobalData()` at startup (needed for target data on older engines; call it once, e.g. in an AssetManager `StartInitialLoading` override).
{% endif %}
{% endif %}
