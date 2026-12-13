#pragma once
#include "MyCharacter.h"
#include "MyHero.generated.h"
UCLASS()
class MYGAME_API AMyHero : public AMyCharacter {
	GENERATED_BODY()
public:
	UPROPERTY(EditAnywhere, BlueprintReadWrite)
	int32 Armor = 5;
};
