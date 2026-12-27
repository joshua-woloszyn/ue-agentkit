# Primary Data Asset, Async Loading & Asset Manager Config

## 1. `UPrimaryDataAsset` with Asset Bundles
```cpp
// Public/Data/MyItemData.h
#pragma once
#include "CoreMinimal.h"
#include "Engine/DataAsset.h"
#include "MyItemData.generated.h"

class UTexture2D;
class UStaticMesh;

UCLASS(BlueprintType)
class MYGAME_API UMyItemData : public UPrimaryDataAsset
{
	GENERATED_BODY()
public:
	static const FPrimaryAssetType PrimaryType;

	virtual FPrimaryAssetId GetPrimaryAssetId() const override
	{
		return FPrimaryAssetId(PrimaryType, GetFName());
	}

	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "Item")
	FText DisplayName;

	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "Item", meta = (AssetBundles = "UI"))
	TSoftObjectPtr<UTexture2D> Icon;

	UPROPERTY(EditDefaultsOnly, BlueprintReadOnly, Category = "Item", meta = (AssetBundles = "Equipped"))
	TSoftObjectPtr<UStaticMesh> WorldMesh;
};
// Private/Data/MyItemData.cpp:
// const FPrimaryAssetType UMyItemData::PrimaryType(TEXT("MyItem"));
```

## 2. Safe `FStreamableManager` async load
```cpp
void UMyInventoryComponent::LoadItemMeshAsync(const TSoftObjectPtr<UStaticMesh>& MeshPtr)
{
	if (MeshPtr.IsNull())
	{
		return;
	}
	if (UStaticMesh* AlreadyLoaded = MeshPtr.Get())
	{
		HandleMeshReady(AlreadyLoaded);
		return;
	}
	ActiveHandle = UAssetManager::GetStreamableManager().RequestAsyncLoad(
		MeshPtr.ToSoftObjectPath(),
		FStreamableDelegate::CreateWeakLambda(this, [this, MeshPtr]()
		{
			if (UStaticMesh* Loaded = MeshPtr.Get())
			{
				HandleMeshReady(Loaded);
			}
		}));
}
```
Keep `TSharedPtr<FStreamableHandle> ActiveHandle;` on the owner while the loaded asset must stay resident, and reset it in `EndPlay`.

## 3. `Config/DefaultGame.ini` Asset Manager scan rule
```ini
[/Script/Engine.AssetManagerSettings]
+PrimaryAssetTypesToScan=(PrimaryAssetType="MyItem",AssetBaseClass=/Script/MyGame.MyItemData,bHasBlueprintClasses=False,bIsEditorOnly=False,Directories=((Path="/Game/Data/Items")),SpecificAssets=,Rules=(Priority=-1,ChunkId=-1,bApplyRecursively=True,CookRule=AlwaysCook))
```
Set `bHasBlueprintClasses=True` if designers create Blueprint subclasses of `UMyItemData` instead of Data Asset instances.
