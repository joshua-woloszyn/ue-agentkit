# GAS Boilerplate and UE 5.3–5.5 Migration Reference

## 1. PlayerState ASC Init (Server + Client)
```cpp
// In AMyPlayerState constructor:
AbilitySystemComponent = CreateDefaultSubobject<UAbilitySystemComponent>(TEXT("AbilitySystemComponent"));
AbilitySystemComponent->SetIsReplicated(true);
AbilitySystemComponent->SetReplicationMode(EGameplayEffectReplicationMode::Mixed);
AttributeSet = CreateDefaultSubobject<UMyAttributeSet>(TEXT("AttributeSet"));
SetNetUpdateFrequency(100.f); // UE 5.5+; on <=5.4: NetUpdateFrequency = 100.f;

// In AMyCharacter:
void AMyCharacter::PossessedBy(AController* NewController)
{
	Super::PossessedBy(NewController);
	InitAbilityActorInfo(); // Server
}

void AMyCharacter::OnRep_PlayerState()
{
	Super::OnRep_PlayerState();
	InitAbilityActorInfo(); // Client
}

void AMyCharacter::InitAbilityActorInfo()
{
	if (AMyPlayerState* PS = GetPlayerState<AMyPlayerState>())
	{
		if (UAbilitySystemComponent* ASC = PS->GetAbilitySystemComponent())
		{
			ASC->InitAbilityActorInfo(PS, this);
		}
	}
}
```

## 2. AttributeSet Clamping & Meta Attribute (`IncomingDamage`)
```cpp
#define ATTRIBUTE_ACCESSORS(ClassName, PropertyName) \
	GAMEPLAYATTRIBUTE_PROPERTY_GETTER(ClassName, PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_GETTER(PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_SETTER(PropertyName) \
	GAMEPLAYATTRIBUTE_VALUE_INITTER(PropertyName)

void UMyAttributeSet::PreAttributeChange(const FGameplayAttribute& Attribute, float& NewValue)
{
	Super::PreAttributeChange(Attribute, NewValue);
	if (Attribute == GetHealthAttribute())
	{
		NewValue = FMath::Clamp(NewValue, 0.f, GetMaxHealth());
	}
}

void UMyAttributeSet::PostGameplayEffectExecute(const FGameplayEffectModCallbackData& Data)
{
	Super::PostGameplayEffectExecute(Data);
	if (Data.EvaluatedData.Attribute == GetIncomingDamageAttribute())
	{
		const float Damage = GetIncomingDamage();
		SetIncomingDamage(0.f);
		if (Damage > 0.f)
		{
			SetHealth(FMath::Clamp(GetHealth() - Damage, 0.f, GetMaxHealth()));
		}
	}
	else if (Data.EvaluatedData.Attribute == GetHealthAttribute())
	{
		SetHealth(FMath::Clamp(GetHealth(), 0.f, GetMaxHealth()));
	}
}
```

## 3. UE 5.3–5.5 GAS Deprecation Table
| Deprecated / Removed | Version | Replacement |
|---|---|---|
| `UGameplayEffect::InheritableGameplayEffectTags` | 5.3 | `UAssetTagsGameplayEffectComponent` + `GetAssetTags()` |
| `UGameplayEffect::InheritableOwnedTagsContainer` | 5.3 | `UTargetTagsGameplayEffectComponent` + `GetGrantedTags()` |
| `UGameplayEffect::ApplicationTagRequirements` | 5.3 | `UTargetTagRequirementsGameplayEffectComponent` |
| `UGameplayEffect::ConditionalGameplayEffects` | 5.3 | `UAdditionalEffectsGameplayEffectComponent` |
| `UGameplayAbility::AbilityTags` | 5.5 | `GetAssetTags()` / `SetAssetTags()` |
| `EGameplayAbilityInstancingPolicy::NonInstanced` | 5.5 | `InstancedPerActor` |
| `AActor::NetUpdateFrequency = 100.f` | 5.5 | `SetNetUpdateFrequency(100.f)` |
