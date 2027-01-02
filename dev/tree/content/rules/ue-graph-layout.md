---
id: ue-graph-layout
title: Unreal node graph layout and hygiene
description: "Read before creating or editing any Unreal node graph (Blueprints, UMG, AnimBP, Materials, Control Rig, MetaSounds, PCG, Niagara Scratch Pads): layout, spacing, comment boxes, zero-overlap rules, and screenshots."
placement: root
always: true
all_roles: true
applies_to: ["Content/**"]
---
## Essentials
- **Scope & hygiene:** Format only created/edited graphs (never untouched graphs; honor do-not-reformat exceptions in `{{ paths.agentkit }}custom/notes.md` or custom rules). Leave zero dead/disconnected nodes, orphaned pure getters, unused temp vars, or empty default events (`Tick`, `BeginPlay`, `Construct`, `PreConstruct`, `ActorBeginOverlap`).
- **Blueprints & UMG (Branch-Row):** Run the primary path (`Then`, `Is Valid`, `True`, `Sequence` `Then 0`, `Completed`) L→R on one straight top row. Drop alternate branches `30` units right of the branch node, ordered **right-to-left** (rightmost highest) so drop wires never cross rows. One `Return` per exit (never shared); right-aligned pure input columns left/below consumers (`40` below, `>= 140` under exec row); duplicate cheap getters; leave `Self` empty.
- **Measured bounds & gaps:** Read real bounds (zoom `-5` or closer) — never guess or call `arrange_nodes`. BP gaps: `100` exec, `140` input col→consumer, `60` input cols, `30` stacked inputs, `260` event chains, `>= 10` pairwise clearance, zero wires behind nodes.
- **Materials & other graphs:** Materials flow L→R via numbered color-coded stage boxes to Root `(0, 0)` (zero backward sweeps; stage-local params; color-coded Named Reroutes; `>= 240` height for tall swatch/texture nodes; parallel Root pin order; 0 wired `UseConstant=True` pins). AnimGraph: L→R pose spine + `Cached Pose`; Control Rig: lanes `>= 2500` apart; MetaSounds: trigger/audio/param lanes; PCG: boxed swimlanes; Niagara Scratch Pads: `Map Get -> Math -> Map Set`.
- **Comment boxes & tools:** Last step before compile/save: box every `> ~5`-node or non-obvious group (what + why, fitting color, no overlap). Tools: {% if graph_plugin %}AgentKitGraph ({% if bridge %}`ue_graph_*`, {% endif %}`unreal.AgentKitGraphLibrary`, `uak-graph-text`){% if native_mcp %}; `BlueprintTools` open, plugin closed{% endif %}{% if bridge %}; real before/after `ue_graph_screenshot` (unless skipped; never mockups or hijacking active user tabs){% endif %}{% elif native_mcp %}`BlueprintTools` or `unreal.BlueprintGraphEditor`; human steps where unsupported{% else %}paste-able text (`uak-graph-text`) or human steps (or enable AgentKitGraph){% endif %}. `code-reviewer` audits all invariants.

<!-- details -->
## Details
### Shared invariants (all Unreal node graphs)
- **Scope:** Format only created/edited graphs. Projects may list do-not-reformat legacy/generated graphs in `{{ paths.agentkit }}custom/notes.md` or custom rules (still zero dead nodes; preserve existing comments).
- **Flow & geometry:** Primary flow runs L→R toward output/root. Read real node bounds at zoom `-5` or closer (or verified tables) — never guess or call Blueprint `arrange_nodes` (vertical staircase). Enforce pairwise AABB clearance `>= 10` (16-unit grid snap recommended) and zero wires passing behind unrelated nodes.
- **Comment boxes (last step before compile/save):** Box every logical chain/stage (`> ~5` nodes or non-obvious) with `48/48/64/48` (L/R/T/B) padding and zero overlapping sibling boxes. Title (1–2 lines): Line 1 = verb phrase (*what*); Line 2 = *why*/invariant (omit if obvious); no tool/agent names or unowned TODOs. Distinct fitting colors per stage; same color for related groups.

