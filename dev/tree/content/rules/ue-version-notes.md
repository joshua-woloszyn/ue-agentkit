---
id: ue-version-notes
title: Engine version notes
description: "Read before using an API you are not sure exists in this engine version: UE4 vs UE5 differences, per-version changes and deprecations agents get wrong."
placement: root
applies_to: ["Source/**", "Plugins/**/Source/**", "Config/**"]
---
## Essentials
{% if bp_only %}
- Target engine: {{ engine.version }}. Use only nodes, classes and settings that exist in it; when unsure, search the editor or grep the engine's `Engine/Source` and `Engine/Plugins` headers (nodes use display names).
{% if ue4 %}
- UE4: `UE4Editor`/`UE4Editor-Cmd` binaries, float world positions, legacy input unless the Enhanced Input plugin is enabled, PhysX by default.
{% else %}
- UE5: `UnrealEditor` binaries; world positions are double precision (Large World Coordinates). Deprecated nodes warn when the Blueprint compiles: replace them as the warning says.
{% endif %}
{% else %}
- Target engine: {{ engine.version }}. Use only APIs that exist in it; when unsure, grep the engine's `Engine/Source` and `Engine/Plugins` headers before writing the call.
{% if ue4 %}
- UE4: no `TObjectPtr` (raw `UPROPERTY() UFoo*`), `FVector` is float, `UE4Editor`/`UE4Editor-Cmd` binaries, `FTicker`, legacy input unless the Enhanced Input plugin is enabled, PhysX by default.
{% else %}
- UE5: `UPROPERTY()` members are `TObjectPtr<T>` (raw pointers stay fine for parameters and locals); `FVector` is double (LWC), use `FVector3f` for float data; `UnrealEditor` binaries.
- `IsValid()`/`MarkAsGarbage()` replace `IsPendingKill()`/`MarkPendingKill()`; `FTSTicker` replaces `FTicker`; editor subsystems replace `EditorLevelLibrary`.
{% endif %}
{% endif %}
{% if engine>=5.1 %}
- Enhanced Input is the default (5.1+); legacy action/axis mappings are deprecated.{% if cpp %} `ANY_PACKAGE` is deprecated (later removed): use `FindFirstObject<T>()` or full paths.{% endif %}
{% endif %}
{% if engine>=5.5 %}
{% if bp_only %}
- 5.5: no `NonInstanced` abilities (use `Instanced Per Actor`).
{% else %}
- 5.5: `SetNetUpdateFrequency()` (direct access deprecated), `UGameplayAbility::GetAssetTags()`, `EAutomationTestFlags_ApplicationContextMask`, no `NonInstanced` abilities.
{% endif %}
{% endif %}
{% if engine>=5.8 %}
- 5.8: Epic's `ModelContextProtocol` editor plugin (experimental, off by default) gives agents native editor tools. Iris is still opt-in (`net.Iris.UseIrisReplication=1`).
{% endif %}
{% if engine>=5.9 %}
{% if engine_beyond %}
- This project's engine ({{ engine.label }}) is newer than UE 5.9, the newest engine this text describes: what the lines below say about UE 5.9 may be wrong here. Trust what the editor itself lists.
{% endif %}
- UE 5.9 is a preview, and this AgentKit (its version number, {{ generator.version }}, is not an engine version) was checked on engines up to UE 5.8. What it says about UE 5.9 comes from Epic's preview documentation and was not tried in a 5.9 editor: the Unreal MCP plugin{% if !native_mcp %} (Epic's own server, not this project's editor link){% endif %} is on by default and its server starts with the editor; its tools are `list_toolsets`, `describe_toolsets`, `describe_tools` and `call_tool` (`describe_toolset` is gone); `execute_python` (`PythonScriptingTools`) runs editor Python. Check such a step in the editor before you rely on it.
{% endif %}
- Mover and Network Prediction are experimental/beta: do not adopt them unless the project already uses them.

<!-- details -->
## Details
{% if cpp %}
### Deprecations agents commonly get wrong (all supported versions)
- `AActor::Role`/`RemoteRole`/`Instigator` members: use `GetLocalRole()`, `GetRemoteRole()`, `GetInstigator()`; set `bReplicates` via `SetReplicates()` outside constructors.
- `UProperty`/`UStructProperty` are `FProperty`/`FStructProperty` (4.25+); `FindField` is `FindFProperty`.
- `FStringAssetReference` is `FSoftObjectPath`; `UNavigationSystem` is `UNavigationSystemV1`.
- `UGameplayStatics::GetPlayerController(this, 0)` is not "the local player" in multiplayer or split-screen.
- Sync loads (`LoadObject`, `StaticLoadObject`) on gameplay paths: use `FStreamableManager` async loads.

{% else %}
### Blueprint pitfalls across versions
- `Get Player Controller` with index 0 is not "the local player" in multiplayer or split-screen.
- Loading soft references synchronously on gameplay paths hitches: use `Async Load Asset`/`Async Load Class Asset`.

