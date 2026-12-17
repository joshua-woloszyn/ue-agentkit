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
Epic has skills of its own for its MCP server: `unreal-mcp`, `create-toolset` and `unreal-skill` in its Claude Code plugin{% if native_mcp %}, and on UE 5.9 skills the editor itself hands out{% endif %}. They describe Epic's default setup, not this project. Where they and this project's rules differ, this project's rules win: they know this project's engine version, version control and what setup already did. (Epic's skill gives way in the same manner to skills a project registers in the editor: their instructions come before its defaults.) A denied call stays denied. The known differences:
- **Building:** Epic's skill reaches for Live Coding after any C++ edit. Here Live Coding is only for changes inside existing function bodies. A new or changed `UPROPERTY`, `UFUNCTION`, `UCLASS`, `USTRUCT` or `UENUM` (a new toolset function too) needs `{{ paths.uak }} build` with the editor closed (ue-build). Epic's Unreal MCP page says the same for tool functions: Live Coding takes changes to existing function bodies, and a new `UFUNCTION` needs an editor restart. Epic's Live Coding page says Live Coding can also take structural changes (Object Reinstancing), with risks; this project still asks for the full build.
- **Saving:** Epic's skill says to save before and after a bulk change, or to call the save tools. Here you never save the human's unsaved work: ask the human to save first, and afterwards save only the assets your task changed.
- **Turning MCP on:** Epic's setup steps edit the `.uproject` (`ModelContextProtocol`, `AllToolsets`) and the per-user ini under `Saved/`. Do not make those edits: AgentKit setup turns the editor link on when the human allows it, and `{{ paths.uak }} doctor` shows whether it is on. {% if native_pending %}Here it is not on yet ({{ native_why_off }}): setup enabled no plugin and set no port. The human's step: {{ native_step }} {% elif native_unsupported %}Here it cannot be turned on: this engine has no Unreal MCP. {% elif native_mcp, vcs_local %}AgentKit's files are local on this computer, so Unreal MCP and its toolsets are on through `{{ paths.project }}Plugins/AgentKitMCP` and the team's `.uproject` stays as it is. {% elif native_mcp %}AgentKit setup turns on single toolsets, not `AllToolsets`. {% endif %}{% if engine>=5.8 %}Adding `AllToolsets` is the human's choice; `Saved/` is never edited by agents.{% else %}`Saved/` is never edited by agents.{% endif %}
{% if bridge %}
- **The name `unreal-mcp`:** here it is AgentKitBridge, AgentKit's own server, with `ue_*` tools. Epic's skill describes Epic's server (`list_toolsets`, `call_tool`): its tool names and its troubleshooting steps do not apply here{% if !engine>=5.8 %}, and this engine has no `ModelContextProtocol` or `AllToolsets` plugin to add{% endif %}.
{% elif !editor.port=8000 %}
{% if native_pending %}
- **The port:** this project's agents expect the editor on port {{ editor.port }}, not Epic's default 8000, so that two projects do not meet on one port. Setup has not set that port in the editor: it is part of the human's step above.
{% else %}
- **The port:** this project's editor serves on port {{ editor.port }}, not Epic's default 8000, so that two projects do not meet on one port.
{% endif %}
{% endif %}
- **`Intermediate/PythonStub/unreal.py`:** Epic's toolset skill says to search this file, and `Intermediate/` is closed to agents. Use `{{ paths.uak }} pystub PATTERN`: it searches that one file and nothing else there{% if native_mcp, engine>=5.9 %} (on UE 5.9 the tools `search_symbols`, `get_symbol` and `grep_stubs` of `PythonScriptingTools` do the same without the file){% endif %}.

### Picking a tool
{% if native_mcp, engine>=5.9 %}
- UE 5.9 is a preview, and this kit's tool lists were checked on 5.8: list the toolsets and read the schemas before every new kind of call. Epic's 5.9 documentation names toolsets as `<Plugin>.<Class>` (for example `EditorToolset.ObjectToolset`, `EditorToolset.EditorAppToolset`), adds toolsets (Blueprints, editor actions, files, console, scene capture and more) and gives each tool an access mode (Read, Write or Execute).
- `PythonScriptingTools`: `execute_python` runs editor Python (`print` goes to the Output Log under `LogPython`; the tool returns the script's last expression); `search_symbols`, `get_symbol` and `grep_stubs` look up the Python API; call its `read_me` once per conversation. `{{ paths.uak }} py FILE --live` tries the same tool from the command line.
- `ProgrammaticToolset` `execute_tool_script` is a different tool: a small script that calls other tools. It can change whatever those tools can.
- Never call `ExitEditor` (in `EditorToolset.EditorAppToolset`), with or without `bDiscardUnsavedChanges`: closing the editor is the human's call.
- A console command: use the console toolset when it is listed; otherwise ask the human to type it in the editor's console.
- The MCP server runs one tool call at a time: do not send calls in parallel. A call that runs longer than about two minutes may time out in the client: split long work.
{% elif native_mcp %}
- Expected toolsets include editor, logs, Live Coding and automation tests, plus feature toolsets (GAS, Niagara, PCG, StateTree, UMG) when enabled. Names vary: always list, never guess.
- Prefer a dedicated tool. EditorToolset tools in 5.8 (check names and arguments with `describe_toolset`):
  - `AssetTools`: `find_assets`, `exists`, `get_asset_class`, `get_referencers`, `get_dependencies`, `is_dirty`, `save_assets`.
  - `ObjectTools`: `list_properties`, `get_properties`, `set_properties` (values as a JSON string; on a Blueprint they act on its class defaults).
  - `BlueprintTools`: `get_default_object`, `list_variables`, `add_variable`, `add_function_graph`, `find_node_types`, `create_node`, `connect_pins`, `set_pin_value`, `write_graph_dsl` (call `get_graph_dsl_docs` first), `compile_blueprint`.
  - `ActorTools`: `add_component` (on a Blueprint or an actor), `get_actor_transform`, `set_actor_transform`. `SceneTools`: `find_actors`, `add_to_scene_from_class`, `save_actor`.
  - `EditorAppToolset`: `GetSelectedActors`, `GetSelectedAssets`, `SearchCVars` (reads CVar values). `LogsToolset`: `GetLogEntries`, `SetVerbosity`.
- `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can: use it like a writer. Epic's texts disagree on what else that script may do (its README says arbitrary Python inside the editor; its UEFN page says no `unreal` module and six allowed imports), so do not count on `import unreal` there.
- This kit found no editor Python or console tool in stock 5.8; if `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that one is real editor Python. For a console command, ask the human to type it in the editor's console. For editor Python, ask the human to close the editor (then `{{ paths.uak }} py FILE --headless`) or to switch the link to the bridge (re-run `{{ paths.agentkit }}agentkit.cmd` or `{{ paths.agentkit }}agentkit`).
{% else %}
- `ue_find_assets` (`path`, `class_name`, `name_contains`, `limit`) and `ue_asset_info` (`asset_path`) for content; `ue_level_actors` (`class_name`, `name_contains`, `limit`) for the open level.
- `ue_run_python` with `mode=eval` for a single expression, `exec` for statements (print or build a result to return).
- `ue_log_tail` (`lines`, `errors_only`) after every change; `ue_run_tests` (`filter`) for automation tests in the running editor.
{% endif %}

{% if native_mcp, engine>=5.9 %}
### Editor Python
These snippets run through `execute_python` in the open editor (when `PythonScriptingTools` is listed), or through `{{ paths.uak }} py FILE --headless` with the editor closed.
{% elif native_mcp %}
### Editor Python (headless on this link)
These snippets run through `{{ paths.uak }} py FILE --headless` with the editor closed; this kit knows no tool on the 5.8 native link that runs them live.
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
- Assets: `unreal.EditorAssetLibrary.load_asset`, `list_assets(path, recursive=True)`, `save_asset`; registry queries via `unreal.AssetRegistryHelpers.get_asset_registry()`.
- Blueprint defaults: `unreal.get_default_object(unreal.EditorAssetLibrary.load_blueprint_class(path))` then `set_editor_property`; compile with `unreal.BlueprintEditorLibrary.compile_blueprint`.
- Dirty check: `unreal.EditorLoadingAndSavingUtils.get_dirty_content_packages()` and `get_dirty_map_packages()`.
- Use `set_editor_property` (fires change notifications) instead of setting Python attributes directly on assets.
- Long batches: `with unreal.ScopedSlowTask(n, "..."):` and save once at the end.
{% if ue5 %}
- Actor/level work uses `EditorActorSubsystem`, `LevelEditorSubsystem`, `UnrealEditorSubsystem`; `EditorLevelLibrary` is deprecated.
{% endif %}

### Editor Python limits and traps
- Feature-detect instead of trusting the version: `hasattr(unreal, "BlueprintGraphEditor")` is true on UE 5.8+ (experimental graph editing: `create_and_edit_function_graph`, `get_graph_editor_by_name`, `add_call_function_node`, pin `try_create_connection`); `hasattr(unreal.BlueprintEditorLibrary, "set_blueprint_variable_replication")` likewise. When both are false (5.7 and older) the graph limits below apply in full.
{% if native_mcp %}
The engine-level traps below apply to work through the Blueprint toolset too.
{% endif %}
- Graph editing: stock editor Python cannot place Blueprint graph nodes, link pins, create function overrides, or set RPC (remote procedure call) flags, replication flags or struct members. `unreal.BlueprintEditorLibrary` covers variables, reparenting, compiling and graph creation only. {% if graph_plugin %}This project has the AgentKitGraph plugin: `unreal.AgentKitGraphLibrary`{% if bridge %} (and the bridge's `ue_graph_*` tools){% endif %} export and import graphs as the editor's copy-paste text, move nodes, add comment boxes, set custom-event net modes and variable replication, compile{% if bridge %}, and screenshot a graph (`ue_graph_screenshot`, live editor only){% endif %}; the `uak-graph-text` skill has the workflow. `{{ paths.uak }} graph-selftest` proves the compiled plugin works on a throwaway Blueprint (run it after the build that compiled it and after an engine or AgentKit update; the Director or a specialist that edits Blueprints runs it, never a read-only role; `{{ paths.uak }} doctor` shows the last result). A graph call that says `AgentKitGraphLibrary` or one of its functions is missing means the plugin binary is missing or stale: report it to the Director or the human, do not work around it. The fix: save and close the editor, run `{{ paths.uak }} build` (a full build: Live Coding cannot add the plugin's new functions), run `{{ paths.uak }} graph-selftest` while the editor is still closed, then open the editor again.{% else %}Without the AgentKitGraph plugin (enable it in AgentKit setup), write graphs as paste-able text for the human: `uak-graph-text` skill.{% endif %} {% if native_mcp, graph_plugin %}With the editor open, use the `BlueprintTools` toolset (`create_node`, `connect_pins`, `write_graph_dsl`); `AgentKitGraphLibrary` is editor Python, so it runs in `{{ paths.uak }} py FILE --headless` with the editor closed{% if engine>=5.9 %} (or through `execute_python` on UE 5.9){% endif %}, for what the toolset cannot do (comment boxes, exact positions).{% elif native_mcp %}Use the `BlueprintTools` toolset instead (`create_node`, `connect_pins`, `write_graph_dsl`).{% elif !graph_plugin %}Write exact numbered steps for the human, or move the logic into C++ (`BlueprintCallable`) where the project allows it. A team may also enable AgentKit's own AgentKitGraph plugin in setup (`--graph-plugin`), or add a custom C++ editor plugin (`UFUNCTION(BlueprintCallable)` statics appear in `unreal` after a restart, or an MCP tool in a server of their own) and describe it in `{{ paths.agentkit }}custom/skills/`.{% endif %}
{% if !native_mcp %}
- Lost error text: a function that returns a bool plus an out parameter gives Python `None` on failure and drops the message. Wrap such calls, read the log right after (`ue_log_tail` with `errors_only`, or `{{ paths.uak }} logs --errors`), and prefer script-facing helpers that return the error string.
- Properties Python cannot read: node positions, a Blueprint's function graphs, variables that are not instance-editable, and settings classes that are not exposed to scripting. Say so (in your message, or in your hand-back) instead of guessing their values.
{% endif %}
- `BlueprintInternalUseOnly` functions (for example `Ease`, `BeginDeferredActorSpawnFromClass`) cannot be called from Python or pasted into graphs; the editor exposes them only through their own nodes (such as `Spawn Actor from Class`).
- Generated extras: a new override graph (a function or event that overrides the parent's) comes with an automatic "Parent" call wired to its result, which silently overrides a default you set; a new child Blueprint gets disabled placeholder events. Check every new graph and remove or rewire them.
- Re-imported custom events lose their RPC flags when the compiled class still has the old function (the pasted event is renamed and its flags dropped): remove the old event, compile, then import the new one.
- Pasted or imported graph text: rotator defaults are `Pitch,Yaw,Roll`; `ForLoop` and `ForEachLoop` use different exec pin names, so check the names per node type; a call node to a function that does not exist yet imports with no pins, so create the function first; an impure call wired only as a value (exec pins unconnected) is pruned at compile.
- Never start a headless editor process (`{{ paths.uak }} py FILE --headless`, a `-run=` commandlet, a direct `UnrealEditor-Cmd` call) while this project is open in the editor: on exit it rewrites the user's `Saved/Config/<Platform>Editor/*.ini` (their editor preferences). `{{ paths.uak }} test` refuses to start a second editor while the project is open and runs the tests through the link; `{{ paths.uak }} test --headless` is the exception, with an isolated `Saved/` folder.
{% if perforce %}
- Perforce: with the editor's Perforce provider on, a scripted save of a new asset opens it for add in the default changelist even with "auto-add new files" off (the save routine's own checkout step does it), and an existing asset the editor checks out lands there too. After scripted saves, run `{{ paths.uak }} cl`: it lists the files in the default changelist{% if hooks %} (editor saves never reach the touched-files log){% endif %}, which may also hold the human's own work. Move only the files this task saved into the task changelist with `{{ paths.uak }} cl --reopen <file>` and list them in your hand-back (the Director: in the report).
{% endif %}

### Building through the link
{% if cpp %}
- With the editor open, `{{ paths.uak }} build` routes to Live Coding for body-only changes. Structural C++ changes need the editor closed: ask the human to save and close it.
{% else %}
- {% if !modules, !targets, !plugin_project, !graph_plugin %}Blueprint-only project: nothing to compile with `{{ paths.uak }} build`.{% else %}Blueprint-only gameplay: a Blueprint change needs no `{{ paths.uak }} build`.{% endif %} Compile Blueprints through the link{% if native_mcp %} (`BlueprintTools` `compile_blueprint`){% endif %} and save them; the editor can stay open.
{% endif %}

### When the editor is closed
- `{{ paths.uak }} py FILE --headless` runs the script in a commandlet (`-run=pythonscript`); it starts slowly, has no viewport, and nothing is saved unless the script saves it.
- `{{ paths.uak }} editor` starts the editor{% if native_mcp %} with the MCP server (`-ModelContextProtocolStartServer`){% endif %}; poll the link until it answers before calling tools.
{% if native_pending %}
- Editor open but the link refuses connections: first of all, setup has not enabled the editor's MCP plugins in this project ({{ native_why_off }}). Tell the human the step: {{ native_step }} Then the editor must be restarted once. Never make these changes yourself, and never edit files directly instead.
{% endif %}
{% if native_unsupported %}
- The link never answers in this project: this engine has no Unreal MCP. See the top of this file.
{% elif native_mcp %}
{% if mcp_autostart %}
- Editor open but the link refuses connections: on UE 5.9 the MCP server starts with the editor unless Auto Start Server was turned off, on the port in its own settings. Ask the human to check {{ mcp_prefs }} (Auto Start Server on, Server Port Number {{ editor.port }}) and restart the editor, or to run `ModelContextProtocol.StartServer {{ editor.port }}` in the editor's console. `{{ paths.uak }} doctor` shows the link state; never edit files directly instead.
{% else %}
- Editor open but the link refuses connections: the editor was started without its MCP server. The server starts on its own only for users who turned on Auto Start Server in their own Editor Preferences. Ask the human to tick {{ mcp_prefs }} > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer {{ editor.port }}` in the editor's console; next time start the editor with `{{ paths.uak }} editor`. `{{ paths.uak }} doctor` shows the link state; never edit files directly instead.
{% endif %}
{% else %}
- If the link stays down with the editor open, run `{{ paths.uak }} doctor` and report the result instead of editing files directly.
{% endif %}