### Blueprints (EventGraphs, Functions, Macros) — Branch-Row Standard
- **Top happy path:** Entry far left; primary path (`Then`, `Is Valid`, `True`, `Sequence` `Then 0`, `Completed`) straight L→R on one row. Align exec pins: subtitled nodes (Interface Message, `"Target is X"`) shift pins ~`16–21` px lower — offset `NodePosY` by `-16`.
- **Right-to-left alternate branches:** Non-primary branches (`False`, `Is Not Valid`, `Cast Failed`, non-default `Switch`, `Sequence` `Then 1..N`, `Loop Body`) start `30` units right of the branch node's right edge. Place the **rightmost** branch highest and earlier branches lower so drop wires never cross rows; tuck branch inputs left of the first node, clear of the drop lane.
- **Dedicated `Return` per exit:** Give every early exit and happy-path exit its own `Return` (`<= 1` incoming exec link per `K2Node_FunctionResult`); never route failure wires across the graph to a shared `Return`.
- **Local pure input columns:** Stack pure inputs right-aligned immediately left of their consumer in top-to-bottom pin order, top `40` below consumer bottom (`>= 140` below exec row). Duplicate cheap getters/params/conversions (`ToString`, `Break`) beside consumers; cache expensive pure calls reused 3+ times in locals. Leave `Self` empty (except `K2Node_Message`).
- **Event chains, latent & control nodes:** Stack independent event chains `260` apart in lifecycle order (Init -> Input -> State -> Cleanup). Keep latent continuations straight per pin (`OnCancelled`/`OnInterrupted` as alternate rows). `Switch`: cases `>= 100` apart; helper functions if `> 4` non-trivial cases. `ForEachLoop`/`ForLoop`: `Completed` on top, `Loop Body` boxed below (or helper if `> ~8` nodes). `Sequence`: boxed rows `>= 180` apart. Extract chains `> ~15–20` nodes or duplicated twice into Functions (value/reusable) or Macros (multi-exec/latent).

| Blueprint element | Gap | Notes |
|---|---:|---|
| Exec nodes on a row / Alternate branch right offset | `100` / `30` | Horizontal edge-to-edge |
| Input col→consumer / Adjacent input cols / Stacked inputs | `140` / `60` / `30` | Fan-in lane / multi-stage / vertical |
| Input col top below consumer (and below exec row) | `40` (`>= 140`) | Keeps inputs clear of exec highway |
| Separate event chains / Min clearance / Comment padding | `260` / `10` / `48,48,64,48` | Lifecycle order / AABB / L,R,T,B |

### Widget Blueprints (UMG)
- Inherit Branch-Row; stack EventGraph by lifecycle (`PreConstruct` if needed -> `Construct` -> UI handlers `260` apart in visual UI order -> `Destruct`), never `Tick`.
- Avoid per-frame Property Bindings (`GetText_0`, `GetVisibility_0`); push updates via `Refresh*`/`Set*` or MVVM.
- Duplicate local `Get <WidgetRef>` beside consumers; bracket programmatic slider/checkbox/combo writes with `bSuppressUIEvents` set/clear on the top row.

### Animation Blueprints (ABP)
- **EventGraph / Thread-Safe Update:** Branch-Row; split `BlueprintThreadSafeUpdateAnimation` into per-system helpers (`UpdateLocomotion`, `UpdateAimOffset`, `UpdateUpperBody`) on one straight top row.
- **AnimGraph:** Straight L→R pose spine into `Output Pose` (`Locomotion SM -> Save Cached Pose -> Slots -> Layered Blend -> Additive/AimOffset -> Control Rig/IK -> Output Pose`). Use `Save/Use Cached Pose` over long pose wires; place scalar/bool `Get`s `40–60` directly below consumers; box each stage (`01_Locomotion`, `02_MontageSlots`, `03_AdditiveAim`, `04_ProceduralIK`).
- **State Machines & Transitions:** `Entry` far left; `>= 240` center-to-center spacing so opposing arrows stay distinct; use Conduits/State Aliases when 3+ states share a target; keep transition rules 1–3 nodes (wrap complex checks in pure helpers).

### Materials & Material Functions — Stage-Column Flow
- **Stage boxes to Root `(0, 0)`:** Partition L→R into numbered color-coded boxes (`01_UV_And_Space`, `02_Motion_And_Pattern`, `03_Masks_And_Shading`, `04_Detail_Or_WPO`, `05_Combine_And_Outputs`), separated by `>= 240–320` H and `>= 200–320` V.
- **Stage-local params & zero backward sweeps:** Dock `ScalarParameter`/`VectorParameter`/`TextureObjectParameter` at col `0` of the consuming stage (group MI Details via numbered `Group` + `SortPriority`). Snap to 16-unit grid (`col_w = 192–224`, `row_h = 112–128`), strictly L→R (`col_dst > col_src`). Use color-coded `NamedRerouteDeclaration`/`Usage` across boxes or for 3+ fan-outs.
- **Tall node heights:** `Constant`/Reroute `~64`; `ScalarParameter`/`Add`/`Multiply` `~80–96`; `Lerp`/`Clamp`/`If` `~104–136`; **`VectorParameter` (swatch open) / `TextureSample` `176–240`** (reserve 2 full rows, `>= 240`).
- **Parallel Root entry & hygiene:** Align final outputs in top-to-bottom Root pin order (`BaseColor -> Metallic -> Specular -> Roughness -> EmissiveColor -> Opacity/OpacityMask -> Normal -> WorldPositionOffset`). Use inline `ConstA`/`ConstB`, `ConstantBiasScale`, `OneMinus`, `Saturate`, vector packing; extract shared/large (`> 150–200` node) blocks into `MaterialFunction` (`MF_*`); run `Clean Up` (0 errors/warnings).
- **UE 5.8 `UseConstant=True` trap:** Wiring an unconnected Root pin via Python (`MaterialEditingLibrary.connect_material_property`) or MCP (`MaterialTools.connect_to_output`) can leave `UseConstant=True`, silently dropping the subgraph. Export T3D and assert zero wired root pins carry `UseConstant=True` (clear via `Clean Up` + `Apply`).

