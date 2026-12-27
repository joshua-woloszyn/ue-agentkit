---
name: uak-gas
description: "Use when implementing or auditing Gameplay Ability System features: ASC placement and dual-side InitAbilityActorInfo, AttributeSet clamping, UE 5.3+ UGameplayEffectComponent setup, UE 5.5+ GetAssetTags and InstancedPerActor rules, AbilityTasks (PlayMontageAndWait), Gameplay Cues, ExecutionCalculation vs MMC, prediction keys, and read-only GAS audits."
requires: ["features:gas"]
roles: [gas-engineer, code-reviewer]
---
# Gameplay Ability System implementation and audit

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Project GAS rules live in `{{ paths.agentkit }}rules/ue-gas.md`; do not duplicate them here. **Read-only reviewers (`code-reviewer`):** run Section 5 (GAS audit checklist) only and report findings without editing files. Copy-ready C++ boilerplate and UE 5.3–5.5 migration table: `references/gas-patterns.md`.

## 1. Set up the Ability System Component (ASC) and AttributeSet
{% if cpp %}
1. Confirm `GameplayAbilities`, `GameplayTags`, and `GameplayTasks` are in `Build.cs` and `GameplayAbilities` is enabled in `{{ project.uproject }}`.
2. **ASC ownership:**
   - **Players{% if multiplayer %} (multiplayer){% endif %}:** place `UAbilitySystemComponent` on `APlayerState` (so cooldowns, attributes, and effects survive pawn respawn), set `ReplicationMode = EGameplayEffectReplicationMode::Mixed`, raise `PlayerState` net update frequency (`{% if engine>=5.5 %}SetNetUpdateFrequency(100.f){% else %}NetUpdateFrequency = 100.f{% endif %}` — default `1.f` causes visible GAS lag!), and call `InitAbilityActorInfo(PlayerState, Pawn)` in BOTH `PossessedBy` (server) and `OnRep_PlayerState` (client).
   - **AI / non-respawning pawns:** place the ASC directly on the Pawn with `ReplicationMode = Minimal` and call `InitAbilityActorInfo(this, this)` in `BeginPlay`.
3. Implement `IAbilitySystemInterface` on both owner (`PlayerState`) and avatar (`Character`) so `UAbilitySystemGlobals::GetAbilitySystemComponentFromActor` always finds the ASC.
4. **AttributeSet clamping:** clamp `NewValue` in `PreAttributeChange` (and `PreAttributeBaseChange`) for display/modifier consistency, and perform authoritative base-value clamping plus meta-attribute consumption (e.g. `IncomingDamage` -> subtract from `Health`, reset `IncomingDamage = 0`) in `PostGameplayEffectExecute`.
{% else %}
1. Confirm `GameplayAbilities` is enabled in `{{ project.uproject }}`.
2. Add an `Ability System Component` to the Character/Pawn Blueprint and initialize attributes from an existing C++/plugin `AttributeSet` via `Default Starting Data` (Blueprint-created AttributeSets lack clamp/replication hooks; new AttributeSets or PlayerState ASCs need C++ and human approval).
{% endif %}

## 2. Author Gameplay Effects (UE 5.3+ components) & Calculations
{% if engine>=5.3 %}
- Configure Gameplay Effect behavior through **`UGameplayEffectComponent`** subobjects rather than deprecated direct fields:
  - `UAssetTagsGameplayEffectComponent` (tags describing the GE itself)
  - `UTargetTagsGameplayEffectComponent` (tags granted to the target while active)
  - `UTargetTagRequirementsGameplayEffectComponent` (application/ongoing/removal tag requirements)
  - `UChanceToApplyGameplayEffectComponent`, `UAdditionalEffectsGameplayEffectComponent`, `UAbilitiesGameplayEffectComponent`, `UImmunityGameplayEffectComponent`.
{% endif %}
- **MMC vs. ExecutionCalculation:**
  - Use `UGameplayModMagnitudeCalculation` (MMC) when computing a single attribute modifier that needs client-side prediction.
  - Use `UGameplayEffectExecutionCalculation` (C++ only) for multi-attribute math (armor mitigation, crit, damage types -> meta `IncomingDamage` + `Health`); it runs server-only and is not predicted.
- Pass runtime values (weapon damage, charge ratio) via `SetByCaller` Gameplay Tags (`AssignTagSetByCallerMagnitude`) on `FGameplayEffectSpecHandle` rather than hardcoding numbers in assets.

## 3. Author Gameplay Abilities, AbilityTasks and Cues
- {% if engine>=5.5 %}Use `InstancedPerActor` (`NonInstanced` is removed in UE 5.5+) and read/write ability tags with `GetAssetTags()` / `SetAssetTags()` (not deprecated `AbilityTags`).{% else %}Prefer `InstancedPerActor` for abilities that use tasks or state.{% endif %}
- Standard flow: `ActivateAbility` -> `CommitAbility` (checks cost & cooldown; call `EndAbility` on failure!) -> run tasks -> apply GE -> `EndAbility` on **every** completion, blend-out, cancel, and interrupt path.
- **Montage & event tasks:** bind `UAbilityTask_PlayMontageAndWait` (`OnCompleted`, `OnBlendOut`, `OnInterrupted`, `OnCancelled` -> call `EndAbility`!) paired with `UAbilityTask_WaitGameplayEvent` for hit-window or notify tags; call `ReadyForActivation()` on every task in C++.
- **Gameplay Cues:** tag must start with `GameplayCue.` (`GameplayCue.Hit.Impact`); keep cues strictly cosmetic (VFX/SFX/camera shake — never mutate gameplay state or depend on cues running on dedicated servers).
- **Prediction keys:** keep predicted client actions (self-GEs, cues, montages) inside the ability's activation prediction key or a valid `FScopedPredictionWindow`; never predict damage or GE application to *other* actors.

## 4. Verification
- Console in PIE / standalone: `showdebug abilitysystem` (press `PageUp`/`PageDown` to cycle ASC targets; verify attributes, active GEs, owned tags, granted abilities).
- {% if cpp %}Run `{{ paths.uak }} build` and automation tests exercising ability grant/activate/cost/cooldown, attribute clamping, and `EndAbility` on cancel (`{{ paths.uak }} test`).{% else %}Compile touched Blueprints and run functional tests (`{{ paths.uak }} test`).{% endif %}
{% if multiplayer %}
- For multiplayer abilities, verify prediction & replication with `{{ paths.uak }} server` + `{{ paths.uak }} clients 2 --net bad` (`uak-mp-test`).
{% endif %}

## 5. Read-only GAS audit checklist (for `code-reviewer` or pre-merge review)
Report findings as High/Medium/Low without editing files:
1. `InitAbilityActorInfo` called on BOTH server (`PossessedBy`) and client (`OnRep_PlayerState`) for PlayerState ASCs, and `PlayerState` net update frequency raised above default `1.f`.
2. Every `UAttributeSet` clamps in `PreAttributeChange` AND `PostGameplayEffectExecute`, resets meta attributes to `0`, and uses `GAMEPLAYATTRIBUTE_REPNOTIFY` + `DOREPLIFETIME_CONDITION_NOTIFY(..., REPNOTIFY_Always)`.
3. Every `ActivateAbility` calls `CommitAbility` before applying effects and reaches `EndAbility` on all branches (`OnCompleted`, `OnInterrupted`, `OnCancelled`, failure paths).
4. No `NonInstanced` policy or deprecated `AbilityTags` / legacy GE fields on UE 5.3–5.5+, and no `GiveAbility` called without `HasAuthority()`.
5. No gameplay state mutated inside Gameplay Cues, and no predicted damage applied to other actors.
