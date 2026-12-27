---
name: uak-api-check
description: "Use before calling any Unreal C++, Blueprint or editor Python API you are not certain exists in this engine version, or after an engine or plugin update: reads the project descriptor, greps local Engine/Source and Engine/Plugins headers for exact signatures and UE_DEPRECATED notices, queries the editor Python stub via uak pystub, checks plugin maturity, and flags setup drift with uak doctor. Read-only."
roles: [director, gameplay-engineer, systems-engineer, code-reviewer]
---
# Engine-version API and project-context check (read-only)

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.

**Read-only:** never edit engine headers, `.uproject`/`.uplugin` descriptors, or setup files during this check. Refer to `{{ paths.agentkit }}rules/ue-version-notes.md` for known per-version deltas; use this skill to verify against the live engine on disk. Quick high-hallucination replacement lookup: `references/deprecated-apis.md`.

## 1. Read the project's real descriptor and engine path
1. Run `{{ paths.uak }} info` to get the configured engine root (`<EngineRoot>`), engine version (`{{ engine.version }}`), targets, and link mode.
2. Open `{{ paths.project }}{{ project.uproject }}` and check:
   - `EngineAssociation` (or `EngineVersion` in a `.uplugin`): exact version or source-build GUID;
   - `Modules` array: module names, `Type` (`Runtime`, `Editor`, `UncookedOnly`), and `LoadingPhase`;
   - `Plugins` array: which optional plugins (`EnhancedInput`, `GameplayAbilities`, `StateTree`, `CommonUI`, `PCG`, `DataValidation`, `PythonScriptPlugin`, etc.) are explicitly enabled or disabled.
3. Check `{{ paths.uak }} doctor` if anything disagrees with `{{ paths.agentkit }}project.json` (engine changed, new plugins, missing stubs, or stale setup). Report setup drift to the Director or human; do not re-run setup yourself.

## 2. Verify C++ symbols and deprecations in local engine headers
Never guess a header path, method signature, enum spelling, or module dependency across UE 5.x releases. Search `<EngineRoot>/Engine/Source` and `<EngineRoot>/Engine/Plugins` directly:
```bash
E="<EngineRoot>/Engine"
rg -n "class\s+\w*_API\s+U<ClassName>\b|struct\s+\w*_API\s+F<StructName>\b" "$E/Source" "$E/Plugins" -g "*.h"
rg -n "\b<MethodOrEnumName>\b" "$E/Source" "$E/Plugins" -g "*.h"
rg -n -B1 -A2 "UE_DEPRECATED\(" "$E/Source" "$E/Plugins" -g "*.h" | rg "<SymbolName>"
```
Confirm four facts from the header before writing code:
- **Exact include path:** relative to the owning module's `Public/` or `Classes/` folder, plus the `<Module>.Build.cs` name to add to `PublicDependencyModuleNames` or `PrivateDependencyModuleNames`.
- **Exact signature:** constness, parameter types (`FVector` double vs `FVector3f`, `TObjectPtr<T>`, `FTopLevelAssetPath`), return type, and virtual override specifiers.
- **Deprecation macro:** if `UE_DEPRECATED(5.x, "...")` sits above the symbol, follow the replacement named in its message.
- **Plugin maturity:** for engine plugins (`StateTree`, `GameplayCameras`, `Mover`, `Iris`, `ModelContextProtocol`, etc.), read the plugin's `.uplugin` and check `IsBetaVersion` and `IsExperimentalVersion` before recommending or depending on it.

## 3. Verify editor Python APIs without touching `Intermediate/`
Agents must not read `Intermediate/` directly. Use the sanctioned stub search:
```bash
{{ paths.uak }} pystub "<ClassOrMethodPattern>"
{{ paths.uak }} pystub "class EditorActorSubsystem|get_all_level_actors" --max 40
```
- If `uak pystub` reports `no Python stub file`, ask the human to enable **Edit > Project Settings > Plugins > Python > Developer Mode** and restart the editor once so Unreal generates `Intermediate/PythonStub/unreal.py`.
{% if native_mcp, engine>=5.9 %}
- With the UE 5.9 native editor link running, `PythonScriptingTools` also offers `search_symbols`, `get_symbol`, and `grep_stubs` without needing the stub file on disk.
{% endif %}
- When writing scripts that must work across versions, feature-detect at runtime (`hasattr(unreal, "BlueprintGraphEditor")`, `getattr(asset_data, "asset_class_path", None)`) rather than assuming a version string.

## 4. Verify and report
- List the exact header path (or `uak pystub` match), verified symbol signature, owning module, and any deprecation or beta/experimental status found.
- If `uak doctor` flagged engine or plugin drift, include that finding so the Director or human can re-run setup (`{{ paths.agentkit }}agentkit.cmd` or `{{ paths.agentkit }}agentkit`).
- After applying any verified API change, confirm with {% if cpp %}`{{ paths.uak }} build` and `{{ paths.uak }} test`{% else %}Blueprint compile and `{{ paths.uak }} test`{% endif %}.
