# Editor Toolsets, Safe Python, and Engine Traps ({{ engine.label }})

Companion reference for `{{ paths.agentkit }}rules/ue-editor-link.md` and the `uak-editor` skill.

## Tool catalog
{% if native_mcp, engine>=5.9 %}
- UE 5.9 is a preview (tool lists below were checked on 5.8): always call `list_toolsets` and `describe_toolsets`/`describe_tools` before calling any tool.
- 5.9 qualifies toolset names as `<Plugin>.<Class>` (e.g., `EditorToolset.ObjectToolset`, `EditorToolset.EditorAppToolset`) and tags each tool Read, Write, or Execute.
- `PythonScriptingTools`: `execute_python` runs full editor Python (`print` logs to `LogPython`, returns last expression); `search_symbols`, `get_symbol`, and `grep_stubs` query stubs; call `read_me` once per chat. `{{ paths.uak }} py FILE --live` calls the same tool.
- `ProgrammaticToolset` `execute_tool_script` runs a script calling other tools (treat as a writer). Never call raw `ExitEditor` (use `{{ paths.uak }} editor close|restart` so unsaved work is checked first). Use a console toolset if listed, else ask the human.
- Send MCP calls serially (one at a time) and split calls longer than ~2 minutes to avoid timeouts.
{% elif native_mcp %}
- Expected 5.8 toolsets include editor, logs, Live Coding, tests, plus enabled feature toolsets (GAS, Niagara, PCG, StateTree, UMG). Always verify schemas with `describe_toolset`:
  - `AssetTools`: `find_assets`, `exists`, `get_asset_class`, `get_referencers`, `get_dependencies`, `is_dirty`, `save_assets`.
  - `ObjectTools`: `list_properties`, `get_properties`, `set_properties` (JSON string values; Blueprint class defaults).
  - `BlueprintTools`: `get_default_object`, `list_variables`, `add_variable`, `add_function_graph`, `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, `write_graph_dsl` (`get_graph_dsl_docs` first), `compile_blueprint`.
  - `ActorTools` / `SceneTools`: `add_component`, `get_actor_transform`, `set_actor_transform`; `find_actors`, `add_to_scene_from_class`, `save_actor`.
  - `EditorAppToolset` / `LogsToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars`; `GetLogEntries`, `SetVerbosity`.
- `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: treat it as a writer and do not count on `import unreal` there (Epic's README and UEFN page conflict).
- This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python. Otherwise ask the human for console commands, close via `{{ paths.uak }} editor close` (ask if unsaved) for `{{ paths.uak }} py FILE --headless`, or switch to the bridge via `{{ paths.agentkit }}agentkit`.
{% else %}
- Inspection: `ue_status`, `ue_find_assets` (`path`, `class_name`, `name_contains`, `limit`), `ue_asset_info` (`asset_path`), `ue_level_actors` (`class_name`, `name_contains`, `limit`), `ue_selected`.
- Execution & checks: `ue_run_python` (`mode=eval` for one expression, `exec` for statements), `ue_console`, `ue_live_coding_compile`, `ue_log_tail` (`lines`, `errors_only`), `ue_run_tests` (`filter`).
{% endif %}

## Safe editor Python
{% if native_mcp, engine>=5.9 %}
Runs via `execute_python` (`PythonScriptingTools`) when listed, or `{{ paths.uak }} py FILE --headless` with the editor closed:
{% elif native_mcp %}
Runs via `{{ paths.uak }} py FILE --headless` with the editor closed; this kit knows no tool on the 5.8 native link that runs these live:
{% else %}
Runs via `ue_run_python` (editor open) or `{{ paths.uak }} py FILE --headless` (editor closed):
{% endif %}
```python
import unreal
eas = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
with unreal.ScopedEditorTransaction("AgentKit: tag lights"):
    for a in eas.get_all_level_actors():
        if isinstance(a, unreal.PointLight):
            a.set_editor_property("tags", list(a.tags) + ["Tuned"])
```
- Assets: `unreal.EditorAssetLibrary.load_asset`, `list_assets(path, recursive=True)`, `save_asset`; registry queries via `unreal.AssetRegistryHelpers.get_asset_registry()`.
- Blueprint defaults: `unreal.get_default_object(unreal.EditorAssetLibrary.load_blueprint_class(path))`, mutate with `set_editor_property` (never plain Python attribute assignment), then `unreal.BlueprintEditorLibrary.compile_blueprint`.
- Dirty check & batching: `unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`. Wrap long loops in `with unreal.ScopedSlowTask(n, "..."):` and save only assets this task changed.
{% if ue5 %}
- Level/actor subsystems: use `EditorActorSubsystem`, `LevelEditorSubsystem`, and `UnrealEditorSubsystem` (`EditorLevelLibrary` is deprecated).
{% endif %}

## Editor Python and Blueprint graph traps
- Feature-detect instead of assuming version: check `hasattr(unreal, "BlueprintGraphEditor")` (experimental 5.8+ graph API) and `hasattr(unreal.BlueprintEditorLibrary, "set_blueprint_variable_replication")`.{% if native_mcp %} Engine traps below apply to Blueprint toolset edits too.{% endif %}
- Stock editor Python cannot place Blueprint nodes, connect pins, create function overrides, or set RPC/replication flags (`BlueprintEditorLibrary` covers variables, reparenting, compiling, and graph creation only).
  - {% if graph_plugin %}AgentKitGraph is installed (`unreal.AgentKitGraphLibrary`{% if bridge %} and `ue_graph_*`{% endif %}): export/import copy-paste text, move nodes, comment boxes, RPC/replication flags, compile{% if bridge %}, and `ue_graph_screenshot`{% endif %} (`uak-graph-text` skill).{% else %}Without AgentKitGraph (enable via setup `--graph-plugin`), write paste-able graph text (`uak-graph-text` skill) or numbered steps.{% endif %}{% if native_mcp, graph_plugin %} With the editor open use `BlueprintTools`; run `AgentKitGraphLibrary` via `{{ paths.uak }} py FILE --headless`{% if engine>=5.9 %} (or `execute_python` on 5.9){% endif %} for comments/layout.{% elif native_mcp %} Use `BlueprintTools` (`create_node`, `connect_pins`, `write_graph_dsl`).{% endif %}
  - {% if graph_plugin %}Run `{{ paths.uak }} graph-selftest` after compiling the plugin or engine/kit updates (Director or Blueprint writer only, never read-only roles; `{{ paths.uak }} doctor` shows the last result). Missing `AgentKitGraphLibrary` functions mean a stale binary: save/close editor, run full `{{ paths.uak }} build`, run `{{ paths.uak }} graph-selftest`, then reopen.{% endif %}
{% if !native_mcp %}
- Lost error text: bool+out functions return `None` on failure and drop the message; read `ue_log_tail` (`errors_only`) or `{{ paths.uak }} logs --errors` right after.
- Unreadable properties (node positions, function graphs, non-instance-editable variables, unexposed settings): report them as unreadable rather than guessing.
{% endif %}
- `BlueprintInternalUseOnly` functions (`Ease`, `BeginDeferredActorSpawnFromClass`) cannot be called or pasted; use their editor nodes.
- Generated extras: new override graphs auto-wire a `Parent` call; new child Blueprints include disabled placeholder events — inspect and clean them.
- Re-imported custom events lose RPC flags if the compiled class still has the old function: delete the old event, compile, then import.
- Graph text traps: rotator defaults use `Pitch,Yaw,Roll`; `ForLoop`/`ForEachLoop` exec pins differ; missing target functions import pinless; impure calls wired only as values are pruned on compile.
- Never run a headless editor (`{{ paths.uak }} py FILE --headless`, `-run=` commandlet, `UnrealEditor-Cmd`) while this project is open: on exit it overwrites `Saved/Config/<Platform>Editor/*.ini` (`{{ paths.uak }} test` routes through the link; `uak test --headless` isolates `Saved/`).
{% if perforce %}
- Perforce scripted saves: with the editor's Perforce provider enabled, scripted saves of new or existing assets open them in the default changelist (even with auto-add off){% if hooks %} and bypass the touched-files log{% endif %}. Run `{{ paths.uak }} cl` after scripted saves, move only this task's files with `{{ paths.uak }} cl --reopen <file>`, and leave the human's files in the default changelist.
{% endif %}
