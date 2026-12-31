---
name: uak-editor-tools
description: "Use when building Unreal Editor tooling, UEditorSubsystem, IDetailCustomization, UToolMenus extensions, Editor Utility Widgets, Commandlets, or UE 5.8/5.9 custom C++/Python Unreal MCP ToolsetDefinition tools and project agent skills while keeping editor code strictly out of Runtime modules."
roles: [build-tools-engineer, systems-engineer]
---
# Editor tooling and custom Unreal MCP toolsets

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if engine>=5.8 %}
Where Epic's `create-toolset` or `unreal-skill` instructions differ from this project's rules, **this project's rules win** (`{{ paths.agentkit }}rules/ue-editor-link.md`): use `{{ paths.uak }} build` with the editor closed for new `UFUNCTION`s, use `{{ paths.uak }} save` (backed up first) instead of raw Save All, and use `{{ paths.uak }} pystub` instead of reading `Intermediate/` directly. Copy-ready `UEditorSubsystem` and UE 5.8/5.9 MCP toolset patterns: `references/mcp-toolset-patterns.md`.
{% else %}
Copy-ready `UEditorSubsystem` and `IDetailCustomization` patterns: `references/mcp-toolset-patterns.md`.
{% endif %}

## 1. Strict module isolation (never ship editor code in Runtime!)
- Place all editor-only C++ (`UEditorSubsystem`, `IDetailCustomization`, `UToolMenus`, `UCommandlet`, `UEditorValidatorBase`, `ToolsetDefinition`) in a module with `"Type": "Editor"` (or `"UncookedOnly"` for Blueprint K2 nodes) in `{{ project.uproject }}` / `.uplugin`.
- **Never** add `"UnrealEd"`, `"PropertyEditor"`, `"ToolMenus"`, or `"Blutility"` to a `Runtime` module's `Build.cs` (breaks game packaging!). If a Runtime class needs small editor-only hooks (`PostEditChangeProperty`, editor-only debug icons), guard them strictly inside `#if WITH_EDITOR ... #endif` and `#if WITH_EDITORONLY_DATA ... #endif`.

## 2. Core Unreal Editor extension points
{% if cpp %}
- **`UEditorSubsystem`:** preferred host for stateful editor services, caches, and Blueprint/Python-callable editor helpers (auto-initialized with editor lifetime; access via `GEditor->GetEditorSubsystem<T>()` or Python `unreal.get_editor_subsystem(unreal.MySub)`).
- **`IDetailCustomization` (`PropertyEditor` module):** register in the Editor module's `StartupModule()` via `FPropertyEditorModule::RegisterCustomClassLayout(...)` and **always** call `UnregisterCustomClassLayout(...)` in `ShutdownModule()` (skipping unregister crashes editor exit/reloads).
- **`UToolMenus` (`ToolMenus` module):** register menu/toolbar entries inside `UToolMenus::RegisterStartupCallback(...)` and call `UToolMenus::UnregisterOwner(this)` in `ShutdownModule()`.
- **Commandlets (`UCommandlet`):** subclass `UCommandlet` in an Editor module for repeatable headless CI/batch tasks (`UnrealEditor-Cmd <Project>.uproject -run=MyTool -unattended -nopause -nosplash -nullrhi`); never assume a viewport or Slate window exists (`-nullrhi`).
{% endif %}
- **Editor Utility Widgets (`UEditorUtilityWidget`, `EUW_`) & Editor Utility Blueprints:** store under `/Game/Editor/` (never referenced by shipping maps/Blueprints so cook excludes them); wrap mutations in `ScopedEditorTransaction` (`Begin Transaction` / `End Transaction`) and save only changed assets by name.

{% if engine>=5.8 %}
## 3. Custom Unreal MCP toolsets and project skills (UE 5.8 / 5.9)
Verify exact class/macro headers in `<EngineRoot>/Engine/Plugins/` (`ModelContextProtocol` / `Toolsets`) with `uak-api-check` before authoring — Epic's MCP APIs are evolving between 5.8 and 5.9:
- **C++ ToolsetDefinition:** place in an `Editor` module, expose functions with `UFUNCTION` + `AICallable` metadata (`AIAccessMode` = Read / Write / Execute on 5.9; `AIRuntimeCallable` only when runtime-safe), accept/return JSON-friendly USTRUCTs or primitives, return clear error strings rather than silent bools, and wrap mutations in `FScopedTransaction`.
- **Register & refresh:** new `UFUNCTION` toolset functions require a full `{{ paths.uak }} build` with the editor closed (Live Coding cannot register new reflected MCP tool functions!). After restarting the editor (or editing Python toolsets), run `ModelContextProtocol.RefreshTools` in the editor console and confirm the new tool appears via `list_toolsets` + `{{ mcp_describe }}`.
- **Project/plugin skills (`UAgentSkill` / `Skills/`):** keep project-specific editor workflows registered as project skills (or in `{{ paths.agentkit }}custom/skills/`) aligned with AgentKit safety rules — never bypass read-only or confirmation walls.
{% endif %}

## 4. Verification
- {% if cpp %}Close the editor, run `{{ paths.uak }} build` (and verify a **Game** target or cook check so no editor header leaked into Runtime!), then run `{{ paths.uak }} test` and inspect `{{ paths.uak }} logs --errors`.{% else %}Compile the Editor Utility Widget/Blueprint, verify zero shipping asset references it (`{{ paths.uak }} check refs`), and confirm clean execution in the editor with zero `LogBlueprint` errors.{% endif %}
{% if engine>=5.8 %}
- For custom MCP tools, verify discovery via `list_toolsets` / `{{ mcp_describe }}` and test a read-only probe call before shipping.
{% endif %}
