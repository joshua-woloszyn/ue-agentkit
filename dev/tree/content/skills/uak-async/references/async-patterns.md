# UE::Tasks, FPipe, AsyncTask & FTSTicker Patterns

## 1. `UE::Tasks::Launch` + Safe Game-Thread Callback
```cpp
#include "Tasks/Task.h"
#include "Async/Async.h"

void UMyPathSubsystem::ComputeGridAsync(TArray<FVector> InputPoints)
{
	check(IsInGameThread());
	TWeakObjectPtr<UMyPathSubsystem> WeakThis(this);

	UE::Tasks::Launch(UE_SOURCE_LOCATION,
		[WeakThis, Points = MoveTemp(InputPoints)]() mutable
		{
			// Worker thread: pure C++ math only — zero UObject/UWorld access
			TArray<float> ComputedScores;
			ComputedScores.Reserve(Points.Num());
			for (const FVector& P : Points)
			{
				ComputedScores.Add(P.SizeSquared());
			}

			AsyncTask(ENamedThreads::GameThread,
				[WeakThis, Scores = MoveTemp(ComputedScores)]() mutable
				{
					if (UMyPathSubsystem* Self = WeakThis.Get())
					{
						Self->ApplyComputedScores(MoveTemp(Scores));
					}
				});
		});
}
```

## 2. Serialized Work Queue with `UE::Tasks::FPipe`
```cpp
#include "Tasks/Pipe.h"

// Member on a subsystem/manager:
UE::Tasks::FPipe IoPipe{ UE_SOURCE_LOCATION };

// Enqueue ordered jobs (never run concurrently with each other):
IoPipe.Launch(UE_SOURCE_LOCATION, [Payload = MoveTemp(Data)]()
{
	// Ordered background work
});
```

## 3. `FTSTicker` with Clean Teardown
```cpp
#include "Containers/Ticker.h"

void UMySubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	TickerHandle = FTSTicker::GetCoreTicker().AddTicker(
		FTickerDelegate::CreateUObject(this, &UMySubsystem::HandleTick), 0.25f);
}

void UMySubsystem::Deinitialize()
{
	if (TickerHandle.IsValid())
	{
		FTSTicker::GetCoreTicker().RemoveTicker(TickerHandle);
		TickerHandle.Reset();
	}
	Super::Deinitialize();
}
```
