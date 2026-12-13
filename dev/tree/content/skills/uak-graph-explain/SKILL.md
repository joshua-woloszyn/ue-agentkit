---
name: uak-graph-explain
description: "Use when someone asks what a Blueprint graph does, when you review or onboard onto a Blueprint you did not write, or before changing a graph you do not understand: read the graph as the editor's exported node text (through the AgentKitGraph plugin, or pasted by the human), follow the execution wires, and write a plain-language explanation in a fixed shape - purpose, entry points, flow, data, timing and cost, risks, unknowns. Read-only: it never imports, edits, compiles or saves anything."
requires: [blueprints]
roles: [blueprint-engineer, gameplay-engineer, ui-engineer, gas-engineer, ai-engineer, network-engineer, qa-engineer, world-builder, tech-artist, code-reviewer, director]
---
# Explain a Blueprint graph ({{ engine.label }})

Every Blueprint graph can be copied to text (Ctrl+C in the graph editor). The text names each node, its pins, the wires between them and the comment boxes, so a graph can be understood without clicking through it in the editor. This skill turns that text into an explanation a teammate reads in a minute, in the same shape every time. It is read-only: while explaining you never import, edit, arrange, comment, compile or save anything, and the explanation goes in your reply or hand-back, never into the graph.

## 1. Get the graph
{% if graph_plugin %}
The AgentKitGraph plugin is installed, so you read graphs yourself{% if bridge %} with the `unreal-mcp` tools{% else %} through editor Python (`unreal.AgentKitGraphLibrary`, run as `{{ paths.uak }} py FILE --headless`, or `{{ paths.uak }} py -c CODE --headless` when you may not create files, while the editor is closed; `bp = unreal.EditorAssetLibrary.load_asset("/Game/...")`; print each result; a read-only role such as the code reviewer never runs `uak py` and uses the pasted text below){% endif %}:
1. {% if bridge %}`ue_graph_list` (`asset_path`){% else %}`list_graphs(bp)`{% endif %}: the graphs of the Blueprint (event graph, functions, macros) with node counts. Explain the one you were asked about; the others go under Unknowns.
2. {% if bridge %}`ue_graph_nodes` (`asset_path`, `graph`){% else %}`list_nodes(bp, graph)`{% endif %}: every node with its class, readable title, position, pins, defaults and links (as `guid:pin`). Enough for the Flow and Data sections of a small graph.
3. {% if bridge %}`ue_graph_export` (`asset_path`, `graph`, optional `node_guids`){% else %}`export_graph_text(bp, graph, guids)`{% endif %}: the exact copy-paste text (section 2). It has what the node list does not: function targets, net flags on events, comment box text and colour. Always take it for a review.
4. A function the graph calls that belongs to the same Blueprint has its own graph in step 1: export that too before saying what it does (section 4). A call on self whose name is not in that list is inherited from the parent class (section 2, `bSelfContext`).
5. The parent class, the dependencies (the hard references) and the referencers come from {% if bridge %}`ue_asset_info` (`asset_path`){% else %}the Reference Viewer in the editor (ask the human for the list){% endif %}.

{% if bridge %}With the editor closed, the same calls run headless: `unreal.AgentKitGraphLibrary.list_graphs(bp)`, `list_nodes(bp, graph)` and `export_graph_text(bp, graph, guids)` through `{{ paths.uak }} py -c CODE --headless` (`bp = unreal.EditorAssetLibrary.load_asset("/Game/...")`; print each result), except for a read-only role such as the code reviewer, which never runs `uak py`. If none of this is in your tools{% else %}If you cannot run this (the editor is open, and a headless run must not start beside it, or you have no shell){% endif %}, ask the human (a subagent asks the Director in its hand-back) to open the graph, select all (Ctrl+A), copy (Ctrl+C) and paste the text to you, into chat or into a file under `{{ paths.agentkit }}.local/graphs/`, and explain from that{% if !bridge %}. Do not ask for the editor to be closed just so you can read a graph{% endif %}.
{% elif bridge %}
The AgentKitGraph plugin is not installed, and editor Python on this engine cannot read graph nodes, so:
1. `ue_asset_info` (`asset_path`) for the class, the parent class, the dependencies (the hard references) and the referencers; `ue_run_python` to list the Blueprint's variables where the engine exposes them (not for a read-only role: it skips this).
2. Ask the human to open the graph, select all (Ctrl+A), copy (Ctrl+C) and paste the text to you, into chat or into a file under `{{ paths.agentkit }}.local/graphs/`. A selection of part of the graph is fine when they say so; you then explain that part only.
3. A function the graph calls that lives in the same Blueprint: ask for its text as well, or mark what it does as a guess (section 4).
The human can enable the plugin in AgentKit setup (`--graph-plugin`, compiled by `{{ paths.uak }} build`) so you can do steps 1 to 3 yourself in future.
{% else %}
Nothing here reads graph nodes for you{% if native_mcp %} (check `{{ mcp_describe }}` for a `BlueprintTools` read tool; it may give a first look, but the copied text is what you explain from){% endif %}, so ask the human: open the graph, select all (Ctrl+A), copy (Ctrl+C) and paste the text to you, into chat or into a file under `{{ paths.agentkit }}.local/graphs/`. A selection of part of the graph is fine when they say so; you then explain that part only. If they can only send a screenshot, explain from the screenshot and say so under Unknowns: a picture hides defaults, net flags, exact function targets and whatever is off screen.
{% endif %}

