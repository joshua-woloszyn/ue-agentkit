# C++/Blueprint Interop Patterns

## 1. Blueprint-safe `UInterface`
```cpp
// Public/InteractableInterface.h
#pragma once
#include "CoreMinimal.h"
#include "UObject/Interface.h"
#include "InteractableInterface.generated.h"

UINTERFACE(MinimalAPI, BlueprintType)
class UInteractableInterface : public UInterface
{
	GENERATED_BODY()
};

class MYGAME_API IInteractableInterface
{
	GENERATED_BODY()
public:
	UFUNCTION(BlueprintNativeEvent, BlueprintCallable, Category = "Interaction")
	void Interact(AActor* InstigatorActor);
};

// Safe call site (works for both C++ and pure-Blueprint implementers):
if (IsValid(Target) && Target->Implements<UInteractableInterface>())
{
	IInteractableInterface::Execute_Interact(Target, Caller);
}
```

## 2. `UBlueprintAsyncActionBase` latent node
```cpp
// Public/AsyncWaitReady.h
#pragma once
#include "CoreMinimal.h"
#include "Kismet/BlueprintAsyncActionBase.h"
#include "AsyncWaitReady.generated.h"

DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnAsyncReadyResult, bool, bSuccess);

UCLASS()
class MYGAME_API UAsyncWaitReady : public UBlueprintAsyncActionBase
{
	GENERATED_BODY()
public:
	UPROPERTY(BlueprintAssignable)
	FOnAsyncReadyResult OnCompleted;

	UFUNCTION(BlueprintCallable, Category = "Async", meta = (BlueprintInternalUseOnly = "true", WorldContext = "WorldContextObject"))
	static UAsyncWaitReady* WaitReady(UObject* WorldContextObject);

	virtual void Activate() override;

private:
	TWeakObjectPtr<UObject> WorldContext;
	void Finish(bool bSuccess);
};

// Private/AsyncWaitReady.cpp
UAsyncWaitReady* UAsyncWaitReady::WaitReady(UObject* WorldContextObject)
{
	UAsyncWaitReady* Node = NewObject<UAsyncWaitReady>();
	Node->WorldContext = WorldContextObject;
	Node->RegisterWithGameInstance(WorldContextObject);
	return Node;
}

void UAsyncWaitReady::Finish(bool bSuccess)
{
	OnCompleted.Broadcast(bSuccess);
	SetReadyToDestroy();
}
```

## 3. `[CoreRedirects]` during migration (`Config/DefaultEngine.ini`)
```ini
[CoreRedirects]
+ClassRedirects=(OldName="/Game/Characters/BP_Hero.BP_Hero_C",NewName="/Script/MyGame.MyHeroCharacter")
+PropertyRedirects=(OldName="/Script/MyGame.MyHeroCharacter.MaxHP",NewName="MaxHealth")
+FunctionRedirects=(OldName="/Script/MyGame.MyHeroCharacter.DoDash",NewName="TriggerDash")
```
