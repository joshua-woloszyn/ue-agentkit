---
name: uak-new-class
description: "Use when adding a new C++ type or header/cpp pair - UCLASS (Actor, Component, UObject, Subsystem), USTRUCT, UENUM or UINTERFACE - to pick the module and folder, apply the right <MODULE>_API macro, order includes with generated.h last, add Build.cs dependencies, regenerate project files and build; also when renaming or moving a reflected type (CoreRedirects)."
requires: [cpp]
---
# Scaffold a reflected C++ type

Commands below use the POSIX launcher; cmd/PowerShell users run `{{ paths.uak_cmd }}` with the same arguments.
Copy-ready headers and .cpp files: `references/templates.md` next to this file.

## 1. Choose the module
Project modules (from the {% if plugin_project %}.uplugin{% else %}.uproject{% endif %}):
{% for m in modules %}
- `{{ m.name }}` ({{ m.type }}) in `{{ paths.project }}Source/{{ m.name }}/`
{% endfor %}
- If the list is empty or the type belongs to a plugin, read the `Modules` array of the .uproject or the plugin's .uplugin.
- Gameplay/runtime types go in a Runtime module. Editor-only types (details customizations, factories, editor utilities) go in an Editor module, never in a Runtime one.
- Export macro = module name in upper case + `_API`: module `MyGame` -> `MYGAME_API`. Confirm it in an existing header: `rg -n "class \w+_API" {{ paths.project }}Source/<Module>/Public`.

## 2. Name and place the files
- Prefix by kind: `A` Actor, `U` UObject/ActorComponent/Subsystem, `F` struct, `E` enum, `I` interface (plus its `U` twin). The file name drops the prefix: `AMyDoor` -> `MyDoor.h` + `MyDoor.cpp`.
- Header in `Public/` if other modules include it (the default for gameplay types), else `Private/`. The .cpp goes in `Private/`, mirroring subfolders: `Public/Doors/MyDoor.h` + `Private/Doors/MyDoor.cpp`.
- Includes are relative to the owning module's `Public/` (or `Private/` inside the module): `#include "Doors/MyDoor.h"`.
- One reflected class per header is the norm; structs and enums may share a `<Area>Types.h` header.

## 3. Header rules
1. `#pragma once`, `#include "CoreMinimal.h"`, the base-class header, other needed headers, and `#include "MyDoor.generated.h"` LAST. The generated.h name equals the header's file name.
2. `GENERATED_BODY()` as the first line of every UCLASS/USTRUCT/UINTERFACE body.
3. `<MODULE>_API` of the owning module on classes other modules use (default: add it). USTRUCT: add it when other modules call its functions. UINTERFACE: `UINTERFACE(MinimalAPI)` on the U class, `<MODULE>_API` on the I class. Never use another module's macro.
4. UENUM for Blueprints: `UENUM(BlueprintType) enum class EDoorState : uint8`.
5. UPROPERTY/UFUNCTION signatures take only reflected types: UObject pointers, USTRUCTs, UENUMs, TArray/TMap/TSet of those, FName/FString/FText, bool, uint8, int32, int64, float, double.
6. {% if ue5 %}UObject members: `UPROPERTY() TObjectPtr<UStaticMeshComponent> Mesh;` (the UE5 convention; raw pointers still compile).{% else %}UObject members: `UPROPERTY() UStaticMeshComponent* Mesh;` (TObjectPtr is UE5-only).{% endif %} A UObject pointer member without UPROPERTY can be garbage-collected under you.
7. Forward-declare pointer-only types in headers (`class UStaticMeshComponent;`) and include their headers in the .cpp.
8. Components: `CreateDefaultSubobject<T>(TEXT("Name"))` in the constructor only; defaults go in the constructor or member initializers.
9. UFUNCTION specifiers decide what you implement: BlueprintNativeEvent and Server/Client/NetMulticast RPCs -> `Name_Implementation`; `WithValidation` -> also `Name_Validate`.

## 4. Build.cs
Add the module that owns the base class or the types you use if it is missing, e.g. UUserWidget -> `UMG`, AAIController -> `AIModule`, UGameplayAbility -> `GameplayAbilities`, AFunctionalTest -> `FunctionalTesting`. AActor, UObject, UActorComponent and subsystems need only `Core`, `CoreUObject`, `Engine`. Use a Public dependency if the type appears in your Public header. More in the uak-build skill.

## 5. Generate and build
1. `{{ paths.uak }} gen-project-files` (IDE and clangd; UBT finds new files by itself).
2. New reflected types are not safe for Live Coding: close the editor (ask the human first), then `{{ paths.uak }} build --target editor`.
3. UHT errors come first and block compilation; fix the header and rebuild.

## 6. Renaming or moving an existing type
Saved assets and Blueprints reference `/Script/<Module>.<Name>`. Add a redirect in `{{ paths.project }}Config/DefaultEngine.ini` together with the rename:
```ini
[CoreRedirects]
+ClassRedirects=(OldName="/Script/MyGame.OldDoor",NewName="/Script/MyGame.MyDoor")
```
Class and struct names drop the A/U/F prefix; enums keep their E. Likewise `+StructRedirects`, `+EnumRedirects`, `+PropertyRedirects`, `+FunctionRedirects`. Keep redirects until every asset that used the old name has been resaved.

## 7. Report back
Files created (paths), module and macro used, Build.cs edits, build result.