Whatever the source, the Unknowns section says which you had: the whole text, a partial selection, or a picture.

## 2. Read the exported text
One `Begin Object Class=/Script/BlueprintGraph.<NodeClass> Name="<NodeName>" ... End Object` block per node (`uak-graph-text` has a sample). Inside a block:
- `NodePosX` / `NodePosY`: where the node sits. Execution normally runs left to right, so sorting by X roughly gives the order.
- `CustomProperties Pin (...)`: one per pin. `PinName`, `Direction` (`EGPD_Input` or `EGPD_Output`), `PinType.PinCategory` (`exec` is a white execution wire; `bool`, `int`, `real` or `float`, `string`, `name`, `text`, `byte`, `struct`, `object`, `class`, `softobject` are data, with `PinSubCategoryObject` naming the class, struct or enum), `PinFriendlyName` (the label the editor shows when it differs from `PinName`).
- `LinkedTo=(OtherNodeName OtherPinId,...)`: the wires; both ends list each other. An exec output with no `LinkedTo` ends that path. A data input with no `LinkedTo` uses its `DefaultValue` (`DefaultObject` for assets and classes, `DefaultTextValue` for text); none of those means the type's default (0, false, empty, None).
- Exec pins: `execute` in, `then` out on most nodes; a Branch has `then` and `else` (shown as True and False); a Sequence has `then_0`, `then_1`, ...; loops have `LoopBody` and `Completed`; a cast has `then` and `CastFailed`.
- `NodeComment="..."` on an ordinary node is the comment bubble over it. `EnabledState=Disabled` means the node does nothing; `EnabledState=DevelopmentOnly` (the default for `Print String`) means it is compiled out of Shipping builds.
- `NodeGuid` identifies the node in the node list output and in `node_guids`.

