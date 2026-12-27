# AI Patterns: Safe UBTTaskNode Memory & StateTree Header Checklist

## 1. Shared-Instance `UBTTaskNode` with `NodeMemory` and `FBlackboardKeySelector`
```cpp
// Public/AI/BTTask_WaitForTarget.h
#pragma once
#include "CoreMinimal.h"
#include "BehaviorTree/BTTaskNode.h"
#include "BTTask_WaitForTarget.generated.h"

struct FBTWaitForTargetMemory
{
	float ElapsedSeconds = 0.f;
};

UCLASS()
class MYGAME_API UBTTask_WaitForTarget : public UBTTaskNode
{
	GENERATED_BODY()
public:
	UBTTask_WaitForTarget();

	virtual uint16 GetInstanceMemorySize() const override { return sizeof(FBTWaitForTargetMemory); }
	virtual void InitializeFromAsset(UBehaviorTree& Asset) override;
	virtual EBTNodeResult::Type ExecuteTask(UBehaviorTreeComponent& OwnerComp, uint8* NodeMemory) override;
	virtual void TickTask(UBehaviorTreeComponent& OwnerComp, uint8* NodeMemory, float DeltaSeconds) override;

protected:
	UPROPERTY(EditAnywhere, Category = "Blackboard")
	FBlackboardKeySelector TargetActorKey;

	UPROPERTY(EditAnywhere, Category = "Wait", meta = (ClampMin = "0.0"))
	float TimeoutSeconds = 3.f;
};

// In constructor:
// bNotifyTick = true;
// TargetActorKey.AddObjectFilter(this, GET_MEMBER_NAME_CHECKED(UBTTask_WaitForTarget, TargetActorKey), AActor::StaticClass());
//
// In InitializeFromAsset(UBehaviorTree& Asset):
// Super::InitializeFromAsset(Asset);
// if (UBlackboardData* BB = GetBlackboardAsset()) { TargetActorKey.ResolveSelectedKey(*BB); }
```

## 2. StateTree Header Verification Checklist (run `uak-api-check` first!)
Before authoring C++ StateTree nodes on `{{ engine.version }}`, grep `<EngineRoot>/Engine/Plugins/Runtime/StateTree/Source/StateTreeModule/Public`:
1. Confirm exact base struct name & header: `StateTreeTaskBase.h` (`FStateTreeTaskCommonBase`), `StateTreeConditionBase.h` (`FStateTreeConditionCommonBase`), `StateTreeEvaluatorBase.h` (`FStateTreeEvaluatorCommonBase`).
2. Confirm `GetInstanceDataType()` return type (`const UStruct*`) and `FInstanceDataType` typedef convention.
3. Confirm whether external data uses `Link(FStateTreeLinker& Linker)` + `TStateTreeExternalDataHandle<T>` or `UPROPERTY(EditAnywhere, Category = "Context")` on the instance data struct (UE 5.4/5.5+ shifted heavily toward instance-data Context properties).
4. Confirm exact `EnterState`, `Tick`, `ExitState`, and `TestCondition` parameter signatures (`const FStateTreeExecutionContext&`).
