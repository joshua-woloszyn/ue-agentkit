---
id: ue-editor-link
title: Using the live editor link
description: "Read before touching assets, levels or anything in the running editor: the unreal-mcp tools, editor Python, and what to do when the editor is closed."
requires: [editor_link]
placement: root
applies_to: ["Content/**", "Config/**", "Source/**"]
---
## Essentials
- MCP server `unreal-mcp` at `{{ editor.url }}`, reachable only while the editor runs{% if native_mcp %} with its MCP server started (`{{ paths.uak }} editor` starts both){% endif %}. Your client may prefix tool names (e.g. `mcp__unreal-mcp__...`).
{% if native_pending %}
- Not enabled yet: AgentKit setup did not turn the editor's MCP plugins on and set no port ({{ native_why_off }}), so the server answers only after the human has done this: {{ native_step }}{% if !plugin_project %} Or the human runs setup again with `--allow-editor-config`.{% endif %} You never make these changes yourself: if the link does not answer, tell the human this step and stop.
{% endif %}
{% if native_unsupported %}
- This cannot work as set up: the editor link is Epic's Unreal MCP, and this engine ({{ engine.label }}) does not have it (it comes with UE 5.8). Nothing answers at that address. Tell the human to run setup again and pick another editor link (`--editor-link bridge` or `--editor-link none`); until then work as if there were no editor link (`{{ paths.uak }} py FILE --headless` with the editor closed).
{% endif %}
{% if native_mcp, engine>=5.9 %}
{% if engine_beyond %}
- This project's engine ({{ engine.label }}) is newer than UE 5.9, the newest engine this text describes: what the lines below say about UE 5.9 may be wrong here. Trust what the editor itself lists.
{% endif %}
- Epic's MCP on UE 5.9 (from Epic's 5.9 preview documentation; not tried in a 5.9 editor): `list_toolsets`, then `describe_toolsets` or `describe_tools` for tool names and schemas, then `call_tool`. The 5.8 tool `describe_toolset` is gone, and Epic does not list the argument names: read each tool's own input schema. If tool search is off, tools appear directly as `<Toolset>.<Tool>`.
- Assets, actors and Blueprints go through the toolsets. List them and never guess a name: the 5.8 names (`AssetTools`, `ObjectTools`, `BlueprintTools`, `ActorTools`, `SceneTools`) may differ on 5.9.
- Editor Python exists on 5.9: `execute_python` in the `PythonScriptingTools` toolset, when it is listed (it needs the Python Editor Script Plugin). It has no safety checks and can change or delete anything, so use it like any writer: read first, short scripts, a transaction around edits.
- Read before write; save explicitly, and only what you changed.
{% elif native_mcp %}
- Native (5.8): `list_toolsets`, then `describe_toolset` (`toolset_name`) for tool names and schemas, then `call_tool` (`toolset_name`, `tool_name`, `arguments`). If tool search is off, toolset tools appear as direct tools.
- Assets, actors and Blueprints go through EditorToolset's `AssetTools`, `ObjectTools`, `BlueprintTools`, `ActorTools` and `SceneTools`. This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8.
- Read before write (`get_properties` before `set_properties`); save explicitly (`AssetTools` `save_assets`).
{% else %}
- Bridge: `ue_status` first. Inspect with `ue_find_assets`, `ue_asset_info`, `ue_level_actors`, `ue_selected`; act with `ue_run_python` (`code`, `mode=exec|eval`) and `ue_console`; `ue_live_coding_compile`, `ue_log_tail`, `ue_run_tests`.
- Read before write. Wrap edits in `with unreal.ScopedEditorTransaction("AgentKit: ..."):` so the human can undo; save explicitly (`unreal.EditorAssetLibrary.save_asset`).
{% endif %}
- Calls block the editor's game thread: keep each one short, no sleeps or unbounded loops, return small results.
- Editor closed (connection refused): launch it with `{{ paths.uak }} editor` (per agent-safety), or for batch work use `{{ paths.uak }} py FILE --headless`. Never run headless scripts while the editor has this project open: a headless instance rewrites the user's editor settings on exit (`{{ paths.uak }} test` knows this and runs through the link instead).
{% if native_mcp %}
- Editor Python, when no tool fits{% if engine>=5.9 %} and `execute_python` is not listed{% endif %}: ask the human to close the editor, then `{{ paths.uak }} py FILE --headless`; or to switch the link to the bridge (re-run setup).
{% else %}
- Shortcuts: `{{ paths.uak }} py -c "..." --live`, `{{ paths.uak }} console "stat unit"`.
{% endif %}
- Never run `quit`/`exit`{% if native_mcp, engine>=5.9 %} or the `ExitEditor` tool{% endif %}, reload or close maps, or save over the human's unsaved changes; check dirty packages first. When a step from elsewhere says "save everything first", ask the human to save; you save only what your task changed.

