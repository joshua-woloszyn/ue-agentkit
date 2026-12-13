---
id: ue-networking
title: Networking and replication
description: "Read before touching replicated state, RPCs, ownership, movement prediction, server targets or multiplayer tests."
requires: [multiplayer]
placement: root
all_roles: true
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/DefaultEngine.ini"]
---
## Essentials
{% if cpp %}
- Server is authoritative. Validate Server RPC params (ownership, range, rate) in `_Implementation`; `_Validate` returning false kicks the client.
- Mutate state only where `HasAuthority()`; `IsLocallyControlled()` for input/camera/UI.
{% else %}
- Server is authoritative: validate `Run on Server` event inputs (ownership, range, rate) on the server.
- Mutate state only on the authority (`Switch Has Authority`); `Is Locally Controlled` for input/camera/UI.
{% endif %}
- Server RPCs need an owning connection (PlayerController, its Pawn/PlayerState, actors they own). `Reliable` only for rare must-arrive events.
{% if cpp %}
- `GetLifetimeReplicatedProps` calls `Super`; `DOREPLIFETIME_CONDITION` cuts traffic. C++ `OnRep_X` does not run on the server.
{% endif %}
{% if blueprints %}
- Blueprint: actor `Replicates`; `Replicated`/`RepNotify` variables set on the server (BP OnReps run there too); events `Run on Server`/`Multicast`/`Run on owning Client`.
{% endif %}
{% if cpp, net.push_model %}
- Push model: `MARK_PROPERTY_DIRTY_FROM_NAME(AClass, Prop, this)` after changing a push-based property.
{% endif %}
{% if cpp, net.iris %}
- Iris: registered subobject lists, no new ReplicationGraph code, Iris serializers for custom `NetSerialize` structs.
{% elif cpp, net.repgraph %}
- ReplicationGraph: give every new replicated class a routing policy in the graph.
{% endif %}
- No VFX/SFX/UI on dedicated servers.
- Only a `Client` target (plus a `Server` target) keeps server code off players' machines{% if cpp %}; `WITH_SERVER_CODE` is 1 in Game targets too{% endif %}. Secrets and anti-cheat stay server-side.
- Test multi-process: `{{ paths.uak }} server --background` + `{{ paths.uak }} clients 2 --net bad`.

<!-- details -->
## Details
{% if cpp %}
### RPC shape
`UFUNCTION(Server, Reliable, WithValidation) void ServerFire(FVector_NetQuantize Aim);` then `ServerFire_Implementation` and `ServerFire_Validate`. Clients predict the cosmetic part locally, the server applies the result and replicates state. Multicasts are for one-shot cosmetics: late joiners and replays miss them, so durable state is a replicated property.

### Subobjects, arrays, rates
- Components: `SetIsReplicatedByDefault(true)` in the constructor.
- Subobjects: {% if engine>=5.1 %}`bReplicateUsingRegisteredSubObjectList = true` + `AddReplicatedSubObject`/`RemoveReplicatedSubObject`{% else %}override `ReplicateSubobjects`{% endif %}.
- Frequently changing arrays: `FFastArraySerializer` + `MarkItemDirty`/`MarkArrayDirty`.
- Rates: {% if engine>=5.5 %}`SetNetUpdateFrequency()`/`SetMinNetUpdateFrequency()`{% else %}`NetUpdateFrequency`/`MinNetUpdateFrequency`{% endif %}; `ForceNetUpdate()` after rare important changes.
- Relevancy: `bAlwaysRelevant`, `bOnlyRelevantToOwner`, `NetCullDistanceSquared`. Dormancy: `NetDormancy = DORM_DormantAll` for rarely changing actors; `FlushNetDormancy()` before changing them.
- Push model setup: `FDoRepLifetimeParams Params; Params.bIsPushBased = true; DOREPLIFETIME_WITH_PARAMS_FAST(AClass, Prop, Params);`, `NetCore` dependency, `Net.IsPushModelEnabled=1`.

