---
name: uak-build
description: "Use when you must compile C++ after editing .h, .cpp, Build.cs or Target.cs files, decide between Live Coding and a full UBT build, run a long build in the background, or diagnose a failed build - UHT reflection errors, MSVC or clang compile errors, linker errors (LNK2019, undefined symbols), missing Build.cs module dependencies, generated.h include order, or DLLs locked by a running editor."
---
# Build {{ project.name }} ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

{% if graph_plugin %}
- This project has the AgentKitGraph plugin (`{{ paths.project }}Plugins/AgentKitGraph/`): `{{ paths.uak }} build` compiles it with the editor target.
- After the first build that compiles it, and after an engine or AgentKit update, run `{{ paths.uak }} graph-selftest` (editor closed{% if bridge %}, or open with the bridge link{% endif %}; refuses during Play In Editor): proves graph calls on an unsaved throwaway Blueprint under `/Game/Developers/<user>/AgentKitSelfTest`, deletes it, and logs the result for `{{ paths.uak }} doctor`. Only the Director or a Blueprint writer runs it — read-only roles (`code-reviewer`, `kit-doctor`) report that it is due.
- A self-test or graph call reporting a missing/stale plugin binary must be reported (never worked around). Fix: save and close the editor, run full `{{ paths.uak }} build` (Live Coding cannot add new plugin functions), run `{{ paths.uak }} graph-selftest` while closed, then reopen.

