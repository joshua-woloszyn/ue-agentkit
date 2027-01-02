---
name: uak-graph-text
description: "Use when you must create, change, lay out or comment Blueprint graph nodes, pins and wires on an engine without a native graph toolset: read and write graphs as the editor's copy-paste text through the AgentKitGraph plugin (ue_graph_* tools or unreal.AgentKitGraphLibrary), or write a paste-able text file for the human when the plugin is not installed. Covers the text format, the workflow, and the import pitfalls."
requires: [blueprints]
roles: [blueprint-engineer, gameplay-engineer, ui-engineer, gas-engineer, ai-engineer, network-engineer, qa-engineer, world-builder, tech-artist]
---
# Blueprint graphs as text ({{ engine.label }})

Every Blueprint graph can be copied to text and pasted from text; that is what Ctrl+C and Ctrl+V do in the graph editor. The text carries node classes, positions, pins, links, defaults and comment boxes with their colour, so a graph written as text arrives laid out and commented. This skill is how to use that{% if graph_plugin %} through the AgentKitGraph plugin, which is installed in this project{% else %}; the AgentKitGraph plugin, which would let you do it yourself, is not installed here (the human can enable it by re-running AgentKit setup){% endif %}.

{% if graph_plugin %}
## 1. With the plugin (do it yourself)
{% if bridge %}
Tools on `unreal-mcp`: `ue_graph_list`, `ue_graph_nodes`, `ue_graph_export`, `ue_graph_import`, `ue_graph_edit`, `ue_graph_compile`, `ue_graph_screenshot`. The same functions exist in editor Python as `unreal.AgentKitGraphLibrary.*` (`ue_run_python`, or `{{ paths.uak }} py FILE --headless` with the editor closed). In Python, nothing saves for you: `compile_blueprint` does not save, so save the asset explicitly (`unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)`).
{% else %}
Editor Python (`bp = unreal.EditorAssetLibrary.load_asset("/Game/...")`; every call returns a JSON string with `"ok"`):
- `unreal.AgentKitGraphLibrary`: `list_graphs(bp)`, `list_nodes(bp, graph)`, `export_graph_text(bp, graph, guids)`, `import_graph_text(bp, graph, text, dx, dy)`, `set_node_positions`, `delete_nodes`, `add_comment`, `add_comment_around_nodes`, `arrange_graph`, `set_custom_event_net_mode`, `set_variable_replication`, `compile_blueprint`.
- Run through {% if native_mcp, engine>=5.9 %}`execute_python` (`PythonScriptingTools`) while the editor is open when listed, or `{{ paths.uak }} py FILE --headless` with the editor closed{% elif native_mcp %}`{{ paths.uak }} py FILE --headless` with the editor closed (the 5.8 native link has no live Python){% else %}`{{ paths.uak }} py FILE --headless` with the editor closed{% endif %}.
{% endif %}
Workflow:
{% if bridge %}
1. Read first: `ue_graph_list` for the graph names, `ue_graph_nodes` for positions, pins and links; on an edited graph, take a before screenshot with `ue_graph_screenshot` (unless the user asked to skip screenshots).
2. Get a template: `ue_graph_export` of the existing nodes closest to what you need (a similar call, event, branch, variable get). Never write node text from memory: pin GUIDs, `PinType` fields, `MemberParent` and `MemberGuid` must be real.
3. Compose the new text from the template (section 2), with measured Branch-Row positions and comment boxes already in it, or add the boxes afterwards with `ue_graph_edit` `comment_around`.
4. `ue_graph_import` at an offset that keeps clear of existing nodes. Check the returned nodes' pins: a call to a function the Blueprint cannot see imports with no pins; an event that already exists in the graph is renamed or disabled.
5. Re-set net flags on imported custom events (`ue_graph_edit` `event_net_mode`): import drops them.
6. Layout (`ue-graph-layout`, Branch-Row): place nodes with `ue_graph_edit` `set_positions` using measured bounds (avoid auto-arrange staircases; straight L→R happy path on top, right-to-left alternate branches, dedicated `Return` per exit, local pure input columns left/below consumers), then `comment_around` for every significant group with its what/why text and color.
7. `ue_graph_compile` with `save: true`; fix every error; read warnings.
8. Look at it with `ue_graph_screenshot`:
   - Opens the graph in the editor, fits it to the view (`zoom_to_fit`, default true), and writes a PNG under `{{ paths.agentkit }}.local/screenshots/` (keeps the newest 40 files; `UAK_SCREENSHOTS_KEEP` changes that; copy elsewhere to keep).
   - Capture happens a frame or two after returning (`ready: false`), queued one at a time (~1 s each; `queued` shows how many are ahead). Poll for the returned `path` (if missing after ~1 s, check `error_path` or `ue_log_tail`).
   - If your host can read images (Claude Code's Read tool can), inspect both before/after PNGs and fix overlaps, behind-node wires, or boxes missing nodes, then compile and capture again; return both real PNG paths in your hand-back (never send synthetic mockups or hijack active user tabs without asking). A large fitted graph shows layout, not readable node text.
Undo: each import or edit is one editor transaction, so Ctrl+Z in the editor reverts it.
{% else %}
Each `{{ paths.uak }} py --headless` run is a fresh editor that saves nothing when it exits. Reading may be a run of its own, but steps 3 to 7 (import, net flags, layout, compile and save) go in one script, or the change is lost while the run still reports success.
1. Read first: `list_graphs(bp)` for the graph names, `list_nodes(bp, graph)` for positions, pins and links.
2. Get a template: `export_graph_text(bp, graph, guids)` of the existing nodes closest to what you need (a similar call, event, branch, variable get). Never write node text from memory: pin GUIDs, `PinType` fields, `MemberParent` and `MemberGuid` must be real.
3. Compose the new text from the template (section 2), with measured Branch-Row positions and comment boxes already in it, then `import_graph_text(bp, graph, text, dx, dy)` at an offset that keeps clear of existing nodes. Check the returned nodes' pins: a call to a function the Blueprint cannot see imports with no pins; an event that already exists in the graph is renamed or disabled.
4. Re-set net flags on imported custom events (`set_custom_event_net_mode`): import drops them.
5. Layout (`ue-graph-layout`, Branch-Row): use `set_node_positions` with measured bounds (avoid auto-arrange staircases; straight L→R happy path on top, right-to-left alternate branches, dedicated `Return` per exit, local pure input columns left/below consumers), then `add_comment_around_nodes` for every significant group with its what/why text and color.
6. `compile_blueprint(bp)`; print the result, fix every error, read warnings.
7. Only when the compile result says `"ok": true`: `unreal.EditorAssetLibrary.save_asset(path, only_if_is_dirty=False)`, and print what it returns. `compile_blueprint` does not save.
8. No screenshot here: `focus_graph` and `screenshot_graph` need the live editor window, which a headless run does not have. Name the graphs you changed in your hand-back so the human can look at them.
Undo: a headless run has no Ctrl+Z. The saved asset is the change, so undoing it means reverting the package {% if perforce %}in Perforce{% elif plastic %}in Plastic{% elif git %}in git{% else %}from the `{{ paths.uak }} backup` snapshot you took before{% endif %} (agent-safety, "Undo paths").
{% endif %}

{% else %}
## 1. Without the plugin (one paste by the human)
1. Ask the human for a template: they select the existing nodes closest to what you need, press Ctrl+C in the graph and paste the text into a file (or into chat). Never write node text from memory.
2. Compose the finished graph text from it (section 2): positions set, no avoidable crossings, comment boxes with text and colour, no dead nodes.
3. Write it to `{{ paths.agentkit }}.local/graphs/<Asset>_<Graph>.txt` and tell the human: open the graph, click an empty spot, Ctrl+V, then compile and save. One paste places everything.
4. After the paste, the human re-sets RPC flags on custom events (import drops them) and checks nodes that arrived without pins (a call to a function the Blueprint cannot see).
To do this yourself in future, the human can enable the AgentKitGraph plugin in AgentKit setup (`--graph-plugin`, compiled by `{{ paths.uak }} build`).

{% endif %}
## 2. The text format, in brief
```
Begin Object Class=/Script/BlueprintGraph.K2Node_CallFunction Name="K2Node_CallFunction_12"
   FunctionReference=(MemberParent="/Script/Engine.KismetSystemLibrary",MemberName="PrintString")
   NodePosX=640
   NodePosY=128
   NodeGuid=3F2504E04F8911D39A0C0305E82C3301
   CustomProperties Pin (PinId=...,PinName="execute",Direction="EGPD_Input",PinType.PinCategory="exec",LinkedTo=(K2Node_Event_3 9A3B...,),...)
   CustomProperties Pin (PinId=...,PinName="InString",PinType.PinCategory="string",DefaultValue="Hello",...)
End Object
Begin Object Class=/Script/UnrealEd.EdGraphNode_Comment Name="EdGraphNode_Comment_0"
   CommentColor=(R=0.100000,G=0.650000,B=0.600000,A=1.000000)
   NodePosX=576
   NodePosY=32
   NodeWidth=720
   NodeHeight=260
   NodeComment="Print the greeting once / so the first player sees the server is up"
   NodeGuid=...
End Object
```
- One `Begin Object ... End Object` block per node; `NodePosX`/`NodePosY` place it (grid of 16); `NodeGuid` is unique per node (any new 32-hex value).
- Links: `LinkedTo=(<OtherNodeName> <OtherPinId>,)` on both ends of a wire; pin ids are the `PinId` values of the nodes in the same text.
- Comment boxes are `EdGraphNode_Comment` nodes: `NodeComment` is the text, `CommentColor` the colour (0 to 1 per channel), `NodeWidth`/`NodeHeight` the box.
- Variables: `K2Node_VariableGet`/`K2Node_VariableSet` with `VariableReference=(MemberName="Health",MemberGuid=...,bSelfContext=True)`: copy the reference from an exported node of the same variable.
- Events: `K2Node_Event` (`EventReference` to the parent function) or `K2Node_CustomEvent` (`CustomFunctionName`); net flags are not kept by import.

## 3. Pitfalls (seen on real projects)
- Rotator defaults are `Pitch,Yaw,Roll`; `ForLoop` and `ForEachLoop` use different exec pin names; a call node to a function that does not exist yet imports with no pins; impure calls wired only as values get pruned on compile.
- A new override graph comes with an automatic "Parent" call wired to its result (it overrides a default you set); a new child Blueprint gets disabled placeholder events.
- Importing an event that already exists renames it; delete the old one, compile, then import.
- `BlueprintInternalUseOnly` functions (`Ease`, `BeginDeferredActorSpawnFromClass`) cannot be pasted or called.
- Text pasted into the wrong graph kind (a function graph instead of the event graph) is rejected: {% if graph_plugin, bridge %}check `ue_graph_list` first{% elif graph_plugin %}check `list_graphs(bp)` first{% else %}tell the human exactly which graph to open (the event graph or the named function) before they paste{% endif %}.
