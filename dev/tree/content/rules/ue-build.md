---
id: ue-build
title: Building the project
description: "Read before compiling: Live Coding vs full builds, the running-editor rule, background builds, and how to read UBT/UHT errors."
placement: root
applies_to: ["Source/**", "Plugins/**/Source/**", "*.uproject", "**/*.Build.cs", "**/*.Target.cs"]
---
## Essentials
{% if bp_only %}
{% if !modules, !targets, !plugin_project %}
- This project is Blueprint-only: {% if graph_plugin %}its only C++ is AgentKit's AgentKitGraph editor plugin, which `{{ paths.uak }} build` compiles{% else %}there is no C++ to compile. `{{ paths.uak }} build` says so and exits{% endif %}; Blueprints compile in the editor (see the Blueprint rules).
- A `Source/` module, `*.Target.cs` or C++ plugin{% if graph_plugin %} of your own{% endif %} converts the project to C++: only with the human's approval. After that, re-run AgentKit setup and choose a C++ option for how gameplay is written, so these rules switch to C++.
{% else %}
- Gameplay is written in Blueprints; Blueprints compile in the editor (see the Blueprint rules). {% if plugin_project %}`{{ paths.uak }} build` runs BuildPlugin into a temporary folder{% if modules %} to compile this plugin's C++ modules{% else %} as a check of this plugin{% endif %}{% elif targets %}`{{ paths.uak }} build` compiles the project's C++ modules (editor target){% else %}`{{ paths.uak }} build` compiles only through a `Source/*.Target.cs`, and this checkout has none{% endif %}.
- Adding or changing C++ needs the human's approval. If the team starts writing gameplay in C++, re-run AgentKit setup and choose a C++ option for how gameplay is written, so these rules switch to C++.
{% endif %}
- Blueprint compile errors still fail cooking and packaging: fix the first `LogBlueprint: Error` in `{{ paths.uak }} logs --errors`.
{% if ue4 %}
- UE4: never use Hot Reload (the editor Compile button without Live Coding); it corrupts Blueprints.
{% endif %}
{% else %}
- Build only with `{{ paths.uak }} build` (`--target editor|game|server|client`, `--config`, `--platform`). {% if editor_link %}With the editor open it uses Live Coding.{% else %}With no live editor link configured, it stops when the editor is open: save and close the editor first.{% endif %}
- Live Coding: `.cpp` function bodies only. Full build, editor closed, for: changed `UCLASS`/`USTRUCT`/`UENUM`/`UPROPERTY`/`UFUNCTION`, class layout, constructor defaults, new files/modules, `Build.cs`/`Target.cs`/`.uproject`/`.uplugin`. This holds whatever another tool's skill says (Epic's `unreal-mcp` and `create-toolset` skills reach for Live Coding after any C++ edit).
- Never build the Editor target while the editor is open (DLLs locked: "Unable to build while Live Coding is active"). Close it with `{{ paths.uak }} editor close` (checks unsaved work first; ask the human if it refuses); never pass `--force` on your own.
- Long builds: `{{ paths.uak }} build --background`, then `{{ paths.uak }} jobs` to follow. One build at a time.
- Fix the first error: UHT (header parser) errors come before compiler errors, compiler before linker.
- `*.generated.h` errors: generated include last, file name matches the header, `GENERATED_BODY()` present, header inside a module. Then `{{ paths.uak }} build --clean`, never delete `Intermediate/` by hand.
- LNK2019/LNK2001: missing module in `Build.cs` dependencies or missing `MODULENAME_API` export.
- After adding/removing files or modules: `{{ paths.uak }} gen-project-files` for IDEs; `{{ paths.uak }} clangdb` for clangd.
{% if ue4 %}
- UE4: never use Hot Reload (the editor Compile button without Live Coding); it corrupts Blueprints. Use Live Coding or close the editor.
{% endif %}
{% endif %}
{% if cpp %}

<!-- details -->
## Details
### Common errors
- `use of undefined type` / `incomplete type`: forward-declared in the header but not included in the `.cpp`.
- `Unrecognized type 'X' - type must be a UCLASS, USTRUCT, UENUM, or global delegate`: UHT cannot see the type; include its header or make it reflected.
- `Class 'X' must have a prefix`: reflected types need `U`/`A`/`F`/`E`/`I` prefixes matching their base.
- `Unable to find module 'X'` / plugin missing: wrong dependency name, or the plugin providing it is not enabled.
- `Expected an include at the top of the header`: the `.generated.h` include is missing or not last.
- Builds pass in unity mode but fail in others: missing includes hidden by unity batching. Run `{{ paths.uak }} check includes` (non-unity check without editing `Build.cs`).
- C4668/C4005 macro warnings as errors: check `#if` on undefined macros (use `#if defined(X)` or `#ifdef`).

### Logs
- `{{ paths.uak }} build` prints the failing lines. The full UBT log is {% if ue5 %}`%LOCALAPPDATA%\UnrealBuildTool\Log.txt` on Windows{% else %}`Engine/Programs/UnrealBuildTool/Log.txt`{% endif %}.
- Background jobs keep their own log; `{{ paths.uak }} jobs` shows the path and tail.

### Live Coding notes
- Patches apply to the running process only; the next full build replaces them.
- Added `UPROPERTY`s, changed struct layout, and new reflected functions are not safely patched; existing Blueprint and asset instances keep old layouts until restart. Epic's own documentation says the same for toolset functions: Live Coding takes changes to existing function bodies, and a new `UFUNCTION` needs an editor restart.
- Constructor or default-value changes do not update already-loaded objects or the CDO reliably: restart the editor to check them.
- Live Coding is Windows-only. On Mac/Linux, close the editor and build.

### Configurations
- `Development` (default): optimized with checks and logging. `DebugGame`: game modules unoptimized for debugging. `Shipping`: no `check`, no console, minimal logging. `Test`: Shipping-like with profiling hooks.
- Editor targets build `Development` or `DebugGame`; {% if !source_engine %}Server/Client targets need a source-built engine (this launcher engine cannot build them){% elif !installed_engine %}Server/Client targets build from this source engine{% elif client_targets %}Server/Client targets build from this installed engine (it was made with them){% else %}Server targets build from this installed engine (it was made with them); Client targets need a source-built engine{% endif %}.
{% endif %}
