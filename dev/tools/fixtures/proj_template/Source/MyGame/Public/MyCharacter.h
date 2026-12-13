#pragma once
#include "GameFramework/Character.h"
#include "MyCharacter.generated.h"
UCLASS()
class MYGAME_API AMyCharacter : public ACharacter {
	GENERATED_BODY()
	UPROPERTY(Replicated) float Health;
	UFUNCTION(Server, Reliable) void ServerFire();
};