### Control Rig, Niagara Scratch Pads, MetaSounds & PCG
- **Control Rig (RigVM):** Separate entry lanes vertically at `X = 0` by `>= 2500–3000` (`Construction` `Y=0`, `Forward Solve` `3000`/`6000`, `Backward Solve` `6000`/`9000`, `Interaction` `9000`/`12000`). Branch-Row per lane; collection loops (`ForEach`/`ForLoopCount`) over duplicated bone chains. Without scriptable comments, leave `>= 400` gaps, tag `<Stage>_<Action>`, and record the lane map in area notes.
- **Niagara Scratch Pads:** `Map Get` (grouped `User.*`/`Emitter.*`/`Particles.*`) -> math -> `Map Set`; 1 job/module; zero unused pins; box math `> ~6` nodes.
- **MetaSounds:** Graph/Trigger inputs -> Trigger/Quartz (top lane), Audio/Generators (middle), Float/Params (bottom) -> Mix/DSP -> Audio + `OnFinished`; Reroutes for shared clocks; box each stage.
- **PCG:** `Input`/Samplers -> Filters/Bounds/Density -> Modifiers -> Spawner/`Output`; parallel scatter layers in boxed horizontal swimlanes `>= 300` apart; `Debug` off before save; delete disabled/dead branches.

### Audit contract & real screenshots
- **6-point audit (`code-reviewer` & tooling):** (1) `0` dead/unreachable nodes or empty default events; (2) `0` pairwise AABB overlaps (`margin = 10`); (3) `0` wires behind unrelated nodes; (4) BP `<= 1` incoming exec link per `K2Node_FunctionResult`; (5) every `> 5`-node chain in a non-default (`!= "Comment"`), non-overlapping comment box; (6) Materials: `0` wired `UseConstant=True` root pins and `0` broken `NamedRerouteUsage` GUIDs.
- **Real editor screenshots:** {% if graph_plugin, bridge %}Capture genuine editor PNGs via `ue_graph_screenshot` before editing and after compiling cleanly (after-only for new graphs) unless the user asks to skip; inspect via image read and return both paths in your hand-back. Never send synthetic/redrawn mockups or hijack active user tabs without asking.{% else %}Never send synthetic/redrawn mockups as before/after graph screenshots. Where live screenshot capture is unavailable, name every edited graph in your hand-back for human inspection.{% endif %}

### On the editor link & writing steps for the human
{% if native_mcp %}
- `BlueprintTools` (`{{ mcp_describe }}`): place nodes with measured positions (`create_node`/`write_graph_dsl`, never `arrange_nodes`), compile, save. Where comments are unsupported, {% if graph_plugin %}add boxes/positions closed via one `{{ paths.uak }} py FILE --headless` script (`unreal.AgentKitGraphLibrary`: `set_node_positions`, `add_comment_around_nodes`, `compile_blueprint`, `save_asset`), or {% endif %}list human steps.
{% elif graph_plugin, bridge %}
- `ue_graph_import` with measured positions (avoiding `arrange`), refine with `ue_graph_edit` (`set_positions`, `comment_around`), run `ue_graph_compile`, then inspect real PNGs via `ue_graph_screenshot` (`uak-graph-text` skill).
{% elif graph_plugin %}
- No live graph link: run one closed-editor `{{ paths.uak }} py FILE --headless` script with `unreal.AgentKitGraphLibrary` (`import_graph_text`, `set_node_positions`, `add_comment_around_nodes`, `compile_blueprint`, explicit `save_asset`); see `uak-graph-text`.
{% elif bridge %}
- Editor Python here cannot place BP nodes: write finished paste-able graph text (`uak-graph-text`) or ask to enable AgentKitGraph in setup (on UE 5.8+, check `hasattr(unreal, "BlueprintGraphEditor")`).
{% else %}
- No editor link: write finished paste-able graph text (`uak-graph-text`) or exact numbered steps below, layout and comments included.
{% endif %}
- **Writing the layout into steps for the human:** When the link cannot place nodes/comments, name each group, nodes, pin links, relative position, comment text (what / why), and color, and list every box still needed in your hand-back.
