---
name: uak-plugin-build
description: "Use when building, packaging or releasing the Unreal plugin in this repository - RunUAT BuildPlugin through uak package or per engine install, targeting several engine versions from one source tree, fixing errors that appear only in BuildPlugin or on another engine version, and checking .uplugin hygiene (module types, loading phases, platform lists, plugin dependencies, versions) before distribution or a Fab/Marketplace submission."
requires: [plugin_project]
---
# Build and package the plugin {{ project.name }}

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

## 1. Package with the configured engine ({{ engine.label }})
```
{{ paths.uak }} package --platform Win64 --archive ../Builds/{{ project.name }}-{{ engine.major }}.{{ engine.minor }}
```
- For plugin repos `uak package` runs UAT BuildPlugin: it compiles the plugin inside a temporary host project for editor and game targets, then writes a distributable copy (descriptor, Source, Binaries, Content, Resources) to the archive folder.
- Keep the output folder outside the plugin folder; nested output confuses later builds and packaging.
- BuildPlugin permanently deletes everything already in the output folder before it builds (also when you call RunUAT yourself), so give every package its own folder. `uak package` refuses a folder that holds anything but an earlier package of this plugin; `--force` lets BuildPlugin empty it anyway.
- `{{ paths.uak }} build` runs the same BuildPlugin into a new temporary folder and deletes it afterwards: a compile check that keeps nothing.
- A clean BuildPlugin run is the real "it compiles" check: it catches missing includes and dependencies that a dev project hides.

## 2. Several engine versions
`uak` drives one engine. For each additional engine, call UAT from that install (launcher installs usually live in `C:/Program Files/Epic Games/UE_<version>`):
```
"<EngineRoot>/Engine/Build/BatchFiles/RunUAT.bat" BuildPlugin -Plugin="<abs path>/{{ project.name }}.uplugin" -Package="<abs path>/Builds/{{ project.name }}-5.4" -TargetPlatforms=Win64
```
- Mac/Linux hosts: `RunUAT.sh`. More platforms: `-TargetPlatforms=Win64+Linux` (each needs its SDK/toolchain).
- `-StrictIncludes` builds without PCH/unity to expose missing includes (slower; use it before releases).
- Build one engine at a time. Each engine expects its own compiler versions (an old engine may reject a newer MSVC); `{{ paths.uak }} doctor` checks only the configured engine.
- Keep one source tree and gate API differences:
```cpp
#include "Runtime/Launch/Resources/Version.h"
#if ENGINE_MAJOR_VERSION > 5 || (ENGINE_MAJOR_VERSION == 5 && ENGINE_MINOR_VERSION >= 3)
    // 5.3+ API
#else
    // older API
#endif
```
  In Build.cs, recent engines expose `Target.Version.MajorVersion` / `MinorVersion` for version-specific dependencies.
- Ship one package per engine version and record which versions passed.

## 3. .uplugin hygiene
```json
{
	"FileVersion": 3,
	"Version": 4,
	"VersionName": "1.3.0",
	"FriendlyName": "{{ project.name }}",
	"Description": "...",
	"Category": "...",
	"CreatedBy": "...",
	"EngineVersion": "{{ engine.major }}.{{ engine.minor }}.0",
	"CanContainContent": false,
	"Modules": [
		{
			"Name": "{{ project.name }}",
			"Type": "Runtime",
			"LoadingPhase": "Default",
			"{% if ue4 %}WhitelistPlatforms{% else %}PlatformAllowList{% endif %}": ["Win64", "Mac", "Linux"]
		},
		{
			"Name": "{{ project.name }}Editor",
			"Type": "Editor",
			"LoadingPhase": "Default"
		}
	],
	"Plugins": [
		{ "Name": "GameplayAbilities", "Enabled": true }
	]
}
```
- `Version` (integer) goes up every release; `VersionName` is for humans.
- `EngineVersion`: set it in each packaged copy to the engine it was built for; a mismatch makes the engine warn or prompt the user.
- Module `Type`: `Runtime` for game code; `Editor` for anything that uses UnrealEd or editor APIs; `UncookedOnly` for editor-time code that uncooked runtime builds also load (e.g. Blueprint nodes). Runtime modules must never depend on Editor modules.
- `LoadingPhase`: `Default` unless the module must load earlier (`PostConfigInit`, `PreDefault`) or later (`PostEngineInit`, e.g. editor UI extensions).
- Platform lists: UE4 uses `WhitelistPlatforms`/`BlacklistPlatforms`; UE5 renamed them `PlatformAllowList`/`PlatformDenyList`. If one descriptor serves both, check that each engine honors the key you use.
- `Plugins` lists every plugin whose modules your Build.cs files depend on (recent engines warn otherwise, and packaged projects can fail to load the plugin).
- `CanContainContent` is true only when a `Content/` folder ships.
- Source you distribute contains no `Binaries/`, `Intermediate/`, `Saved/` or IDE folders; BuildPlugin output adds Binaries for the built platforms.
- Fill FriendlyName, Description, Category, CreatedBy, DocsURL and SupportURL; follow the store's current technical requirements, which change over time.
- Each Build.cs sets `PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;` and lists only dependencies it uses.

## 4. Triage
| Error | Fix |
|---|---|
| Plugin not found / descriptor fails to load | `-Plugin` must be the absolute path of the .uplugin; the JSON must parse (no trailing commas) |
| Missing include or undeclared identifier only in BuildPlugin | Add the explicit include (the dev project's unity/PCH build hid it) |
| `Unable to instantiate module 'UnrealEd' ... non-editor targets` | A Runtime module depends on editor modules: move that code to the Editor module |
| `does not list plugin 'X' as a dependency` | Add X under "Plugins" |
| API errors on one engine version only | Version macros (section 2), or drop that version |
| Compiler or SDK not found / unsupported | Install the toolchain that engine version expects (see its release notes) |
| Link errors on one platform only | Platform SDK missing, or exclude the platform in the module's platform list |

## 5. Verify and report
- Install the packaged output into a clean test project's `Plugins/` folder, open it, and confirm the plugin loads and its tests pass (uak-test skill with the plugin's test prefix).
- Report: engine versions and platforms built, output paths, remaining warnings, and descriptor changes.
