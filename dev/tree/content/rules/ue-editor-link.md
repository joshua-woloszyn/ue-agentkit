---
id: ue-editor-link
title: Using the live editor link
description: "Read before touching assets, levels or anything in the running editor: the unreal-mcp tools, editor Python, and what to do when the editor is closed."
requires: [editor_link]
placement: root
applies_to: ["Content/**", "Config/**", "Source/**"]
---
## Essentials
- MCP server `unreal-mcp` at `{{ editor.url }}`, reachable only while the editor runs{% if native_mcp %} with its MCP server started (`{{ paths.uak }} editor` starts both){% endif %}. Clients may prefix tool names (`mcp__unreal-mcp__...`).
{% if native_pending %}
- {{ editor_link_status_line }}
{% elif native_unsupported %}
- {{ editor_link_status_line }}
{% endif %}
{% if native_mcp, engine>=5.9 %}
{% if engine_beyond %}
- This project's engine ({{ engine.label }}) is newer than UE 5.9, the newest engine this text describes: verify everything against what the editor itself lists.
{% endif %}
- Native MCP on UE 5.9 (from Epic's 5.9 preview documentation; not tried in a 5.9 editor): call `list_toolsets`, then `describe_toolsets` or `describe_tools` (the 5.8 `describe_toolset` tool is gone; read each tool's input schema), then `call_tool`. List toolsets instead of assuming 5.8 names.
- Editor Python on 5.9: `execute_python` in `PythonScriptingTools` (when listed; needs Python Editor Script Plugin). Treat it as a writer (read first, short scripts, wrap edits in a transaction).
- Read before write; save explicitly, and only what your task changed.
{% elif native_mcp %}
- Native MCP (5.8): `list_toolsets`, then `describe_toolset` (`toolset_name`) for schemas, then `call_tool` (`toolset_name`, `tool_name`, `arguments`).
- Assets, actors, and Blueprints go through EditorToolset (`AssetTools`, `ObjectTools`, `BlueprintTools`, `ActorTools`, `SceneTools`). This kit found no editor Python (`import unreal`) or console tool in stock 5.8.
- Read before write (`get_properties` before `set_properties`); save explicitly (`AssetTools` `save_assets`).
{% else %}
- Bridge (`ue_*` tools): `ue_status` first; inspect via `ue_find_assets`, `ue_asset_info`, `ue_level_actors`, `ue_selected`; act via `ue_run_python` (`mode=exec|eval`) and `ue_console`; verify via `ue_live_coding_compile`, `ue_log_tail`, `ue_run_tests`.
- Read before write; wrap edits in `with unreal.ScopedEditorTransaction("AgentKit: ..."):` and save explicitly (`unreal.EditorAssetLibrary.save_asset`).
{% endif %}
- Calls block the editor's game thread: keep calls short, no sleeps or unbounded loops.
- Editor lifecycle & saves: `{{ paths.uak }} editor [open|close|restart]` and `{{ paths.uak }} save [ASSET...]` (per `agent-safety`). `close`/`restart` check unsaved work and PIE first; `{{ paths.uak }} save` snapshots dirty `.uasset`/`.umap` files before saving all (no ask needed).
- Crashes, popups & headless rule: `{{ paths.uak }} editor cleanup` terminates only crashed/hung Unreal processes and CrashReportClient (never a healthy editor); `popups`/`popup` handle blocking Unreal dialogs. Never start a headless editor beside an open one (`Saved/Config/` overwrite; `{{ paths.uak }} test` runs through the link).
{% if native_mcp %}
- Editor Python when no tool fits{% if engine>=5.9 %} and `execute_python` is not listed{% endif %}: close via `{{ paths.uak }} editor close` (ask human if unsaved), then `{{ paths.uak }} py FILE --headless`, or switch to bridge via setup.
{% else %}
- CLI shortcuts: `{{ paths.uak }} py -c "..." --live`, `{{ paths.uak }} console "stat unit"`.
{% endif %}
- Never run raw `quit`/`exit`{% if native_mcp, engine>=5.9 %} or `ExitEditor`{% endif %}, raw `taskkill` on a healthy editor, reload/close maps, or run raw unbacked-up Save All (`save_dirty_packages` / `save_directory`): use `{{ paths.uak }} editor cleanup` for crashed/hung Unreal sessions and `{{ paths.uak }} save` for Save All.