{% endif %}
### UE4 (4.26, 4.27)
- {% if cpp %}C++14 by default; {% endif %}Chaos physics requires an engine built with it (PhysX is the default).
- Enhanced Input exists as a plugin (opt-in). Live Coding (Ctrl+Alt+F11) exists but is off by default; Hot Reload is unsafe.
- `EditorLevelLibrary`/`EditorAssetLibrary` need the Editor Scripting Utilities plugin.
- `.uplugin` uses `WhitelistPlatforms`/`BlacklistPlatforms`.
{% if ue5 %}

### UE5 changes by version
- 5.0: {% if cpp %}`TObjectPtr`, {% endif %}Large World Coordinates, {% if cpp %}`MarkAsGarbage`, `FTSTicker`, `UE::Tasks`, {% endif %}editor subsystems (`EditorActorSubsystem`, `LevelEditorSubsystem`), `.uplugin` `PlatformAllowList`/`PlatformDenyList`, World Partition, Lumen, Nanite, MetaSounds, StateTree and Mass (early).
{% endif %}
{% if engine>=5.1 %}
- 5.1: Enhanced Input default; `UInputSettings` action/axis mappings deprecated; {% if cpp %}`ANY_PACKAGE` deprecated; asset registry moved to `FTopLevelAssetPath` (`FAssetData::AssetClassPath`, `GetObjectPathString()`, `FARFilter::ClassPaths`){% else %}asset registry class names became class paths (`FTopLevelAssetPath`){% endif %}; `RemoveFromViewport` deprecated (use `RemoveFromParent`); registered replicated subobject lists; MVVM plugin (beta).
{% endif %}
{% if engine>=5.2 %}
- 5.2: `IWYUSupport` replaces `bEnforceIWYU`; PCG framework appears (experimental).
{% endif %}
{% if engine>=5.3 %}
- 5.3: {% if cpp %}C++20 is the default standard; {% endif %}Gameplay Effects configured through GE components; `UPlayerMappableInputConfig` deprecated for `UEnhancedInputUserSettings`; `UDataLayerManager` replaces `UDataLayerSubsystem` runtime calls.
{% endif %}
{% if engine>=5.4 %}
- 5.4: Motion Matching (PoseSearch) for production use; Mover plugin introduced as experimental.
{% endif %}
{% if engine>=5.5 %}
- 5.5: {% if cpp %}`EAutomationTestFlags` is an `enum class`; `AActor` net update frequency accessors; {% endif %}{% if cpp %}`UGameplayAbility::AbilityTags` deprecated for `GetAssetTags()`/`SetAssetTags()`{% else %}a Gameplay Ability's `AbilityTags` default is now shown as Asset Tags{% endif %}; `NonInstanced` ability instancing removed.
{% endif %}
{% if engine>=5.8 %}
- 5.8: native editor MCP (`ModelContextProtocol` plugin plus `Toolsets/*`, HTTP, server key `unreal-mcp`); `ANY_PACKAGE` is gone. Iris is the recommended direction for new multiplayer projects, but it remains opt-in (`net.Iris.UseIrisReplication`, default 0) and the shipped Iris plugin is still marked Beta: confirm in the 5.8 release notes before migrating an existing project.
{% endif %}
{% if engine>=5.9 %}
- 5.9 (preview; from Epic's documentation, not tried in an editor by this kit): Unreal MCP{% if !native_mcp %}, Epic's own server (not this project's editor link{% if bridge %}, which is AgentKitBridge{% endif %}),{% endif %} is enabled by default and its server starts with the editor (Auto Start Server on; settings under {{ mcp_prefs }}, and a new project-level settings page). With tool search on, the server lists four tools (`list_toolsets`, `describe_toolsets`, `describe_tools`, `call_tool`); toolset names are qualified (`<Plugin>.<Class>`), and each tool has an access mode (Read, Write or Execute). `PythonScriptingTools` runs editor Python (`execute_python`); `ExitEditor` closes the editor (agents never call it). A commandlet does not start the MCP server by itself. New toolsets cover Blueprints, editor actions, files, console, scene capture and more: Epic's notes name areas, not tool names, so list them.
- 5.9: the Unreal Assistant panel can run an external agent (Claude Code, Codex, Cursor, OpenCode or a custom command) inside the editor and connects it to this editor's MCP server. Epic does not say which folder such an agent starts in, so it may load this project's instruction files and hooks or not: if your session start did not show the hooks line your instructions describe, say so to the human before you change anything. Preview builds are not meant for production projects.
{% endif %}

### How to check
- Deprecations: search the header for `UE_DEPRECATED(5.x, "...")`; the message names the replacement.{% if bp_only %} In Blueprint, deprecated nodes warn on compile.{% endif %}
- Plugin maturity: the `.uplugin` keys `IsBetaVersion`/`IsExperimentalVersion`.
{% if cpp %}
- Version in code: `ENGINE_MAJOR_VERSION`/`ENGINE_MINOR_VERSION` (`Runtime/Launch/Resources/Version.h`) or `UE_VERSION_OLDER_THAN(5, 3, 0)` (`Misc/EngineVersionComparison.h`).
{% endif %}
