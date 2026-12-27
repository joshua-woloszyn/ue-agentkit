# Thread-Safe UAnimInstance & Preview-Safe UAnimNotify Patterns

## 1. Thread-Safe `UAnimInstance` Split
```cpp
// Public/Animation/MyAnimInstance.h
#pragma once
#include "CoreMinimal.h"
#include "Animation/AnimInstance.h"
#include "MyAnimInstance.generated.h"

class ACharacter;
class UCharacterMovementComponent;

UCLASS()
class MYGAME_API UMyAnimInstance : public UAnimInstance
{
	GENERATED_BODY()
public:
	virtual void NativeInitializeAnimation() override;
	virtual void NativeUpdateAnimation(float DeltaSeconds) override;             // Game Thread: gather only
	virtual void NativeThreadSafeUpdateAnimation(float DeltaSeconds) override;   // Worker Thread: pure math only

protected:
	// Gathered on Game Thread (never call UObject methods on these from worker thread)
	FVector CachedVelocity = FVector::ZeroVector;
	FVector CachedAcceleration = FVector::ZeroVector;
	bool bCachedIsFalling = false;

	// Read by Anim Graph fast-path
	UPROPERTY(BlueprintReadOnly, Category = "Locomotion")
	float GroundSpeed = 0.f;

	UPROPERTY(BlueprintReadOnly, Category = "Locomotion")
	bool bShouldMove = false;

	UPROPERTY(BlueprintReadOnly, Category = "Locomotion")
	bool bIsFalling = false;

private:
	TWeakObjectPtr<ACharacter> OwnerCharacter;
	TWeakObjectPtr<UCharacterMovementComponent> MoveComp;
};

// Private/Animation/MyAnimInstance.cpp
void UMyAnimInstance::NativeInitializeAnimation()
{
	Super::NativeInitializeAnimation();
	OwnerCharacter = Cast<ACharacter>(TryGetPawnOwner());
	MoveComp = OwnerCharacter.IsValid() ? OwnerCharacter->GetCharacterMovement() : nullptr;
}

void UMyAnimInstance::NativeUpdateAnimation(float DeltaSeconds)
{
	Super::NativeUpdateAnimation(DeltaSeconds);
	if (MoveComp.IsValid())
	{
		CachedVelocity = MoveComp->Velocity;
		CachedAcceleration = MoveComp->GetCurrentAcceleration();
		bCachedIsFalling = MoveComp->IsFalling();
	}
}

void UMyAnimInstance::NativeThreadSafeUpdateAnimation(float DeltaSeconds)
{
	Super::NativeThreadSafeUpdateAnimation(DeltaSeconds);
	GroundSpeed = CachedVelocity.Size2D();
	bShouldMove = GroundSpeed > 3.f && !CachedAcceleration.IsNearlyZero();
	bIsFalling = bCachedIsFalling;
}
```

## 2. Preview-World-Safe `UAnimNotify`
```cpp
void UMyFootstepNotify::Notify(USkeletalMeshComponent* MeshComp, UAnimSequenceBase* Animation,
	const FAnimNotifyEventReference& EventReference)
{
	Super::Notify(MeshComp, Animation, EventReference);
	if (!MeshComp)
	{
		return;
	}
	UWorld* World = MeshComp->GetWorld();
	AActor* Owner = MeshComp->GetOwner();
	if (!World || !World->IsGameWorld() || !IsValid(Owner))
	{
		return; // Skip gameplay side effects in Persona / Asset Editor previews
	}
	// Trigger gameplay / audio logic safely here
}
```
