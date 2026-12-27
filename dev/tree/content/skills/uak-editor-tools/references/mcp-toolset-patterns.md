# Editor Tooling & Custom MCP Toolset Patterns

## 1. Clean `IDetailCustomization` Registration (Editor Module)
```cpp
// In FMyGameEditorModule::StartupModule():
FPropertyEditorModule& PropMod = FModuleManager::LoadModuleChecked<FPropertyEditorModule>("PropertyEditor");
PropMod.RegisterCustomClassLayout(
	AMyActor::StaticClass()->GetFName(),
	FOnGetDetailCustomizationInstance::CreateStatic(&FMyActorDetails::MakeInstance));

// In FMyGameEditorModule::ShutdownModule():
if (FModuleManager::Get().IsModuleLoaded("PropertyEditor"))
{
	FPropertyEditorModule& PropMod = FModuleManager::GetModuleChecked<FPropertyEditorModule>("PropertyEditor");
	PropMod.UnregisterCustomClassLayout(AMyActor::StaticClass()->GetFName());
}
```

## 2. `UEditorSubsystem` Callable from Python & Editor Utilities
```cpp
#pragma once
#include "CoreMinimal.h"
#include "EditorSubsystem.h"
#include "MyToolsSubsystem.generated.h"

UCLASS()
class MYGAMEEDITOR_API UMyToolsSubsystem : public UEditorSubsystem
{
	GENERATED_BODY()
public:
	UFUNCTION(BlueprintCallable, Category = "MyTools")
	FString InspectSelection() const;
};
```
Add `"EditorSubsystem"` and `"UnrealEd"` to `PrivateDependencyModuleNames` of `<Project>Editor.Build.cs` ONLY (never the Runtime module).

## 3. UE 5.8 / 5.9 Custom MCP Toolset Checklist (verify headers via `uak-api-check`)
Before writing a custom C++ or Python MCP toolset:
1. Grep `<EngineRoot>/Engine/Plugins/` for `ToolsetDefinition`, `AICallable`, `AIAccessMode`, and `AIRuntimeCallable` to confirm exact base class, header path, and metadata keys in `{{ engine.version }}`.
2. Mark read-only tools explicitly (`Read` access mode) and mutating tools as `Write` / `Execute`; wrap asset/actor mutations in `FScopedTransaction`.
3. Close the editor and run `{{ paths.uak }} build` after adding any new `UFUNCTION` (Live Coding only reloads existing function bodies).
4. After reopening the editor, run `ModelContextProtocol.RefreshTools` if needed and verify the schema with `list_toolsets` + `{{ mcp_describe }}`.
