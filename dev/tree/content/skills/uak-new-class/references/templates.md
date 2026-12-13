# C++ type templates

Replace `MYMODULE_API` with the owning module's macro (module name in upper case + `_API`) and rename the types. File names drop the type prefix (`AMyDoor` -> `MyDoor.h`), and each `X.generated.h` include matches its header's file name.
{% if ue5 %}
This project is UE5: prefer `TObjectPtr<T>` for UPROPERTY object members (e.g. `TObjectPtr<UStaticMeshComponent> Mesh;`); the raw pointers below still compile.
{% else %}
This project is UE4: keep raw `T*` UPROPERTY members as below (`TObjectPtr` is UE5-only).
{% endif %}

{% raw %}
## Actor
```cpp
// Public/Doors/MyDoor.h
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "MyDoor.generated.h"

class UStaticMeshComponent;

UCLASS()
class MYMODULE_API AMyDoor : public AActor
{
	GENERATED_BODY()

public:
	AMyDoor();

protected:
	virtual void BeginPlay() override;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Door")
	UStaticMeshComponent* Mesh = nullptr;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Door")
	float OpenSpeed = 90.f;
};
```
```cpp
// Private/Doors/MyDoor.cpp
#include "Doors/MyDoor.h"
#include "Components/StaticMeshComponent.h"

AMyDoor::AMyDoor()
{
	PrimaryActorTick.bCanEverTick = false;
	Mesh = CreateDefaultSubobject<UStaticMeshComponent>(TEXT("Mesh"));
	SetRootComponent(Mesh);
}

void AMyDoor::BeginPlay()
{
	Super::BeginPlay();
}
```

## Actor component
```cpp
// Public/MyHealthComponent.h
#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "MyHealthComponent.generated.h"

DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnHealthChanged, float, NewHealth);

UCLASS(ClassGroup = (Custom), meta = (BlueprintSpawnableComponent))
class MYMODULE_API UMyHealthComponent : public UActorComponent
{
	GENERATED_BODY()

public:
	UMyHealthComponent();

	UFUNCTION(BlueprintCallable, Category = "Health")
	void ApplyDelta(float Delta);

	UPROPERTY(BlueprintAssignable, Category = "Health")
	FOnHealthChanged OnHealthChanged;

protected:
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "Health")
	float Health = 100.f;
};
```
```cpp
// Private/MyHealthComponent.cpp
#include "MyHealthComponent.h"

UMyHealthComponent::UMyHealthComponent()
{
	PrimaryComponentTick.bCanEverTick = false;
}

void UMyHealthComponent::ApplyDelta(float Delta)
{
	Health = FMath::Max(0.f, Health + Delta);
	OnHealthChanged.Broadcast(Health);
}
```

## Plain UObject
```cpp
// Public/MyItem.h
#pragma once

#include "CoreMinimal.h"
#include "UObject/Object.h"
#include "MyItem.generated.h"

UCLASS(BlueprintType)
class MYMODULE_API UMyItem : public UObject
{
	GENERATED_BODY()

public:
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Item")
	FName ItemId;
};

// Create with NewObject<UMyItem>(Outer); keep it alive through a UPROPERTY reference.
```

## Game instance subsystem
```cpp
// Public/MySaveSubsystem.h
#pragma once

#include "CoreMinimal.h"
#include "Subsystems/GameInstanceSubsystem.h"
#include "MySaveSubsystem.generated.h"

UCLASS()
class MYMODULE_API UMySaveSubsystem : public UGameInstanceSubsystem
{
	GENERATED_BODY()

public:
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;
	virtual void Deinitialize() override;
};

// Access: GetGameInstance()->GetSubsystem<UMySaveSubsystem>()
```
```cpp
// Private/MySaveSubsystem.cpp
#include "MySaveSubsystem.h"

void UMySaveSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
}

void UMySaveSubsystem::Deinitialize()
{
	Super::Deinitialize();
}
```

## USTRUCT and UENUM
```cpp
// Public/DoorTypes.h
#pragma once

#include "CoreMinimal.h"
#include "DoorTypes.generated.h"

UENUM(BlueprintType)
enum class EDoorState : uint8
{
	Closed,
	Opening,
	Open UMETA(DisplayName = "Fully Open")
};

USTRUCT(BlueprintType)
struct MYMODULE_API FDoorConfig
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Door")
	float OpenAngle = 90.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Door")
	EDoorState InitialState = EDoorState::Closed;
};
```

## UINTERFACE
```cpp
// Public/Interactable.h
#pragma once

#include "CoreMinimal.h"
#include "UObject/Interface.h"
#include "Interactable.generated.h"

UINTERFACE(MinimalAPI, Blueprintable)
class UInteractable : public UInterface
{
	GENERATED_BODY()
};

class MYMODULE_API IInteractable
{
	GENERATED_BODY()

public:
	UFUNCTION(BlueprintNativeEvent, BlueprintCallable, Category = "Interaction")
	void Interact(AActor* InstigatorActor);
};
```
Implement and call it:
```cpp
// Implementer header: class AMyDoor : public AActor, public IInteractable
virtual void Interact_Implementation(AActor* InstigatorActor) override;

// Caller (works for C++ and Blueprint implementers)
if (Target && Target->Implements<UInteractable>())
{
	IInteractable::Execute_Interact(Target, InstigatorActor);
}
```
The editor's New C++ Class wizard also creates a near-empty `Private/Interactable.cpp` (just `#include "Interactable.h"`); keep one if you add default implementations.
{% endraw %}
