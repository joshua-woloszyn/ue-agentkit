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
- Scope: only graphs you create or change (never reformat untouched graphs).
- Flow & wires: execution runs left to right, one straight row per branch; data feeds from above/below near its consumer; separate logical groups; avoid crossings (reroute/align/straighten; execution wires almost never cross). Collapse crowded groups into functions, macros or collapsed graphs.
- Comment boxes (last step before compile/save): give every significant group (>~5 nodes, or purpose not obvious) a comment box with 1–2 short lines saying what and why and a distinct fitting colour (same colour for related groups). Leave no dead/disconnected nodes.
- Tools: {% if graph_plugin %}AgentKitGraph is installed ({% if bridge %}`ue_graph_*` or {% endif %}`unreal.AgentKitGraphLibrary`, `uak-graph-text` skill){% if native_mcp %}; `BlueprintTools` while open, plugin headless when closed{% endif %}{% if bridge %}; inspect with `ue_graph_screenshot`{% endif %}{% elif native_mcp %}`BlueprintTools` or `unreal.BlueprintGraphEditor`; write comment steps for the human where unsupported{% else %}write paste-able Blueprint text (`uak-graph-text` skill: layout + comments) or ask the human to enable AgentKitGraph in setup{% endif %}. Formatting never replaces compile, save and test checks; `code-reviewer` flags crossings, missing comments and dead nodes.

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
