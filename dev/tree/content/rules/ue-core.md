---
id: ue-core
title: Unreal project core rules
description: "Always on. Project facts, directory map, files you must never touch, and the UObject/GC rules every change must respect."
placement: root
always: true
applies_to: ["**"]
---
## Essentials
- Project `{{ project.name }}` ({{ project.kind }}), {{ engine.label }} ({{ engine.version }}, {% if installed_engine, source_engine %}installed{% else %}{{ engine.kind }}{% endif %} engine), language `{{ lang }}`, mode `{{ game.mode }}`, VCS `{{ vcs }}`.
- Map: {% if cpp %}`{{ paths.project }}Source/` C++, {% endif %}`{{ paths.project }}Content/` assets, `{{ paths.project }}Config/` ini, `{{ paths.project }}Plugins/`, `{{ paths.agentkit }}` roles, rules, tools.
- Never edit, delete or commit `Binaries/`, `Intermediate/`, `Saved/`, `DerivedDataCache/`: generated.
- Never hand-edit `.uasset`/`.umap` (binary). Use the editor link{% if !editor_link %} (none configured){% endif %} or ask the human. Move or rename assets only in the editor.
- Every build, test and run goes through `{{ paths.uak }}` (cmd/PowerShell: `{{ paths.uak_cmd }}`): `build`, `test`, `logs --errors`, `info`.
{% if cpp %}
- UObject pointers held by a UObject/USTRUCT are `UPROPERTY()`{% if ue5 %} `TObjectPtr<T>`{% endif %} or GC frees them; `TWeakObjectPtr` observes, `TStrongObjectPtr` owns.
- `NewObject<T>(Outer)`, `SpawnActor`, `CreateDefaultSubobject` (constructors only); never `new`/`delete` a UObject. `IsValid()` before use; game thread only.
- `#include "X.generated.h"` is the last include of its header.
{% endif %}
{% if bp_only %}
{% if !modules, !targets, !plugin_project %}
- Blueprint-only: no C++{% if graph_plugin %} (AgentKit's AgentKitGraph plugin aside){% endif %}. Adding a module, Target.cs or C++ plugin converts the project: only with the human's approval.
{% else %}
- Blueprint-only: gameplay is written in Blueprints. Adding or changing C++ in `Source/` needs the human's approval.
{% endif %}
- `Is Valid` (or a validated Get) before using object references; `Accessed None` in the log is a missed check.
- Object/class variables and casts are hard references that load with the Blueprint; use soft references for big optional assets.
{% endif %}
- Never edit engine source or AgentKit managed blocks; notes go in `{{ paths.agentkit }}custom/`.

<!-- details -->
## Details
### Directory map
- `{{ project.uproject }}`: modules, enabled plugins, engine association. Edit only with confirmation (agent-safety).
{% if cpp %}
- `Source/<Module>/Public|Private/`, `<Module>.Build.cs`, `Source/*.Target.cs` (Game/Editor/Server/Client targets).
{% elif !modules, !targets, !plugin_project %}
- No `Source/`: the engine's prebuilt game binary runs this project. A `Source/` folder with a module or `*.Target.cs` makes it a C++ project (the human decides).
{% elif !modules, !targets %}
- This plugin is content-only (its `.uplugin` lists no modules). A C++ module in `Source/` makes it a code plugin (the human decides).
{% else %}
- `Source/` holds the existing C++ (the {% if modules %}modules{% if targets %} and targets{% endif %}{% else %}targets{% endif %} below). Gameplay is written in Blueprints: change that C++ only with the human's approval.
{% endif %}
- `Content/`: `.uasset`/`.umap` packages, addressed as `/Game/...`. Plugin content is `/<PluginName>/...`.
- `Config/Default*.ini` committed settings; `Config/<Platform>/` overrides. `Saved/Config` is per-user and generated.
- `Saved/Logs/{{ project.name }}.log` current log (read via `{{ paths.uak }} logs`), `Saved/Crashes/` crash reports.
{% for m in modules %}
- Module `{{ m.name }}` ({{ m.type }}): `Source/{{ m.name }}/`
{% endfor %}
{% for t in targets %}
- Target `{{ t.name }}` ({{ t.type }})
{% endfor %}

{% if cpp %}
### Object lifetime
- GC reachability flows only through `UPROPERTY` references, root set objects and `AddReferencedObjects`. A raw member pointer is invisible to GC and dangles after collection.
- Containers: `UPROPERTY() TArray<{% if ue5 %}TObjectPtr<UFoo>{% else %}UFoo*{% endif %}>`, `TMap`, `TSet` are tracked; nested containers are not reflected (wrap the inner one in a USTRUCT).
- USTRUCTs are tracked only when reachable through a `UPROPERTY` of a UObject.
- `TSharedPtr`/`TUniquePtr` are for non-UObject types only.
- Destroyed actors stay in memory until GC: `IsValid()` is false after `Destroy()`/`EndPlay`. Clear timers and unbind delegates in `EndPlay`.
- Asset references: hard (`{% if ue5 %}TObjectPtr{% else %}UObject*{% endif %}`, `TSubclassOf`) load with the owner; soft (`TSoftObjectPtr`, `TSoftClassPtr`) load on demand via the Asset Manager.

### Strings and logging
- `FName` identifiers, `FText` user-facing text, `FString` manipulation; literals in `TEXT("...")`.
- `UE_LOG(LogCategory, Verbosity, TEXT("Fmt %s"), *Str)` with a module log category (`DECLARE_LOG_CATEGORY_EXTERN` + `DEFINE_LOG_CATEGORY`).
- `check` (dev only, no side effects), `verify` (keeps the expression), `ensure` (non-fatal, reported once).
{% endif %}
{% if bp_only %}
### Object lifetime (Blueprint)
- Variables keep pointing at a destroyed actor until GC: `Is Valid` is false after `Destroy Actor`, so check it before use. Clear timers (`Clear and Invalidate Timer by Handle`) and unbind events in `Event End Play`.
- Hard references (object/class variables, cast nodes, spawn class pins) load the referenced asset whenever this Blueprint loads; check the Size Map and use soft object/class references with `Async Load Asset` for large optional content.
- Interfaces or event dispatchers instead of casting to a concrete class keep dependency chains short.

### Logging
- `Print String` is development-only output (stripped from Shipping); remove debug prints from committed graphs. The log shows `Accessed None` and Blueprint runtime errors with the asset and node name.
{% endif %}

### Asking for help
If a task requires a binary asset edit and no editor link is available, write exact steps for the human (asset path, panel, property, value) instead of guessing.