{% endif %}
{% if bp_only %}
## Blueprint-only project
{% if !modules, !targets, !plugin_project, !graph_plugin %}
- There is no C++ to compile: `{{ paths.uak }} build` reports that there is nothing to compile and exits successfully. That is expected, not a failure.
{% elif !modules, !targets, !plugin_project %}
- Gameplay is written in Blueprints, so a Blueprint change needs no build. The only C++ here is AgentKit's AgentKitGraph editor plugin: `{{ paths.uak }} build` compiles it by building the engine's editor target for this project (the first build takes a while). Packaged builds do not include it.
{% elif plugin_project %}
- Gameplay is written in Blueprints, so a Blueprint change needs no build. `{{ paths.uak }} build` runs BuildPlugin into a temporary folder{% if modules %} to compile this plugin's C++ modules{% else %} as a check of this plugin{% endif %} (see the uak-plugin-build skill).
{% elif targets %}
- Gameplay is written in Blueprints, so a Blueprint change needs no build. `{{ paths.uak }} build` compiles the project's C++ modules (editor target).
{% else %}
- Gameplay is written in Blueprints, so a Blueprint change needs no build. `{{ paths.uak }} build` compiles only through a `Source/*.Target.cs`, and this checkout has none.
{% endif %}
- Blueprints compile in the editor: {% if editor_link %}compile through the editor link (or ask the human){% else %}no editor link is configured, so ask the human to compile them{% endif %}, then read `{{ paths.uak }} logs --errors` for `LogBlueprint: Error` and `Accessed None`.
- CI-style check of every Blueprint: the `CompileAllBlueprints` commandlet (`-run=CompileAllBlueprints`) on the editor `-Cmd` binary.
{% if !modules, !targets, !plugin_project %}
- Packaging cooks and stages without a compile step: see the uak-package skill.
- Adding a `Source/` module, `*.Target.cs` or C++ plugin{% if graph_plugin %} of your own (AgentKit's AgentKitGraph does not count){% endif %} converts the project to C++: only with the human's approval. After that, re-run AgentKit setup and choose a C++ option so this skill shows the C++ build workflow.
{% else %}
{% if targets, !plugin_project %}
- Packaging also compiles the project's C++ modules: see the uak-package skill.
{% endif %}
- Adding or changing C++ needs the human's approval. If the team starts writing gameplay in C++, re-run AgentKit setup and choose a C++ option so this skill shows the C++ build workflow.
{% endif %}

## Verification
- Confirm every touched Blueprint compiles cleanly with 0 errors and 0 new warnings.
- Run `{{ paths.uak }} logs --errors` and verify no new `LogBlueprint: Error` or `Accessed None` entries.

## Report back
What you compiled (Blueprints, through which route), the result, and the first error with asset path and node.
{% else %}
## 1. Live Coding or full build?
| What changed | Build path |
|---|---|
{% if editor_link %}
| Only function bodies in .cpp, editor open | Live Coding: `{{ paths.uak }} build --target editor` routes there through the editor link |
{% else %}
| Only function bodies in .cpp, editor open | Live Coding: ask the human to press Ctrl+Alt+F11 in the editor (no editor link here, so `{{ paths.uak }} build` refuses while the editor runs) |
{% endif %}
| Headers: UPROPERTY/UFUNCTION/UCLASS/USTRUCT, class layout, new classes or files, constructor defaults | Close the editor, then full build |
| Build.cs, Target.cs, .uproject/.uplugin, engine version | Close the editor, full build (add `--clean` if errors look stale) |
| Editor closed | Full build |

Live Coding patches the running process; reflection and layout changes are not reliably patched{% if ue5 %}, even with re-instancing enabled{% endif %}. When unsure, close the editor with `{{ paths.uak }} editor close` (checks for unsaved work and PIE first; ask the human only if it refuses), do a full build, then reopen with `{{ paths.uak }} editor` if it was open.
{% if ue4 %}
UE4: the editor defaults to Hot Reload, which can leave HOTRELOAD_/REINST_ classes and corrupt Blueprints after reflection changes. Prefer closed-editor builds; Live Coding exists but must be enabled in Editor Preferences.
{% endif %}
{% if bridge %}
Direct Live Coding compile over the editor link: MCP tool `ue_live_coding_compile` on server `unreal-mcp`.
{% elif native_mcp %}
Direct Live Coding compile over the editor link: the LiveCoding toolset on `unreal-mcp` (`list_toolsets` -> `{{ mcp_describe }}` -> `call_tool`).
{% endif %}

## 2. Commands
```
{{ paths.uak }} build --target editor                   # Development editor build{% if editor_link %} (Live Coding if the editor runs){% else %} (refused while the editor runs){% endif %}
{{ paths.uak }} build --target editor --background      # returns at once; prints the job and log
{{ paths.uak }} jobs                                    # list/tail background builds; check before starting another
{{ paths.uak }} build --target game --config Shipping   # other targets: server, client, or a Target.cs name
{{ paths.uak }} build --target editor --clean           # stale intermediates, after an engine switch
{{ paths.uak }} gen-project-files                       # after adding/removing files or modules (IDE, clangd)
```
- Targets in this project:{% for t in targets %} `{{ t.name }}` ({{ t.type }}){% endfor %}
{% if !source_engine %}
- Installed (launcher) engine: Server/Client targets usually need a source-built engine.
{% endif %}
- `uak build` refuses a full editor build while the editor runs. `--force` overrides that; use it only when the human confirms, because UBT then fails on locked DLLs or with `Unable to build while Live Coding is active`.
- Run one build at a time; UBT refuses to start while a conflicting instance runs.
- UBT finds new .cpp/.h files on its own; `gen-project-files` is for IDEs and tools.
{% if !plugin_project %}

### Checks that are not a build
```
{{ paths.uak }} check headers        # Unreal's header tool alone: UCLASS/UPROPERTY/UFUNCTION markup errors in about a minute, nothing compiled (UE 5.1 and newer)
{{ paths.uak }} check includes       # compiles without unity files and precompiled headers: finds a file that misses an #include
{{ paths.uak }} check analyze        # UnrealBuildTool's static analyzer (--analyzer default|visualcpp|clang)
{{ paths.uak }} check --last         # the last result of each, without running anything
```
- `headers` works while the editor is open and changes no source file and no program file (UnrealBuildTool may write its own files under `Intermediate/`); run it after a header edit, before the long build. It needs UE 5.1 or newer.
- `includes` and `analyze` compile again without unity files (minutes to hours; `--module <Name>` limits them to one module, and on a source-built engine only the project's own modules are compiled unless you name others) and need the editor closed. They are told not to link (`-NoLink`), so the editor's and the game's program files should stay as they are; if the editor then says its modules are out of date, run `{{ paths.uak }} build`.
- `analyze` fails (exit 1) on any finding in the project's own files; findings in engine files are counted, not listed. UnrealBuildTool compiles a file again only when it changed, so a second run prints nothing for a file that still has its warning: uak keeps such a finding (marked "from an earlier run") until the file changes or is compiled again without it.
- Each check writes `{{ paths.agentkit }}.local/checks/last-<what>.json` (`--json` prints it): `issues` with `file`, `line`, `severity`, `code`, `message`. Fix what is in the project's files; report the rest. `--last` also says when source files changed after a result. A check that broke off is kept as "did not finish".
{% endif %}

## 3. Read the output
1. Fix the FIRST error; most later errors cascade from it. Ignore warnings until the errors are gone.
2. Filter: `rg -n "error C[0-9]+|error LNK|: error:|fatal error|Error:|ERROR:" <log>` (uak prints the log path; for background builds see `{{ paths.uak }} jobs`).
3. Formats:
   - MSVC: `Door.cpp(42): error C2065: 'Foo': undeclared identifier`
   - clang: `Door.cpp:42:7: error: use of undeclared identifier 'Foo'`
   - UHT (runs before the compiler; nothing compiles until it passes): `Door.h(12): Error: ...`
   - Linker: `error LNK2019: unresolved external symbol`, `undefined reference to`, `Undefined symbols for architecture`
4. Full UBT log when output is truncated: installed engines usually `%LOCALAPPDATA%/UnrealBuildTool/Log.txt`, source engines `Engine/Programs/UnrealBuildTool/Log.txt` (the location has moved between versions).

## 4. Common errors -> fixes
| Error | Cause and fix |
|---|---|
| `C1083: Cannot open include file` / `file not found` | The module owning the header is missing from Build.cs, or the path is wrong (relative to the owning module's Public/ or Classes/ folder) |
| `LNK2019`/`LNK2001` unresolved external, `undefined reference` | Missing Build.cs dependency; the type lacks `<MODULE>_API` in its own module; or a declared function has no body (often a UFUNCTION's `_Implementation`/`_Validate`) |
| `LNK1104: cannot open file ...dll` | DLL locked by a running editor/game: close it or use Live Coding |
| `#include found after .generated.h file` | `#include "X.generated.h"` must be the last include in the header |
| `Expected a GENERATED_BODY() at the start of ...` | Add `GENERATED_BODY()` as the first line of the reflected type |
| `Unable to find 'class', 'delegate', 'enum', or 'struct' with name` | UHT cannot see the type: include its header, or the type is not reflected (UPROPERTY/UFUNCTION signatures accept only reflected types) |
| `C2027: use of undefined type` / `incomplete type` | Only forward-declared: include the full header in the .cpp |
| `Unable to instantiate module 'UnrealEd' ... non-editor targets` | Editor module in a runtime Build.cs: wrap it in `if (Target.bBuildEditor)` and the code in `#if WITH_EDITOR` |
| `Could not find definition for module 'X'` | Typo, or the plugin providing X is not enabled |
| `Missing precompiled manifest for 'X'` | Installed engine lacks that module for this target (often Server/Client): needs a source engine |
| Errors only on another target/config | Missing includes hidden by unity builds, or editor-only code outside `#if WITH_EDITOR`/`WITH_EDITORONLY_DATA` |

## 5. Adding a module dependency
```csharp
// {{ paths.project }}Source/<Module>/<Module>.Build.cs
PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "InputCore" });
PrivateDependencyModuleNames.AddRange(new string[] { "UMG", "Slate", "SlateCore" });
```
- Public if the dependency's types appear in your Public headers, otherwise Private.
- Type -> module: UUserWidget -> UMG; UInputAction -> EnhancedInput; AAIController -> AIModule; UNavigationSystemV1 -> NavigationSystem; UNiagaraComponent -> Niagara; UAbilitySystemComponent -> GameplayAbilities + GameplayTags + GameplayTasks; FJsonObject -> Json; FHttpModule -> HTTP; push model -> NetCore.
- To find the module for any header, look at its engine path: the folder above `Public/` or `Classes/` is the module name.
- Modules that come from plugins (EnhancedInput, GameplayAbilities, Niagara, ...) also need the plugin enabled in the .uproject (or listed under "Plugins" in a .uplugin).

## 6. Report back
Target and config, Live Coding or full build, result, the first error with file:line and its fix, and whether the editor needs a restart.
{% endif %}