<!-- details -->
## Details
### Server name and MCP config
- AgentKit registers the editor connection as `unreal-mcp`.{% if native_mcp %} If your tools show `unreal-mcp-proxy` instead, Epic's MCP proxy is installed: use it and never add a second entry beside it.{% endif %}
- Adding, renaming, or removing MCP servers (`.mcp.json`, other agent MCP configs, Epic's proxy installer, `claude mcp add`) is the human's decision{% if hooks %} (hooks{{ hooks_scope }} ask too){% endif %}; `{{ paths.uak }} doctor` shows active configs.

### Next to Epic's own skills
Epic ships skills for its MCP server (`unreal-mcp`, `create-toolset`, `unreal-skill`{% if native_mcp %}, plus UE 5.9 editor skills{% endif %}). They assume Epic's defaults, not this project. Where they conflict, **this project's rules win** (they know this engine, VCS, and setup; Epic's skill defers to project-registered editor skills in the same way). A denied call stays denied:
- **Building:** Epic's skill uses Live Coding after any C++ edit. Here Live Coding is for existing function bodies only; any new/changed `UPROPERTY`, `UFUNCTION`, `UCLASS`, `USTRUCT`, or `UENUM` requires `{{ paths.uak }} build` with the editor closed (`ue-build`).
  - Epic's Unreal MCP page agrees for tool functions (new `UFUNCTION` needs an editor restart); even where Epic's Live Coding page mentions structural changes (Object Reinstancing), this project still requires a full build.
- **Saving:** Never run raw unbacked-up Save All over the human's unsaved work — use `{{ paths.uak }} save` (which snapshots existing dirty `.uasset`/`.umap` files into `AgentKit/.local/backups/` first, no ask needed), or save only the assets this task changed.
- **Turning MCP on:** Do not edit `.uproject` (`ModelContextProtocol`, `AllToolsets`) or `Saved/` ini files; AgentKit setup manages activation and `{{ paths.uak }} doctor` reports state.
  - {% if native_pending %}Not enabled yet ({{ native_why_off }}): tell the human to complete {{ native_step }} {% elif native_unsupported %}This engine has no Unreal MCP. {% elif native_mcp, vcs_local %}Local mode activates Unreal MCP via `{{ paths.project }}Plugins/AgentKitMCP` so the team's `.uproject` stays untouched. {% elif native_mcp %}Setup enables individual toolsets, not `AllToolsets`. {% endif %}{% if engine>=5.8 %}Adding `AllToolsets` is the human's choice; `Saved/` is never edited by agents.{% else %}`Saved/` is never edited by agents.{% endif %}
{% if bridge %}
- **The name `unreal-mcp`:** here it is AgentKitBridge (`ue_*` tools), not Epic's server (`list_toolsets`/`call_tool`): Epic's tool names and troubleshooting steps do not apply here{% if !engine>=5.8 %}, and this engine has no `ModelContextProtocol` or `AllToolsets` plugin to add{% endif %}.
{% elif !editor.port=8000 %}
- **The port:** {% if native_pending %}this project expects port {{ editor.port }} (not Epic's default 8000), included in the human's setup step above.{% else %}this project's editor serves on port {{ editor.port }} (not Epic's default 8000) so projects do not collide.{% endif %}
{% endif %}
- **`Intermediate/PythonStub/unreal.py`:** `Intermediate/` is closed to agents; run `{{ paths.uak }} pystub PATTERN`{% if native_mcp, engine>=5.9 %} (or `PythonScriptingTools` `search_symbols`, `get_symbol`, `grep_stubs` on UE 5.9){% endif %}.

### Building, troubleshooting, and tool reference
{% if cpp %}
- Building through the link: `{{ paths.uak }} build` uses Live Coding while open (body-only); structural changes need the editor saved and closed.
{% else %}
- Blueprint-only: {% if !modules, !targets, !plugin_project, !graph_plugin %}no C++ to compile with `{{ paths.uak }} build`.{% else %}Blueprint edits need no `{{ paths.uak }} build`.{% endif %} Compile{% if native_mcp %} (`BlueprintTools` `compile_blueprint`){% endif %} and save through the link while open.
{% endif %}
- Link status & connection refused: {{ editor_link_status_line }}{% if native_mcp, !native_pending, !native_unsupported %} Ask the human to check {{ mcp_prefs }} (Auto Start Server on, Server Port Number {{ editor.port }}) and restart, or run `ModelContextProtocol.StartServer {{ editor.port }}` in the editor console.{% endif %} Run `{{ paths.uak }} doctor` rather than editing files directly.
- Full toolset catalog, safe editor Python patterns, AgentKitGraph workflow, and Blueprint/Perforce traps: see the `uak-editor` skill and its `references/toolsets-and-python.md`.