<!-- details -->
## Details
### The server's name, and who changes the MCP config
- AgentKit writes the editor connection as `unreal-mcp`.{% if native_mcp %} If your tools show `unreal-mcp-proxy` instead, Epic's optional MCP proxy is installed: it is the same editor with the same tools, so use it, and never add a second connection next to it.{% endif %}
- Adding, renaming or removing an MCP server (`.mcp.json` and the other agents' MCP files, Epic's proxy installer, `claude mcp add`) is the human's call: ask first{% if hooks %} (the hooks{{ hooks_scope }} ask too){% endif %}. `{{ paths.uak }} doctor` shows what each agent really connects to.

### Next to Epic's own skills
Epic ships skills for its MCP server (`unreal-mcp`, `create-toolset`, `unreal-skill` in its Claude Code plugin{% if native_mcp %}, plus skills the UE 5.9 editor hands out{% endif %}). They describe Epic's defaults, not this project. Where they differ, **this project's rules win** (they know this engine, VCS, and setup; Epic's skill likewise defers to skills a project registers in the editor). A denied call stays denied:
- **Building:** Epic's skill reaches for Live Coding after any C++ edit. Here Live Coding is only for changes inside existing function bodies; any new or changed `UPROPERTY`, `UFUNCTION`, `UCLASS`, `USTRUCT` or `UENUM` needs `{{ paths.uak }} build` with the editor closed (`ue-build`).
  - Epic's Unreal MCP page says the same for tool functions: Live Coding takes changes to existing function bodies, and a new `UFUNCTION` needs an editor restart. Epic's Live Coding page says Live Coding can also take structural changes (Object Reinstancing), with risks; this project still asks for the full build.
- **Saving:** Epic's skill says to save before/after bulk edits; here you never save the human's unsaved work — ask them to save first, then save only assets your task changed.
- **Turning MCP on:** Epic's setup steps edit `.uproject` (`ModelContextProtocol`, `AllToolsets`) and the per-user ini under `Saved/`. Do not make those edits: AgentKit setup turns the link on when allowed, and `{{ paths.uak }} doctor` reports state.
  - {% if native_pending %}Here it is not on yet ({{ native_why_off }}): setup enabled no plugin and set no port. The human's step: {{ native_step }} {% elif native_unsupported %}Here it cannot be turned on: this engine has no Unreal MCP. {% elif native_mcp, vcs_local %}AgentKit's files are local on this computer, so Unreal MCP and its toolsets are on through `{{ paths.project }}Plugins/AgentKitMCP` and the team's `.uproject` stays as it is. {% elif native_mcp %}AgentKit setup turns on single toolsets, not `AllToolsets`. {% endif %}{% if engine>=5.8 %}Adding `AllToolsets` is the human's choice; `Saved/` is never edited by agents.{% else %}`Saved/` is never edited by agents.{% endif %}
{% if bridge %}
- **The name `unreal-mcp`:** here it is AgentKitBridge, AgentKit's own server, with `ue_*` tools. Epic's skill describes Epic's server (`list_toolsets`, `call_tool`): its tool names and its troubleshooting steps do not apply here{% if !engine>=5.8 %}, and this engine has no `ModelContextProtocol` or `AllToolsets` plugin to add{% endif %}.
{% elif !editor.port=8000 %}
{% if native_pending %}
- **The port:** this project's agents expect port {{ editor.port }}, not Epic's default 8000, so projects do not collide (part of the human's step above).
{% else %}
- **The port:** this project's editor serves on port {{ editor.port }}, not Epic's default 8000, so projects do not collide.
{% endif %}
{% endif %}
- **`Intermediate/PythonStub/unreal.py`:** `Intermediate/` is closed to agents; use `{{ paths.uak }} pystub PATTERN`{% if native_mcp, engine>=5.9 %} (or `PythonScriptingTools` `search_symbols`, `get_symbol`, `grep_stubs` on UE 5.9){% endif %}.

### Picking a tool
{% if native_mcp, engine>=5.9 %}
- UE 5.9 is a preview (tool lists below were checked on 5.8): always list toolsets and read schemas first. 5.9 names toolsets as `<Plugin>.<Class>` (e.g. `EditorToolset.ObjectToolset`, `EditorToolset.EditorAppToolset`) and tags each tool Read, Write, or Execute.
- `PythonScriptingTools`: `execute_python` runs editor Python (`print` logs to `LogPython`; returns last expression); `search_symbols`/`get_symbol`/`grep_stubs` query stubs; call its `read_me` once per chat. `{{ paths.uak }} py FILE --live` calls the same tool.
- `ProgrammaticToolset` `execute_tool_script` calls other tools (treat as a writer). Never call `ExitEditor` (`EditorToolset.EditorAppToolset`). Use the console toolset if listed, else ask the human.
- Send MCP calls one at a time (no parallel calls); split calls longer than ~2 minutes to avoid timeouts.
{% elif native_mcp %}
- Expected toolsets include editor, logs, Live Coding, tests, plus enabled feature toolsets (GAS, Niagara, PCG, StateTree, UMG). Always list with `describe_toolset`, never guess:
  - `AssetTools`: `find_assets`, `exists`, `get_asset_class`, `get_referencers`, `get_dependencies`, `is_dirty`, `save_assets`.
  - `ObjectTools`: `list_properties`, `get_properties`, `set_properties` (JSON string values; Blueprint class defaults).
  - `BlueprintTools`: `get_default_object`, `list_variables`, `add_variable`, `add_function_graph`, `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, `write_graph_dsl` (call `get_graph_dsl_docs` first), `compile_blueprint`.
  - `ActorTools` / `SceneTools`: `add_component`, `get_actor_transform`, `set_actor_transform`; `find_actors`, `add_to_scene_from_class`, `save_actor`.
  - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.
- `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic docs conflict between README and UEFN page).
- This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that one is real editor Python. For console commands ask the human; for editor Python close the editor (`{{ paths.uak }} py FILE --headless`) or switch to bridge (`{{ paths.agentkit }}agentkit`).
{% else %}
- `ue_find_assets` (`path`, `class_name`, `name_contains`, `limit`) and `ue_asset_info` (`asset_path`) for content; `ue_level_actors` (`class_name`, `name_contains`, `limit`) for the open level.
- `ue_run_python` (`mode=eval` for one expression, `exec` for statements); `ue_log_tail` (`lines`, `errors_only`) after every change; `ue_run_tests` (`filter`) for live automation tests.
{% endif %}

{% if native_mcp, engine>=5.9 %}
### Editor Python
Runs via `execute_python` (`PythonScriptingTools`) when listed, or `{{ paths.uak }} py FILE --headless` with the editor closed:
{% elif native_mcp %}
### Editor Python (headless on this link)
Runs via `{{ paths.uak }} py FILE --headless` with the editor closed; this kit knows no tool on the 5.8 native link that runs them live:
{% else %}
### Safe editor Python
{% endif %}
```python
import unreal
eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
with unreal.ScopedEditorTransaction("AgentKit: tag lights"):
    for a in eas.get_all_level_actors():
        if isinstance(a, unreal.PointLight):
            a.set_editor_property("tags", list(a.tags) + ["Tuned"])
```
- Assets: `unreal.EditorAssetLibrary.load_asset`, `list_assets(path, recursive=True)`, `save_asset`; `unreal.AssetRegistryHelpers.get_asset_registry()`.
- Blueprint defaults: `unreal.get_default_object(unreal.EditorAssetLibrary.load_blueprint_class(path))` + `set_editor_property` (never set Python attributes directly) + `unreal.BlueprintEditorLibrary.compile_blueprint`.
- Dirty check: `unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`. Wrap batches in `with unreal.ScopedSlowTask(n, "..."):` and save once at the end.
{% if ue5 %}
- Actor/level work uses `EditorActorSubsystem`, `LevelEditorSubsystem`, `UnrealEditorSubsystem`; `EditorLevelLibrary` is deprecated.
{% endif %}

### Editor Python limits and traps
- Feature-detect instead of assuming version: check `hasattr(unreal, "BlueprintGraphEditor")` (experimental 5.8+ graph API) and `hasattr(unreal.BlueprintEditorLibrary, "set_blueprint_variable_replication")`.{% if native_mcp %} Engine-level traps below apply to Blueprint toolset work too.{% endif %}
- Graph editing: stock editor Python cannot place Blueprint nodes, wire pins, add overrides, or set RPC/replication flags (`BlueprintEditorLibrary` handles variables, reparenting, compiling, graph creation only).
  - {% if graph_plugin %}AgentKitGraph is installed (`unreal.AgentKitGraphLibrary`{% if bridge %} and `ue_graph_*`{% endif %}): export/import copy-paste text, move nodes, comment boxes, RPC/replication flags, compile{% if bridge %}, and `ue_graph_screenshot`{% endif %} (see `uak-graph-text`).{% else %}Without AgentKitGraph (enable via setup `--graph-plugin`), write paste-able graph text (`uak-graph-text`).{% endif %}{% if native_mcp, graph_plugin %} With the editor open use `BlueprintTools`; run `AgentKitGraphLibrary` via `{{ paths.uak }} py FILE --headless`{% if engine>=5.9 %} (or `execute_python` on 5.9){% endif %} for comments/layout.{% elif native_mcp %} Use `BlueprintTools` (`create_node`, `connect_pins`, `write_graph_dsl`).{% elif !graph_plugin %} Write numbered steps for the human or move logic to C++ (`BlueprintCallable`).{% endif %}
  - {% if graph_plugin %}Run `{{ paths.uak }} graph-selftest` after compiling the plugin or engine/kit updates (Director or Blueprint writer only, never read-only roles; `{{ paths.uak }} doctor` shows last result). Missing `AgentKitGraphLibrary` functions mean a stale binary: report it, save/close editor, run full `{{ paths.uak }} build`, run `{{ paths.uak }} graph-selftest`, then reopen.{% endif %}
{% if !native_mcp %}
- Lost error text: bool+out functions return `None` on failure and hide the error; read `ue_log_tail` (`errors_only`) or `{{ paths.uak }} logs --errors` right after.
- Unreadable properties (node positions, function graphs, non-instance-editable vars, unexposed settings): say so instead of guessing.
{% endif %}
- `BlueprintInternalUseOnly` functions (`Ease`, `BeginDeferredActorSpawnFromClass`) cannot be called or pasted; use their editor nodes.
- Generated extras: new override graphs auto-wire a "Parent" call; new child Blueprints get disabled placeholders — inspect and clean them.
- Re-imported custom events lose RPC flags if the compiled class still has the old function: delete old event, compile, then import.
- Graph text traps: rotator defaults are `Pitch,Yaw,Roll`; `ForLoop`/`ForEachLoop` exec pins differ; missing target functions import pinless; impure calls wired only as values get pruned at compile.
- Never start a headless editor (`uak py --headless`, commandlets, `UnrealEditor-Cmd`) while this project is open: on exit it overwrites `Saved/Config/<Platform>Editor/*.ini`. (`{{ paths.uak }} test` routes through the link; `uak test --headless` isolates `Saved/`.)
{% if perforce %}
- Perforce: scripted asset saves open new/edited assets in the default changelist even with auto-add off.
  - Run `{{ paths.uak }} cl` after scripted saves{% if hooks %} (editor saves bypass the touched-files log){% endif %} and move only this task's saved files into the task changelist with `{{ paths.uak }} cl --reopen <file>`, listing them in hand-back/report.
{% endif %}

### Building through the link
{% if cpp %}
- With editor open, `{{ paths.uak }} build` uses Live Coding (body-only changes); structural C++ changes require asking the human to save and close the editor.
{% else %}
- {% if !modules, !targets, !plugin_project, !graph_plugin %}Blueprint-only project: nothing to compile with `{{ paths.uak }} build`.{% else %}Blueprint-only gameplay: Blueprint edits need no `{{ paths.uak }} build`.{% endif %} Compile{% if native_mcp %} (`BlueprintTools` `compile_blueprint`){% endif %} and save through the link with editor open.
{% endif %}

### When the editor is closed
- `{{ paths.uak }} py FILE --headless` runs `-run=pythonscript` (slower, no viewport, saves nothing unless scripted). `{{ paths.uak }} editor` starts the editor{% if native_mcp %} with `-ModelContextProtocolStartServer`{% endif %}; poll until reachable.
{% if native_pending %}
- Editor open but the link refuses connections: first of all, setup has not enabled the editor's MCP plugins in this project ({{ native_why_off }}). Tell the human the step: {{ native_step }} Then restart the editor once; never edit files directly.
{% endif %}
{% if native_unsupported %}
- Link never answers: this engine has no Unreal MCP (see Essentials).
{% elif native_mcp %}
{% if mcp_autostart %}
- Editor open but the link refuses connections: on UE 5.9 the MCP server starts with the editor unless Auto Start Server was turned off, on the port in its own settings. Ask the human to check {{ mcp_prefs }} (Auto Start Server on, Server Port Number {{ editor.port }}) and restart, or run `ModelContextProtocol.StartServer {{ editor.port }}`. Check `{{ paths.uak }} doctor`; never edit files directly.
{% else %}
- Link refuses connections while open: Auto Start Server is off in Editor Preferences. Ask the human to enable {{ mcp_prefs }} > Auto Start Server and restart, or run `ModelContextProtocol.StartServer {{ editor.port }}` (or launch via `{{ paths.uak }} editor`). Check `{{ paths.uak }} doctor`; never edit files directly.
{% endif %}
{% else %}
- Link stays down while open: run `{{ paths.uak }} doctor` and report instead of editing files directly.
{% endif %}