Node classes you will meet most:
| Class | What it is | What to read |
|---|---|---|
| `K2Node_Event` | Engine or parent-class event: `Event BeginPlay`, `Event Tick`, overlaps, hits, damage, input, interface events | `EventReference=(MemberParent=...,MemberName=...)`. `MemberName` is the C++ name: `ReceiveBeginPlay` is Event BeginPlay, `ReceiveTick` is Event Tick, `ReceiveActorBeginOverlap`, `ReceiveEndPlay`, `ReceiveAnyDamage` |
| `K2Node_CustomEvent` | Custom event: called from this or another graph, by a timer, by a dispatcher binding, or as an RPC (remote procedure call) | `CustomFunctionName`; its input pins are the parameters. `FunctionFlags` is a bitmask: 0x40 (64) Net means it is an RPC, 0x80 (128) Reliable, 0x200000 (2097152) Run on Server, 0x1000000 (16777216) Run on Owning Client, 0x4000 (16384) Multicast; the other bits do not matter here |
| `K2Node_CallFunction` | Function call | `FunctionReference=(MemberParent="/Script/Module.Class",MemberName="Function")`; `bSelfContext=True` (no `MemberParent`) means a call on this object: a function of this Blueprint or one it inherits. The `self` pin says which: `PinSubCategory="self"` is this Blueprint's own function (it has its own graph), while a `PinSubCategoryObject` names the parent class that declares it (`/Script/...` is C++ or engine, `/Game/..._C` a parent Blueprint). `bIsPureFunc=True` is a pure node: no exec pins, re-runs for every connected output. `bIsInterfaceCall=True` is a Blueprint Interface call. The `self` input is the target; unlinked means this object |
| `K2Node_VariableGet` / `K2Node_VariableSet` | Read or write a variable | `VariableReference=(MemberName=...,MemberGuid=...,bSelfContext=True)` for variables of this object, declared in this Blueprint or inherited from its parent; `MemberParent` plus a linked target pin for another object's. The pin type gives the type; Set has exec pins, Get has none |
| `K2Node_IfElse` | Branch | `Condition` input; `then` (True) and `else` (False) outputs |
| `K2Node_ExecutionSequence` | Sequence | `then_0`, `then_1`, ... run in order |
| `K2Node_MacroInstance` | Macro: `ForEachLoop`, `ForLoop`, `WhileLoop`, `IsValid`, `Gate`, `DoOnce`, `FlipFlop` from the standard macros, or the Blueprint's own | `MacroGraphReference=(MacroGraph=...StandardMacros:ForEachLoop,...)`. Loops run `LoopBody` once per item, then `Completed` |
| `K2Node_DynamicCast` | Cast To | `TargetType=`: a `/Script/` path is a C++ class, a `/Game/` path a Blueprint class (a hard reference). `then` and `CastFailed` outputs; `bIsPureCast=True` gives a `bSuccess` output instead of exec pins |
| `K2Node_Composite` | Collapsed graph | Has its own graph in the graph list; export it |
| `K2Node_FunctionEntry` / `K2Node_FunctionResult` | The inputs and outputs of a function graph | Its output pins are the function's parameters; `K2Node_CallParentFunction` calls the parent's version |
| `K2Node_Timeline`, `K2Node_SpawnActorFromClass`, `K2Node_AddComponent`, `K2Node_CreateWidget`, `K2Node_Select`, `K2Node_Switch*`, `K2Node_MakeStruct` / `K2Node_BreakStruct`, `K2Node_MakeArray`, `K2Node_AddDelegate` (Bind Event), `K2Node_CallDelegate` (call a dispatcher), `K2Node_EnhancedInputAction`, `K2Node_Knot` (reroute: pass through, skip it) | The title in the node list says what it is | Pins and `LinkedTo` |
| `EdGraphNode_Comment` | Comment box | `NodeComment` text, `CommentColor`, `NodePosX/Y` with `NodeWidth/Height`: the nodes inside are those whose positions fall in the box, the text does not list them |

Reading order: find the entry nodes first (`K2Node_Event`, `K2Node_CustomEvent`, `K2Node_FunctionEntry`, input action nodes). From each, follow the `exec` output's `LinkedTo` to the next node, then its `then` (or the branch and loop outputs) and so on until a pin with no link. For every node on the way, trace its data inputs back one step (a Get, a pure call, a Break, a cast output) to know where the values come from. Use the readable titles (`Set Health`, `Branch`, `Cast To BP_Door`) in the explanation, not the `Name=` values.

