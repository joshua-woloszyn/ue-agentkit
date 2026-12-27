# Deprecated and Frequently Misremembered UE5 APIs (Quick Lookup)

Always confirm exact signatures in `<EngineRoot>/Engine/Source` or `<EngineRoot>/Engine/Plugins` before writing code.

| Old / Hallucinated API | Replacement (UE 5.x) | Notes |
|---|---|---|
| `IsPendingKill()` / `MarkPendingKill()` | `IsValid(Obj)` / `Obj->MarkAsGarbage()` | Deprecated/removed in UE 5.0+ |
| `FTicker::GetCoreTicker()` | `FTSTicker::GetCoreTicker()` (`Containers/Ticker.h`) | Thread-safe ticker since UE 5.0 |
| `ANY_PACKAGE` | `FindFirstObject<T>(Name)` or full object path | Deprecated 5.1, removed 5.8 |
| `FAssetData::AssetClass` / `ObjectPath` / `FARFilter::ClassNames` | `AssetClassPath`, `GetObjectPathString()`, `ClassPaths` (`FTopLevelAssetPath`) | Changed in UE 5.1 |
| `UInputSettings` action/axis mappings | `UEnhancedInputLocalPlayerSubsystem` + `UInputMappingContext` | Deprecated 5.1 |
| `UPlayerMappableInputConfig` | `UEnhancedInputUserSettings` | Deprecated 5.3 |
| `UUserWidget::RemoveFromViewport()` | `RemoveFromParent()` | Deprecated 5.1 |
| `UDataLayerSubsystem` runtime calls | `UDataLayerManager` (`World->GetDataLayerManager()`) | UE 5.3+ |
| `UGameplayEffect` direct `InheritableOwnedTagsContainer` / `InheritableGameplayEffectTags` | `UTargetTagsGameplayEffectComponent`, `UAssetTagsGameplayEffectComponent`, etc. | UE 5.3+ GE Components |
| `UGameplayAbility::AbilityTags` direct access | `GetAssetTags()` / `SetAssetTags()` | Deprecated 5.5 |
| `EGameplayAbilityInstancingPolicy::NonInstanced` | `InstancedPerActor` | Deprecated/removed 5.5 |
| `AActor::NetUpdateFrequency` direct access | `GetNetUpdateFrequency()` / `SetNetUpdateFrequency()` | Deprecated 5.5 |
| `EAutomationTestFlags::ApplicationContextMask` | `EAutomationTestFlags_ApplicationContextMask` (`enum class`) | Changed 5.5 |
| `UMatineeCameraShake` | `UCameraShakeBase` + `UCameraShakePattern` | Legacy Matinee shake deprecated in UE5 |
| `EditorLevelLibrary` (Python/C++) | `EditorActorSubsystem`, `LevelEditorSubsystem`, `UnrealEditorSubsystem` | Deprecated in UE 5.0+ |
| `UNavigationSystem` | `UNavigationSystemV1` | Renamed since 4.20 |
| `FStringAssetReference` | `FSoftObjectPath` | Renamed |
| `UProperty` / `UStructProperty` / `FindField` | `FProperty` / `FStructProperty` / `FindFProperty` | Changed since 4.25 |
| `AActor::Role` / `RemoteRole` / `Instigator` | `GetLocalRole()`, `GetRemoteRole()`, `GetInstigator()` | Accessors required |
| `bEnforceIWYU = true` (`Build.cs`) | `IWYUSupport = IWYUSupport.Full` | Changed 5.2 |
