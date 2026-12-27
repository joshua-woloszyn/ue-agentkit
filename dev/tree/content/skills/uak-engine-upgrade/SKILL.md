---
name: uak-engine-upgrade
description: "Use when upgrading an Unreal project or plugin to a newer engine version (e.g., UE 5.4 to 5.8): pre-upgrade backup and VCS safety, updating EngineAssociation and Target.cs BuildSettings/IncludeOrderVersion, sweeping UE_DEPRECATED warnings against target headers, recompiling C++ and Blueprints, running Data Validation and cook smoke tests, and refreshing UE AgentKit setup."
roles: [build-tools-engineer, systems-engineer, director]
---
# Engine version upgrade and deprecation migration

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

Per-version deltas live in `{{ paths.agentkit }}rules/ue-version-notes.md`; do not guess target APIs — verify every uncertain symbol against the new engine's headers using `uak-api-check`.

## 1. Pre-upgrade safety (before touching any file)
1. Confirm the workspace is clean in version control (commit, shelve, or create a dedicated upgrade branch/changelist with human approval).
2. Ask the human to save and close any running Unreal Editor instance.
3. Snapshot key descriptor/build/config files before editing (`{{ paths.uak }} backup {{ paths.project }}{{ project.uproject }}`, `Source/*.Target.cs`, `Config/DefaultEngine.ini`).
4. Confirm the target engine is installed and note its exact `<NewEngineRoot>` and version string.

## 2. Update descriptors and build settings
1. **Descriptor (`{{ paths.project }}{{ project.uproject }}`{% if !plugin_project %} and project `Plugins/*/*.uplugin`{% endif %}):**
   - Update `EngineAssociation` (game `.uproject`) or `EngineVersion` (plugin `.uplugin`) to the target engine version (e.g. `"5.8"` or the source build's association). Confirm `.uproject`/`.uplugin` edits with the human per `agent-safety.md`.
   - Check enabled plugins in `Plugins`: verify each engine/third-party plugin still exists in `<NewEngineRoot>/Engine/Plugins` and check `IsBetaVersion`/`IsExperimentalVersion` changes.
{% if cpp %}
2. **Targets (`{{ paths.project }}Source/*.Target.cs`):**
   - Check `<NewEngineRoot>/Engine/Source/Programs/UnrealBuildTool/Configuration/TargetRules.cs` (`uak-api-check`) for the latest `BuildSettingsVersion` (e.g. `V5`, `V6`) and `EngineIncludeOrderVersion` (e.g. `Unreal5_5`..`Unreal5_8`).
   - Update `DefaultBuildSettings` and `IncludeOrderVersion` consistently across Game, Editor, Server, and Client targets.
3. **Regenerate project files:** run `{{ paths.uak }} gen-project-files` (or point setup at the new engine first if `uak` still targets the old engine).
{% endif %}

## 3. Sweep deprecations, removed APIs and C++ compilation
{% if cpp %}
1. Run a clean build (`{{ paths.uak }} build`) and capture every compile error and `C4996` / `UE_DEPRECATED` warning.
2. Fix module splits/renames in `*.Build.cs` first (grep `<NewEngineRoot>/Engine/Source` for missing header owners via `uak-api-check`).
3. Replace removed and deprecated APIs systematically — never silence `UE_DEPRECATED` warnings by disabling deprecation warnings globally.
4. Re-run `{{ paths.uak }} build` until there are zero errors and zero new project deprecation warnings.
{% else %}
1. If the project has third-party or project C++ plugins, rebuild or update them for the target engine version before opening Blueprints.
{% endif %}

## 4. Validate Blueprints, assets and cook
1. **Compile all Blueprints:** with the editor closed, run `<NewEngineRoot>/Engine/Binaries/<Platform>/UnrealEditor-Cmd <Project>.uproject -run=CompileAllBlueprints -unattended -nopause -nosplash -nullrhi` (or compile through the editor) and fix any deprecated node warnings or broken pins.
2. {% if !plugin_project %}**Data Validation & references:** run `{{ paths.uak }} check assets` (`-run=DataValidation`) and `{{ paths.uak }} check refs` (`uak-data-validation`).{% else %}**Plugin validation:** build and package the plugin with `{{ paths.uak }} build` and `{{ paths.uak }} package` (`BuildPlugin`) and verify in a host game project with `-run=DataValidation`.{% endif %}
3. **Tests:** run `{{ paths.uak }} test` (confirm >0 tests execute and pass).
4. **Cook smoke test:** run a quick cook/package validation (`{{ paths.uak }} package` with human approval) to catch editor-only dependencies, missing primary assets, or shader compilation errors that editor startup hides.

## 5. Refresh UE AgentKit setup (mandatory final step)
Ask the human to re-run UE AgentKit setup (`{{ paths.agentkit }}agentkit.cmd` or `{{ paths.agentkit }}agentkit`) pointing at the new engine so `AgentKit/project.json`, `ue-version-notes.md`, MCP link settings (e.g. UE 5.8/5.9 native MCP), and engine paths stay accurate. Then run `{{ paths.uak }} doctor`{% if graph_plugin %} and `{{ paths.uak }} graph-selftest` (editor closed){% endif %} to confirm zero drift.
