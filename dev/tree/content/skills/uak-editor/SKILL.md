---
name: uak-editor
description: "Use when you need the running Unreal Editor - starting it, checking the unreal-mcp link, querying or changing assets, Blueprints, level actors or the selection through its tools (native toolsets, or editor Python and console commands over the AgentKitBridge link) - and for the headless Python fallback when the editor is closed."
requires: [editor_link]
---
# Drive the live editor ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

MCP server `unreal-mcp` at `{{ editor.url }}` (Streamable HTTP). It exists only while the editor runs.

## 1. Make sure the editor is up
1. Cheap probe: {% if native_mcp %}`list_toolsets`{% else %}`ue_status`{% endif %}. If it answers, go to section 2.
2. Start, close, or restart it{% if autonomy_ask %} only with the human's OK (autonomy `ask`, see agent-safety; as a specialist, report back to the Director instead){% endif %}: `{{ paths.uak }} editor` (optionally `--map /Game/Maps/MyMap`), `{{ paths.uak }} editor close`, or `{{ paths.uak }} editor restart`.
   - `close` and `restart` check for unsaved packages and Play In Editor first (or on Windows without live Python, send a polite window close so Unreal prompts and stays open if anything is unsaved) and never force-kill — ask the human only if they refuse.
   - Opening returns immediately{% if native_mcp %} and adds the native MCP start flags{% endif %}. A first start can take many minutes (shaders, DDC): re-probe about every 30 s and give up after ~15 min.
3. Still unreachable: `{{ paths.uak }} doctor` (port, plugin, reachability) and `{{ paths.uak }} logs --tail 200 --errors`.{% if native_pending %} Setup has not enabled the editor's MCP plugins yet ({{ native_why_off }}): tell the human the step (`{{ native_step }}`) and stop; never enable them yourself.{% elif native_unsupported %} This engine ({{ engine.label }}) has no Unreal MCP (it comes with UE 5.8), so the link will never answer: tell the human to re-run setup with `--editor-link bridge` or `--editor-link none`.{% elif mcp_autostart %} Editor open but the link refuses connections: on UE 5.9 the MCP server starts with the editor unless Auto Start Server was turned off, on the port in its own settings. Ask the human to check {{ mcp_prefs }} (Auto Start Server on, Server Port Number {{ editor.port }}) and restart the editor, or to run `ModelContextProtocol.StartServer {{ editor.port }}` in its console.{% elif native_mcp %} Editor open but the link refuses connections: it was started without its MCP server, which starts on its own only for users who turned on Auto Start Server. Ask the human to tick {{ mcp_prefs }} > Auto Start Server and restart the editor, or to run `ModelContextProtocol.StartServer {{ editor.port }}` in its console.{% endif %}
4. `{{ paths.uak }} info` shows the configured link mode and port. `--no-mcp` starts an editor for a human without the link; don't use it for agent work.

