# UMG, CommonUI and MVVM C++ Patterns

## 1. `UUserWidget` with `BindWidget` and clean `NativeDestruct`
```cpp
// Public/UI/MyHealthWidget.h
#pragma once
#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "MyHealthWidget.generated.h"

class UProgressBar;
class UTextBlock;
class UMyHealthComponent;

UCLASS(Abstract)
class MYGAME_API UMyHealthWidget : public UUserWidget
{
	GENERATED_BODY()
protected:
	UPROPERTY(meta = (BindWidget))
	TObjectPtr<UProgressBar> HealthBar;

	UPROPERTY(meta = (BindWidgetOptional))
	TObjectPtr<UTextBlock> HealthLabel;

	virtual void NativeConstruct() override;
	virtual void NativeDestruct() override;

private:
	TWeakObjectPtr<UMyHealthComponent> ObservedHealth;

	UFUNCTION()
	void HandleHealthChanged(float NewHealth, float MaxHealth);
};
```
Bind `ObservedHealth->OnHealthChanged.AddDynamic(...)` in `NativeConstruct()` and call `ObservedHealth->OnHealthChanged.RemoveDynamic(...)` in `NativeDestruct()`.

## 2. `UCommonActivatableWidget` Focus & Input Config
```cpp
UWidget* UMyPauseMenu::NativeGetDesiredFocusTarget() const
{
	return ResumeButton ? ResumeButton : Super::NativeGetDesiredFocusTarget();
}

TOptional<FUIInputConfig> UMyPauseMenu::GetDesiredInputConfig() const
{
	return FUIInputConfig(ECommonInputMode::Menu, EMouseCaptureMode::NoCapture);
}
```

## 3. `UMVVMViewModelBase` (`ModelViewViewModel` module)
```cpp
// Public/UI/MyPlayerViewModel.h
#pragma once
#include "CoreMinimal.h"
#include "MVVMViewModelBase.h"
#include "MyPlayerViewModel.generated.h"

UCLASS(BlueprintType)
class MYGAME_API UMyPlayerViewModel : public UMVVMViewModelBase
{
	GENERATED_BODY()
public:
	UFUNCTION(BlueprintPure, FieldNotify)
	float GetHealthPercent() const { return MaxHealth > 0.f ? Health / MaxHealth : 0.f; }

	void SetHealth(float NewHealth)
	{
		if (UE_MVVM_SET_PROPERTY_VALUE(Health, NewHealth))
		{
			UE_MVVM_BROADCAST_FIELD_VALUE_CHANGED(GetHealthPercent);
		}
	}

private:
	UPROPERTY(BlueprintReadOnly, FieldNotify, meta = (AllowPrivateAccess = "true"))
	float Health = 100.f;

	UPROPERTY(BlueprintReadOnly, FieldNotify, meta = (AllowPrivateAccess = "true"))
	float MaxHealth = 100.f;
};
```
Verify exact `FieldNotify` / `UE_MVVM_*` headers in `<EngineRoot>/Engine/Plugins/Runtime/ModelViewViewModel` via `uak-api-check`.
