---
id: ue-blueprint
title: Blueprint conventions
description: "Read before creating or changing Blueprints or the C++ API they use: editing rules, BP/C++ split, references, performance and safe renames."
requires: [blueprints]
placement: root
applies_to: ["Content/**"]
---
## Essentials
- Blueprints are binary assets: change them only in the editor{% if editor_link %} (via the editor link){% else %} (no editor link configured: write exact steps for the human){% endif %}. Never edit, move or delete them on disk.
{% if bp_only %}
- Blueprint-only project: all logic lives in Blueprints (adding C++ needs the human's approval). Small functions, function libraries (`BPFL_`), Data Assets for data.
{% else %}
- Split: systems, loops, math and networking in C++; Blueprints for content wiring, tuning, cosmetic events and layouts.
{% endif %}
- No Event Tick for polling; use events, dispatchers and timers. No `Get All Actors Of Class` outside initialization.
- Avoid hard-reference chains: casts to Blueprint classes and Blueprint-typed variables load whole asset trees. Use interfaces (`BPI_`), {% if bp_only %}Event Dispatchers{% else %}C++ base classes{% endif %} and soft references.
- `BlueprintPure` nodes re-run for every connected pin: keep them cheap or make them impure.
- {% if cpp %}Prefer C++ structs/enums: {% endif %}changing user-defined structs breaks dependent assets; add fields rather than renaming or removing them.
{% if cpp %}
- Renaming or removing C++ members used by Blueprints needs `[CoreRedirects]` or a deprecation step first.
{% endif %}
- Compile with zero errors and warnings; `Accessed None` in the log is a null reference: add `IsValid` checks at the source.
- Construction Scripts run on every editor change: cheap and deterministic only.

<!-- details -->
## Details
{% if cpp %}
### Exposing C++ to Blueprints
- Functions: `BlueprintCallable` (actions), `BlueprintPure` (getters), `BlueprintImplementableEvent` (BP-only implementation), `BlueprintNativeEvent` (C++ default in `_Implementation`, BP may override; call the parent node).
- Properties: `EditDefaultsOnly` + `BlueprintReadOnly` by default; `BlueprintReadWrite` only when designers must change it at runtime. Private members need `meta=(AllowPrivateAccess="true")`.
- Events to Blueprints: `DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnHealthChanged, float, NewHealth);` + `UPROPERTY(BlueprintAssignable)`.
- Async nodes: subclass `UBlueprintAsyncActionBase` for latent operations with output pins.
- Keep categories consistent (`Category="Inventory|Items"`) so nodes are findable.

{% endif %}
### Organization
- One responsibility per Blueprint; shared helpers in a function library (`BPFL_`), shared contracts in interfaces (`BPI_`).
- Data-only Blueprints for variants of a class; Data Assets for pure data.
- Collapse large graphs into functions; local variables over member variables for temporaries.
- Layout and comment boxes follow the always-on `ue-graph-layout` rule (Branch-Row standard): straight L→R happy path on top, right-to-left alternate branches, dedicated `Return` per exit, local pure input columns, measured bounds (never `arrange_nodes`), color-coded what-and-why comment boxes on significant groups (> ~5 nodes), and zero dead nodes. Applies only to graphs you create or edit.

### Performance
{% if bp_only %}
- Expensive loops (`ForEachLoop` over hundreds of items each frame): spread the work with timers, cache results, or report it (moving it to C++ needs the human's approval).
{% else %}
- Expensive loops (`ForEachLoop` over hundreds of items each frame) belong in C++.
{% endif %}
- Cache component and actor references in `BeginPlay`, not per tick.
- `Delay` nodes are not timers; use `Set Timer by Event` for repeating work and clear it on `EndPlay`.
- Widget property bindings evaluate every frame; push updates via events instead.
{% if multiplayer %}

### Multiplayer Blueprints
- Set `Replicates` and `Replicate Movement` deliberately; RepNotify variables for state.
- `Switch Has Authority` before changing gameplay state; `Is Locally Controlled` for input and UI.
- Run on Server events are untrusted input: validate parameters on the server.
- Multicast events are for cosmetics, not state (late joiners miss them).
{% endif %}

{% if editor_link %}
### Scripting Blueprints
Full list in `{{ paths.agentkit }}rules/ue-editor-link.md` (Editor Python limits and traps); the short version:
- Editor Python cannot place nodes, link pins, create overrides, or set RPC (remote procedure call) flags, replication flags or struct members{% if native_mcp %}: graph work goes through the `BlueprintTools` toolset{% if graph_plugin %} (and `unreal.AgentKitGraphLibrary` for comment boxes and exact positions, `uak-graph-text` skill){% endif %}{% elif graph_plugin %}: graph work goes through the installed AgentKitGraph plugin ({% if bridge %}`ue_graph_*` tools or {% endif %}`unreal.AgentKitGraphLibrary`, `uak-graph-text` skill){% else %}: graph work is paste-able graph text (`uak-graph-text` skill) or exact numbered steps for the human{% if cpp %} or a `BlueprintCallable` C++ function{% endif %}{% endif %}.
- `BlueprintInternalUseOnly` functions (`Ease`, `BeginDeferredActorSpawnFromClass`) cannot be called from scripts or pasted into graphs.
- A new override graph carries an automatic "Parent" call wired to its result, and a new child Blueprint gets disabled placeholder events: remove or rewire them.
- Re-importing a custom event while the compiled class still has the old one drops its RPC flags: remove the old one, compile, then import.
- Pasted graph text: rotators are `Pitch,Yaw,Roll`; `ForLoop` and `ForEachLoop` exec pins differ by name; a call to a function that does not exist yet imports without pins; impure calls wired only as values are pruned.

{% endif %}
### Safe renames and moves
- Rename/move assets in the editor (creates redirectors), then fix up redirectors.
{% if cpp %}
- C++ renames used by Blueprints: `+ClassRedirects`, `+PropertyRedirects`, `+FunctionRedirects` under `[CoreRedirects]` before removing the old name.
{% endif %}

### Verification
- Compile all touched Blueprints and check `LogBlueprint` warnings in `{{ paths.uak }} logs --errors`.
- CI-style full check: the `CompileAllBlueprints` commandlet (`-run=CompileAllBlueprints`) on the editor `-Cmd` binary.