## 3. Write the explanation
Always this shape, these headings, this order:
```
## <Asset path> : <Graph>
### Purpose
One paragraph: what the graph is for, in gameplay or UI terms. No node names.
### Entry points
- `Event BeginPlay`: runs once when the actor starts, on the server and on every client.
- `Server Fire` (custom event, Run on Server, reliable): called by the owning client when the fire input is pressed.
### Flow
`Event BeginPlay`
1. `Get Game Mode` then `Cast To BP_ArenaGameMode`: if the cast succeeds, `Register Pickup` on the game mode adds this actor to its pickup list, otherwise nothing more happens on this path.
2. `Set Timer by Event` starts `Respawn Tick` every 5 seconds, looping.
### Data
- Reads `Ammo` (int, replication unknown); writes `Health` (float).
- Touches the game mode (`Register Pickup`) and the `Mesh` component (visibility).
### Timing and cost
- No Tick. One looping timer (5 s), never cleared. One cast to a Blueprint class on BeginPlay. No loops, no Get All Actors Of Class.
### Risks
- `Cast To BP_ArenaGameMode` hard-references BP_ArenaGameMode (ue-blueprint: interface or base class instead).
- `Get Player Controller` result used without `Is Valid` (Accessed None when the controller is gone).
- The 9 nodes right of `Event BeginPlay` have no comment box (ue-blueprint-format).
### Unknowns
- What the C++ parent does in BeginPlay; the `Respawn Tick` graph (not exported); whether `Health` is replicated.
```
What goes under each heading:
- Purpose: one paragraph, the job the graph does. No node names, no tool names.
- Entry points: every event and what triggers it. Engine events: when the engine fires them{% if multiplayer %} and on which side (server, owning client, everyone){% endif %}. Input events: the action. Overlaps and hits: with what. Custom events: who calls them (other graphs, timers, dispatcher bindings, RPCs){% if multiplayer %}, the RPC mode (none, Run on Server, Run on Owning Client, Multicast) and whether it is reliable, from `FunctionFlags`{% endif %}. A function graph: its inputs, and who calls it when you know.
- Flow: one block per entry point, numbered steps in plain language following the execution wires. Name the function called, in backticks, and say what it does. Branches read "if ..., otherwise ...", loops "for each X in Y", latent nodes "waits N seconds, then". Stop where the wire ends. Mention data wires only when they explain a decision.
- Data: variables read and written, with their types, and their replication where you know it (the graph text does not carry variable replication: say unknown unless you read it elsewhere); other actors, components, subsystems and widgets touched, and how (called, set, spawned, destroyed, bound).
- Timing and cost: Tick and what runs on it; timers (interval, looping, where cleared); delays; loops (over what, how large); casts (to which classes); `Get All Actors Of Class`; pure nodes with real cost wired to several pins; spawns; synchronous loads; widget bindings. "Nothing notable" is a valid entry.
- Risks: checked against ue-blueprint and ue-blueprint-format: objects used without `Is Valid` where they can be destroyed; hard references (casts to Blueprint classes, Blueprint-typed variables); Tick for polling; `Delay` as a timer; timers never cleared; bindings without an unbind in `End Play`; `Print String` left in; significant groups (more than about five nodes) without a comment box; likely wire crossings (an exec wire running right to left, or two wires whose end positions cross); dead nodes (no links, or on an exec path no entry point reaches); {% if multiplayer %}state changed without `Switch Has Authority`; Run on Server inputs not validated; Reliable on frequent events; Multicast carrying state; {% endif %}tuning values hard-coded in the graph. Write "none found" when there are none.
- Unknowns: what the text cannot show: the C++ parent's behaviour and native functions you did not read; called functions whose graphs you did not export; data assets and tables read; the Blueprint's other graphs; variable defaults and replication; component settings; which nodes each comment box covers; and the source you had (whole text, partial selection, screenshot).
Short sentences. Node names only in backticks, and never in Purpose.

## 4. Rules
- Never guess what a called function does when you can read it. A function of this Blueprint or a parent Blueprint: {% if graph_plugin %}export its graph from the Blueprint that declares it{% else %}ask for its text{% endif %}. {% if cpp %}A C++ function of this project: `rg -n "FunctionName" {{ paths.project }}Source` and read it. {% endif %}An engine function: describe it from what you know of the engine API, and say when you are not sure. Mark every guess with "(guess)" where it stands and repeat it under Unknowns.
- Read-only. No import, edit, arrange, comment, compile or save{% if bridge %}, no `ue_run_python` that writes{% endif %}. Something you would fix goes in Risks, or becomes a separate task the Director assigns.
- Length: a normal graph (one or two entry points, up to about 40 nodes) stays under about 60 lines. For a bigger graph write one Flow block per entry point with the busiest paths first, keep only what matters in Data and Timing, and say what you skipped.
- Fragments: text with no event, custom event or function entry node is part of a graph. Say so and ask for the whole graph before writing Purpose.
- For the code reviewer: the Risks section is the review finding list. Each item carries the asset path, the graph and the node, a severity (Blocker, Major, Minor, Nit, as in the role) and the fix. A graph you cannot explain from its text (no text, an unreadable fragment, a screenshot only) is listed as not reviewed, never approved.
- Where it goes: your reply or your hand-back to the Director. The Director decides whether it also belongs in the brief or in `{{ paths.agentkit }}custom/notes.md`; read-only roles write it nowhere.

## Triage
| Symptom | Fix |
|---|---|
{% if graph_plugin %}
| The graph tool reports the plugin or one of its functions is missing | The plugin binary is missing or stale (`{{ paths.uak }} doctor` shows its state). While explaining you never build or restart anything: report it to the Director or the human, and do not work around it. The fix is theirs: save and close the editor, run `{{ paths.uak }} build` (a full build: Live Coding cannot add the plugin's new functions), run `{{ paths.uak }} graph-selftest` while the editor is still closed, then open the editor again. Meanwhile explain from text the human pastes (section 1) |
| Export is huge | Export per entry point: `node_guids` of the nodes along one exec path, from the node list |
{% endif %}
| A call node has no pins in the text | The function is not visible to this Blueprint any more (renamed, removed, module unloaded): report it as broken, not as a call |
| Two nodes share a title | Tell them apart by position or by the `Name=` value in Flow, once |
| The human's text has no comment boxes | Fine, the boxes are optional in a selection; note it under Risks only when they copied the whole graph |