{% endif %}
{% if blueprints %}
### Blueprint replication
- Actor Class Defaults > Replication: `Replicates` (required for any variable or event replication), `Replicate Movement` (only for actors the server moves), `Net Load on Client`, `Always Relevant` / `Only Relevant to Owner` / `Net Cull Distance Squared` (relevancy), `Net Update Frequency` / `Min Net Update Frequency`, `Net Dormancy`. Components: `Component Replicates`.
- Variables: Details > Replication = `None`, `Replicated` or `RepNotify`. RepNotify creates `OnRep_<Var>`, called on clients when the value arrives and on the server when the server sets it (unlike C++). Replication Condition: `Initial Only`, `Owner Only`, `Skip Owner`, `Simulated Only`, `Autonomous Only`.
- Only the server's changes replicate. A client that sets a replicated variable changes its local copy until the next update overwrites it.
- Custom events: Details > Replicates = `Run on Server` (needs an owning connection; untrusted input, there is no `WithValidation` in Blueprint), `Multicast` (call it on the server; called on a client it only runs there), `Run on owning Client`. Check `Reliable` only for rare must-arrive events.
- Authority nodes: `Switch Has Authority`, `Has Authority`, `Is Server`, `Is Dedicated Server`, `Is Locally Controlled` (pawns), `Is Local Player Controller`. `Get Game Mode` is None on clients; `Get Game State` and `Get Player State` work everywhere.
- Spawn replicated actors on the server (behind `Switch Has Authority`); give them an owner (`Owner` pin or `Set Owner`) when a client must call `Run on Server` events on them.
- Bandwidth: `Force Net Update` after rare important changes; `Flush Net Dormancy` before changing a dormant actor.
- Map and Set variables do not replicate; use arrays or structs.
{% if bp_only %}
- Blueprint cannot do: push model, custom net serialization (`NetSerialize`, fast arrays), replicating plain UObjects (only actors and components), Iris serializers, ReplicationGraph policies, predicted custom CharacterMovement. These need a C++ module (the human's decision).
{% endif %}

{% endif %}
{% if cpp %}
### Replication systems
{% if engine>=5.1 %}
- Iris (UE 5.1+, opt-in): `net.Iris.UseIrisReplication=1` (`[SystemSettings]` or `-UseIrisReplication=1`), `SetupIrisSupport(Target)` in Build.cs{% if engine<5.8 %}, `bUseIris = true` in Target.cs if the engine default is off{% endif %}. Requires registered subobject lists; uses its own filtering and prioritization config, not ReplicationGraph.
{% endif %}
- ReplicationGraph: `UReplicationGraph` subclass set via `ReplicationDriverClassName` under `[/Script/OnlineSubsystemUtils.IpNetDriver]`; spatialization grid plus always-relevant and owner-only nodes. Debug with `Net.RepGraph.PrintGraph`.

{% endif %}
### Server code and client builds
{% if cpp %}
- `WITH_SERVER_CODE` is 1 in every target type except `Client` (UBT `bWithServerCode` defaults to `Type != TargetType.Client`). Code inside it is compiled into Game, Editor and Server targets, so it still ships to players who run the default Game target; it only strips server code from `Client` builds.
- `UE_SERVER` is 1 only in `Server` targets; `IsRunningDedicatedServer()` checks at runtime.
{% endif %}
- To keep server logic out of what players install, ship a `Client` target (`Type = TargetType.Client`) to players and a separate `Server` target for your servers{% if bp_only %}; both are Target.cs files{% if !modules, !targets, !plugin_project %}, so a Blueprint-only project must gain C++ first{% endif %} (the human decides){% endif %}. A Game target or listen-server build contains everything, and a listen-server host runs the server itself.
- Secrets (backend keys, admin credentials) and anti-cheat or economy validation belong only in server builds players never receive, or in a backend service. Never rely on client-side checks.

{% if dedicated %}
### Dedicated server
{% if cpp %}
- `{{ project.name }}Server.Target.cs` with `Type = TargetType.Server`; build `{{ paths.uak }} build --target server`, package `{{ paths.uak }} package --server`.
{% elif targets_label:(Server) %}
- The project already has a `Server` target (`Type = TargetType.Server` in `Source/`): package the dedicated server with `{{ paths.uak }} package --server`. Changing a Target.cs is C++: only with the human's approval.
{% else %}
- Needs `Source/{{ project.name }}Server.Target.cs` (`Type = TargetType.Server`){% if !modules, !targets, !plugin_project %}, which converts this Blueprint-only project to C++{% endif %}: the human decides. Then `{{ paths.uak }} package --server`.
{% endif %}
{% if !source_engine %}
- WARNING: this is a launcher engine. Launcher builds cannot build Server targets; a source-built engine is required. Use listen servers until then.
{% endif %}
- Servers render nothing: no widgets, audio or cosmetic-only components.
{% endif %}

### Travel and replays
{% if cpp %}
- Seamless travel: `bUseSeamlessTravel = true` on the GameMode, a `TransitionMap` in Maps & Modes, persist actors via `GetSeamlessTravelActorList`, player data via `APlayerState::CopyProperties`. Verify in standalone or packaged runs; PIE support is limited.
{% else %}
- Seamless travel: `Use Seamless Travel` on the GameMode, a Transition Map in Project Settings > Maps & Modes, player data carried over in the PlayerState's `Copy Properties` event (copy your variables to the new PlayerState). Verify in standalone or packaged runs; PIE support is limited.
{% endif %}
- Replays use `DemoNetDriver` (`demorec <name>`, `demostop`, `demoplay <name>`); state must be in replicated properties to survive scrubbing.

### Movement prediction
{% if cpp %}
- CharacterMovementComponent: extend through `FSavedMove_Character` and a custom `FNetworkPredictionData_Client_Character` (compressed flags or custom move data). Never set location or velocity directly on the owning client. `p.NetShowCorrections 1` shows corrections.
{% else %}
- Character Movement predicts its built-in modes. Blueprint changes to movement settings (`Max Walk Speed`, `Jump Z Velocity`) are not predicted: apply them on the server and the owning client and expect corrections under lag. Never set location or velocity directly on the owning client. `p.NetShowCorrections 1` shows corrections.
{% endif %}
- Mover{% if engine>=5.4 %} (5.4+, experimental){% endif %} and Network Prediction (beta): only if the project already uses them.

### Testing and debugging
- PIE: Net Mode "Play As Client" or "Play As Listen Server", 2+ players, "Run Under One Process" off.
- Emulation: {% if ue5 %}`NetEmulation.PktLag 150`, `NetEmulation.PktLoss 5`, `NetEmulation.PktEmulationProfile Bad`, `NetEmulation.Off`{% else %}`Net PktLag=150`, `Net PktLoss=5`{% endif %}; `{{ paths.uak }} clients 2 --net average|bad|terrible`.
- `stat net`; Networking Insights with `-trace=net -NetTrace=1`; `LogNet`/`LogNetTraffic` verbosity for deep dives.
