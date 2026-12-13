---
id: ue-blueprint-format
title: Blueprint graph formatting (graphs a human can read later)
description: "Always on where Blueprints exist. How every Blueprint graph you create or change must look when you hand it back: execution left to right, no avoidable wire crossings, a comment box on every significant group saying what it does and why, a fitting colour per box, no dead nodes."
requires: [blueprints]
placement: root
always: true
all_roles: true
applies_to: ["Content/**"]
---
## Essentials
- Scope: every graph you create or change (event graphs, functions, macros, collapsed graphs, widget graphs, functional test graphs). Graphs you did not touch stay as they are: reformatting them is an edit outside your task.
- Flow: execution runs left to right, one straight line per branch; data pins feed in from above or below, close to the node that uses them; one logical group per area, with space between groups.
- Wires: no crossings when a reroute node, a moved node, a straightened connection or an alignment fixes it without cluttering the area. A short variable or data wire may cross when untangling it would spread the group out; execution wires almost never cross.
- Crowding: a group that no longer reads at a glance is collapsed into a function (reused logic), a macro (execution helpers) or a collapsed graph (one-off), named for what it does.
- Comment boxes are the last step before compile and save: every significant group gets a box whose text says what the group does and why it is there, in one or two short lines. Significant means more than about five nodes, or anything whose purpose the node names alone do not make obvious; only a tiny, completely self-explanatory group (five nodes or fewer) may go without. Give each box a distinct colour; any fitting fun colour will do, random is fine, the same colour for groups that belong together. No dead or disconnected nodes left behind.
- Tools: {% if graph_plugin %}the AgentKitGraph plugin is installed: you place nodes, positions, comment boxes and colours yourself ({% if bridge %}`ue_graph_*` tools or {% endif %}`unreal.AgentKitGraphLibrary`, `uak-graph-text` skill){% if native_mcp %}; with the editor open, `BlueprintTools` first, the plugin in a headless run once it is closed{% endif %}{% if bridge %}, and you look at the finished graph (`ue_graph_screenshot`, Details){% endif %}{% elif native_mcp %}use the `BlueprintTools` toolset or `unreal.BlueprintGraphEditor`; where neither covers comment boxes, write them into the steps for the human{% else %}editor Python on this engine cannot place nodes, so write the finished graph as paste-able Blueprint text (`uak-graph-text` skill: positions, wires and comment boxes included) for the human to paste once, or ask the human to enable the AgentKitGraph plugin in AgentKit setup so you can do it yourself{% endif %}. Formatting never replaces the compile, save and test checks.
- `code-reviewer` lists avoidable crossings, missing comment boxes and dead nodes as findings.

<!-- details -->
## Details
### Why
Blueprints are read far more often than they are written, by people who did not write them. A graph with straight execution lines and a comment box per group can be understood without running it; one with crossing wires and no comments has to be traced node by node.

### Layout techniques (in the editor)
- Select nodes and press `C` to wrap them in a comment box; type the text in the box header; set the colour in the Details panel (`Comment Color`).
- Press `Q` with a wire's nodes selected to straighten the connection; right-click a node for `Alignment` (align top, left, straighten connections); double-click a wire to add a reroute node, or drag from a pin and release on empty space to place one.
- Keep execution on one row per branch (`Branch`, `Sequence`, loops), with the true and false paths stacked; data producers sit above the row and feed down.
- Variables used by several nodes: one `Get` per group rather than one long wire across the graph.
- Collapse: select the group, right-click, `Collapse to Function` (reused logic), `Collapse to Macro` (execution helpers), or `Collapse Nodes` (one-off); name it for what it does (`ApplyFallDamage`, `RefreshAmmoWidget`).

### Comment box text
- First line: what the group does, as a verb phrase (`Spawn the pickup and register it with the manager`).
- Second line: why it exists or the rule it serves (`so the HUD counter updates on the server first`). Skip the second line only when the why is obvious from the first.
- No node names, no tool names, no "TODO" without an owner.

### Writing the layout into steps for the human
When the link cannot place nodes, each step names the group, its nodes, how they connect, where it sits (left of / below group X) and its comment box:
```
Group 2, right of group 1, one row:
  Event BeginPlay -> Get Game Mode -> Cast To BP_MyGameMode -> Register Pickup (self)
  Comment box: "Register this pickup with the game mode / so the HUD counter counts it from the start"  Colour: teal
```
Name every box the human still has to add (in your message, or in your hand-back).

### On the editor link
{% if native_mcp %}
- `BlueprintTools` (`{{ mcp_describe }}` for the exact names): place nodes with positions where `create_node` or `write_graph_dsl` accept them, then compile and save. If the toolset has no comment tool, {% if graph_plugin %}add the boxes and positions once the editor is closed with one `{{ paths.uak }} py FILE --headless` script (`unreal.AgentKitGraphLibrary` `add_comment_around_nodes`, `set_node_positions`, `compile_blueprint`, then save the asset), or {% endif %}add the boxes to the human steps instead and say so in the report.
{% elif graph_plugin, bridge %}
- `ue_graph_import` with the text laid out, then `ue_graph_edit` (`arrange`, `set_positions`, `comment_around`), then `ue_graph_compile`, then `ue_graph_screenshot` to look at the result (the PNG is written a frame or so after the call); the `uak-graph-text` skill has the steps.
{% elif graph_plugin %}
- No live link for graphs: one `{{ paths.uak }} py FILE --headless` script with the editor closed runs `unreal.AgentKitGraphLibrary` `import_graph_text` with the text laid out, `arrange_graph`, `set_node_positions`, `add_comment_around_nodes` and `compile_blueprint`, then saves the asset (a headless run saves nothing on its own); the `uak-graph-text` skill has the steps.
{% elif bridge %}
- Editor Python on this engine cannot place or move nodes: write the finished graph as paste-able text for the human (`uak-graph-text` skill), one Ctrl+V. Ask the human to enable the AgentKitGraph plugin in AgentKit setup to do it yourself. On UE 5.8+ engines `unreal.BlueprintGraphEditor` also exists; test with `hasattr(unreal, "BlueprintGraphEditor")`.
{% else %}
- No editor link: write the finished graph as paste-able text for the human (`uak-graph-text` skill), layout and comment boxes included.
{% endif %}
