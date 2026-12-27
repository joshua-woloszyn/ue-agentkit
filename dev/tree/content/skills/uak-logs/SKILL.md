---
name: uak-logs
description: "Use when you need to know what the editor, game, server, cook or a test run actually did - reading Saved/Logs, finding crash folders and callstacks, filtering errors and warnings, interpreting ensure, check, assertion and access-violation output or Blueprint Accessed None warnings, or tagging your own log lines (a log category instead of LogTemp, or Print String from Blueprint) and changing verbosity."
---
# Logs, crashes, ensures

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Where to look
| Source | Location |
|---|---|
| Editor, `-game`, commandlets, headless tests | `{{ paths.project }}Saved/Logs/{{ project.name }}.log` (current or last run) |
| Earlier runs | `{{ paths.project }}Saved/Logs/{{ project.name }}-backup-<date>.log` |
| Local servers/clients started by uak | their own log names: see `{{ paths.uak }} jobs` and `--name` |
| Crashes | `{{ paths.project }}Saved/Crashes/<one folder per crash>/`: `CrashContext.runtime-xml` (reason, callstack), a copy of the log, `{% if ue4 %}UE4Minidump.dmp{% else %}UEMinidump.dmp{% endif %}` |
| Packaged game | usually `<build>/{{ project.name }}/Saved/Logs/`, sometimes `%LOCALAPPDATA%/{{ project.name }}/Saved/Logs/`; Shipping writes no log{% if bp_only %} (enabling it is a Target.cs setting{% if !modules, !targets, !plugin_project %}, which converts this Blueprint-only project to C++{% endif %}: the human's approval){% else %} unless the Target.cs sets `bUseLoggingInShipping = true`{% endif %} |
| Build, cook, package | the UBT/UAT log path that uak prints |

## 2. Commands
```
{{ paths.uak }} logs --tail 200                  # end of the newest log
{{ paths.uak }} logs --errors                    # errors, ensures, assertions, Blueprint script problems
{{ paths.uak }} logs --crash                     # each new crash: reason and callstack; then marks them seen
{{ paths.uak }} logs --name <NAME> --tail 300    # a specific log, e.g. a server or client
```
- `--errors` shows lines with `Error:` or `Fatal`, ensures, assertions and compiler errors, plus the Blueprint problems Unreal logs as warnings: every `LogScript` warning (`Accessed None`, `Script Msg:` lines such as divide by zero or an array index out of range), `Blueprint Runtime Error` lines and `LogBlueprint` compile warnings, each with the indented lines under it (the script call stack).
- Other warnings (`LogTemp`, `LogNet`, ...) and `Print String` output are not shown by `--errors`: read them with `--tail`. A message that repeats (an `Accessed None` in Tick comes every frame) is shown once, where it last came, with `[repeated N times, last at TIME]`.
- Errors, ensures and assertions come first: when there are more than `--tail` lines (200 by default), the older Blueprint warnings are left out before any error, and a line says how many lines were left out and the `--tail` that shows them all.

- Every crash nobody has looked at yet is listed, with its first error line, by `{{ paths.uak }} start`, `{{ paths.uak }} info` and `{{ paths.uak }} doctor`{% if hooks, hooks_line %}, and when a session starts on hosts whose hooks can show session-start text{% if hooks_no_line_label %} (not {{ hooks_no_line_label }}){% endif %}{% endif %}, until someone runs `{{ paths.uak }} logs --crash`.
  - That shows each new crash (a crash report folder, or the fatal line in the editor log when the editor died without a report) and then marks them seen. Read them before anything else and tell the Director or the human.
- Ensure reports are not announced as crashes; hang and abnormal-shutdown reports are labelled as such. Headless runs (`uak test`, `uak py --headless`) keep their crashes and logs in `{{ paths.agentkit }}.local/headless/Saved/`; `uak logs` reads both places.
{% if bridge %}
Live editor: MCP tool `ue_log_tail` (`lines`, `errors_only`) on `unreal-mcp`; `errors_only` shows the same lines as `--errors`, with `lines` (100 by default) in place of `--tail`.
{% endif %}
Direct search with ripgrep:
```
rg -n "Error:|Fatal|Ensure condition failed|Assertion failed|Unhandled Exception|Accessed None" {{ paths.project }}Saved/Logs/{{ project.name }}.log
rg -n "{% if bp_only %}LogBlueprintUserMessages: .*\[Inventory\]{% else %}LogMyGame:{% endif %}" {{ paths.project }}Saved/Logs/{{ project.name }}.log
```

## 3. Reading a line
`[2026.10.28-14.03.11:123][ 42]LogDoor: Warning: Door_3 has no key` = timestamp, frame counter, category, verbosity, message. Verbosities: Fatal, Error, Warning, Display, Log, Verbose, VeryVerbose (no level shown = Log). Use the timestamps to line up several processes.

## 4. Crashes, checks and ensures
| Pattern | Meaning -> what to do |
|---|---|
| `Assertion failed: X [File:...Door.cpp] [Line: 87]` | `check()`/`checkf()` fired; fatal. Fix the broken invariant at the caller; don't delete the check |
| `Ensure condition failed: X [File:...] [Line: N]` + callstack | `ensure()`; not fatal and by default reported once per call site per session, so search earlier logs too |
| `Fatal error: [File:...]`, `LowLevelFatalError` | Engine-level fatal; the message above the callstack says why |
| `Unhandled Exception: EXCEPTION_ACCESS_VIOLATION reading address 0x0000000000000010` | Address near 0: member accessed through a null pointer. Garbage/huge address: dangling pointer (missing UPROPERTY, destroyed actor, GC) |
| `LogScript: Warning: Accessed None trying to read property X` | Blueprint null access, logged as a warning; the indented lines or the `Script call stack` under it name the Blueprint and function, and in Play In Editor a `Blueprint Runtime Error: "Accessed None ..."` line names the node and graph |
| `Script Stack` lines | Blueprint frames that led to a native crash or ensure |
| `Ran out of memory allocating ...` | Out of memory; see the uak-profile skill (memreport) |

Callstacks: read top-down{% if bp_only %}. {% if !modules, !targets, !plugin_project %}This project has no C++ modules, so every native frame is engine code: the{% else %}Gameplay is written in Blueprints: the{% endif %} `Script Stack` lines name the Blueprint and function that led there.{% else %} and stop at the first frame in project code (`{% if ue4 %}UE4Editor{% else %}UnrealEditor{% endif %}-<Module>.dll!AClass::Func() [path:line]` in editor builds).{% endif %} Frames without names or files (`UnknownFunction`) mean missing symbols: install the engine's "Editor symbols for debugging" option or rebuild the module with debug info.

{% if bp_only %}
## 5. Logging from Blueprint
`Print String` (or `Print Text`) with Print to Log on writes to the `LogBlueprintUserMessages` category at Log verbosity{% if engine>=5.5 %} (by default prefixed with the calling object's name: `[BP_Door_C_3] ...`){% endif %}; with Print to Log off it only reaches the log at Verbose. Print nodes do nothing in Test and Shipping builds.
- Blueprint cannot declare its own log categories (that needs C++ and the human's approval). Start each message with a fixed tag such as `[Inventory]` so `rg` can filter one feature.
- Use `Print String` for state you want in the log, not for every frame: an Event Tick print floods the log and costs time.
- Warnings and errors that should fail checks belong in a data validator or functional test assertion, not in a print.
Change verbosity:
- Live console: `log LogBlueprintUserMessages Verbose` ({% if bridge %}or `{{ paths.uak }} console "log LogBlueprintUserMessages Verbose"` when the editor link is up{% elif native_mcp %}or the `LogsToolset` `SetVerbosity` tool over the editor link{% else %}typed in the editor or game console{% endif %}) also shows prints that have Print to Log off.
- Command line: `-LogCmds="LogBlueprintUserMessages Verbose"`.
- Config, `{{ paths.project }}Config/DefaultEngine.ini`:
```ini
[Core.Log]
LogBlueprintUserMessages=Verbose
```
{% else %}
## 5. Use a category, not LogTemp
LogTemp is for throwaway debugging. Give each module or feature its own category so it can be filtered and tuned:
```cpp
// Public/MyGameLog.h
DECLARE_LOG_CATEGORY_EXTERN(LogMyGame, Log, All);
// Private/MyGameLog.cpp
DEFINE_LOG_CATEGORY(LogMyGame);
// usage
UE_LOG(LogMyGame, Warning, TEXT("Door %s locked (key %d)"), *GetName(), KeyId);
```
File-local alternative: `DEFINE_LOG_CATEGORY_STATIC(LogDoor, Log, All);`.
{% if engine>=5.2 %}
Structured logging (5.2+): `#include "Logging/StructuredLog.h"`, then `UE_LOGFMT(LogMyGame, Warning, "Door {Name} locked", GetName());`.
{% endif %}
Change verbosity:
- Live console: `log LogMyGame Verbose` ({% if bridge %}or `{{ paths.uak }} console "log LogMyGame Verbose"` when the editor link is up{% elif native_mcp %}or the `LogsToolset` `SetVerbosity` tool over the editor link{% else %}typed in the editor or game console{% endif %}).
- Command line: `-LogCmds="LogMyGame Verbose"`.
- Config, `{{ paths.project }}Config/DefaultEngine.ini`:
```ini
[Core.Log]
LogMyGame=Verbose
```
{% endif %}
Turn it back down when done; Verbose and VeryVerbose logging cost time.

## 6. Visual Logger and Gameplay Debugger (spatial, AI and movement bugs)
When text logs alone cannot show positions, sightlines, nav paths, or AI/GAS state frame by frame:
- **Visual Logger (`vislog`):** open with console command `vislog` (or Tools > Debug > Visual Logger) to record timeline snapshots to `.bvlog` files.{% if cpp %} Emit entries from C++ with `#include "VisualLogger/VisualLogger.h"`: `UE_VLOG(this, LogMyGame, Verbose, TEXT("..."))`, `UE_VLOG_LOCATION(...)`, `UE_VLOG_SEGMENT(...)`, and `UE_VLOG_BOX(...)` (compiled out in Shipping; always gate expensive debug geometry with `#if ENABLE_VISUAL_LOG`).{% endif %}
- **Gameplay Debugger (`'`):** press `'` (apostrophe) in PIE or run console `EnableGDT` to inspect live runtime state on the actor under the crosshair. Toggle categories with number keys (`NavMesh`, `BehaviorTree`, `StateTree`, `Perception`, `EQS`, `Abilities`, `Network`, `Input`).{% if cpp %} Add project-specific overlays by subclassing `FGameplayDebuggerCategory` inside `#if WITH_GAMEPLAY_DEBUGGER`.{% endif %}

## 7. Triage flow
1. Did the process die? `{{ paths.uak }} logs --crash`. Otherwise `{{ paths.uak }} logs --errors`.
2. Take the FIRST error or ensure by time; later ones often follow from it.
3. Map it to code (file:line in the message or the first project frame), reproduce, fix, re-run, and confirm the line is gone.
4. Report: the exact log lines (trimmed), file:line, cause, fix, and how you verified it.
