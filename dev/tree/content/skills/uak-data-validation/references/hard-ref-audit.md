# Hard-Reference Bloat Audit Script & UEditorValidatorBase Template

## 1. Transitive hard-reference closure script (read-only)
Save as `{{ paths.agentkit }}.local/scratch/hard_ref_audit.py` and run with `{{ paths.uak }} py {{ paths.agentkit }}.local/scratch/hard_ref_audit.py --headless` (editor closed){% if bridge %} or `--live`{% endif %}.

{% raw %}
```python
import os
import unreal

ROOT = "/Game"
TOP_N = 25

ar = unreal.AssetRegistryHelpers.get_asset_registry()
ar.search_all_assets(True)
opts = unreal.AssetRegistryDependencyOptions(
    include_soft_package_references=False,
    include_hard_package_references=True,
    include_searchable_names=False,
    include_soft_management_references=False,
    include_hard_management_references=False,
)

assets = ar.get_assets_by_path(ROOT, recursive=True)
pkg_size = {}
pkg_class = {}
for a in assets:
    pkg = str(a.package_name)
    path = getattr(a, "asset_class_path", None)
    pkg_class[pkg] = str(path.asset_name) if path is not None else str(a.asset_class)
    if pkg not in pkg_size:
        disk = unreal.SystemLibrary.convert_to_absolute_path(
            unreal.Paths.project_content_dir() + pkg[len("/Game/"):] + ".uasset"
        ) if pkg.startswith("/Game/") else ""
        pkg_size[pkg] = os.path.getsize(disk) if disk and os.path.isfile(disk) else 0

deps_cache = {}
def hard_deps(pkg):
    if pkg not in deps_cache:
        raw = ar.get_dependencies(pkg, opts) or []
        deps_cache[pkg] = [str(d) for d in raw if str(d).startswith("/Game/")]
    return deps_cache[pkg]

def closure(start):
    seen, stack = set(), [start]
    while stack:
        cur = stack.pop()
        for d in hard_deps(cur):
            if d not in seen and d != start:
                seen.add(d)
                stack.append(d)
    return seen

rows = []
for pkg, cls in pkg_class.items():
    if cls in ("Blueprint", "WidgetBlueprint", "AnimBlueprint", "DataTable", "DataAsset"):
        c = closure(pkg)
        mb = sum(pkg_size.get(d, 0) for d in c) / (1024.0 * 1024.0)
        rows.append((mb, len(c), cls, pkg))

rows.sort(reverse=True)
for mb, count, cls, pkg in rows[:TOP_N]:
    print(f"{mb:7.1f} MB | {count:4d} hard deps | {cls:16s} | {pkg}")
```
{% endraw %}

## 2. Minimal C++ `UEditorValidatorBase` (Editor module only)
Put in `Source/<Project>Editor/Public/MyAssetValidator.h` and `Private/MyAssetValidator.cpp` (`PrivateDependencyModuleNames`: `"DataValidation"`):

```cpp
// MyAssetValidator.h
#pragma once
#include "CoreMinimal.h"
#include "EditorValidatorBase.h"
#include "MyAssetValidator.generated.h"

UCLASS()
class UMyAssetValidator : public UEditorValidatorBase
{
	GENERATED_BODY()
protected:
	virtual bool CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InObject,
		FDataValidationContext& InContext) const override;
	virtual EDataValidationResult ValidateLoadedAsset_Implementation(const FAssetData& InAssetData,
		UObject* InAsset, FDataValidationContext& Context) override;
};
```
Confirm exact `CanValidateAsset_Implementation` / `ValidateLoadedAsset_Implementation` signatures in `<EngineRoot>/Engine/Plugins/Editor/DataValidation` (`uak-api-check`), as older UE5 versions use the 1-arg `UObject*` overload.
