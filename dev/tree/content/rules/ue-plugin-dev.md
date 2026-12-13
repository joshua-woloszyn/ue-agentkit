---
id: ue-plugin-dev
title: Plugin development
description: "Read before editing the .uplugin, adding modules, supporting several engine versions or packaging this plugin with BuildPlugin."
requires: [plugin_project]
placement: root
applies_to: ["*.uplugin", "Source/**", "Config/**", "Resources/**"]
---
## Essentials
- This repo is a plugin (`{{ project.uproject }}`), built against {{ engine.label }}. Editing the `.uplugin` follows agent-safety; keep its formatting (tabs, key order, CRLF).
- Each module in `Modules` has `Name`, `Type` and `LoadingPhase`. Runtime code in `Runtime` modules; editor code in separate `Editor` (or `UncookedOnly` for graph nodes) modules. A runtime module must never depend on an editor module.
- Depending on another plugin's module requires listing that plugin under `Plugins` in the `.uplugin`.
- Multi-version code: `#include "Runtime/Launch/Resources/Version.h"` then `#if ENGINE_MAJOR_VERSION >= 5` / `ENGINE_MINOR_VERSION`; in Build.cs branch on `Target.Version.MajorVersion`/`MinorVersion`. Keep version branches small and in one place.
- To support UE4 and UE5 from one source, plain `UPROPERTY() UFoo*` members compile on both; `TObjectPtr` does not exist in UE4.
- Package with `{{ paths.uak }} package` (BuildPlugin under the hood). The output folder must be outside the plugin directory.
- Never commit `Binaries/` or `Intermediate/` of the plugin unless the repo deliberately ships precompiled binaries.
- Content lives under `Content/` (mount point `/<PluginName>/`) and needs `"CanContainContent": true`.

<!-- details -->
## Details
### .uplugin fields
- Identity: `FileVersion` (3), `Version` (integer, bump on every release), `VersionName`, `FriendlyName`, `Description`, `Category`, `CreatedBy`, `DocsURL`.
- Flags: `CanContainContent`, `IsBetaVersion`, `IsExperimentalVersion`, `Installed` (set by packaging), `EnabledByDefault`.
- `EngineVersion` (e.g. `"5.5.0"`): required for marketplace/Fab distribution; it pins the plugin to that engine line.
- Modules: `{ "Name": "MyPluginEditor", "Type": "Editor", "LoadingPhase": "Default" }`; platform filters are {% if ue5 %}`PlatformAllowList`/`PlatformDenyList` (UE4 used `WhitelistPlatforms`/`BlacklistPlatforms`){% else %}`WhitelistPlatforms`/`BlacklistPlatforms` (UE5 renames them `PlatformAllowList`/`PlatformDenyList`){% endif %}.
- Module types: `Runtime`, `RuntimeNoCommandlet`, `CookedOnly`, `UncookedOnly`, `DeveloperTool`, `Editor`, `EditorNoCommandlet`, `Program`, `ServerOnly`, `ClientOnly`.
- Loading phases (earliest first): `EarliestPossible`, `PostConfigInit` (needed for shader directory mappings), `PreEarlyLoadingScreen`, `PreLoadingScreen`, `PreDefault`, `Default`, `PostDefault`, `PostEngineInit`.

### Module boilerplate
- `IMPLEMENT_MODULE(FMyPluginModule, MyPlugin)` with `StartupModule`/`ShutdownModule`; `FDefaultModuleImpl` when nothing is needed.
- Export API used by other modules with `MYPLUGIN_API`; keep `Public/` headers minimal.
- Editor extensions (menus, details customizations, asset actions) register in the editor module and unregister on shutdown.

### Engine-version compatibility
```cpp
#include "Runtime/Launch/Resources/Version.h"
#if ENGINE_MAJOR_VERSION > 5 || (ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 3)
	// 5.3+ API
#else
	// older API
#endif
```
- `Misc/EngineVersionComparison.h` adds `UE_VERSION_NEWER_THAN(5, 2, 0)`/`UE_VERSION_OLDER_THAN(...)` on engines that ship it.
- Build.cs: `if (Target.Version.MajorVersion >= 5) { PrivateDependencyModuleNames.Add("..."); }`; put version-specific defines in `PublicDefinitions` only when headers need them.
- Prefer wrapping version differences in a small compat header (`MyPluginCompat.h`) over `#if` blocks across the codebase.
- Deprecated-but-present APIs: compile warnings are fine for older engines; do not break newer ones to silence them.

### Packaging and verification
- BuildPlugin (what `{{ paths.uak }} package` runs): `RunUAT BuildPlugin -Plugin="<abs path>/{{ project.uproject }}" -Package="<abs out dir>" -TargetPlatforms=Win64`; add `-StrictIncludes` to catch missing includes.
- It builds every module type for each platform in a temporary host project, so editor-only references from runtime modules fail here even if the editor build passed.
- Test each supported engine version separately; a successful build on one engine proves nothing for another.
- Ship `Resources/Icon128.png`, a `Config/FilterPlugin.ini` listing extra files to package (docs, configs), and keep `Source/` for source distributions.
