# Blueprint Graph Node Classes Reference

Common node classes found in Unreal Blueprint copy-paste / `export_graph_text` output:

| Class | What it is | What to read |
|---|---|---|
| `K2Node_Event` | Engine or parent-class event (`Event BeginPlay`, `Event Tick`, overlaps, hits, damage, input, interface events) | `EventReference=(MemberParent=...,MemberName=...)`. `MemberName` is the C++ name (`ReceiveBeginPlay`, `ReceiveTick`, `ReceiveActorBeginOverlap`, `ReceiveEndPlay`, `ReceiveAnyDamage`) |
| `K2Node_CustomEvent` | Custom event: called from a graph, timer, dispatcher binding, or as an RPC | `CustomFunctionName`; input pins are parameters. `FunctionFlags` bitmask: `0x40` (64) Net/RPC, `0x80` (128) Reliable, `0x200000` (2097152) Run on Server, `0x1000000` (16777216) Run on Owning Client, `0x4000` (16384) Multicast |
| `K2Node_CallFunction` | Function call | `FunctionReference=(MemberParent="/Script/Module.Class",MemberName="Function")`; `bSelfContext=True` calls on this object (`PinSubCategory="self"` = own graph; `PinSubCategoryObject` = parent `/Script/...` or `/Game/..._C`). `bIsPureFunc=True` has no exec pins and re-runs per connected output; `bIsInterfaceCall=True` is a BPI call |
| `K2Node_VariableGet` / `K2Node_VariableSet` | Read or write a variable | `VariableReference=(MemberName=...,MemberGuid=...,bSelfContext=True)` for own/inherited variables; `MemberParent` + linked target pin for another object's. Set has exec pins, Get has none |
| `K2Node_IfElse` | Branch | `Condition` input; `then` (True) and `else` (False) outputs |
| `K2Node_ExecutionSequence` | Sequence | `then_0`, `then_1`, ... run in order |
| `K2Node_MacroInstance` | Macro (`ForEachLoop`, `ForLoop`, `WhileLoop`, `IsValid`, `Gate`, `DoOnce`, `FlipFlop`, or custom) | `MacroGraphReference=(MacroGraph=...StandardMacros:ForEachLoop,...)`. Loops run `LoopBody` once per item, then `Completed` |
| `K2Node_DynamicCast` | Cast To | `TargetType=`: `/Script/` is C++, `/Game/` is a Blueprint class (hard reference). `then` / `CastFailed` outputs (`bIsPureCast=True` gives `bSuccess` instead of exec pins) |
| `K2Node_Composite` | Collapsed graph | Has its own graph in the graph list; export it |
| `K2Node_FunctionEntry` / `K2Node_FunctionResult` | Inputs and outputs of a function graph | Output pins are parameters; `K2Node_CallParentFunction` calls the parent version |
| `K2Node_Timeline`, `K2Node_SpawnActorFromClass`, `K2Node_AddComponent`, `K2Node_CreateWidget`, `K2Node_Select`, `K2Node_Switch*`, `K2Node_MakeStruct` / `K2Node_BreakStruct`, `K2Node_MakeArray`, `K2Node_AddDelegate`, `K2Node_CallDelegate`, `K2Node_EnhancedInputAction`, `K2Node_Knot` | Standard utility/flow nodes (`K2Node_Knot` is a reroute: skip it) | Title in the node list + pins and `LinkedTo` |
| `EdGraphNode_Comment` | Comment box | `NodeComment`, `CommentColor`, `NodePosX/Y` + `NodeWidth/Height` (nodes inside are determined by position, not listed) |
