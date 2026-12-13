#include "MyCharacter.h"
#include "Net/UnrealNetwork.h"
#include "NativeGameplayTags.h"
#include "UObject/ConstructorHelpers.h"

UE_DEFINE_GAMEPLAY_TAG(TAG_Ability_Fire_Primary, "Ability.Fire.Primary");

void AMyCharacter::GetLifetimeReplicatedProps(TArray<FLifetimeProperty>& OutLifetimeProps) const
{
	Super::GetLifetimeReplicatedProps(OutLifetimeProps);
	DOREPLIFETIME(AMyCharacter, Health);
}

static const TCHAR* HeroClassPath = TEXT("/Game/Blueprints/BP_Hero.BP_Hero_C");
