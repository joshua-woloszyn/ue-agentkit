# Asset Audit Editor Python Script

Save this read-only script to `{{ paths.agentkit }}.local/scratch/uak_asset_audit.py` and run it via `uak py`:

```python
import json
import unreal

ROOT = "/Game"
PREFIX = {
    "Blueprint": "BP_", "WidgetBlueprint": "WBP_", "AnimBlueprint": "ABP_",
    "StaticMesh": "SM_", "SkeletalMesh": "SK_", "Skeleton": "SKEL_", "PhysicsAsset": "PHYS_",
    "Material": "M_", "MaterialInstanceConstant": "MI_", "MaterialFunction": "MF_",
    "Texture2D": "T_", "TextureCube": "T_", "NiagaraSystem": "NS_", "NiagaraEmitter": "NE_",
    "SoundWave": "S_", "SoundCue": "SC_", "AnimSequence": "AS_", "AnimMontage": "AM_",
    "BlendSpace": "BS_", "DataTable": "DT_", "CurveFloat": "Curve_",
    "UserDefinedEnum": "E_", "UserDefinedStruct": "F_",
    "InputAction": "IA_", "InputMappingContext": "IMC_",
}
ENTRY_POINTS = ("World",)  # maps are loaded by name, never "unreferenced"


def class_name(a):
    path = getattr(a, "asset_class_path", None)  # UE 5.1+
    return str(path.asset_name) if path is not None else str(a.asset_class)


ar = unreal.AssetRegistryHelpers.get_asset_registry()
ar.search_all_assets(True)  # complete scan; matters for headless runs
rows = []
for a in ar.get_assets_by_path(ROOT, recursive=True):
    cls, name, pkg = class_name(a), str(a.asset_name), str(a.package_name)
    if cls == "ObjectRedirector":
        rows.append([pkg, cls, "redirector", "fix up redirectors"])
        continue
    want = PREFIX.get(cls)
    if want and not name.startswith(want):
        rows.append([pkg, cls, "naming", "rename to " + want + name])
    if cls not in ENTRY_POINTS:
        refs = unreal.EditorAssetLibrary.find_package_referencers_for_asset(pkg, False)
        if not refs:
            rows.append([pkg, cls, "unreferenced", "verify (section 3)"])
print(json.dumps(rows))
```
