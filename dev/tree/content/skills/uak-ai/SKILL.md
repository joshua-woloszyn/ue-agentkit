---
name: uak-ai
description: "Use when implementing or debugging Unreal NPC AI: StateTree tasks/conditions/evaluators/schemas, Behavior Tree tasks and Blackboard key selectors (avoiding node instancing traps), AI Perception and team attitudes, NavMesh and Navigation Invokers, EQS queries, Smart Objects, and verifying behavior with Visual Logger and Gameplay Debugger."
requires: ["features:ai"]
roles: [ai-engineer]
---
# NPC AI: StateTree, Behavior Trees, EQS, Perception and Smart Objects

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if cpp %}Typical `Build.cs` dependencies: `"AIModule"`, `"NavigationSystem"`, `"GameplayTasks"`{% if features:statetree %}, `"StateTreeModule"`, `"GameplayStateTreeModule"`{% endif %}.{% endif %} Safe `UBTTaskNode` `NodeMemory` template and StateTree header-check list: `references/ai-patterns.md`.

{% if features:statetree %}
## 1. StateTree (primary in this project)
{% else %}
## 1. StateTree (UE5)
{% endif %}
- **Verify headers first (`uak-api-check`):** StateTree struct signatures, `Link(FStateTreeLinker&)`, `TStateTreeExternalDataHandle`, property-binding metadata (`Context` / `Input` / `Output`), and `EnterState`/`Tick`/`ExitState` overrides changed substantially across UE 5.3–5.9. Always grep `<EngineRoot>/Engine/Plugins/Runtime/StateTree/Source/StateTreeModule/Public` before writing C++ tasks, conditions, or evaluators!
- **Structure:** keep per-instance runtime state in a dedicated `USTRUCT()` (`FInstanceDataType`), never as mutable members on the `FStateTreeTaskCommonBase` / `FStateTreeConditionCommonBase` / `FStateTreeEvaluatorCommonBase` node struct itself.
- **Schema & component:** match `UStateTreeAIComponent` with `UStateTreeAIComponentSchema` (for `AAIController`-driven NPCs) or `UStateTreeComponent` with `UStateTreeComponentSchema` (for actors/objects). Bind Actor/AIController through Context properties rather than calling `GetAllActorsOfClass` inside tasks.
- Always handle `ExitState` (and `StateCompleted`) to stop movement, release Smart Object claims, or clear timers cleanly when transitions interrupt a state.

## 2. Behavior Trees and Blackboards
- **Node instancing trap (`UBTTaskNode` / `UBTService` / `UBTDecorator`):** by default `bCreateNodeInstance = false`, meaning **every AI running that tree shares ONE C++ node instance**!
  - Never store per-AI mutable fields directly on a `UBTTaskNode` unless `bCreateNodeInstance = true` (which costs extra UObjects per AI).
  - Instead, store per-AI state in a plain struct returned by `GetInstanceMemorySize()` and cast `NodeMemory` inside `ExecuteTask` / `TickTask` / `AbortTask` (see `references/ai-patterns.md`).
- **`FBlackboardKeySelector`:** filter keys in the node constructor (`TargetKey.AddObjectFilter(this, GET_MEMBER_NAME_CHECKED(ThisClass, TargetKey), AActor::StaticClass())`) and resolve them in `InitializeFromAsset(UBehaviorTree& Asset)` via `TargetKey.ResolveSelectedKey(*BBAsset)`.
- Always call `FinishLatentTask(OwnerComp, EBTNodeResult::Succeeded|Failed)` on every completion path and clean up in `AbortTask` (returning `Aborted` or `InProgress` + `FinishLatentAbort`).

## 3. AI Perception, NavMesh, EQS and Smart Objects
- **Perception:** attach `UAIPerceptionComponent` to the `AAIController`, configure senses (`UAISenseConfig_Sight`, `UAISenseConfig_Hearing`, `UAISenseConfig_Damage`), and implement `IGenericTeamAgentInterface` (`SetGenericTeamId` / `GetTeamAttitudeTowards`) so `DetectionByAffiliation` works instead of treating every pawn as Neutral.
- **Navigation:** use `UNavigationSystemV1` (not old `UNavigationSystem`), validate `ProjectPointToNavigation` before issuing moves, and for large/World Partition maps use `UNavigationInvokerComponent` on moving AI instead of baking static NavMesh over the entire world.
- **EQS:** keep generators bounded (reasonable radius/item count), place cheap tests first (Distance/Dot before Trace/Pathfinding) so early-out filters prune candidates before raycasts, and run queries asynchronously (`FEnvQueryRequest::Execute` with weak-ptr callback).
- **Smart Objects:** claim slots via `USmartObjectSubsystem::MarkSlotAsClaimed` (storing `FSmartObjectClaimHandle`), use the slot, and **always** call `MarkSlotAsFree(ClaimHandle)` on completion, abort, or `EndPlay` so slots never stay permanently locked.

## 4. Verification
- **Visual Logger (`vislog`) & Gameplay Debugger (`'`):** log AI decisions/targets/paths with `UE_VLOG` / `UE_VLOG_LOCATION` (`uak-logs`), and inspect live Behavior Tree, StateTree, Perception, NavMesh, and EQS scores with Gameplay Debugger (`'` in PIE).
- {% if cpp %}Run `{{ paths.uak }} build` and automation tests covering Blackboard resolution, StateTree transitions, and Smart Object claim/release cleanup (`{{ paths.uak }} test`).{% else %}Compile touched AI assets/Blueprints and run functional tests (`{{ paths.uak }} test`).{% endif %}
- Check `{{ paths.uak }} logs --errors` for unresolved Blackboard keys, missing NavMesh, or StateTree schema binding errors.