{% if native_mcp, engine>=5.9 %}
## 2. Native toolsets (Epic's MCP plugin, UE 5.9)
What follows is from Epic's documentation of the 5.9 preview; this kit was checked on UE 5.8 and not tried in a 5.9 editor.{% if engine_beyond %} This project's engine ({{ engine.label }}) is newer than UE 5.9, so it may be wrong here.{% endif %} Trust what the server lists over this text.
- Discover, then call: `list_toolsets` -> `describe_toolsets` or `describe_tools` (read each tool's input schema; `describe_toolset` of 5.8 is gone) -> `call_tool` with exactly those arguments. If your client lists the toolset tools directly (`<Toolset>.<Tool>`), call them directly.
- AgentKit enables Editor, AutomationTest and LiveCoding, plus project-relevant toolsets (for example GAS, Niagara, PCG, StateTree, UMG). Toolset names are qualified on 5.9 (`<Plugin>.<Class>`, for example `EditorToolset.ObjectToolset`): list them, never guess.
- Editor Python: `execute_python` in `PythonScriptingTools`, when it is listed (it needs the Python Editor Script Plugin). It runs with the full Python API and no safety checks, so it is a writer: read first, keep scripts short, wrap edits in a transaction (section 4). `print` goes to the Output Log; the tool returns the script's last expression. `{{ paths.uak }} py FILE --live` tries the same tool. `search_symbols`, `get_symbol` and `grep_stubs` look up the Python API.
- `ProgrammaticToolset` `execute_tool_script` is a different tool: a small script that calls other tools.
- Never call raw `ExitEditor`: use `{{ paths.uak }} editor close` / `restart` instead so unsaved work and PIE are checked first. Send one tool call at a time (the server runs them one by one), and split work that takes longer than about two minutes.
- The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.
{% elif native_mcp %}
## 2. Native toolsets (Epic's MCP plugin)
- Discover, then call: `list_toolsets` -> `describe_toolset` (read each tool's input schema) -> `call_tool` with exactly those arguments. If your client lists the toolset tools directly, call them directly.
- AgentKit enables Editor, AutomationTest and LiveCoding, plus project-relevant toolsets (for example GAS, Niagara, PCG, StateTree, UMG).
- EditorToolset covers most asset work: `AssetTools` (`find_assets`, `get_referencers`, `save_assets`), `ObjectTools` (`get_properties`, `set_properties` with JSON values; on a Blueprint they act on its class defaults), `BlueprintTools` (`add_variable`, `create_node`, `connect_pins`, `write_graph_dsl`, `compile_blueprint`), `ActorTools` (`add_component`), `SceneTools` (`find_actors`), `EditorAppToolset` (`GetSelectedActors`, `SearchCVars`), `LogsToolset` (`GetLogEntries`).
- Python and console:
  - This kit found no tool for editor Python (`import unreal`) or console commands in stock 5.8, and `{{ paths.uak }} py --live` / `{{ paths.uak }} console` say so when the server offers none.
  - `ProgrammaticToolset` `execute_tool_script` runs a script that calls the other tools, so it can change whatever they can; Epic's texts disagree on what else it may do, so do not count on `import unreal` there. If `list_toolsets` shows `PythonScriptingTools` (`execute_python`), that is real editor Python.
  - Otherwise, for work that needs editor Python, close the editor with `{{ paths.uak }} editor close` (ask the human if unsaved changes block it), then use `{{ paths.uak }} py <file.py> --headless` (section 3); or ask them to switch the link to the bridge by re-running AgentKit setup. Console commands: ask the human to type them in the editor's console.
- The plugin is experimental: names and schemas can change between engine versions. Always describe before calling.
{% elif bridge %}
## 2. AgentKitBridge tools
| Tool | Inputs and use |
|---|---|
| `ue_status` | health check: is the editor reachable |
| `ue_run_python` | `code`, `mode=exec` (statements; returns printed output) or `eval` (one expression -> value) |
| `ue_console` | `command`, e.g. `stat unit` |
| `ue_find_assets` | `path`, `class_name`, `name_contains`, `limit` |
| `ue_asset_info` | `asset_path` -> details of one asset |
| `ue_level_actors` | `class_name`, `name_contains`, `limit` |
| `ue_selected` | the current editor selection |
| `ue_live_coding_compile` | Live Coding compile |
| `ue_log_tail` | `lines`, `errors_only` |
| `ue_run_tests` | `filter` |

Calls run on the editor's game thread with a timeout: keep each call short and prefer the specific tools over Python.
{% endif %}

{% if bridge %}
CLI equivalents over the same link: `{{ paths.uak }} py tool.py --live --json`, `{{ paths.uak }} py -c "import unreal; print(unreal.SystemLibrary.get_engine_version())" --live`, `{{ paths.uak }} console "stat unit"`.
{% endif %}

## 3. Editor closed: headless fallback
`{{ paths.uak }} py tool.py --headless` runs the script in a `-run=pythonscript` commandlet: no viewport, selection, PIE or undo, and a slow start. Never run it while an editor has the same project open: both may write the same packages.

{% if native_mcp, engine>=5.9 %}
## 4. Safe asset edits
With the editor open, use the toolsets: read first, change, save the assets you changed, and read again to confirm what changed. The Python below runs through `execute_python` (when `PythonScriptingTools` is listed) or with the editor closed (`{{ paths.uak }} py FILE --headless`).
{% elif native_mcp %}
## 4. Safe asset edits
With the editor open, use the toolsets: read first (`ObjectTools` `get_properties`), change (`set_properties`, or the `BlueprintTools` tools, then `compile_blueprint`), save (`AssetTools` `save_assets` with the asset paths) and read again to confirm what changed. The Python below runs with the editor closed (`{{ paths.uak }} py FILE --headless`) on this link.
{% else %}
## 4. Safe asset edits in Python
{% endif %}
```python
import unreal

path = "/Game/Data/DA_Sword"                       # object path, not a file path
if not unreal.EditorAssetLibrary.does_asset_exist(path):
    raise RuntimeError("missing asset: " + path)
asset = unreal.EditorAssetLibrary.load_asset(path)
print("before:", asset.get_editor_property("damage"))
with unreal.ScopedEditorTransaction("AgentKit: set sword damage"):
    asset.set_editor_property("damage", 25.0)      # snake_case property name
saved = unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)
print("after:", asset.get_editor_property("damage"), "saved:", saved)
```
- Read and print current values first; put before/after values in your hand-back.
- One transaction per logical change so the human can undo it (Ctrl+Z). If a script fails midway, earlier changes may remain applied: re-read and report the actual state.
- Use `set_editor_property` (works for editor-only properties and sends change notifications) rather than plain attribute assignment.
- Save assets your task changed by name: `unreal.EditorAssetLibrary.save_loaded_asset(asset, only_if_is_dirty=True)` (or `save_asset(path)`){% if native_mcp %}; with the toolsets, `AssetTools` `save_assets` with those asset paths{% endif %}.
- **Save All (no ask needed):** run `{{ paths.uak }} save` (or `{{ paths.uak }} save /Game/Path/Asset ...`, or `{{ paths.uak }} editor close --save` / `restart --save`).
  - It refuses during PIE, snapshots every existing dirty `.uasset`/`.umap` into `AgentKit/.local/backups/` first (restorable via `{{ paths.uak }} backup --restore` even without Perforce), then saves cleanly and prints the backup stamp. Never call raw unbacked-up `save_directory`, `save_dirty_packages`, or File > Save All directly in Python.
- Your own unsaved edits are lost when the editor closes: say in your hand-back what you saved (and any pre-save backup stamp) and what you left unsaved.
- Level actors: {% if ue5 %}`unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()`{% else %}`unreal.EditorLevelLibrary.get_all_level_actors()`{% endif %}. A level is saved as a whole: if `get_dirty_map_packages()` shows the map was already dirty before you started, save it through `{{ paths.uak }} save` so the prior `.umap` on disk is backed up first, and name it in your hand-back.
- Long loops: `with unreal.ScopedSlowTask(len(items), "Working") as task:` and `task.enter_progress_frame(1)` per item; split very long jobs into several calls.
- Never edit .uasset/.umap bytes on disk. Never delete, rename or move assets without explicit human approval (renames leave redirectors to fix up).
{% if perforce %}
- Perforce: files must be checked out before saving (`unreal.EditorAssetLibrary.checkout_asset(path)` when the editor's source control is connected, otherwise `p4 edit -c <N>` into the task changelist). An editor checkout lands in the default changelist (`{{ paths.uak }} cl` lists it there): move it with `{{ paths.uak }} cl --reopen <file>`.
{% endif %}

### Live-editor crash guards
- **Stop PIE before asset edits:** never edit Blueprints, materials, levels, Niagara systems or MetaSounds while Play In Editor is running; stop PIE first and confirm it ended.
- **Check referencers before deleting:** always inspect referencers (`{% if native_mcp %}AssetTools get_referencers{% else %}find_package_referencers_for_asset{% endif %}` and `{{ paths.uak }} impact`) before deleting meshes, materials or Blueprints, and get explicit human approval.
- **Save Niagara and MetaSound assets before PIE:** newly created or modified Niagara systems and MetaSound graphs should be explicitly saved before launching PIE to avoid live-compile crashes.
- **Change notifications & `_C` class paths:** mutate asset properties through `set_editor_property` (or C++ `Modify()` + `PostEditChangeProperty`) rather than raw memory/attribute edits, and remember a Blueprint asset path is `/Game/Path/BP_Foo` while its generated class path is `/Game/Path/BP_Foo.BP_Foo_C` (`load_blueprint_class`).

### Crashed sessions & editor popups
- **Clean up a crashed or hung Unreal session:** run `{{ paths.uak }} editor cleanup` (add `--include-headless` to clear orphan `UnrealEditor-Cmd` runs, or `--reopen` to relaunch once cleared).
  - Closes/terminates this project's `CrashReportClient` / `WerFault` windows and confirmed hung/crashed `UnrealEditor` processes without deleting `Saved/Crashes/` (so `{{ paths.uak }} logs --crash` still works). Never force-kills a healthy, responding editor.
- **Inspect blocking Unreal popups:** run `{{ paths.uak }} editor popups` (read-only; add `--screenshot` to save PNG captures under `AgentKit/.local/popups/` for Slate popups whose buttons aren't Win32 controls).
- **Act on / decide a popup:** run `{{ paths.uak }} editor popup` (pass `--hwnd <ID>` when multiple popups are open) with one action:
  - `--click "<Button>"` (Win32/UIA button), `--key <enter|esc|y|n|space|tab>`, `--click-at X,Y` (Slate coordinates from `--screenshot`), or `--close` (polite `WM_CLOSE`, e.g. close Crash Reporter without sending or cancel Save Content).
  - **Destructive buttons** (`Don't Save`, `Discard`, `Delete`, or confirming a Delete/Save dialog blindly):{% if autonomy_autonomous %} allowed without asking in `autonomous` mode (report what you chose in your hand-back).{% else %} ask the human first at autonomy `{{ autonomy }}`, then re-run with `--allow-destructive` once approved (in `autonomous` mode no ask is needed).{% endif %}

## 5. Triage
| Symptom | Fix |
|---|---|
| Connection refused / no server | Editor not running or link not started: section 1 (if crashed/hung, run `{{ paths.uak }} editor cleanup --reopen` and `{{ paths.uak }} logs --crash`) |
| Call times out | Check for a blocking modal dialog with `{{ paths.uak }} editor popups` (handle with `{{ paths.uak }} editor popup`), check if hung (`{{ paths.uak }} editor cleanup`), split long scripts, or turn off Background CPU Throttling |
| `AttributeError` / property not found | Python names are snake_case; inspect with `print(dir(obj))` |
| Asset not found | Use `/Game/Folder/Asset` object paths; list with {% if bridge %}`ue_find_assets`{% else %}`AssetTools` `find_assets` (`folder_path="/Game/Folder"`){% endif %} |
{% if bridge %}
| Python unavailable | PythonScriptPlugin and EditorScriptingUtilities must be enabled: `{{ paths.uak }} doctor` |
{% else %}
| `uak py` or `uak console`: no Python/console tool | The server offered none (usual on UE 5.8; on 5.9 check that `PythonScriptingTools` is listed): use the toolsets (section 2), or headless Python with the editor closed |
| Headless Python unavailable | PythonScriptPlugin must be enabled: `{{ paths.uak }} doctor` |
{% endif %}
{% if bridge %}| Log shows `[AgentKitBridge] MCP bridge idle` | Setup has not run on this machine: ask the human to run `{{ paths.agentkit }}agentkit.cmd` (or `{{ paths.agentkit }}agentkit` on macOS/Linux) once (or set `UAK_BRIDGE=on`) and restart the editor |
| `401` from the bridge | The editor has `UAK_BRIDGE_TOKEN` set: set the same `UAK_BRIDGE_TOKEN` in the agent's environment (`uak` sends it automatically; other MCP clients need an `Authorization: Bearer <token>` header) |
| No `Plugins/AgentKitBridge` | The editor change was declined at setup: re-run setup and allow it |
{% endif %}

See `references/toolsets-and-python.md` for the full toolset catalog, safe Python snippets, and Blueprint/Perforce traps.

Report back: what you queried or changed (asset paths, before/after values), whether it was saved, and anything left for the human to do in the editor.
