---
name: uak-package
description: "Use when you need a cooked, packaged build of the game (BuildCookRun via uak package) - choosing the platform and the Development, Test or Shipping config, packaging a dedicated server or client, finding and smoke-testing the output, or diagnosing cook, stage and package failures such as missing assets, editor-only code in runtime modules, Blueprint compile errors or missing SDKs."
---
# Package {{ project.name }} ({{ engine.label }})

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Before packaging
{% if bp_only %}
- Every Blueprint compiles without errors (a broken Blueprint fails the cook) and the functional tests pass (uak-test skill).
{% else %}
- C++ builds (`{{ paths.uak }} build --target editor`) and tests pass (uak-test skill).
{% endif %}
- Maps to cook are listed (Project Settings > Packaging > List of maps to include), i.e. in `{{ paths.project }}Config/DefaultGame.ini`:
```ini
[/Script/UnrealEd.ProjectPackagingSettings]
+MapsToCook=(FilePath="/Game/Maps/MainMenu")
+DirectoriesToAlwaysCook=(Path="/Game/Data")
```
- Startup maps live in `DefaultEngine.ini` under `[/Script/EngineSettings.GameMapsSettings]`: `GameDefaultMap`{% if multiplayer %}, `ServerDefaultMap`{% endif %}.
- Assets reached only through soft/string paths are not cooked unless a map, `DirectoriesToAlwaysCook` or an Asset Manager primary-asset rule pulls them in.
{% if plugin_project %}
- Packaging works with the editor open but is slow; don't save assets while it cooks.
{% elif !modules, !targets %}
- Packaging works with the editor open but is slow; don't save assets while it cooks.
{% else %}
- Save your work and close the editor first: BuildCookRun also builds the editor target, which UBT refuses while the editor's Live Coding is active, so `uak package` refuses (exit 2) while the editor runs for this project. An editor open on another project with the same engine blocks the build too (`Unable to build while Live Coding is active`).
{% endif %}
- Targets in this project:{% for t in targets %} `{{ t.name }}` ({{ t.type }}){% endfor %}

## 2. Package
```
{{ paths.uak }} package --platform Win64 --config Development --archive Builds/Dev
{{ paths.uak }} package --platform Win64 --config Shipping --archive Builds/Release
```
| Config | Use |
|---|---|
| Development | first package and QA: logs, console, ensures, stats |
| Test | near-Shipping performance with some tooling left in |
| Shipping | release: no console, no logs (unless `bUseLoggingInShipping`), most checks compiled out |
| DebugGame | debugging game code in a packaged build |

- Output: `<archive>/{% if ue4 %}WindowsNoEditor{% else %}Windows{% endif %}/{{ project.name }}.exe` (other platforms get their own folder).
- Smoke test: run it with `-log`, load every shipped map, then read its `Saved/Logs` (uak-logs skill). Package and test Development before Shipping.
- Other platforms need their SDK installed; `{{ paths.uak }} doctor` checks the toolchain.
{% if dedicated %}

## 3. Dedicated server and client builds
- `{{ paths.uak }} package --server --config Development --archive Builds/Server` builds the server; add `--client` for a client-only build.
- Needs `{{ paths.project }}Source/{{ project.name }}Server.Target.cs` (`Type = TargetType.Server`); `--client` needs a `TargetType.Client` target.{% if bp_only %} Adding a Target.cs {% if !modules, !targets, !plugin_project %}converts this Blueprint-only project to C++{% else %}is C++ work{% endif %}: only with the human's approval.{% endif %}
- Run: `<archive>/WindowsServer/{{ project.name }}Server.exe /Game/Maps/MyMap -log -port=7777`. Linux servers: `--platform Linux` with the cross-compile toolchain installed.
- Keep server-only logic behind {% if bp_only %}`Switch Has Authority`{% else %}`HasAuthority()`{% endif %} and client-only work (UI, audio, VFX) out of dedicated-server code paths.
{% endif %}
{% if dedicated, !source_engine %}
- This project uses an installed (launcher) engine: Server/Client targets need a source-built engine (typical error: `Missing precompiled manifest`). Package the game here and build the server on a source engine.
{% endif %}

## {% if dedicated %}4{% else %}3{% endif %}. Cook and package errors
1. uak prints the UAT log path; the cook log (`Cook-*.txt`) is usually next to it. Find the FIRST error: `rg -n "Error:|LogCook: Error|LogBlueprint: Error|ERROR:" <log>`.
2. Match it:

| Error | Fix |
|---|---|
{% if cpp %}
| `Unable to instantiate module 'UnrealEd' ... non-editor targets` | Editor module in a runtime Build.cs: move the code to an Editor module, or `if (Target.bBuildEditor)` + `#if WITH_EDITOR` |
| Compile errors only for Game/Shipping | Editor-only API (`GEditor`, `WITH_EDITORONLY_DATA` members, UnrealEd headers) used outside `#if WITH_EDITOR` |
{% else %}
| Runtime asset references an Editor Utility Blueprint or editor-only class | Move editor tools out of runtime content and break the reference (the Reference Viewer shows the chain) |
{% endif %}
| `LogBlueprint: Error: [Compiler] ...` | A Blueprint doesn't compile: open and fix it (report it if it is outside your scope) |
| `Can't find file` / `Failed to load '/Game/...'` | A referenced asset was deleted or moved: restore it, re-point the reference, or fix up redirectors in the editor (with approval) |
| Content missing at runtime, no error | Soft/string reference not cooked: add MapsToCook, DirectoriesToAlwaysCook or an Asset Manager rule |
| `Missing precompiled manifest for '...'` | The installed engine lacks that module for this target: needs a source engine |
| SDK / platform not valid / toolchain not found | Install or point to the SDK; `{{ paths.uak }} doctor` |
| Crash or ensure while cooking | Read the callstack in the cook log (uak-logs skill); often one bad asset |

3. Fix, then rerun the same command. Don't switch platform or config just to make it pass.

## Report back
Command, platform and config, output path, first error and fix (if any), smoke-test result.
