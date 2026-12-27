# Enhanced Input C++ Binding, Rebinding & Deprecation Reference

## 1. Adding a Mapping Context and Binding Actions
```cpp
#include "EnhancedInputComponent.h"
#include "EnhancedInputSubsystems.h"
#include "InputActionValue.h"

void AMyPlayerController::BeginPlay()
{
	Super::BeginPlay();
	if (ULocalPlayer* LP = GetLocalPlayer())
	{
		if (UEnhancedInputLocalPlayerSubsystem* Sub = LP->GetSubsystem<UEnhancedInputLocalPlayerSubsystem>())
		{
			if (DefaultMappingContext)
			{
				Sub->AddMappingContext(DefaultMappingContext, 0);
			}
		}
	}
}

void AMyCharacter::SetupPlayerInputComponent(UInputComponent* PlayerInputComponent)
{
	Super::SetupPlayerInputComponent(PlayerInputComponent);
	if (UEnhancedInputComponent* EIC = Cast<UEnhancedInputComponent>(PlayerInputComponent))
	{
		if (MoveAction)
		{
			EIC->BindAction(MoveAction, ETriggerEvent::Triggered, this, &AMyCharacter::HandleMove);
		}
	}
}
```

## 2. UE 5.3+ Runtime Rebinding (`UEnhancedInputUserSettings`)
Verify exact `FMapPlayerKeyArgs` fields in `<EngineRoot>/Engine/Plugins/EnhancedInput/Source/EnhancedInput/Public/UserSettings/EnhancedInputUserSettings.h` (`uak-api-check`):
```cpp
#include "UserSettings/EnhancedInputUserSettings.h"

bool RebindKey(APlayerController* PC, UInputMappingContext* IMC, FName MappingName,
	EPlayerMappableKeySlot Slot, FKey NewKey, FGameplayTagContainer& OutFailureReason)
{
	ULocalPlayer* LP = PC ? PC->GetLocalPlayer() : nullptr;
	UEnhancedInputLocalPlayerSubsystem* Sub = LP ? LP->GetSubsystem<UEnhancedInputLocalPlayerSubsystem>() : nullptr;
	UEnhancedInputUserSettings* Settings = Sub ? Sub->GetUserSettings() : nullptr;
	if (!Settings)
	{
		return false;
	}
	if (IMC)
	{
		Settings->RegisterInputMappingContext(IMC);
	}
	FMapPlayerKeyArgs Args;
	Args.MappingName = MappingName;
	Args.Slot = Slot;
	Args.NewKey = NewKey;
	Settings->MapPlayerKey(Args, OutFailureReason);
	if (OutFailureReason.IsEmpty())
	{
		Settings->AsyncSaveSettings();
		return true;
	}
	return false;
}
```

## 3. Deprecation Do-Not-Use Table
| Deprecated API | Version | Use instead |
|---|---|---|
| `UInputSettings::AddActionMapping` / `AxisMappings` | UE 5.1 | `UInputAction` + `UInputMappingContext` + `UEnhancedInputLocalPlayerSubsystem` |
| `UPlayerMappableInputConfig` (`AddPlayerMappableConfig`) | UE 5.3 | `UEnhancedInputUserSettings::RegisterInputMappingContext` + `MapPlayerKey` |
| `FEnhancedActionKeyMapping::PlayerMappableOptions` (direct) | UE 5.3+ | `UPlayerMappableKeySettings` (`SettingBehavior` on `IMC_` / `IA_`) |
