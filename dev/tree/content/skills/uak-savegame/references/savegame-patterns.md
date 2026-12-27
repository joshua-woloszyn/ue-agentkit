# SaveGame Archive Serialization, FCustomVersion & Round-Trip Test

## 1. `FCustomVersion` Registration
```cpp
// Public/Save/MySaveVersion.h
#pragma once
#include "CoreMinimal.h"
#include "Misc/Guid.h"

struct FMySaveCustomVersion
{
	enum Type
	{
		Initial = 0,
		AddedInventoryWeights = 1,
		VersionPlusOne,
		LatestVersion = VersionPlusOne - 1
	};
	static const FGuid GUID;
};

// Private/Save/MySaveVersion.cpp
// #include "Serialization/CustomVersion.h"
// const FGuid FMySaveCustomVersion::GUID(0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00);
// static FCustomVersionRegistration GRegisterMySaveVersion(
//     FMySaveCustomVersion::GUID, FMySaveCustomVersion::LatestVersion, TEXT("MySaveVersion"));
```

## 2. `UPROPERTY(SaveGame)` Actor Blob Serialization
```cpp
#include "Serialization/MemoryWriter.h"
#include "Serialization/MemoryReader.h"
#include "Serialization/ObjectAndNameAsStringProxyArchive.h"

void SaveActorProperties(AActor* Actor, TArray<uint8>& OutBytes)
{
	OutBytes.Reset();
	FMemoryWriter MemWriter(OutBytes, /*bIsPersistent=*/true);
	FObjectAndNameAsStringProxyArchive Ar(MemWriter, /*bInLoadIfFindFails=*/true);
	Ar.ArIsSaveGame = true;
	Ar.UsingCustomVersion(FMySaveCustomVersion::GUID);
	Actor->Serialize(Ar);
}

void LoadActorProperties(AActor* Actor, const TArray<uint8>& InBytes)
{
	FMemoryReader MemReader(InBytes, /*bIsPersistent=*/true);
	FObjectAndNameAsStringProxyArchive Ar(MemReader, /*bInLoadIfFindFails=*/true);
	Ar.ArIsSaveGame = true;
	Actor->Serialize(Ar);
}
```

## 3. Round-Trip Automation Test Sketch
```cpp
#if WITH_DEV_AUTOMATION_TESTS
IMPLEMENT_SIMPLE_AUTOMATION_TEST(FMySaveRoundTripTest, "{{ project.name }}.SaveGame.RoundTrip",
	EAutomationTestFlags::EditorContext | EAutomationTestFlags::ProductFilter)
bool FMySaveRoundTripTest::RunTest(const FString& Parameters)
{
	UMySaveGame* OutSave = NewObject<UMySaveGame>();
	OutSave->SaveVersion = UMySaveGame::CurrentVersion;
	OutSave->PlayerGold = 420;

	TArray<uint8> Bytes;
	TestTrue(TEXT("SaveGameToMemory"), UGameplayStatics::SaveGameToMemory(OutSave, Bytes));
	UMySaveGame* InSave = Cast<UMySaveGame>(UGameplayStatics::LoadGameFromMemory(Bytes));
	TestNotNull(TEXT("Loaded SaveGame"), InSave);
	if (InSave)
	{
		TestEqual(TEXT("PlayerGold preserved"), InSave->PlayerGold, 420);
	}
	return true;
}
#endif
```
Using `SaveGameToMemory` / `LoadGameFromMemory` keeps unit tests fast and avoids polluting `Saved/SaveGames/`.
